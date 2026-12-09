"""Authenticated ``/api/projects`` and ``/api/checkpoints/*`` backend for HolyClauder.

Exposes canonical ``/workspace``-contained project listing and Git-backed Time
Machine checkpoint operations (ADR-0003) for the terminal router.

Top-level imports are intentionally stdlib-only (plus sibling stdlib modules)
so unit tests can run on any host without ``aiohttp`` installed.
"""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
import json
import os
from pathlib import Path
import re
import stat
from typing import Any

from .checkpoints import (
    DEFAULT_LIST_LIMIT,
    MAX_LIST_LIMIT,
    CheckpointError,
    checkpoint_list,
    checkpoint_redo,
    checkpoint_save,
    checkpoint_status,
    checkpoint_undo,
)
from .config import DEFAULT_WORKSPACE_ROOT
from .security import (
    CsrfError,
    WorkspacePathError,
    resolve_workspace_path,
    validate_request_csrf,
)

MAX_CHECKPOINT_JSON_BODY_BYTES = 64 * 1024  # 64 KiB
MAX_CHECKPOINT_MESSAGE_LENGTH = 500

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def _canonical_root(workspace_root: str | os.PathLike[str]) -> Path:
    return Path(os.path.realpath(os.fspath(workspace_root)))


def _git_env_for_workspace(
    workspace_root: str | os.PathLike[str],
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build a Git subprocess env with ``GIT_CEILING_DIRECTORIES`` set to workspace root.

    Prevents Git from ever climbing above ``/workspace/<project>`` into
    ``/workspace/.git`` or any host parent repository.
    """
    base = dict(os.environ if env is None else env)
    canonical_root = str(_canonical_root(workspace_root))
    existing = base.get("GIT_CEILING_DIRECTORIES", "")
    if existing:
        parts = [p for p in existing.split(os.pathsep) if p]
        if canonical_root not in parts:
            parts.insert(0, canonical_root)
        base["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(parts)
    else:
        base["GIT_CEILING_DIRECTORIES"] = canonical_root
    base.setdefault("GIT_TERMINAL_PROMPT", "0")
    return base


def _has_contained_file(
    project_dir: Path,
    filename: str,
    canonical_root: Path,
) -> bool:
    """Return True when ``project_dir / filename`` exists as a contained regular file."""
    candidate = project_dir / filename
    try:
        st_link = candidate.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(st_link.st_mode):
        try:
            resolved = Path(os.path.realpath(candidate, strict=True))
        except OSError:
            return False
        if not resolved.is_relative_to(canonical_root):
            return False
        try:
            st = resolved.stat()
        except OSError:
            return False
        return stat.S_ISREG(st.st_mode)
    return stat.S_ISREG(st_link.st_mode)


def validate_project_name(project_name: Any) -> str:
    """Validate that *project_name* is a single non-hidden top-level directory name."""
    if not isinstance(project_name, str):
        raise WorkspacePathError("Project name must be a string")
    if not project_name:
        raise WorkspacePathError("Project name must not be empty")
    if "\x00" in project_name or _CONTROL_CHARS_RE.search(project_name):
        raise WorkspacePathError("Project name contains invalid control characters")
    if project_name != project_name.strip():
        raise WorkspacePathError("Project name must not have leading or trailing whitespace")
    if "/" in project_name or "\\" in project_name:
        raise WorkspacePathError("Project name must be a single top-level directory name")
    if project_name in (".", "..") or project_name.startswith("."):
        raise WorkspacePathError("Hidden or relative project names are not allowed")
    return project_name


def resolve_project_dir(
    project_name: Any,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
) -> tuple[str, Path]:
    """Resolve and validate a direct top-level non-hidden project directory in ``/workspace``.

    Returns ``(project_name, canonical_project_dir)``.
    Raises ``WorkspacePathError`` (400) for invalid names, hidden dirs, nested
    paths, traversal attempts, or escaping/nested symlinks.
    Raises ``CheckpointError`` (404) if the project does not exist, or (400) if
    it is not a directory.
    """
    clean_name = validate_project_name(project_name)
    canonical_root = _canonical_root(workspace_root)
    canonical_target = resolve_workspace_path(
        clean_name, workspace_root, allow_root=False
    )

    # Enforce that the canonical resolved target is ALSO a direct top-level
    # non-hidden entry inside canonical_root (blocks internal symlinks pointing
    # to hidden directories like .uploads or nested subdirectories).
    if canonical_target.parent != canonical_root or canonical_target.name.startswith("."):
        raise WorkspacePathError(
            "Project must resolve to a top-level non-hidden directory in workspace"
        )

    if not canonical_target.exists():
        raise CheckpointError(
            f"Project not found: {clean_name}",
            code="project_not_found",
            status=404,
        )
    if not canonical_target.is_dir():
        raise CheckpointError(
            f"Project path is not a directory: {clean_name}",
            code="not_a_directory",
            status=400,
        )
    return clean_name, canonical_target


def inspect_project(
    project_name: str,
    project_dir: Path,
    canonical_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Inspect a validated project directory and return its Dashboard metadata."""
    has_env = _has_contained_file(project_dir, ".env", canonical_root)
    has_env_example = _has_contained_file(project_dir, ".env.example", canonical_root)

    git_marker = project_dir / ".git"
    has_git_marker = False
    try:
        st_git = git_marker.lstat()
        if stat.S_ISLNK(st_git.st_mode):
            resolved_git = Path(os.path.realpath(git_marker, strict=True))
            has_git_marker = resolved_git.is_relative_to(canonical_root)
        else:
            has_git_marker = True
    except OSError:
        has_git_marker = False

    if not has_git_marker:
        return {
            "name": project_name,
            "path": project_name,
            "has_git": False,
            "branch": None,
            "has_commits": False,
            "dirty": False,
            "changed_count": 0,
            "checkpoint_count": 0,
            "latest_checkpoint": None,
            "can_undo": False,
            "can_redo": False,
            "redo_count": 0,
            "has_env": has_env,
            "has_env_example": has_env_example,
        }

    git_env = _git_env_for_workspace(canonical_root, env)
    status = checkpoint_status(project_dir, env=git_env, git_bin=git_bin)
    is_own_repo = bool(status.get("initialized")) and (
        status.get("repo_root") == str(project_dir)
    )
    if not is_own_repo:
        return {
            "name": project_name,
            "path": project_name,
            "has_git": False,
            "branch": None,
            "has_commits": False,
            "dirty": False,
            "changed_count": 0,
            "checkpoint_count": 0,
            "latest_checkpoint": None,
            "can_undo": False,
            "can_redo": False,
            "redo_count": 0,
            "has_env": has_env,
            "has_env_example": has_env_example,
        }

    return {
        "name": project_name,
        "path": project_name,
        "has_git": True,
        "branch": status.get("branch"),
        "has_commits": bool(status.get("has_commits")),
        "dirty": bool(status.get("dirty")),
        "changed_count": int(status.get("dirty_count", 0)),
        "checkpoint_count": int(status.get("checkpoint_count", 0)),
        "latest_checkpoint": status.get("latest_checkpoint"),
        "can_undo": bool(status.get("can_undo")),
        "can_redo": bool(status.get("can_redo")),
        "redo_count": int(status.get("redo_count", 0)),
        "has_env": has_env,
        "has_env_example": has_env_example,
    }


def list_projects(
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """List all top-level non-hidden directories in canonical ``workspace_root``."""
    canonical_root = _canonical_root(workspace_root)
    if not canonical_root.exists():
        return {"ok": True, "projects": []}
    if not canonical_root.is_dir():
        raise WorkspacePathError("Workspace root is not a directory")

    candidates: list[tuple[str, Path]] = []
    with os.scandir(canonical_root) as it:
        for entry in it:
            name = entry.name
            if not name or name.startswith("."):
                continue
            try:
                is_symlink = entry.is_symlink()
            except OSError:
                continue
            if is_symlink:
                try:
                    resolved = resolve_workspace_path(
                        name, canonical_root, allow_root=False
                    )
                except WorkspacePathError:
                    continue
                if resolved.parent != canonical_root or resolved.name.startswith("."):
                    continue
                if not resolved.exists() or not resolved.is_dir():
                    continue
                candidates.append((name, resolved))
            else:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                candidates.append((name, canonical_root / name))

    candidates.sort(key=lambda item: (item[0].lower(), item[0]))

    projects: list[dict[str, Any]] = []
    for name, project_dir in candidates:
        try:
            projects.append(
                inspect_project(
                    name,
                    project_dir,
                    canonical_root,
                    env=env,
                    git_bin=git_bin,
                )
            )
        except CheckpointError as exc:
            has_env = _has_contained_file(project_dir, ".env", canonical_root)
            has_env_example = _has_contained_file(
                project_dir, ".env.example", canonical_root
            )
            projects.append(
                {
                    "name": name,
                    "path": name,
                    "has_git": (project_dir / ".git").exists(),
                    "branch": None,
                    "has_commits": False,
                    "dirty": False,
                    "changed_count": 0,
                    "checkpoint_count": 0,
                    "latest_checkpoint": None,
                    "can_undo": False,
                    "can_redo": False,
                    "redo_count": 0,
                    "has_env": has_env,
                    "has_env_example": has_env_example,
                    "error": str(exc),
                }
            )

    return {
        "ok": True,
        "projects": projects,
    }


def get_project_checkpoints(
    project_name: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    limit: int = DEFAULT_LIST_LIMIT,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    """Return checkpoint timeline and current status for a validated project."""
    clean_name, project_dir = resolve_project_dir(project_name, workspace_root)
    canonical_root = _canonical_root(workspace_root)
    git_env = _git_env_for_workspace(canonical_root, env)

    project_meta = inspect_project(
        clean_name, project_dir, canonical_root, env=git_env, git_bin=git_bin
    )
    if not project_meta["has_git"]:
        return {
            "ok": True,
            "project": clean_name,
            "path": clean_name,
            "has_git": False,
            "branch": None,
            "dirty": False,
            "changed_count": 0,
            "checkpoint_count": 0,
            "latest_checkpoint": None,
            "can_undo": False,
            "can_redo": False,
            "redo_count": 0,
            "has_env": project_meta["has_env"],
            "has_env_example": project_meta["has_env_example"],
            "checkpoints": [],
            "total": 0,
        }

    listing = checkpoint_list(
        project_dir, limit=limit, env=git_env, git_bin=git_bin
    )
    return {
        "ok": True,
        "project": clean_name,
        "path": clean_name,
        "has_git": True,
        "branch": project_meta["branch"],
        "dirty": project_meta["dirty"],
        "changed_count": project_meta["changed_count"],
        "checkpoint_count": project_meta["checkpoint_count"],
        "latest_checkpoint": project_meta["latest_checkpoint"],
        "can_undo": project_meta["can_undo"],
        "can_redo": project_meta["can_redo"],
        "redo_count": project_meta["redo_count"],
        "has_env": project_meta["has_env"],
        "has_env_example": project_meta["has_env_example"],
        "checkpoints": listing["checkpoints"],
        "total": listing["total"],
    }


def _save_project_checkpoint_sync(
    clean_name: str,
    project_dir: Path,
    canonical_root: Path,
    *,
    message: str | None = None,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    git_env = _git_env_for_workspace(canonical_root, env)
    result = checkpoint_save(
        project_dir, message=message, env=git_env, git_bin=git_bin
    )
    project_meta = inspect_project(
        clean_name, project_dir, canonical_root, env=git_env, git_bin=git_bin
    )
    payload: dict[str, Any] = {
        "ok": True,
        "action": "save",
        "project": clean_name,
        "path": clean_name,
        "branch": result.get("branch"),
        "created": bool(result.get("created")),
        "auto_initialized": bool(result.get("auto_initialized")),
        "fallback_identity_applied": bool(result.get("fallback_identity_applied")),
        "ignored_secrets": list(result.get("ignored_secrets") or []),
        "checkpoint": result.get("checkpoint"),
        "project_status": project_meta,
    }
    if "message" in result:
        payload["message"] = result["message"]
    return payload


def _undo_project_checkpoint_sync(
    clean_name: str,
    project_dir: Path,
    canonical_root: Path,
    *,
    to_sha: str | None = None,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    git_env = _git_env_for_workspace(canonical_root, env)
    result = checkpoint_undo(
        project_dir, to_sha=to_sha, env=git_env, git_bin=git_bin
    )
    project_meta = inspect_project(
        clean_name, project_dir, canonical_root, env=git_env, git_bin=git_bin
    )
    return {
        "ok": True,
        "action": "undo",
        "project": clean_name,
        "path": clean_name,
        "mode": result.get("mode"),
        "branch": result.get("branch"),
        "changed": bool(result.get("changed")),
        "backup_ref": result.get("backup_ref"),
        "backup_sha": result.get("backup_sha"),
        "restored_to": result.get("restored_to"),
        "checkpoint": result.get("checkpoint"),
        "ignored_secrets": list(result.get("ignored_secrets") or []),
        "project_status": project_meta,
    }


def _redo_project_checkpoint_sync(
    clean_name: str,
    project_dir: Path,
    canonical_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> dict[str, Any]:
    git_env = _git_env_for_workspace(canonical_root, env)
    result = checkpoint_redo(project_dir, env=git_env, git_bin=git_bin)
    project_meta = inspect_project(
        clean_name, project_dir, canonical_root, env=git_env, git_bin=git_bin
    )
    return {
        "ok": True,
        "action": "redo",
        "project": clean_name,
        "path": clean_name,
        "branch": result.get("branch"),
        "created": bool(result.get("created")),
        "consumed_ref": result.get("consumed_ref"),
        "restored_backup_sha": result.get("restored_backup_sha"),
        "checkpoint": result.get("checkpoint"),
        "remaining_redo_count": int(result.get("remaining_redo_count", 0)),
        "ignored_secrets": list(result.get("ignored_secrets") or []),
        "project_status": project_meta,
    }


async def _read_json_body(request: Any) -> dict[str, Any]:
    raw_len = request.headers.get("Content-Length")
    if raw_len is not None:
        try:
            length = int(raw_len.strip())
        except ValueError as exc:
            raise CheckpointError(
                "Invalid Content-Length header",
                code="invalid_request",
                status=400,
            ) from exc
        if length < 0:
            raise CheckpointError(
                "Invalid Content-Length header",
                code="invalid_request",
                status=400,
            )
        if length > MAX_CHECKPOINT_JSON_BODY_BYTES:
            raise CheckpointError(
                "Request body exceeds maximum size",
                code="payload_too_large",
                status=413,
            )
    body = await request.read()
    if len(body) > MAX_CHECKPOINT_JSON_BODY_BYTES:
        raise CheckpointError(
            "Request body exceeds maximum size",
            code="payload_too_large",
            status=413,
        )
    if not body:
        return {}
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError(
            "Request body must be valid JSON",
            code="invalid_json",
            status=400,
        ) from exc
    if not isinstance(parsed, dict):
        raise CheckpointError(
            "JSON body must be an object",
            code="invalid_json",
            status=400,
        )
    return parsed


def _parse_limit(raw: str | None) -> int:
    if raw is None or raw.strip() == "":
        return DEFAULT_LIST_LIMIT
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise CheckpointError(
            "limit must be an integer",
            code="invalid_limit",
            status=400,
        ) from exc
    if value < 1:
        raise CheckpointError(
            "limit must be at least 1",
            code="invalid_limit",
            status=400,
        )
    return min(value, MAX_LIST_LIMIT)


def _get_project_lock(
    locks: dict[str, asyncio.Lock] | None,
    key: str,
) -> asyncio.Lock:
    if locks is None:
        return asyncio.Lock()
    lock = locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        locks[key] = lock
    return lock


async def handle_projects_api_request(
    request: Any,
    *,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> Any:
    """Handle authenticated ``GET /api/projects`` (and ``HEAD``) requests."""
    from aiohttp import web

    method = request.method.upper()
    if method not in ("GET", "HEAD"):
        return web.json_response(
            {
                "ok": False,
                "code": "method_not_allowed",
                "error": "Method not allowed",
            },
            status=405,
            headers={"Allow": "GET, HEAD", "Cache-Control": "no-store"},
        )

    if method == "HEAD":
        return web.Response(
            status=200,
            body=b"",
            content_type="application/json",
            charset="utf-8",
            headers={"Cache-Control": "no-store"},
        )

    try:
        payload = await asyncio.to_thread(
            list_projects,
            workspace_root,
            env=env,
            git_bin=git_bin,
        )
        return web.json_response(
            payload,
            status=200,
            headers={"Cache-Control": "no-store"},
        )
    except WorkspacePathError as exc:
        return web.json_response(
            {"ok": False, "code": "invalid_path", "error": str(exc)},
            status=exc.status,
            headers={"Cache-Control": "no-store"},
        )
    except OSError as exc:
        return web.json_response(
            {"ok": False, "code": "io_error", "error": f"Filesystem error: {exc}"},
            status=500,
            headers={"Cache-Control": "no-store"},
        )


async def handle_checkpoints_api_request(
    request: Any,
    *,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    project_locks: dict[str, asyncio.Lock] | None = None,
    env: Mapping[str, str] | None = None,
    git_bin: str = "git",
) -> Any:
    """Dispatch authenticated ``/api/checkpoints`` and ``/api/checkpoints/*`` requests."""
    from aiohttp import web

    def _json_error(
        message: str,
        *,
        status: int,
        code: str = "error",
        headers: dict[str, str] | None = None,
    ) -> Any:
        resp_headers = {"Cache-Control": "no-store"}
        if headers:
            resp_headers.update(headers)
        return web.json_response(
            {"ok": False, "code": code, "error": message},
            status=status,
            headers=resp_headers,
        )

    def _json_ok(payload: dict[str, Any], *, status: int = 200) -> Any:
        return web.json_response(
            payload, status=status, headers={"Cache-Control": "no-store"}
        )

    path = request.raw_path.partition("?")[0]
    method = request.method.upper()

    allowed_methods: dict[str, tuple[str, ...]] = {
        "/api/checkpoints": ("GET", "HEAD"),
        "/api/checkpoints/save": ("POST",),
        "/api/checkpoints/undo": ("POST",),
        "/api/checkpoints/redo": ("POST",),
    }

    if path not in allowed_methods:
        return _json_error(
            "Unknown checkpoints API endpoint",
            status=404,
            code="not_found",
        )

    allowed = allowed_methods[path]
    if method not in allowed:
        return _json_error(
            "Method not allowed",
            status=405,
            code="method_not_allowed",
            headers={"Allow": ", ".join(allowed)},
        )

    try:
        validate_request_csrf(method, request)
    except CsrfError as exc:
        return _json_error(str(exc), status=exc.status, code="csrf_rejected")

    canonical_root = _canonical_root(workspace_root)

    try:
        if path == "/api/checkpoints":
            project_raw = request.query.get("project", "")
            limit = _parse_limit(request.query.get("limit"))
            # Validate project containment & existence even for HEAD
            clean_name, _ = resolve_project_dir(project_raw, workspace_root)
            if method == "HEAD":
                return web.Response(
                    status=200,
                    body=b"",
                    content_type="application/json",
                    charset="utf-8",
                    headers={"Cache-Control": "no-store"},
                )
            payload = await asyncio.to_thread(
                get_project_checkpoints,
                clean_name,
                workspace_root,
                limit=limit,
                env=env,
                git_bin=git_bin,
            )
            return _json_ok(payload)

        body = await _read_json_body(request)
        clean_name, project_dir = resolve_project_dir(
            body.get("project"), workspace_root
        )
        lock = _get_project_lock(project_locks, str(project_dir))

        if path == "/api/checkpoints/save":
            raw_message = body.get("message")
            message: str | None = None
            if raw_message is not None:
                if not isinstance(raw_message, str):
                    raise CheckpointError(
                        "message must be a string",
                        code="invalid_message",
                        status=400,
                    )
                if "\x00" in raw_message:
                    raise CheckpointError(
                        "message must not contain NUL bytes",
                        code="invalid_message",
                        status=400,
                    )
                cleaned = raw_message.strip()
                if len(cleaned) > MAX_CHECKPOINT_MESSAGE_LENGTH:
                    raise CheckpointError(
                        f"message is too long (maximum {MAX_CHECKPOINT_MESSAGE_LENGTH} characters)",
                        code="invalid_message",
                        status=400,
                    )
                message = cleaned or None

            async with lock:
                payload = await asyncio.to_thread(
                    _save_project_checkpoint_sync,
                    clean_name,
                    project_dir,
                    canonical_root,
                    message=message,
                    env=env,
                    git_bin=git_bin,
                )
            return _json_ok(payload)

        if path == "/api/checkpoints/undo":
            raw_to = body.get("to")
            if raw_to is None:
                raw_to = body.get("sha")
            to_sha: str | None = None
            if raw_to is not None:
                if not isinstance(raw_to, str):
                    raise CheckpointError(
                        "to must be a string",
                        code="invalid_reference",
                        status=400,
                    )
                cleaned_to = raw_to.strip()
                if not cleaned_to:
                    raise CheckpointError(
                        "Invalid checkpoint reference: must not be empty",
                        code="invalid_reference",
                        status=400,
                    )
                to_sha = cleaned_to

            async with lock:
                payload = await asyncio.to_thread(
                    _undo_project_checkpoint_sync,
                    clean_name,
                    project_dir,
                    canonical_root,
                    to_sha=to_sha,
                    env=env,
                    git_bin=git_bin,
                )
            return _json_ok(payload)

        if path == "/api/checkpoints/redo":
            async with lock:
                payload = await asyncio.to_thread(
                    _redo_project_checkpoint_sync,
                    clean_name,
                    project_dir,
                    canonical_root,
                    env=env,
                    git_bin=git_bin,
                )
            return _json_ok(payload)

    except CheckpointError as exc:
        return _json_error(str(exc), status=exc.status, code=exc.code)
    except WorkspacePathError as exc:
        return _json_error(str(exc), status=exc.status, code="invalid_path")
    except PermissionError as exc:
        return _json_error(
            f"Permission denied: {exc}",
            status=403,
            code="permission_denied",
        )
    except OSError as exc:
        return _json_error(
            f"Filesystem error: {exc}",
            status=500,
            code="io_error",
        )

    return _json_error(
        "Unknown checkpoints API endpoint",
        status=404,
        code="not_found",
    )


__all__ = [
    "MAX_CHECKPOINT_JSON_BODY_BYTES",
    "MAX_CHECKPOINT_MESSAGE_LENGTH",
    "get_project_checkpoints",
    "handle_checkpoints_api_request",
    "handle_projects_api_request",
    "inspect_project",
    "list_projects",
    "resolve_project_dir",
    "validate_project_name",
]
