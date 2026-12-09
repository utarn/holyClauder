"""Git-backed Time Machine checkpoint engine for HolyClauder (ADR-0003).

Every checkpoint is a standard Git commit inside a project directory.
Undo is always non-destructive:
- Before restoring, any dirty working-tree edits and non-ignored untracked
  files (or clean ``HEAD``) are snapshotted onto a hidden Git ref under
  ``refs/holyclauder/undo-backups/<timestamp>`` via a temporary
  ``GIT_INDEX_FILE`` without mutating ``HEAD`` or the real index.
- Dirty-tree ``undo`` restores ``HEAD`` cleanly while preserving ignored files.
- Clean-tree ``undo`` and ``undo --to <sha>`` create an append-only restore
  commit so branch history is never rewritten.
- ``redo`` restores the latest ``refs/holyclauder/undo-backups/*`` snapshot
  via an append-only commit and deletes the consumed backup ref.
- Before every stage, untracked ``.env``, ``.env*.local``, ``*.pem``, and
  ``*.key`` files (excluding ``.env.example``, ``.env.sample``, and
  ``.env.template``) are automatically ensured in ``.gitignore`` and never
  staged or deleted.

This module uses the Python standard library only so it can be imported both by
the standalone ``hc-checkpoint`` CLI and by the terminal router HTTP API.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import subprocess
import tempfile
from typing import Any

UNDO_BACKUP_REF_PREFIX = "refs/holyclauder/undo-backups/"
DEFAULT_BRANCH = "main"
DEFAULT_LIST_LIMIT = 20
MAX_LIST_LIMIT = 200
GIT_TIMEOUT_SECONDS = 30.0

FALLBACK_COMMITTER_NAME = "HolyClauder Checkpoint"
FALLBACK_COMMITTER_EMAIL = "checkpoint@holyclauder.local"

ALLOWED_ENV_TEMPLATES: frozenset[str] = frozenset(
    {
        ".env.example",
        ".env.sample",
        ".env.template",
    }
)

DEFAULT_GITIGNORE_ENTRIES: tuple[str, ...] = (
    ".env",
    ".env.local",
    ".env.*.local",
    "*.pem",
    "*.key",
    "node_modules/",
    ".venv/",
    "venv/",
    "__pycache__/",
    "*.pyc",
    ".next/",
    ".nuxt/",
    ".astro/",
    ".svelte-kit/",
    ".cache/",
    ".turbo/",
    "dist/",
    "build/",
    "target/",
    ".DS_Store",
    ".uploads/",
)

DEFAULT_GITIGNORE_TEMPLATE = """# Secrets & private keys (protected by HolyClauder checkpoints)
.env
.env.local
.env.*.local
*.pem
*.key

# Dependencies & virtual environments
node_modules/
.venv/
venv/
__pycache__/
*.pyc

# Framework & build outputs
.next/
.nuxt/
.astro/
.svelte-kit/
.cache/
.turbo/
dist/
build/
target/

# OS & HolyClauder transient uploads
.DS_Store
.uploads/
"""

_SAFE_REV_RE = re.compile(r"^[A-Za-z0-9._/~^@:{}-]+$")
_TIMESTAMP_PREFIX_RE = re.compile(r"^(\d{8}T\d{6}\d{6})Z")


class CheckpointError(ValueError):
    """Structured error raised for invalid or failed checkpoint operations."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "checkpoint_error",
        status: int = 400,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def is_allowed_env_template(name: str) -> bool:
    """Return True when *name* is an allowed non-secret ``.env`` template."""
    if not name:
        return False
    return name.lower() in ALLOWED_ENV_TEMPLATES


def is_guarded_secret_path(rel_path: str) -> bool:
    """Return True when *rel_path* is a secret file guarded from staging.

    Matches ``.env``, ``.env*.local`` (including ``.env.local`` and
    ``.env.production.local``), ``*.pem``, and ``*.key`` anywhere in the
    repository, while explicitly excluding ``.env.example``, ``.env.sample``,
    and ``.env.template``.
    """
    if not rel_path:
        return False
    normalized = rel_path.replace("\\", "/")
    name = PurePosixPath(normalized).name
    if not name:
        return False
    lower = name.lower()
    if is_allowed_env_template(lower):
        return False
    if lower == ".env":
        return True
    if lower.startswith(".env") and lower.endswith(".local"):
        return True
    if lower.endswith(".pem") or lower.endswith(".key"):
        return True
    return False


def _canonical_secret_pattern(rel_path: str) -> str:
    """Return the canonical ``.gitignore`` pattern covering *rel_path*."""
    name = PurePosixPath(rel_path.replace("\\", "/")).name
    lower = name.lower()
    if lower == ".env":
        return ".env"
    if lower == ".env.local":
        return ".env.local"
    if lower.startswith(".env") and lower.endswith(".local"):
        return ".env*.local"
    if lower.endswith(".pem"):
        return "*.pem"
    if lower.endswith(".key"):
        return "*.key"
    return f"/{rel_path.replace(os.sep, '/').lstrip('/')}"


