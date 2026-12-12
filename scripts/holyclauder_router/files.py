"""Workspace-contained ``/api/files/*`` backend for the HolyClauder Files route.

Provides strictly canonical ``/workspace``-contained operations for browsing,
reading/atomically writing UTF-8 text files (up to 1 MiB), streaming multipart
uploads (25 MiB/file, 50 MiB/request), creating folders, renaming, deleting,
downloading with safe headers, and checking/fixing ``.gitignore`` protection
for ``.env*`` files inside Git projects.

Top-level imports are intentionally stdlib-only (plus sibling stdlib modules)
so unit tests can run on any host without ``aiohttp`` installed.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
from typing import Any
from urllib.parse import quote
import zipfile

from .config import DEFAULT_WORKSPACE_ROOT
from .security import (
    CsrfError,
    WorkspacePathError,
    resolve_workspace_path,
    sanitize_filename,
    validate_request_csrf,
)
from .uploads import (
    MAX_UPLOAD_FILE_BYTES,
    MAX_UPLOAD_FILES,
    MAX_UPLOAD_REQUEST_BYTES,
    UPLOAD_CHUNK_SIZE,
    UPLOADS_SUBDIR,
    UploadError,
    UploadTooLargeError,
)

try:
    from aiohttp import ClientPayloadError as _ClientPayloadError
except ImportError:  # pragma: no cover - aiohttp is pinned in runtime image
    _ClientPayloadError = ()  # type: ignore[assignment]

MAX_TEXT_FILE_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_JSON_BODY_BYTES = 2 * 1024 * 1024  # 2 MiB (accommodates 1 MiB UTF-8 + JSON escaping)
DOWNLOAD_CHUNK_SIZE = 65536  # 64 KiB
MAX_ZIP_BYTES = 250 * 1024 * 1024  # 250 MiB
ZIP_CHUNK_SIZE = 65536  # 64 KiB
ENV_FILE_MODE = 0o600
DEFAULT_FILE_MODE = 0o644
GIT_TIMEOUT_SECONDS = 5.0
# Remote-browser downloads land here inside the workspace. Kept in sync with
# ``DEFAULT_BROWSER_DOWNLOAD_DIR`` ("/workspace/.downloads") and surfaced as a
# Files-route shortcut so users can retrieve downloads without toggling hidden
# files first.
DOWNLOADS_SUBDIR = ".downloads"
_MAX_NON_FILE_FIELD_BYTES = 64 * 1024

ZIP_EXCLUDED_NAMES: frozenset[str] = frozenset(
    {
        "node_modules",
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".next",
        ".nuxt",
        ".astro",
        ".svelte-kit",
        ".cache",
        ".turbo",
        "target",
        "dist",
        "build",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".DS_Store",
        ".uploads",
        ".downloads",
    }
)
ZIP_EXCLUDED_SUFFIXES: tuple[str, ...] = (".pyc",)

# Private-key files protected by the checkpoint guardrail. Like secret ``.env``
# files they are omitted from Smart ZIP exports unless ``include_env`` opts in.
SECRET_KEY_SUFFIXES: tuple[str, ...] = (".pem", ".key")

_ENV_EXAMPLE_NAMES = frozenset(
    {
        ".env.example",
        ".env.sample",
        ".env.template",
        ".env.dist",
    }
)
_ENV_EXAMPLE_SUFFIXES = (".example", ".sample", ".template", ".dist")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


class FilesError(ValueError):
    """Base error raised for invalid ``/api/files/*`` operations."""

    status: int = 400
    code: str = "files_error"

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        if status is not None:
            self.status = status
        if code is not None:
            self.code = code
        self.extra = dict(extra) if extra else {}


class FilesNotFoundError(FilesError):
    status: int = 404
    code: str = "not_found"


class FilesConflictError(FilesError):
    status: int = 409
    code: str = "already_exists"


class FilesTooLargeError(FilesError):
    status: int = 413
    code: str = "file_too_large"


class FilesBinaryError(FilesError):
    status: int = 415
    code: str = "binary_file"


def is_env_file(name: str) -> bool:
    """Return True when *name* is a ``.env*`` file (always visible in listings)."""
    return bool(name) and name.startswith(".env")


def is_env_example_file(name: str) -> bool:
    """Return True when *name* is a non-secret ``.env`` template/example file."""
    if not is_env_file(name):
        return False
    lower = name.lower()
    if lower in _ENV_EXAMPLE_NAMES:
        return True
    return lower.endswith(_ENV_EXAMPLE_SUFFIXES)


def is_secret_env_file(name: str) -> bool:
    """Return True when *name* is a secret ``.env*`` file (excluding example/sample templates)."""
    return is_env_file(name) and not is_env_example_file(name)


def is_secret_key_file(name: str) -> bool:
    """Return True when *name* is a private-key file (``*.pem`` or ``*.key``)."""
    if not name:
        return False
    return name.lower().endswith(SECRET_KEY_SUFFIXES)


def should_exclude_from_zip(
    name: str,
    *,
    is_dir: bool = False,
    include_env: bool = False,
) -> bool:
    """Return True when a directory or file entry should be omitted from Smart ZIP exports."""
    if not name:
        return True
    if name in ZIP_EXCLUDED_NAMES:
        return True
    if not is_dir:
        if name.lower().endswith(ZIP_EXCLUDED_SUFFIXES):
            return True
        if not include_env and (
            is_secret_env_file(name) or is_secret_key_file(name)
        ):
            return True
    return False


def build_zip_download_name(norm_rel: str) -> str:
    """Return a clean ``<name>.zip`` filename for a workspace directory."""
    raw = Path(norm_rel).name if norm_rel else "workspace"
    cleaned = _CONTROL_CHARS_RE.sub("", raw).strip()
    cleaned = re.split(r"[/\\]+", cleaned)[-1].strip()
    if cleaned in ("", ".", ".."):
        cleaned = "workspace"
    if cleaned.lower().endswith(".zip"):
        return cleaned
    return f"{cleaned}.zip"


def _canonical_root(workspace_root: str | os.PathLike[str]) -> Path:
    return Path(os.path.realpath(os.fspath(workspace_root)))


def _relative_posix(canonical_path: Path, canonical_root: Path) -> str:
    if canonical_path == canonical_root:
        return ""
    return canonical_path.relative_to(canonical_root).as_posix()


def _format_iso_mtime(ts: float) -> str:
    return (
        datetime.fromtimestamp(ts, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _format_mode(st_mode: int) -> str:
    return f"{stat.S_IMODE(st_mode):04o}"


def _format_limit_mib(limit_bytes: int) -> str:
    mib = limit_bytes / (1024 * 1024)
    if mib.is_integer():
        return f"{int(mib)} MiB"
    return f"{mib:.1f} MiB"


def _unlink_quietly(path: Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _validate_single_name(name: Any, *, field: str = "name") -> str:
    if not isinstance(name, str):
        raise FilesError(f"{field} must be a string")
    cleaned = name.strip()
    if not cleaned:
        raise FilesError(f"{field} must not be empty")
    if "\x00" in cleaned or _CONTROL_CHARS_RE.search(cleaned):
        raise FilesError(f"{field} contains invalid control characters")
    if "/" in cleaned or "\\" in cleaned:
        raise FilesError(f"{field} must not contain path separators")
    if cleaned in (".", ".."):
        raise FilesError(f"{field} must not be '.' or '..'")
    if len(cleaned) > 255:
        raise FilesError(f"{field} is too long (maximum 255 characters)")
    return cleaned


def sanitize_files_upload_name(
    raw_filename: str | None, *, content_type: str | None = None
) -> str:
    """Clean an uploaded filename for ``/files`` while preserving project names like ``.env``."""
    raw = (raw_filename or "").replace("\x00", "")
    basename = re.split(r"[/\\]+", raw)[-1]
    basename = _CONTROL_CHARS_RE.sub("", basename).strip()
    if basename in ("", ".", ".."):
        return sanitize_filename(
            raw_filename, content_type=content_type, default_stem="upload"
        )
    if len(basename) > 200:
        stem, ext = os.path.splitext(basename)
        if ext and len(ext) <= 24:
            basename = stem[: 200 - len(ext)] + ext
        else:
            basename = basename[:200]
        if basename in ("", ".", ".."):
            return sanitize_filename(
                raw_filename, content_type=content_type, default_stem="upload"
            )
    return basename


def _resolve_entry_without_following_leaf(
    relative_path: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
) -> tuple[Path, Path, Path]:
    """Validate containment and return ``(entry_path, canonical_target, canonical_root)``.

    ``entry_path`` points at the entry itself (without dereferencing a final
    internal symlink), while ``canonical_target`` is its fully resolved target.
    Root, ``..``, absolute paths, escaping symlinks, and symlink loops are
    strictly rejected.
    """
    canonical_target = resolve_workspace_path(
        relative_path, workspace_root, allow_root=False
    )
    canonical_root = _canonical_root(workspace_root)
    raw = os.fspath(relative_path)
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts:
        raise WorkspacePathError("Path must refer to an entry inside workspace")
    parent_rel = "/".join(parts[:-1])
    leaf = parts[-1]
    canonical_parent = resolve_workspace_path(
        parent_rel, workspace_root, allow_root=True
    )
    entry_path = canonical_parent / leaf
    if entry_path == canonical_root or not entry_path.is_relative_to(canonical_root):
        raise WorkspacePathError("Path resolves outside workspace")
    return entry_path, canonical_target, canonical_root


def _atomic_write_bytes(target: Path, data: bytes, *, mode: int) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=target.parent)
    tmp_path = Path(tmp_name)
    fh: Any = None
    try:
        try:
            fh = os.fdopen(fd, "wb")
        except Exception:
            os.close(fd)
            raise
        fh.write(data)
        fh.flush()
        fh.close()
        fh = None
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
    except Exception:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
        _unlink_quietly(tmp_path)
        raise


def _breadcrumbs_for_rel(rel_path: str) -> list[dict[str, str]]:
    crumbs = [{"name": "/workspace", "path": ""}]
    if not rel_path:
        return crumbs
    acc: list[str] = []
    for part in rel_path.split("/"):
        acc.append(part)
        crumbs.append({"name": part, "path": "/".join(acc)})
    return crumbs


def _find_git_repo_root(canonical_target: Path, canonical_root: Path) -> Path | None:
    """Walk from *canonical_target*'s directory up to *canonical_root* for ``.git``."""
    current = (
        canonical_target if canonical_target.is_dir() else canonical_target.parent
    )
    while True:
        if not (current == canonical_root or current.is_relative_to(canonical_root)):
            return None
        git_marker = current / ".git"
        try:
            if git_marker.exists():
                return current
        except OSError:
            pass
        if current == canonical_root or current.parent == current:
            return None
        current = current.parent


def list_directory(
    relative_path: str = "",
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    show_hidden: bool = False,
) -> dict[str, Any]:
    """List a workspace directory with folders-first sorting and ``.env*`` always shown."""
    canonical_root = _canonical_root(workspace_root)
    target_dir = resolve_workspace_path(
        relative_path, workspace_root, allow_root=True
    )
    if not target_dir.exists():
        raise FilesNotFoundError("Directory not found")
    if not target_dir.is_dir():
        raise FilesError("Path is not a directory")

    norm_rel = _relative_posix(target_dir, canonical_root)
    parent_rel: str | None = None
    if norm_rel:
        parent_rel = norm_rel.rsplit("/", 1)[0] if "/" in norm_rel else ""

    entries: list[dict[str, Any]] = []
    hidden_count = 0
    has_env = False
    has_env_example = False

    with os.scandir(target_dir) as it:
        for entry in it:
            name = entry.name
            entry_rel = f"{norm_rel}/{name}" if norm_rel else name
            try:
                is_symlink = entry.is_symlink()
            except OSError:
                continue

            if is_symlink:
                try:
                    resolved = resolve_workspace_path(
                        entry_rel, workspace_root, allow_root=False
                    )
                except WorkspacePathError:
                    # Never expose escaping symlinks or symlink loops in listings.
                    continue
                if not resolved.exists():
                    continue
                try:
                    st = resolved.stat()
                    is_dir = stat.S_ISDIR(st.st_mode)
                except OSError:
                    continue
            else:
                try:
                    st = entry.stat(follow_symlinks=False)
                    is_dir = stat.S_ISDIR(st.st_mode)
                except OSError:
                    continue

            env_flag = (not is_dir) and is_env_file(name)
            env_example_flag = (not is_dir) and is_env_example_file(name)
            if not is_dir and name == ".env":
                has_env = True
            elif not is_dir and name == ".env.example":
                has_env_example = True

            is_hidden = name.startswith(".")
            if is_hidden and not env_flag:
                hidden_count += 1
                if not show_hidden:
                    continue

            entries.append(
                {
                    "name": name,
                    "path": entry_rel,
                    "type": "dir" if is_dir else "file",
                    "size": 0 if is_dir else int(st.st_size),
                    "mtime": _format_iso_mtime(st.st_mtime),
                    "mtime_ts": st.st_mtime,
                    "is_hidden": is_hidden,
                    "is_env": env_flag,
                    "is_env_example": env_example_flag,
                    "is_symlink": is_symlink,
                }
            )

    entries.sort(
        key=lambda item: (
            0 if item["type"] == "dir" else 1,
            item["name"].lower(),
            item["name"],
        )
    )

    has_uploads_dir = False
    try:
        uploads_candidate = resolve_workspace_path(
            UPLOADS_SUBDIR, workspace_root, allow_root=False
        )
        has_uploads_dir = uploads_candidate.exists() and uploads_candidate.is_dir()
    except WorkspacePathError:
        has_uploads_dir = False

    has_downloads_dir = False
    try:
        downloads_candidate = resolve_workspace_path(
            DOWNLOADS_SUBDIR, workspace_root, allow_root=False
        )
        has_downloads_dir = (
            downloads_candidate.exists() and downloads_candidate.is_dir()
        )
    except WorkspacePathError:
        has_downloads_dir = False

    env_path = f"{norm_rel}/.env" if norm_rel else ".env"
    env_example_path = f"{norm_rel}/.env.example" if norm_rel else ".env.example"
    is_project_root = bool(norm_rel) and "/" not in norm_rel and not norm_rel.startswith(".")

    return {
        "ok": True,
        "path": norm_rel,
        "parent": parent_rel,
        "breadcrumbs": _breadcrumbs_for_rel(norm_rel),
        "show_hidden": bool(show_hidden),
        "hidden_count": hidden_count,
        "has_uploads_dir": has_uploads_dir,
        "uploads_path": UPLOADS_SUBDIR,
        "has_downloads_dir": has_downloads_dir,
        "downloads_path": DOWNLOADS_SUBDIR,
        "has_env": has_env,
        "has_env_example": has_env_example,
        "env_path": env_path,
        "env_example_path": env_example_path,
        "is_project_root": is_project_root,
        "entries": entries,
    }


async def check_env_gitignore(
    relative_path: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Check whether a ``.env*`` file inside a Git project is ignored by Git."""
    canonical_root = _canonical_root(workspace_root)
    target = resolve_workspace_path(
        relative_path, workspace_root, allow_root=False
    )
    norm_rel = _relative_posix(target, canonical_root)
    name = target.name
    env_flag = is_env_file(name)
    env_example_flag = is_env_example_file(name)
    recommended_pattern = name if env_flag else ".env"

    repo_root = _find_git_repo_root(target, canonical_root)
    if repo_root is None:
        return {
            "ok": True,
            "path": norm_rel,
            "name": name,
            "is_env": env_flag,
            "is_env_example": env_example_flag,
            "in_git_repo": False,
            "ignored": None,
            "tracked": False,
            "needs_gitignore": False,
            "repo_root": None,
            "gitignore_path": None,
            "recommended_pattern": recommended_pattern,
        }

    repo_rel = _relative_posix(repo_root, canonical_root)
    rel_in_repo = target.relative_to(repo_root).as_posix()
    gitignore_rel = f"{repo_rel}/.gitignore" if repo_rel else ".gitignore"

    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = str(canonical_root.parent)

    async def _run_git(*args: str) -> int:
        proc = await asyncio.create_subprocess_exec(
            git_bin,
            "-C",
            str(repo_root),
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
        )
        try:
            return await asyncio.wait_for(proc.wait(), timeout=GIT_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
            return 128

    try:
        rc = await _run_git("check-ignore", "-q", "--", rel_in_repo)
    except FileNotFoundError:
        return {
            "ok": True,
            "path": norm_rel,
            "name": name,
            "is_env": env_flag,
            "is_env_example": env_example_flag,
            "in_git_repo": True,
            "ignored": None,
            "tracked": False,
            "needs_gitignore": False,
            "repo_root": repo_rel,
            "gitignore_path": gitignore_rel,
            "recommended_pattern": recommended_pattern,
        }

    ignored = rc == 0
    tracked = False
    if not ignored and rc == 1:
        try:
            tracked = (
                await _run_git("ls-files", "--error-unmatch", "--", rel_in_repo)
            ) == 0
        except FileNotFoundError:
            tracked = False

    needs_gitignore = bool(env_flag and not env_example_flag and not ignored)

    return {
        "ok": True,
        "path": norm_rel,
        "name": name,
        "is_env": env_flag,
        "is_env_example": env_example_flag,
        "in_git_repo": True,
        "ignored": ignored,
        "tracked": tracked,
        "needs_gitignore": needs_gitignore,
        "repo_root": repo_rel,
        "gitignore_path": gitignore_rel,
        "recommended_pattern": recommended_pattern,
    }


async def add_env_to_gitignore(
    relative_path: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Append the ``.env*`` pattern safely to the containing Git repo's ``.gitignore``."""
    canonical_root = _canonical_root(workspace_root)
    target = resolve_workspace_path(
        relative_path, workspace_root, allow_root=False
    )
    name = target.name
    if not is_env_file(name) or is_env_example_file(name):
        raise FilesError("Target must be a non-example .env* file")

    repo_root = _find_git_repo_root(target, canonical_root)
    if repo_root is None:
        raise FilesError("File is not inside a Git repository")

    repo_rel = _relative_posix(repo_root, canonical_root)
    gitignore_rel = f"{repo_rel}/.gitignore" if repo_rel else ".gitignore"
    gitignore_path = resolve_workspace_path(
        gitignore_rel, workspace_root, allow_root=False
    )
    pattern = name
    existing_text = ""
    mode = DEFAULT_FILE_MODE
    if gitignore_path.exists():
        st = gitignore_path.stat()
        if stat.S_ISDIR(st.st_mode):
            raise FilesError(".gitignore exists and is a directory")
        if not stat.S_ISREG(st.st_mode):
            raise FilesError(".gitignore is not a regular file")
        mode = stat.S_IMODE(st.st_mode)
        raw = gitignore_path.read_bytes()
        if b"\x00" in raw:
            raise FilesBinaryError(".gitignore is a binary file")
        try:
            existing_text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FilesBinaryError(".gitignore is not valid UTF-8") from exc

    before = await check_env_gitignore(
        relative_path, workspace_root, git_bin=git_bin
    )
    existing_lines = [line.strip() for line in existing_text.splitlines()]
    already_listed = pattern in existing_lines
    added = False

    if not before["ignored"] and not already_listed:
        if existing_text and not existing_text.endswith("\n"):
            updated_text = f"{existing_text}\n{pattern}\n"
        else:
            updated_text = f"{existing_text}{pattern}\n"
        _atomic_write_bytes(
            gitignore_path, updated_text.encode("utf-8"), mode=mode
        )
        added = True

    after = await check_env_gitignore(
        relative_path, workspace_root, git_bin=git_bin
    )
    after["added"] = added
    after["pattern"] = pattern
    return after


async def read_text_file(
    relative_path: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    max_bytes: int = MAX_TEXT_FILE_BYTES,
) -> dict[str, Any]:
    """Read a UTF-8 plain-text file up to *max_bytes*, rejecting binary/oversized files."""
    canonical_root = _canonical_root(workspace_root)
    target = resolve_workspace_path(
        relative_path, workspace_root, allow_root=False
    )
    if not target.exists():
        raise FilesNotFoundError("File not found")
    st = target.stat()
    if stat.S_ISDIR(st.st_mode):
        raise FilesError("Cannot read a directory as a file")
    if not stat.S_ISREG(st.st_mode):
        raise FilesError("Only regular files can be read")

    norm_rel = _relative_posix(target, canonical_root)
    if st.st_size > max_bytes:
        raise FilesTooLargeError(
            f"File exceeds {_format_limit_mib(max_bytes)} plain-text editor limit",
            extra={
                "path": norm_rel,
                "name": target.name,
                "size": int(st.st_size),
                "limit_bytes": max_bytes,
            },
        )

    with open(target, "rb") as fh:
        raw = fh.read(max_bytes + 1)

    if len(raw) > max_bytes:
        raise FilesTooLargeError(
            f"File exceeds {_format_limit_mib(max_bytes)} plain-text editor limit",
            extra={
                "path": norm_rel,
                "name": target.name,
                "size": len(raw),
                "limit_bytes": max_bytes,
            },
        )

    if b"\x00" in raw:
        raise FilesBinaryError(
            "Binary file cannot be opened in the plain-text editor",
            extra={
                "path": norm_rel,
                "name": target.name,
                "size": len(raw),
            },
        )

    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FilesBinaryError(
            "File is not valid UTF-8 text",
            extra={
                "path": norm_rel,
                "name": target.name,
                "size": len(raw),
            },
        ) from exc

    env_flag = is_env_file(target.name)
    env_example_flag = is_env_example_file(target.name)
    gitignore_info: dict[str, Any] | None = None
    if env_flag and not env_example_flag:
        gitignore_info = await check_env_gitignore(norm_rel, workspace_root)

    return {
        "ok": True,
        "path": norm_rel,
        "name": target.name,
        "content": content,
        "size": len(raw),
        "lines": len(content.splitlines()) if content else 0,
        "mtime": _format_iso_mtime(st.st_mtime),
        "mode": _format_mode(st.st_mode),
        "is_env": env_flag,
        "is_env_example": env_example_flag,
        "gitignore": gitignore_info,
    }


async def write_text_file(
    relative_path: str,
    content: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    max_bytes: int = MAX_TEXT_FILE_BYTES,
    create_only: bool = False,
) -> dict[str, Any]:
    """Atomically write UTF-8 text up to *max_bytes* and enforce ``0600`` on new ``.env*`` files."""
    if not isinstance(content, str):
        raise FilesError("File content must be a string")
    if "\x00" in content:
        raise FilesError("Plain-text files cannot contain NUL bytes")

    data = content.encode("utf-8")
    if len(data) > max_bytes:
        raise FilesTooLargeError(
            f"Content exceeds {_format_limit_mib(max_bytes)} plain-text editor limit",
            extra={"size": len(data), "limit_bytes": max_bytes},
        )

    canonical_root = _canonical_root(workspace_root)
    target = resolve_workspace_path(
        relative_path, workspace_root, allow_root=False
    )
    if not target.parent.exists() or not target.parent.is_dir():
        raise FilesNotFoundError("Parent directory does not exist")

    existed = target.exists()
    existing_stat = target.stat() if existed else None
    if existing_stat is not None:
        if stat.S_ISDIR(existing_stat.st_mode):
            raise FilesError("Cannot overwrite a directory")
        if not stat.S_ISREG(existing_stat.st_mode):
            raise FilesError("Cannot overwrite a non-regular file")
    if create_only and existed:
        raise FilesConflictError("File already exists")

    env_flag = is_env_file(target.name)
    env_example_flag = is_env_example_file(target.name)
    if not existed and env_flag:
        mode = ENV_FILE_MODE
    elif existing_stat is not None:
        mode = stat.S_IMODE(existing_stat.st_mode)
    else:
        mode = DEFAULT_FILE_MODE

    _atomic_write_bytes(target, data, mode=mode)

    st = target.stat()
    norm_rel = _relative_posix(target, canonical_root)
    gitignore_info: dict[str, Any] | None = None
    if env_flag and not env_example_flag:
        gitignore_info = await check_env_gitignore(norm_rel, workspace_root)

    return {
        "ok": True,
        "path": norm_rel,
        "name": target.name,
        "created": not existed,
        "size": len(data),
        "lines": len(content.splitlines()) if content else 0,
        "mtime": _format_iso_mtime(st.st_mtime),
        "mode": _format_mode(st.st_mode),
        "is_env": env_flag,
        "is_env_example": env_example_flag,
        "gitignore": gitignore_info,
    }


def create_directory(
    relative_path: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
) -> dict[str, Any]:
    """Create a new directory strictly inside ``workspace_root``."""
    entry_path, _, canonical_root = _resolve_entry_without_following_leaf(
        relative_path, workspace_root
    )
    _validate_single_name(entry_path.name, field="folder name")
    if not entry_path.parent.exists() or not entry_path.parent.is_dir():
        raise FilesNotFoundError("Parent directory does not exist")
    if entry_path.exists() or entry_path.is_symlink():
        raise FilesConflictError("A file or folder with that name already exists")
    entry_path.mkdir(exist_ok=False)
    norm_rel = _relative_posix(entry_path, canonical_root)
    return {
        "ok": True,
        "path": norm_rel,
        "name": entry_path.name,
    }


def rename_entry(
    source_path: str,
    dest_path: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
) -> dict[str, Any]:
    """Rename or move a file or directory strictly within ``workspace_root``."""
    src_entry, _, canonical_root = _resolve_entry_without_following_leaf(
        source_path, workspace_root
    )
    if not (src_entry.exists() or src_entry.is_symlink()):
        raise FilesNotFoundError("Source path not found")

    dst_entry, _, _ = _resolve_entry_without_following_leaf(
        dest_path, workspace_root
    )
    _validate_single_name(dst_entry.name, field="destination name")
    if not dst_entry.parent.exists() or not dst_entry.parent.is_dir():
        raise FilesNotFoundError("Destination parent directory does not exist")

    if dst_entry == src_entry:
        raise FilesError("Destination path is identical to source path")
    if dst_entry.exists() or dst_entry.is_symlink():
        raise FilesConflictError("Destination path already exists")
    if (not src_entry.is_symlink()) and src_entry.is_dir():
        if dst_entry.is_relative_to(src_entry):
            raise FilesError("Cannot move a folder inside itself")

    old_rel = _relative_posix(src_entry, canonical_root)
    os.rename(src_entry, dst_entry)
    new_rel = _relative_posix(dst_entry, canonical_root)
    return {
        "ok": True,
        "old_path": old_rel,
        "path": new_rel,
        "name": dst_entry.name,
    }


def delete_entry(
    relative_path: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
) -> dict[str, Any]:
    """Delete a file, symlink, or directory inside workspace without following symlinks."""
    entry_path, _, canonical_root = _resolve_entry_without_following_leaf(
        relative_path, workspace_root
    )
    if not (entry_path.exists() or entry_path.is_symlink()):
        raise FilesNotFoundError("Path not found")

    norm_rel = _relative_posix(entry_path, canonical_root)
    if entry_path.is_symlink() or not entry_path.is_dir():
        os.unlink(entry_path)
    else:
        shutil.rmtree(entry_path)
    return {
        "ok": True,
        "deleted": norm_rel,
    }


def build_content_disposition_attachment(filename: str) -> str:
    """Build an RFC 6266 / RFC 5987 ``Content-Disposition: attachment`` header."""
    cleaned = _CONTROL_CHARS_RE.sub("", filename or "download")
    cleaned = re.split(r"[/\\]+", cleaned)[-1] or "download"
    ascii_fallback = (
        cleaned.encode("ascii", "ignore")
        .decode("ascii")
        .replace("\\", "_")
        .replace('"', "_")
        .strip()
    )
    if not ascii_fallback or (
        ascii_fallback.startswith(".") and not cleaned.startswith(".")
    ):
        ascii_fallback = (
            f"download{ascii_fallback}"
            if ascii_fallback.startswith(".") and len(ascii_fallback) > 1
            else "download"
        )
    utf8_encoded = quote(cleaned, safe="")
    return (
        f'attachment; filename="{ascii_fallback}"; '
        f"filename*=UTF-8''{utf8_encoded}"
    )


def _zip_date_time(mtime: float) -> tuple[int, int, int, int, int, int]:
    """Convert a POSIX timestamp to a valid ZIP date_time tuple (>= 1980-01-01)."""
    try:
        dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return (1980, 1, 1, 0, 0, 0)
    if dt.year < 1980:
        return (1980, 1, 1, 0, 0, 0)
    if dt.year > 2107:
        return (2107, 12, 31, 23, 59, 58)
    return (dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)


def build_project_zip(
    relative_path: str = "",
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    include_env: bool = False,
    max_bytes: int = MAX_ZIP_BYTES,
    temp_dir: str | os.PathLike[str] | None = None,
    chunk_size: int = ZIP_CHUNK_SIZE,
    cancel_event: threading.Event | None = None,
) -> tuple[Path, int, str]:
    """Build a Smart Project ZIP archive in a temporary file.

    Returns ``(tmp_path, zip_size_bytes, download_filename)``. The caller is
    responsible for unlinking ``tmp_path`` in a ``finally`` block. If any error
    occurs during archive creation (including exceeding ``max_bytes`` or
    cancellation), the temporary file is unlinked before raising.
    """
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")

    canonical_root = _canonical_root(workspace_root)
    target_dir = resolve_workspace_path(
        relative_path, workspace_root, allow_root=True
    )
    if not target_dir.exists():
        raise FilesNotFoundError("Directory not found")
    if not target_dir.is_dir():
        raise FilesError("Path is not a directory")

    norm_rel = _relative_posix(target_dir, canonical_root)
    download_filename = build_zip_download_name(norm_rel)
    root_prefix = Path(norm_rel).name if norm_rel else "workspace"
    root_prefix = _CONTROL_CHARS_RE.sub("", root_prefix).strip()
    if root_prefix in ("", ".", "..") or "/" in root_prefix or "\\" in root_prefix:
        root_prefix = "workspace"

    target_stat = target_dir.stat()
    visited_dirs: set[tuple[int, int]] = {(target_stat.st_dev, target_stat.st_ino)}

    fd, tmp_name = tempfile.mkstemp(
        prefix="hc-zip-",
        suffix=".zip",
        dir=os.fspath(temp_dir) if temp_dir is not None else None,
    )
    tmp_path = Path(tmp_name)
    tmp_fh: Any = None
    zf: zipfile.ZipFile | None = None
    total_uncompressed = 0
    files_added = 0

    def _check_cancelled() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError("ZIP export cancelled")

    def _check_limits(current_uncompressed: int) -> None:
        _check_cancelled()
        if current_uncompressed > max_bytes:
            raise FilesTooLargeError(
                f"ZIP archive exceeds maximum size of {_format_limit_mib(max_bytes)}",
                code="zip_too_large",
                extra={"limit_bytes": max_bytes},
            )
        if tmp_fh is not None and tmp_fh.tell() > max_bytes:
            raise FilesTooLargeError(
                f"ZIP archive exceeds maximum size of {_format_limit_mib(max_bytes)}",
                code="zip_too_large",
                extra={"limit_bytes": max_bytes},
            )

    def _walk_dir(current_dir: Path, rel_parts: tuple[str, ...]) -> None:
        nonlocal total_uncompressed, files_added
        assert zf is not None
        _check_cancelled()
        try:
            with os.scandir(current_dir) as it:
                entries = sorted(list(it), key=lambda e: e.name)
        except OSError:
            return

        for entry in entries:
            _check_cancelled()
            name = entry.name
            if not name or name in (".", ".."):
                continue
            if name in ZIP_EXCLUDED_NAMES:
                continue

            try:
                is_symlink = entry.is_symlink()
            except OSError:
                continue

            if is_symlink:
                try:
                    resolved_str = os.path.realpath(entry.path, strict=True)
                except OSError:
                    # Broken symlink, symlink loop (ELOOP), or unreadable target -> skip.
                    continue
                resolved = Path(resolved_str)
                if (
                    resolved == canonical_root
                    or not resolved.is_relative_to(canonical_root)
                ):
                    # Symlink escapes /workspace (or points to /workspace root) -> skip.
                    continue
                try:
                    st = resolved.stat()
                except OSError:
                    continue
                actual_path = resolved
            else:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                actual_path = Path(entry.path)

            if stat.S_ISDIR(st.st_mode):
                if should_exclude_from_zip(
                    name, is_dir=True, include_env=include_env
                ):
                    continue
                if is_symlink and should_exclude_from_zip(
                    actual_path.name, is_dir=True, include_env=include_env
                ):
                    continue
                dir_key = (st.st_dev, st.st_ino)
                if dir_key in visited_dirs:
                    continue
                visited_dirs.add(dir_key)
                _walk_dir(actual_path, rel_parts + (name,))
                continue

            if not stat.S_ISREG(st.st_mode):
                # Skip FIFOs, sockets, and devices so we never hang or leak special files.
                continue

            if should_exclude_from_zip(
                name, is_dir=False, include_env=include_env
            ):
                continue
            if is_symlink and should_exclude_from_zip(
                actual_path.name, is_dir=False, include_env=include_env
            ):
                continue

            _check_limits(total_uncompressed + int(st.st_size))

            arcname = "/".join((root_prefix,) + rel_parts + (name,))
            zinfo = zipfile.ZipInfo(
                filename=arcname, date_time=_zip_date_time(st.st_mtime)
            )
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            zinfo.external_attr = (stat.S_IMODE(st.st_mode) & 0xFFFF) << 16

            try:
                src_fh = open(actual_path, "rb")
            except FileNotFoundError:
                continue

            with src_fh, zf.open(zinfo, "w") as dst_fh:
                while True:
                    chunk = src_fh.read(chunk_size)
                    if not chunk:
                        break
                    total_uncompressed += len(chunk)
                    _check_limits(total_uncompressed)
                    dst_fh.write(chunk)
                    _check_limits(total_uncompressed)
            files_added += 1

    try:
        try:
            tmp_fh = os.fdopen(fd, "wb")
        except Exception:
            os.close(fd)
            raise

        zf = zipfile.ZipFile(
            tmp_fh,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            allowZip64=True,
        )
        _walk_dir(target_dir, ())

        if files_added == 0:
            dir_info = zipfile.ZipInfo(
                filename=f"{root_prefix}/",
                date_time=_zip_date_time(target_stat.st_mtime),
            )
            dir_info.external_attr = (0o755 << 16) | 0x10
            zf.writestr(dir_info, b"")

        zf.close()
        zf = None
        tmp_fh.flush()
        final_size = tmp_fh.tell()
        tmp_fh.close()
        tmp_fh = None

        if final_size > max_bytes:
            raise FilesTooLargeError(
                f"ZIP archive exceeds maximum size of {_format_limit_mib(max_bytes)}",
                code="zip_too_large",
                extra={"limit_bytes": max_bytes},
            )

        return tmp_path, final_size, download_filename
    except BaseException:
        if zf is not None:
            try:
                zf.close()
            except Exception:
                pass
        if tmp_fh is not None:
            try:
                tmp_fh.close()
            except OSError:
                pass
        _unlink_quietly(tmp_path)
        raise


async def stream_files_upload(
    request: Any,
    *,
    dir_path: str = "",
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    max_file_bytes: int = MAX_UPLOAD_FILE_BYTES,
    max_request_bytes: int = MAX_UPLOAD_REQUEST_BYTES,
    max_files: int = MAX_UPLOAD_FILES,
    chunk_size: int = UPLOAD_CHUNK_SIZE,
) -> tuple[str, list[dict[str, Any]]]:
    """Stream multipart file uploads into a validated workspace directory."""
    content_type = (getattr(request, "content_type", "") or "").strip().lower()
    if not content_type.startswith("multipart/"):
        raise UploadError("Expected multipart/form-data upload")

    raw_length = request.headers.get("Content-Length")
    if raw_length is not None:
        try:
            content_length = int(raw_length.strip())
        except ValueError as exc:
            raise UploadError("Invalid Content-Length header") from exc
        if content_length < 0:
            raise UploadError("Invalid Content-Length header")
        if content_length > max_request_bytes:
            raise UploadTooLargeError(
                f"Upload exceeds maximum request size of {_format_limit_mib(max_request_bytes)}",
                scope="request",
                limit_bytes=max_request_bytes,
            )

    canonical_root = _canonical_root(workspace_root)
    target_dir = resolve_workspace_path(
        dir_path, workspace_root, allow_root=True
    )
    if not target_dir.exists():
        raise FilesNotFoundError("Target directory does not exist")
    if not target_dir.is_dir():
        raise FilesError("Target path is not a directory")
    norm_dir = _relative_posix(target_dir, canonical_root)

    try:
        reader = await request.multipart()
    except (AssertionError, KeyError, ValueError) as exc:
        raise UploadError(f"Invalid multipart upload: {exc}") from exc

    pending: list[tuple[Path, Path, int, dict[str, Any]]] = []
    reserved_targets: set[Path] = set()
    total_bytes = 0
    current_tmp: Path | None = None
    current_fh: Any = None

    try:
        while True:
            try:
                part = await reader.next()
            except (AssertionError, ValueError, _ClientPayloadError) as exc:
                raise UploadError(f"Malformed multipart upload: {exc}") from exc
            if part is None:
                break

            if not hasattr(part, "read_chunk"):
                raise UploadError("Nested multipart payloads are not supported")

            part_filename = getattr(part, "filename", None)
            part_name = getattr(part, "name", None)
            is_file_part = (part_filename is not None) or (
                part_name in ("file", "files")
            )

            if not is_file_part:
                field_bytes = 0
                while True:
                    try:
                        chunk = await part.read_chunk(
                            min(chunk_size, _MAX_NON_FILE_FIELD_BYTES)
                        )
                    except (ValueError, _ClientPayloadError) as exc:
                        raise UploadError(
                            f"Malformed multipart field: {exc}"
                        ) from exc
                    if not chunk:
                        break
                    field_bytes += len(chunk)
                    total_bytes += len(chunk)
                    if total_bytes > max_request_bytes:
                        raise UploadTooLargeError(
                            f"Upload exceeds maximum request size of {_format_limit_mib(max_request_bytes)}",
                            scope="request",
                            limit_bytes=max_request_bytes,
                        )
                    if field_bytes > _MAX_NON_FILE_FIELD_BYTES:
                        raise UploadError("Form field exceeds maximum size")
                continue

            if len(pending) >= max_files:
                raise UploadError(
                    f"Too many files in a single upload (maximum {max_files})"
                )

            part_headers = getattr(part, "headers", None) or {}
            raw_ct = part_headers.get("Content-Type", "")
            normalized_ct = (
                raw_ct.split(";", 1)[0].strip().lower()
                if raw_ct
                else "application/octet-stream"
            )

            clean_name = sanitize_files_upload_name(
                part_filename, content_type=raw_ct
            )
            final_rel = f"{norm_dir}/{clean_name}" if norm_dir else clean_name
            final_path = resolve_workspace_path(
                final_rel, workspace_root, allow_root=False
            )
            if final_path in reserved_targets:
                raise FilesConflictError(
                    f"Duplicate filename in upload: {clean_name}"
                )
            if final_path.exists():
                existing_st = final_path.stat()
                if stat.S_ISDIR(existing_st.st_mode):
                    raise FilesConflictError(
                        f"Cannot overwrite directory {clean_name!r}"
                    )
                if not stat.S_ISREG(existing_st.st_mode):
                    raise FilesConflictError(
                        f"Cannot overwrite non-regular file {clean_name!r}"
                    )
            reserved_targets.add(final_path)

            fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=target_dir)
            current_tmp = Path(tmp_name)
            try:
                current_fh = os.fdopen(fd, "wb")
            except Exception:
                os.close(fd)
                raise

            file_bytes = 0
            while True:
                try:
                    chunk = await part.read_chunk(chunk_size)
                except (ValueError, _ClientPayloadError) as exc:
                    raise UploadError(f"Malformed upload stream: {exc}") from exc
                if not chunk:
                    break
                file_bytes += len(chunk)
                total_bytes += len(chunk)
                if file_bytes > max_file_bytes:
                    raise UploadTooLargeError(
                        f"File exceeds maximum size of {_format_limit_mib(max_file_bytes)}",
                        scope="file",
                        limit_bytes=max_file_bytes,
                    )
                if total_bytes > max_request_bytes:
                    raise UploadTooLargeError(
                        f"Upload exceeds maximum request size of {_format_limit_mib(max_request_bytes)}",
                        scope="request",
                        limit_bytes=max_request_bytes,
                    )
                current_fh.write(chunk)

            current_fh.flush()
            current_fh.close()
            current_fh = None

            existed = final_path.exists()
            env_flag = is_env_file(clean_name)
            if not existed and env_flag:
                mode = ENV_FILE_MODE
            elif existed:
                mode = stat.S_IMODE(final_path.stat().st_mode)
            else:
                mode = DEFAULT_FILE_MODE

            meta = {
                "name": clean_name,
                "path": _relative_posix(final_path, canonical_root),
                "size": file_bytes,
                "content_type": normalized_ct,
                "is_env": env_flag,
            }
            pending.append((current_tmp, final_path, mode, meta))
            current_tmp = None

        if not pending:
            raise UploadError("No files provided in upload")

        uploaded: list[dict[str, Any]] = []
        for idx, (tmp_path, final_path, mode, meta) in enumerate(pending):
            os.chmod(tmp_path, mode)
            os.replace(tmp_path, final_path)
            pending[idx] = (final_path, final_path, mode, meta)
            uploaded.append(meta)
        pending.clear()
        return norm_dir, uploaded
    finally:
        if current_fh is not None:
            try:
                current_fh.close()
            except OSError:
                pass
        if current_tmp is not None:
            _unlink_quietly(current_tmp)
        for tmp_path, final_path, _, _ in pending:
            if tmp_path != final_path:
                _unlink_quietly(tmp_path)


async def _read_json_body(request: Any) -> dict[str, Any]:
    raw_len = request.headers.get("Content-Length")
    if raw_len is not None:
        try:
            length = int(raw_len.strip())
        except ValueError as exc:
            raise FilesError("Invalid Content-Length header") from exc
        if length > MAX_JSON_BODY_BYTES:
            raise FilesTooLargeError(
                "Request body exceeds maximum size",
                extra={"limit_bytes": MAX_JSON_BODY_BYTES},
            )
    body = await request.read()
    if len(body) > MAX_JSON_BODY_BYTES:
        raise FilesTooLargeError(
            "Request body exceeds maximum size",
            extra={"limit_bytes": MAX_JSON_BODY_BYTES},
        )
    if not body:
        return {}
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FilesError("Request body must be valid JSON") from exc
    if not isinstance(parsed, dict):
        raise FilesError("JSON body must be an object")
    return parsed


def _parse_bool_flag(raw: str | None) -> bool:
    return (raw or "").strip().lower() in ("1", "true", "yes", "on")


async def handle_files_api_request(
    request: Any,
    *,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    max_file_bytes: int = MAX_UPLOAD_FILE_BYTES,
    max_request_bytes: int = MAX_UPLOAD_REQUEST_BYTES,
    max_text_bytes: int = MAX_TEXT_FILE_BYTES,
    max_zip_bytes: int = MAX_ZIP_BYTES,
    zip_temp_dir: str | os.PathLike[str] | None = None,
) -> Any:
    """Dispatch authenticated ``/api/files/*`` requests and enforce CSRF on mutations."""
    from aiohttp import web

    def _json_error(
        message: str,
        *,
        status: int,
        code: str = "error",
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        close_connection: bool = False,
    ) -> Any:
        payload: dict[str, Any] = {"ok": False, "code": code, "error": message}
        if extra:
            payload.update(extra)
        resp_headers = {"Cache-Control": "no-store"}
        if headers:
            resp_headers.update(headers)
        resp = web.json_response(payload, status=status, headers=resp_headers)
        if close_connection and hasattr(resp, "force_close"):
            resp.force_close()
        return resp

    def _json_ok(payload: dict[str, Any], *, status: int = 200) -> Any:
        return web.json_response(
            payload, status=status, headers={"Cache-Control": "no-store"}
        )

    path = request.raw_path.partition("?")[0]
    method = request.method.upper()

    # Route table of allowed methods per endpoint.
    allowed_methods: dict[str, tuple[str, ...]] = {
        "/api/files/list": ("GET", "HEAD"),
        "/api/files/read": ("GET",),
        "/api/files/write": ("POST",),
        "/api/files/upload": ("POST",),
        "/api/files/mkdir": ("POST",),
        "/api/files/rename": ("POST",),
        "/api/files/delete": ("POST", "DELETE"),
        "/api/files/download": ("GET", "HEAD"),
        "/api/files/zip": ("GET", "HEAD"),
        "/api/files/env-gitignore": ("GET", "POST"),
    }

    if path not in allowed_methods:
        return _json_error("Unknown files API endpoint", status=404, code="not_found")

    allowed = allowed_methods[path]
    if method not in allowed:
        return _json_error(
            "Method not allowed",
            status=405,
            code="method_not_allowed",
            headers={"Allow": ", ".join(allowed)},
            close_connection=(path == "/api/files/upload"),
        )

    try:
        validate_request_csrf(method, request)
    except CsrfError as exc:
        return _json_error(
            str(exc),
            status=exc.status,
            code="csrf_rejected",
            close_connection=(path == "/api/files/upload"),
        )

    try:
        if path == "/api/files/list":
            rel = request.query.get("path", "")
            show_hidden = _parse_bool_flag(request.query.get("show_hidden"))
            result = list_directory(
                rel, workspace_root, show_hidden=show_hidden
            )
            if method == "HEAD":
                return web.Response(
                    status=200,
                    body=b"",
                    content_type="application/json",
                    charset="utf-8",
                    headers={"Cache-Control": "no-store"},
                )
            return _json_ok(result)

        if path == "/api/files/read":
            rel = request.query.get("path", "")
            result = await read_text_file(
                rel, workspace_root, max_bytes=max_text_bytes
            )
            return _json_ok(result)

        if path == "/api/files/write":
            body = await _read_json_body(request)
            rel = body.get("path")
            if not isinstance(rel, str):
                raise FilesError("path must be a string")
            content = body.get("content")
            create_only = bool(body.get("create_only", False))
            result = await write_text_file(
                rel,
                content,  # type: ignore[arg-type]
                workspace_root,
                max_bytes=max_text_bytes,
                create_only=create_only,
            )
            return _json_ok(result)

        if path == "/api/files/upload":
            dir_rel = request.query.get("path", "")
            norm_dir, uploaded = await stream_files_upload(
                request,
                dir_path=dir_rel,
                workspace_root=workspace_root,
                max_file_bytes=max_file_bytes,
                max_request_bytes=max_request_bytes,
            )
            return _json_ok({"ok": True, "dir": norm_dir, "files": uploaded})

        if path == "/api/files/mkdir":
            body = await _read_json_body(request)
            rel = body.get("path")
            if rel is None:
                parent_dir = body.get("dir", "")
                name = _validate_single_name(body.get("name"), field="folder name")
                if not isinstance(parent_dir, str):
                    raise FilesError("dir must be a string")
                if parent_dir.startswith("/") or os.path.isabs(parent_dir):
                    raise WorkspacePathError("Absolute paths are not allowed")
                clean_parent = parent_dir.rstrip("/")
                rel = f"{clean_parent}/{name}" if clean_parent else name
            elif not isinstance(rel, str):
                raise FilesError("path must be a string")
            result = create_directory(rel, workspace_root)
            return _json_ok(result)

        if path == "/api/files/rename":
            body = await _read_json_body(request)
            src = body.get("path")
            if src is None:
                src = body.get("from")
            if not isinstance(src, str):
                raise FilesError("path must be a string")
            dst = body.get("new_path")
            if dst is None:
                dst = body.get("to")
            if dst is None and body.get("new_name") is not None:
                new_name = _validate_single_name(
                    body.get("new_name"), field="new_name"
                )
                src_parts = [p for p in src.split("/") if p not in ("", ".")]
                parent = "/".join(src_parts[:-1])
                dst = f"{parent}/{new_name}" if parent else new_name
            if not isinstance(dst, str):
                raise FilesError("new_path or new_name must be provided")
            result = rename_entry(src, dst, workspace_root)
            return _json_ok(result)

        if path == "/api/files/delete":
            body = await _read_json_body(request)
            rel = body.get("path")
            if rel is None and method == "DELETE":
                rel = request.query.get("path", "")
            if not isinstance(rel, str):
                raise FilesError("path must be a string")
            result = delete_entry(rel, workspace_root)
            return _json_ok(result)

        if path == "/api/files/download":
            rel = request.query.get("path", "")
            target = resolve_workspace_path(
                rel, workspace_root, allow_root=False
            )
            if not target.exists():
                raise FilesNotFoundError("File not found")
            st = target.stat()
            if stat.S_ISDIR(st.st_mode):
                raise FilesError("Cannot download a directory")
            if not stat.S_ISREG(st.st_mode):
                raise FilesError("Only regular files can be downloaded")
            headers = {
                "Content-Type": "application/octet-stream",
                "Content-Disposition": build_content_disposition_attachment(
                    target.name
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
                "Content-Length": str(int(st.st_size)),
            }
            if method == "HEAD":
                return web.Response(status=200, body=b"", headers=headers)
            resp = web.StreamResponse(status=200, headers=headers)
            await resp.prepare(request)
            with open(target, "rb") as fh:
                while True:
                    chunk = fh.read(DOWNLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    await resp.write(chunk)
            await resp.write_eof()
            return resp

        if path == "/api/files/zip":
            rel = request.query.get("path", "")
            include_env = _parse_bool_flag(request.query.get("include_env"))
            if method == "HEAD":
                canonical_root = _canonical_root(workspace_root)
                target_dir = resolve_workspace_path(
                    rel, workspace_root, allow_root=True
                )
                if not target_dir.exists():
                    raise FilesNotFoundError("Directory not found")
                if not target_dir.is_dir():
                    raise FilesError("Path is not a directory")
                norm_rel = _relative_posix(target_dir, canonical_root)
                download_name = build_zip_download_name(norm_rel)
                headers = {
                    "Content-Type": "application/zip",
                    "Content-Disposition": build_content_disposition_attachment(
                        download_name
                    ),
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "no-store",
                }
                return web.Response(status=200, body=b"", headers=headers)

            cancel_event = threading.Event()
            build_task = asyncio.create_task(
                asyncio.to_thread(
                    build_project_zip,
                    rel,
                    workspace_root,
                    include_env=include_env,
                    max_bytes=max_zip_bytes,
                    temp_dir=zip_temp_dir,
                    cancel_event=cancel_event,
                )
            )
            try:
                tmp_path, zip_size, download_name = await build_task
            except BaseException:
                cancel_event.set()

                def _cleanup_cancelled(done_task: asyncio.Task[Any]) -> None:
                    if done_task.cancelled():
                        return
                    if done_task.exception() is None:
                        orphan_path, _, _ = done_task.result()
                        _unlink_quietly(orphan_path)

                build_task.add_done_callback(_cleanup_cancelled)
                raise

            try:
                headers = {
                    "Content-Type": "application/zip",
                    "Content-Disposition": build_content_disposition_attachment(
                        download_name
                    ),
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "no-store",
                    "Content-Length": str(int(zip_size)),
                }
                resp = web.StreamResponse(status=200, headers=headers)
                await resp.prepare(request)
                try:
                    with open(tmp_path, "rb") as fh:
                        while True:
                            chunk = fh.read(DOWNLOAD_CHUNK_SIZE)
                            if not chunk:
                                break
                            await resp.write(chunk)
                    await resp.write_eof()
                except ConnectionError:
                    return resp
                return resp
            finally:
                _unlink_quietly(tmp_path)

        if path == "/api/files/env-gitignore":
            if method == "GET":
                rel = request.query.get("path", "")
                result = await check_env_gitignore(rel, workspace_root)
                return _json_ok(result)
            body = await _read_json_body(request)
            rel = body.get("path")
            if not isinstance(rel, str):
                raise FilesError("path must be a string")
            result = await add_env_to_gitignore(rel, workspace_root)
            return _json_ok(result)

    except UploadTooLargeError as exc:
        return _json_error(
            str(exc),
            status=413,
            code="upload_too_large",
            extra={"scope": exc.scope, "limit_bytes": exc.limit_bytes},
            close_connection=True,
        )
    except UploadError as exc:
        return _json_error(
            str(exc),
            status=exc.status,
            code="upload_error",
            close_connection=True,
        )
    except FilesError as exc:
        return _json_error(
            str(exc),
            status=exc.status,
            code=exc.code,
            extra=exc.extra,
            close_connection=(path == "/api/files/upload"),
        )
    except WorkspacePathError as exc:
        return _json_error(
            str(exc),
            status=exc.status,
            code="invalid_path",
            close_connection=(path == "/api/files/upload"),
        )
    except PermissionError as exc:
        return _json_error(
            f"Permission denied: {exc}",
            status=403,
            code="permission_denied",
            close_connection=(path == "/api/files/upload"),
        )
    except OSError as exc:
        return _json_error(
            f"Filesystem error: {exc}",
            status=500,
            code="io_error",
            close_connection=(path == "/api/files/upload"),
        )

    return _json_error("Unknown files API endpoint", status=404, code="not_found")