def _build_git_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    base = dict(os.environ if env is None else env)
    base.setdefault("GIT_TERMINAL_PROMPT", "0")
    return base


def _run_git(
    cwd: Path,
    args: list[str],
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
    check: bool = True,
    text: bool = True,
    timeout: float = GIT_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[Any]:
    git_env = _build_git_env(env)
    try:
        result = subprocess.run(
            [git_bin, *args],
            cwd=str(cwd),
            env=git_env,
            capture_output=True,
            text=text,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise CheckpointError(
            f"Git executable not found: {git_bin}",
            code="git_not_found",
            status=500,
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise CheckpointError(
            f"Git command timed out: git {' '.join(args)}",
            code="git_timeout",
            status=504,
        ) from exc
    except OSError as exc:
        raise CheckpointError(
            f"Failed to run git: {exc}",
            code="git_error",
            status=500,
        ) from exc

    if check and result.returncode != 0:
        detail = (
            result.stderr.decode("utf-8", errors="replace")
            if isinstance(result.stderr, bytes)
            else (result.stderr or "")
        ).strip()
        if not detail:
            detail = (
                result.stdout.decode("utf-8", errors="replace")
                if isinstance(result.stdout, bytes)
                else (result.stdout or "")
            ).strip()
        raise CheckpointError(
            detail or f"git {args[0]} failed with exit code {result.returncode}",
            code="git_failed",
            status=500,
        )
    return result


def _validate_project_dir(project_dir: str | os.PathLike[str]) -> Path:
    path = Path(project_dir).expanduser().resolve()
    if not path.exists():
        raise CheckpointError(
            f"Project directory does not exist: {path}",
            code="directory_not_found",
            status=404,
        )
    if not path.is_dir():
        raise CheckpointError(
            f"Project path is not a directory: {path}",
            code="not_a_directory",
            status=400,
        )
    return path


def _find_repo_root(
    project_dir: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> Path | None:
    res = _run_git(
        project_dir,
        ["rev-parse", "--show-toplevel"],
        env=env,
        git_bin=git_bin,
        check=False,
    )
    if res.returncode != 0:
        return None
    top = res.stdout.strip()
    if not top:
        return None
    return Path(top).resolve()


def _has_head(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> bool:
    res = _run_git(
        repo_root,
        ["rev-parse", "--verify", "--quiet", "HEAD^{commit}"],
        env=env,
        git_bin=git_bin,
        check=False,
    )
    return res.returncode == 0


def _current_branch(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> str | None:
    res = _run_git(
        repo_root,
        ["symbolic-ref", "--short", "-q", "HEAD"],
        env=env,
        git_bin=git_bin,
        check=False,
    )
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    return None


def _read_commit_info(
    repo_root: Path,
    rev: str,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, str]:
    res = _run_git(
        repo_root,
        ["show", "-s", "--format=%H%x1f%h%x1f%cI%x1f%s", rev],
        env=env,
        git_bin=git_bin,
    )
    parts = res.stdout.rstrip("\r\n").split("\x1f", 3)
    if len(parts) != 4:
        raise CheckpointError(
            f"Unable to read checkpoint metadata for {rev}",
            code="invalid_commit",
            status=500,
        )
    return {
        "sha": parts[0],
        "short_sha": parts[1],
        "timestamp": parts[2],
        "message": parts[3],
    }


def _resolve_commit_sha(
    repo_root: Path,
    rev: str,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> str:
    candidate = rev.strip()
    if not candidate or candidate.startswith("-") or not _SAFE_REV_RE.match(candidate):
        raise CheckpointError(
            f"Invalid checkpoint reference: {rev}",
            code="invalid_reference",
            status=400,
        )
    res = _run_git(
        repo_root,
        ["rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"],
        env=env,
        git_bin=git_bin,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        raise CheckpointError(
            f"Checkpoint not found: {candidate}",
            code="checkpoint_not_found",
            status=404,
        )
    return res.stdout.strip()


def _commit_tree_sha(
    repo_root: Path,
    rev: str,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> str:
    res = _run_git(
        repo_root,
        ["rev-parse", "--verify", f"{rev}^{{tree}}"],
        env=env,
        git_bin=git_bin,
    )
    return res.stdout.strip()


def _commit_count(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> int:
    if not _has_head(repo_root, env=env, git_bin=git_bin):
        return 0
    res = _run_git(
        repo_root,
        ["rev-list", "--count", "HEAD"],
        env=env,
        git_bin=git_bin,
    )
    return int(res.stdout.strip() or "0")


def _get_dirty_files(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> list[dict[str, str]]:
    """Return changed/untracked non-ignored entries via ``git status --porcelain -uall -z``."""
    res = _run_git(
        repo_root,
        ["status", "--porcelain=v1", "-uall", "-z"],
        env=env,
        git_bin=git_bin,
        text=False,
    )
    raw: bytes = res.stdout
    if not raw:
        return []

    tokens = raw.split(b"\x00")
    entries: list[dict[str, str]] = []
    idx = 0
    while idx < len(tokens):
        token = tokens[idx]
        idx += 1
        if not token or len(token) < 4:
            continue
        status_code = token[:2].decode("ascii", errors="replace")
        path = token[3:].decode("utf-8", errors="surrogateescape")
        # Renames and copies emit a second NUL-terminated original path.
        if status_code[0] in ("R", "C") or status_code[1] in ("R", "C"):
            idx += 1
        entries.append({"status": status_code, "path": path})
    return entries


def _list_untracked_files(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> list[str]:
    res = _run_git(
        repo_root,
        ["ls-files", "--others", "--exclude-standard", "-z"],
        env=env,
        git_bin=git_bin,
        text=False,
    )
    raw: bytes = res.stdout
    if not raw:
        return []
    return [
        part.decode("utf-8", errors="surrogateescape")
        for part in raw.split(b"\x00")
        if part
    ]


def _list_newly_staged_files(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> list[str]:
    """Return files staged as newly Added (not present in HEAD)."""
    if _has_head(repo_root, env=env, git_bin=git_bin):
        res = _run_git(
            repo_root,
            ["diff", "--cached", "--name-only", "--diff-filter=A", "-z"],
            env=env,
            git_bin=git_bin,
            text=False,
        )
    else:
        res = _run_git(
            repo_root,
            ["ls-files", "--cached", "-z"],
            env=env,
            git_bin=git_bin,
            text=False,
        )
    raw: bytes = res.stdout
    if not raw:
        return []
    return [
        part.decode("utf-8", errors="surrogateescape")
        for part in raw.split(b"\x00")
        if part
    ]


def _is_git_ignored(
    repo_root: Path,
    rel_path: str,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> bool:
    res = _run_git(
        repo_root,
        ["check-ignore", "-q", "--", rel_path],
        env=env,
        git_bin=git_bin,
        check=False,
    )
    return res.returncode == 0


def _append_gitignore_patterns(gitignore_path: Path, patterns: list[str]) -> list[str]:
    """Append missing *patterns* to ``.gitignore`` cleanly, preserving user lines."""
    if not patterns:
        return []
    existing_text = ""
    if gitignore_path.exists():
        try:
            existing_text = gitignore_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise CheckpointError(
                f"Cannot read {gitignore_path}: {exc}",
                code="gitignore_unreadable",
                status=500,
            ) from exc

    existing_lines = {line.strip() for line in existing_text.splitlines()}
    to_add: list[str] = []
    for pattern in patterns:
        if pattern not in existing_lines and pattern not in to_add:
            to_add.append(pattern)

    if not to_add:
        return []

    prefix = existing_text
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    updated = prefix + "\n".join(to_add) + "\n"
    gitignore_path.write_text(updated, encoding="utf-8")
    return to_add


def _ensure_default_gitignore(repo_root: Path) -> tuple[bool, list[str]]:
    """Create or augment ``.gitignore`` with safe default rules."""
    gitignore_path = repo_root / ".gitignore"
    if not gitignore_path.exists():
        gitignore_path.write_text(DEFAULT_GITIGNORE_TEMPLATE, encoding="utf-8")
        return True, list(DEFAULT_GITIGNORE_ENTRIES)

    added = _append_gitignore_patterns(gitignore_path, list(DEFAULT_GITIGNORE_ENTRIES))
    return False, added


def _ensure_git_identity(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> bool:
    """Apply a local committer fallback only when Git identity is unset."""
    git_env = _build_git_env(env)
    applied = False

    has_env_name = bool(
        (git_env.get("GIT_COMMITTER_NAME") or "").strip()
        and (git_env.get("GIT_AUTHOR_NAME") or "").strip()
    )
    if not has_env_name:
        res_name = _run_git(
            repo_root,
            ["config", "--get", "user.name"],
            env=git_env,
            git_bin=git_bin,
            check=False,
        )
        if res_name.returncode != 0 or not res_name.stdout.strip():
            _run_git(
                repo_root,
                ["config", "--local", "user.name", FALLBACK_COMMITTER_NAME],
                env=git_env,
                git_bin=git_bin,
            )
            applied = True

    has_env_email = bool(
        (git_env.get("GIT_COMMITTER_EMAIL") or "").strip()
        and (git_env.get("GIT_AUTHOR_EMAIL") or "").strip()
    )
    if not has_env_email:
        res_email = _run_git(
            repo_root,
            ["config", "--get", "user.email"],
            env=git_env,
            git_bin=git_bin,
            check=False,
        )
        if res_email.returncode != 0 or not res_email.stdout.strip():
            _run_git(
                repo_root,
                ["config", "--local", "user.email", FALLBACK_COMMITTER_EMAIL],
                env=git_env,
                git_bin=git_bin,
            )
            applied = True

    return applied


def enforce_secret_guardrail(
    repo_root: str | os.PathLike[str],
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> list[str]:
    """Auto-ignore untracked secret files and ensure they are never staged.

    Returns the sorted list of relative paths that were auto-ignored or
    unstaged during this pass.
    """
    root = Path(repo_root).resolve()
    gitignore_path = root / ".gitignore"
    guarded: list[str] = []

    # 1. Unstage any newly-added (never committed in HEAD) secret files first.
    newly_staged = _list_newly_staged_files(root, env=env, git_bin=git_bin)
    staged_secrets = [p for p in newly_staged if is_guarded_secret_path(p)]
    if staged_secrets:
        _run_git(
            root,
            ["rm", "--cached", "--ignore-unmatch", "-q", "--", *staged_secrets],
            env=env,
            git_bin=git_bin,
        )
        guarded.extend(staged_secrets)

    # 2. Detect all untracked non-ignored secret files.
    untracked = _list_untracked_files(root, env=env, git_bin=git_bin)
    untracked_secrets = [p for p in untracked if is_guarded_secret_path(p)]

    if untracked_secrets:
        canonical_patterns = [_canonical_secret_pattern(p) for p in untracked_secrets]
        _append_gitignore_patterns(gitignore_path, canonical_patterns)

        # If a negation rule (e.g. `!.env`) in an existing .gitignore still
        # leaves a secret unignored, append an explicit anchored override.
        still_unignored: list[str] = []
        for rel in untracked_secrets:
            if not _is_git_ignored(root, rel, env=env, git_bin=git_bin):
                still_unignored.append("/" + rel.replace("\\", "/").lstrip("/"))
        if still_unignored:
            existing = gitignore_path.read_text(encoding="utf-8") if gitignore_path.exists() else ""
            if existing and not existing.endswith("\n"):
                existing += "\n"
            gitignore_path.write_text(
                existing + "\n".join(still_unignored) + "\n",
                encoding="utf-8",
            )
        guarded.extend(untracked_secrets)

    return sorted(set(guarded))


def _list_backup_refs(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> list[dict[str, str]]:
    """Return undo backup refs sorted oldest-to-newest by refname."""
    res = _run_git(
        repo_root,
        [
            "for-each-ref",
            "--sort=refname",
            "--format=%(refname)%09%(objectname)",
            UNDO_BACKUP_REF_PREFIX.rstrip("/"),
        ],
        env=env,
        git_bin=git_bin,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    refs: list[dict[str, str]] = []
    for line in res.stdout.splitlines():
        if not line.strip() or "\t" not in line:
            continue
        refname, sha = line.split("\t", 1)
        refs.append({"ref": refname.strip(), "sha": sha.strip()})
    return refs


def _next_backup_ref_name(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> str:
    """Generate a strictly monotonic UTC timestamp ref under ``UNDO_BACKUP_REF_PREFIX``."""
    now = datetime.now(timezone.utc)
    ts_str = now.strftime("%Y%m%dT%H%M%S%f")

    existing = _list_backup_refs(repo_root, env=env, git_bin=git_bin)
    if existing:
        last_leaf = existing[-1]["ref"][len(UNDO_BACKUP_REF_PREFIX) :]
        match = _TIMESTAMP_PREFIX_RE.match(last_leaf)
        if match and match.group(1) >= ts_str:
            # Parse last timestamp and increment by 1 microsecond for strict LIFO ordering.
            last_dt = datetime.strptime(match.group(1), "%Y%m%dT%H%M%S%f").replace(
                tzinfo=timezone.utc
            )
            bumped = last_dt + timedelta(microseconds=1)
            ts_str = bumped.strftime("%Y%m%dT%H%M%S%f")

    suffix = secrets.token_hex(2)
    return f"{UNDO_BACKUP_REF_PREFIX}{ts_str}Z-{suffix}"


def _snapshot_to_backup_ref(
    repo_root: Path,
    message: str,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> tuple[str, str]:
    """Snapshot working tree onto a hidden safety ref using a temporary index.

    Never mutates ``HEAD``, the active branch, or the real ``.git/index``.
    """
    base_env = _build_git_env(env)
    has_head = _has_head(repo_root, env=base_env, git_bin=git_bin)
    head_sha = (
        _run_git(repo_root, ["rev-parse", "HEAD"], env=base_env, git_bin=git_bin).stdout.strip()
        if has_head
        else None
    )

    tmp_dir = tempfile.mkdtemp(prefix="hc-checkpoint-index-")
    # Do not pre-create the file: Git treats a 0-byte file as a corrupt index.
    tmp_index = os.path.join(tmp_dir, "index")
    try:
        tmp_env = {**base_env, "GIT_INDEX_FILE": tmp_index}
        if has_head:
            _run_git(repo_root, ["read-tree", "HEAD"], env=tmp_env, git_bin=git_bin)
        _run_git(repo_root, ["add", "-A"], env=tmp_env, git_bin=git_bin)

        # Defense in depth: ensure zero newly-added secret files ever enter the backup tree.
        staged_new = _list_newly_staged_files(repo_root, env=tmp_env, git_bin=git_bin)
        leaked = [p for p in staged_new if is_guarded_secret_path(p)]
        if leaked:
            _run_git(
                repo_root,
                ["rm", "--cached", "--ignore-unmatch", "-q", "--", *leaked],
                env=tmp_env,
                git_bin=git_bin,
            )

        tree_sha = _run_git(
            repo_root, ["write-tree"], env=tmp_env, git_bin=git_bin
        ).stdout.strip()
        commit_args = ["commit-tree", tree_sha, "-m", message]
        if head_sha:
            commit_args.extend(["-p", head_sha])
        snapshot_sha = _run_git(
            repo_root, commit_args, env=tmp_env, git_bin=git_bin
        ).stdout.strip()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    ref_name = _next_backup_ref_name(repo_root, env=base_env, git_bin=git_bin)
    _run_git(
        repo_root,
        ["update-ref", ref_name, snapshot_sha],
        env=base_env,
        git_bin=git_bin,
    )
    return ref_name, snapshot_sha


def _clean_untracked_preserving_secrets(
    repo_root: Path,
    exclude_paths: list[str],
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> None:
    """Remove non-ignored untracked files without touching ignored or secret files."""
    args = ["clean", "-fd"]
    for rel in exclude_paths:
        if rel:
            anchored = "/" + rel.replace("\\", "/").lstrip("/")
            args.extend(["-e", anchored])
    _run_git(repo_root, args, env=env, git_bin=git_bin)


def _index_differs_from_head(
    repo_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> bool:
    if _has_head(repo_root, env=env, git_bin=git_bin):
        res = _run_git(
            repo_root,
            ["diff", "--cached", "--quiet"],
            env=env,
            git_bin=git_bin,
            check=False,
        )
        return res.returncode != 0
    res = _run_git(
        repo_root,
        ["ls-files", "--cached", "-z"],
        env=env,
        git_bin=git_bin,
        text=False,
    )
    return bool(res.stdout)


def checkpoint_init(
    project_dir: str | os.PathLike[str],
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Initialize Git on ``main`` with safe ``.gitignore`` defaults and fallback identity."""
    target = _validate_project_dir(project_dir)
    existing_root = _find_repo_root(target, env=env, git_bin=git_bin)

    if existing_root is None:
        _run_git(
            target,
            ["init", "-b", DEFAULT_BRANCH],
            env=env,
            git_bin=git_bin,
        )
        repo_root = target
        newly_initialized = True
    else:
        repo_root = existing_root
        newly_initialized = False

    gitignore_created, gitignore_added = _ensure_default_gitignore(repo_root)
    fallback_identity_applied = _ensure_git_identity(
        repo_root, env=env, git_bin=git_bin
    )
    branch = _current_branch(repo_root, env=env, git_bin=git_bin)

    return {
        "ok": True,
        "action": "init",
        "repo_root": str(repo_root),
        "branch": branch,
        "initialized": newly_initialized,
        "is_repo": True,
        "gitignore_created": gitignore_created,
        "gitignore_added": gitignore_added,
        "fallback_identity_applied": fallback_identity_applied,
    }


def checkpoint_status(
    project_dir: str | os.PathLike[str],
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Return structured checkpoint status for a project directory."""
    target = _validate_project_dir(project_dir)
    repo_root = _find_repo_root(target, env=env, git_bin=git_bin)

    if repo_root is None:
        return {
            "ok": True,
            "action": "status",
            "path": str(target),
            "repo_root": None,
            "initialized": False,
            "branch": None,
            "has_commits": False,
            "dirty": False,
            "dirty_count": 0,
            "changed_files": [],
            "latest_checkpoint": None,
            "checkpoint_count": 0,
            "can_undo": False,
            "can_redo": False,
            "redo_count": 0,
            "latest_redo_ref": None,
        }

    branch = _current_branch(repo_root, env=env, git_bin=git_bin)
    has_commits = _has_head(repo_root, env=env, git_bin=git_bin)
    changed_files = _get_dirty_files(repo_root, env=env, git_bin=git_bin)
    dirty = len(changed_files) > 0
    latest_checkpoint = (
        _read_commit_info(repo_root, "HEAD", env=env, git_bin=git_bin)
        if has_commits
        else None
    )
    count = _commit_count(repo_root, env=env, git_bin=git_bin)
    backup_refs = _list_backup_refs(repo_root, env=env, git_bin=git_bin)
    can_undo = has_commits and (dirty or count >= 2)
    can_redo = len(backup_refs) > 0

    return {
        "ok": True,
        "action": "status",
        "path": str(target),
        "repo_root": str(repo_root),
        "initialized": True,
        "branch": branch,
        "has_commits": has_commits,
        "dirty": dirty,
        "dirty_count": len(changed_files),
        "changed_files": changed_files,
        "latest_checkpoint": latest_checkpoint,
        "checkpoint_count": count,
        "can_undo": can_undo,
        "can_redo": can_redo,
        "redo_count": len(backup_refs),
        "latest_redo_ref": backup_refs[-1]["ref"] if backup_refs else None,
    }


def checkpoint_save(
    project_dir: str | os.PathLike[str],
    message: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Save a named checkpoint, auto-initializing Git and enforcing the secret guardrail."""
    target = _validate_project_dir(project_dir)
    repo_root = _find_repo_root(target, env=env, git_bin=git_bin)
    auto_initialized = False
    fallback_identity_applied = False

    if repo_root is None:
        init_res = checkpoint_init(target, env=env, git_bin=git_bin)
        repo_root = Path(init_res["repo_root"])
        auto_initialized = True
        fallback_identity_applied = bool(init_res["fallback_identity_applied"])
    else:
        fallback_identity_applied = _ensure_git_identity(
            repo_root, env=env, git_bin=git_bin
        )

    ignored_secrets = enforce_secret_guardrail(repo_root, env=env, git_bin=git_bin)

    _run_git(repo_root, ["add", "-A"], env=env, git_bin=git_bin)

    # Belt-and-suspenders: never allow newly-added guarded secrets to remain staged.
    post_staged = _list_newly_staged_files(repo_root, env=env, git_bin=git_bin)
    leaked = [p for p in post_staged if is_guarded_secret_path(p)]
    if leaked:
        _run_git(
            repo_root,
            ["rm", "--cached", "--ignore-unmatch", "-q", "--", *leaked],
            env=env,
            git_bin=git_bin,
        )
        ignored_secrets = sorted(set(ignored_secrets + leaked))

    has_head = _has_head(repo_root, env=env, git_bin=git_bin)
    branch = _current_branch(repo_root, env=env, git_bin=git_bin)

    if not _index_differs_from_head(repo_root, env=env, git_bin=git_bin):
        latest = (
            _read_commit_info(repo_root, "HEAD", env=env, git_bin=git_bin)
            if has_head
            else None
        )
        return {
            "ok": True,
            "action": "save",
            "repo_root": str(repo_root),
            "branch": branch,
            "created": False,
            "auto_initialized": auto_initialized,
            "fallback_identity_applied": fallback_identity_applied,
            "ignored_secrets": ignored_secrets,
            "checkpoint": latest,
            "message": "No changes to save",
        }

    clean_message = (message or "").strip()
    if not clean_message:
        if not has_head:
            clean_message = "Initial checkpoint"
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            clean_message = f"Checkpoint {stamp}"

    _run_git(
        repo_root,
        ["-c", "commit.gpgsign=false", "commit", "-m", clean_message],
        env=env,
        git_bin=git_bin,
    )
    info = _read_commit_info(repo_root, "HEAD", env=env, git_bin=git_bin)
    return {
        "ok": True,
        "action": "save",
        "repo_root": str(repo_root),
        "branch": branch,
        "created": True,
        "auto_initialized": auto_initialized,
        "fallback_identity_applied": fallback_identity_applied,
        "ignored_secrets": ignored_secrets,
        "checkpoint": info,
    }


def checkpoint_list(
    project_dir: str | os.PathLike[str],
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """List recent checkpoints in reverse chronological order."""
    target = _validate_project_dir(project_dir)
    if limit < 1:
        raise CheckpointError(
            "limit must be at least 1",
            code="invalid_limit",
            status=400,
        )
    capped_limit = min(limit, MAX_LIST_LIMIT)
    repo_root = _find_repo_root(target, env=env, git_bin=git_bin)

    if repo_root is None:
        return {
            "ok": True,
            "action": "list",
            "repo_root": None,
            "initialized": False,
            "branch": None,
            "checkpoints": [],
            "total": 0,
        }

    branch = _current_branch(repo_root, env=env, git_bin=git_bin)
    if not _has_head(repo_root, env=env, git_bin=git_bin):
        return {
            "ok": True,
            "action": "list",
            "repo_root": str(repo_root),
            "initialized": True,
            "branch": branch,
            "checkpoints": [],
            "total": 0,
        }

    res = _run_git(
        repo_root,
        [
            "log",
            "-n",
            str(capped_limit),
            "--format=%H%x1f%h%x1f%cI%x1f%s%x1e",
            "HEAD",
        ],
        env=env,
        git_bin=git_bin,
    )
    checkpoints: list[dict[str, str]] = []
    for record in res.stdout.split("\x1e"):
        cleaned = record.strip("\r\n")
        if not cleaned:
            continue
        parts = cleaned.split("\x1f", 3)
        if len(parts) != 4:
            continue
        checkpoints.append(
            {
                "sha": parts[0],
                "short_sha": parts[1],
                "timestamp": parts[2],
                "message": parts[3],
            }
        )

    total = _commit_count(repo_root, env=env, git_bin=git_bin)
    return {
        "ok": True,
        "action": "list",
        "repo_root": str(repo_root),
        "initialized": True,
        "branch": branch,
        "checkpoints": checkpoints,
        "total": total,
    }


def checkpoint_undo(
    project_dir: str | os.PathLike[str],
    *,
    to_sha: str | None = None,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Non-destructively undo dirty edits or restore an earlier checkpoint."""
    target = _validate_project_dir(project_dir)
    repo_root = _find_repo_root(target, env=env, git_bin=git_bin)
    if repo_root is None or not _has_head(repo_root, env=env, git_bin=git_bin):
        raise CheckpointError(
            "No checkpoints exist yet in this project.",
            code="no_checkpoints",
            status=400,
        )

    _ensure_git_identity(repo_root, env=env, git_bin=git_bin)

    # Identify dirty changes BEFORE auto-ignoring secrets so adding a missing
    # .env rule doesn't misclassify an otherwise clean repo as dirty.
    pre_dirty = _get_dirty_files(repo_root, env=env, git_bin=git_bin)
    non_secret_dirty = [
        item
        for item in pre_dirty
        if not (item["status"] == "??" and is_guarded_secret_path(item["path"]))
    ]
    is_dirty = len(non_secret_dirty) > 0

    ignored_secrets = enforce_secret_guardrail(repo_root, env=env, git_bin=git_bin)
    branch = _current_branch(repo_root, env=env, git_bin=git_bin)
    head_info = _read_commit_info(repo_root, "HEAD", env=env, git_bin=git_bin)

    # Case 1: Dirty-tree undo without --to -> snapshot dirty state, restore HEAD.
    if to_sha is None and is_dirty:
        backup_ref, backup_sha = _snapshot_to_backup_ref(
            repo_root,
            f"undo-backup: dirty working tree before restoring {head_info['short_sha']}",
            env=env,
            git_bin=git_bin,
        )
        clean_excludes = list(ignored_secrets)
        if ignored_secrets:
            clean_excludes.append(".gitignore")
        _clean_untracked_preserving_secrets(
            repo_root, clean_excludes, env=env, git_bin=git_bin
        )
        _run_git(repo_root, ["reset", "--hard", "HEAD"], env=env, git_bin=git_bin)

        return {
            "ok": True,
            "action": "undo",
            "mode": "dirty_restore_head",
            "repo_root": str(repo_root),
            "branch": branch,
            "changed": True,
            "backup_ref": backup_ref,
            "backup_sha": backup_sha,
            "restored_to": head_info,
            "checkpoint": head_info,
            "ignored_secrets": ignored_secrets,
        }

    # Case 2 & 3: Clean-tree undo (target = HEAD~1) or explicit --to <sha>.
    if to_sha is None:
        parent_res = _run_git(
            repo_root,
            ["rev-parse", "--verify", "--quiet", "HEAD~1^{commit}"],
            env=env,
            git_bin=git_bin,
            check=False,
        )
        if parent_res.returncode != 0 or not parent_res.stdout.strip():
            raise CheckpointError(
                "Already at the first checkpoint; there is no earlier checkpoint to restore.",
                code="no_earlier_checkpoint",
                status=400,
            )
        target_sha = parent_res.stdout.strip()
    else:
        target_sha = _resolve_commit_sha(repo_root, to_sha, env=env, git_bin=git_bin)

    target_info = _read_commit_info(repo_root, target_sha, env=env, git_bin=git_bin)
    target_tree = _commit_tree_sha(repo_root, target_sha, env=env, git_bin=git_bin)
    head_tree = _commit_tree_sha(repo_root, "HEAD", env=env, git_bin=git_bin)

    # If clean and target tree already matches HEAD, avoid creating an empty commit.
    if not is_dirty and target_tree == head_tree:
        return {
            "ok": True,
            "action": "undo",
            "mode": "already_at_target",
            "repo_root": str(repo_root),
            "branch": branch,
            "changed": False,
            "backup_ref": None,
            "backup_sha": None,
            "restored_to": target_info,
            "checkpoint": head_info,
            "ignored_secrets": ignored_secrets,
        }

    snapshot_label = (
        f"undo-backup: dirty working tree before restoring {target_info['short_sha']}"
        if is_dirty
        else f"undo-backup: clean HEAD {head_info['short_sha']} before restoring {target_info['short_sha']}"
    )
    backup_ref, backup_sha = _snapshot_to_backup_ref(
        repo_root, snapshot_label, env=env, git_bin=git_bin
    )

    # Remove non-ignored untracked files before read-tree so nothing collides
    # with restored paths, while keeping ignored files (such as .env) intact.
    clean_excludes = list(ignored_secrets)
    if ignored_secrets:
        clean_excludes.append(".gitignore")
    _clean_untracked_preserving_secrets(
        repo_root, clean_excludes, env=env, git_bin=git_bin
    )

    _run_git(
        repo_root,
        ["read-tree", "--reset", "-u", target_sha],
        env=env,
        git_bin=git_bin,
    )

    if _index_differs_from_head(repo_root, env=env, git_bin=git_bin):
        commit_msg = (
            f"Undo: restored to {target_info['short_sha']} — {target_info['message']}"
        )
        _run_git(
            repo_root,
            ["-c", "commit.gpgsign=false", "commit", "-m", commit_msg],
            env=env,
            git_bin=git_bin,
        )
        new_head = _read_commit_info(repo_root, "HEAD", env=env, git_bin=git_bin)
        mode = "append_only_restore"
    else:
        new_head = head_info
        mode = "dirty_restore_head"

    return {
        "ok": True,
        "action": "undo",
        "mode": mode,
        "repo_root": str(repo_root),
        "branch": branch,
        "changed": True,
        "backup_ref": backup_ref,
        "backup_sha": backup_sha,
        "restored_to": target_info,
        "checkpoint": new_head,
        "ignored_secrets": ignored_secrets,
    }


def checkpoint_redo(
    project_dir: str | os.PathLike[str],
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Restore the latest ``refs/holyclauder/undo-backups/*`` snapshot and consume it."""
    target = _validate_project_dir(project_dir)
    repo_root = _find_repo_root(target, env=env, git_bin=git_bin)
    if repo_root is None or not _has_head(repo_root, env=env, git_bin=git_bin):
        raise CheckpointError(
            "Nothing to redo (no checkpoints exist in this project).",
            code="nothing_to_redo",
            status=400,
        )

    backup_refs = _list_backup_refs(repo_root, env=env, git_bin=git_bin)
    if not backup_refs:
        raise CheckpointError(
            "Nothing to redo (no undo backup snapshot is available).",
            code="nothing_to_redo",
            status=400,
        )

    latest_backup = backup_refs[-1]
    backup_ref = latest_backup["ref"]
    backup_sha = latest_backup["sha"]

    _ensure_git_identity(repo_root, env=env, git_bin=git_bin)
    ignored_secrets = enforce_secret_guardrail(repo_root, env=env, git_bin=git_bin)
    branch = _current_branch(repo_root, env=env, git_bin=git_bin)

    clean_excludes = list(ignored_secrets)
    if ignored_secrets:
        clean_excludes.append(".gitignore")
    _clean_untracked_preserving_secrets(
        repo_root, clean_excludes, env=env, git_bin=git_bin
    )

    _run_git(
        repo_root,
        ["read-tree", "--reset", "-u", backup_sha],
        env=env,
        git_bin=git_bin,
    )

    created_commit = False
    if _index_differs_from_head(repo_root, env=env, git_bin=git_bin):
        _run_git(
            repo_root,
            [
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-m",
                "Redo: restored pre-undo state",
            ],
            env=env,
            git_bin=git_bin,
        )
        created_commit = True

    _run_git(
        repo_root,
        ["update-ref", "-d", backup_ref, backup_sha],
        env=env,
        git_bin=git_bin,
    )

    head_info = _read_commit_info(repo_root, "HEAD", env=env, git_bin=git_bin)
    remaining_refs = _list_backup_refs(repo_root, env=env, git_bin=git_bin)

    return {
        "ok": True,
        "action": "redo",
        "repo_root": str(repo_root),
        "branch": branch,
        "created": created_commit,
        "consumed_ref": backup_ref,
        "restored_backup_sha": backup_sha,
        "checkpoint": head_info,
        "remaining_redo_count": len(remaining_refs),
        "ignored_secrets": ignored_secrets,
    }


__all__ = [
    "ALLOWED_ENV_TEMPLATES",
    "CheckpointError",
    "DEFAULT_BRANCH",
    "DEFAULT_GITIGNORE_ENTRIES",
    "DEFAULT_GITIGNORE_TEMPLATE",
    "DEFAULT_LIST_LIMIT",
    "FALLBACK_COMMITTER_EMAIL",
    "FALLBACK_COMMITTER_NAME",
    "MAX_LIST_LIMIT",
    "UNDO_BACKUP_REF_PREFIX",
    "checkpoint_init",
    "checkpoint_list",
    "checkpoint_redo",
    "checkpoint_save",
    "checkpoint_status",
    "checkpoint_undo",
    "enforce_secret_guardrail",
    "is_allowed_env_template",
    "is_guarded_secret_path",
]
