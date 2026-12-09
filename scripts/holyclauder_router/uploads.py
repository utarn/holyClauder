"""Streaming multipart file upload pipeline for ``/claude/upload`` and ``/shell/upload``.

Streams multipart chunks directly to temporary files inside
``<workspace>/.uploads/`` with atomic ``os.replace`` on completion, enforces
explicit per-file (25 MiB) and per-request (50 MiB) byte limits without
buffering files in RAM, sanitizes filenames to space-free shell-safe names
with timestamp/unique prefixes and MIME-inferred extensions, and lazily prunes
expired uploads older than ``HOLYCLAUDER_UPLOAD_TTL_DAYS``.

Intentionally keeps top-level imports stdlib-only so unit tests can import and
test the module on hosts without ``aiohttp`` installed.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import tempfile
import time
from typing import Any

from .config import DEFAULT_UPLOAD_TTL_DAYS, DEFAULT_WORKSPACE_ROOT
from .security import (
    CsrfError,
    WorkspacePathError,
    resolve_workspace_path,
    sanitize_filename,
    validate_request_csrf,
)

try:
    from aiohttp import ClientPayloadError as _ClientPayloadError
except ImportError:  # pragma: no cover - aiohttp is pinned in runtime image
    _ClientPayloadError = ()  # type: ignore[assignment]

UPLOADS_SUBDIR = ".uploads"

MAX_UPLOAD_FILE_BYTES = 25 * 1024 * 1024  # 25 MiB
MAX_UPLOAD_REQUEST_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_UPLOAD_FILES = 50
UPLOAD_CHUNK_SIZE = 65536  # 64 KiB
_MAX_NON_FILE_FIELD_BYTES = 64 * 1024

# Image and video formats natively attached by `claude` when sent as bare
# absolute paths via bracketed paste (`window.term.paste(absPath)`).
CLAUDE_MEDIA_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".tif",
        ".tiff",
        ".svg",
        ".mp4",
        ".mov",
        ".webm",
        ".avi",
    }
)

CLAUDE_MEDIA_MIME_TYPES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/jpg",
        "image/gif",
        "image/webp",
        "image/bmp",
        "image/x-ms-bmp",
        "image/tiff",
        "image/svg+xml",
        "video/mp4",
        "video/quicktime",
        "video/webm",
        "video/x-msvideo",
    }
)


class UploadError(ValueError):
    """Base error raised when an upload request is invalid."""

    status: int = 400


class UploadTooLargeError(UploadError):
    """Raised when a single file or total request exceeds upload limits."""

    status: int = 413

    def __init__(self, message: str, *, scope: str, limit_bytes: int) -> None:
        super().__init__(message)
        self.scope = scope
        self.limit_bytes = limit_bytes


def _normalize_mime(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def is_claude_media(filename: str, content_type: str | None = None) -> bool:
    """Return True when ``claude`` natively attaches this file via bracketed paste."""
    suffix = Path(filename).suffix.lower()
    if suffix:
        return suffix in CLAUDE_MEDIA_EXTENSIONS
    return _normalize_mime(content_type) in CLAUDE_MEDIA_MIME_TYPES


def build_upload_filename(
    raw_filename: str | None,
    *,
    content_type: str | None = None,
    now: datetime | None = None,
    unique_hex: str | None = None,
) -> str:
    """Build ``YYYYMMDD-HHMMSS-<4hex>-<sanitized-stem><ext>`` (space-free, shell-safe)."""
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(
        "%Y%m%d-%H%M%S"
    )
    if unique_hex is None:
        token = secrets.token_hex(2)
    else:
        cleaned_hex = "".join(
            ch for ch in unique_hex.lower() if ch in "0123456789abcdef"
        )
        token = (cleaned_hex[:4] if len(cleaned_hex) >= 4 else secrets.token_hex(2))
    prefix = f"{timestamp}-{token}-"
    sanitized = sanitize_filename(
        raw_filename,
        content_type=content_type,
        default_stem="upload",
        max_length=128 - len(prefix),
    )
    return f"{prefix}{sanitized}"


def ensure_uploads_dir(
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
) -> Path:
    """Ensure ``<workspace>/.uploads`` exists and stays strictly inside workspace."""
    uploads_dir = resolve_workspace_path(UPLOADS_SUBDIR, workspace_root)
    if uploads_dir.exists() and not uploads_dir.is_dir():
        raise WorkspacePathError("Uploads path exists and is not a directory")
    uploads_dir.mkdir(parents=True, exist_ok=True)
    # Re-verify after creation in case of symlink changes.
    verified = resolve_workspace_path(UPLOADS_SUBDIR, workspace_root)
    if not verified.is_dir():
        raise WorkspacePathError("Uploads path is not a directory")
    return verified


def prune_expired_uploads(
    uploads_dir: str | os.PathLike[str],
    ttl_days: int = DEFAULT_UPLOAD_TTL_DAYS,
    *,
    now_ts: float | None = None,
) -> int:
    """Lazily remove regular files in *uploads_dir* older than *ttl_days*.

    ``ttl_days <= 0`` disables pruning and returns ``0``. Never recurses into
    subdirectories and never follows symlinks.
    """
    if ttl_days <= 0:
        return 0
    directory = Path(uploads_dir)
    if not directory.exists() or not directory.is_dir():
        return 0
    current = time.time() if now_ts is None else now_ts
    cutoff = current - (ttl_days * 86400.0)
    removed = 0
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    stat_result = entry.stat(follow_symlinks=False)
                    if stat_result.st_mtime < cutoff:
                        os.unlink(entry.path)
                        removed += 1
                except OSError:
                    continue
    except OSError:
        return removed
    return removed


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


def _allocate_unique_target(
    workspace_root: str | os.PathLike[str],
    raw_filename: str | None,
    content_type: str | None,
    reserved: set[Path],
) -> tuple[str, Path]:
    for _ in range(16):
        name = build_upload_filename(raw_filename, content_type=content_type)
        candidate = resolve_workspace_path(
            f"{UPLOADS_SUBDIR}/{name}", workspace_root
        )
        if candidate not in reserved and not candidate.exists():
            reserved.add(candidate)
            return name, candidate
    raise UploadError("Could not allocate a unique upload filename")


async def stream_multipart_uploads(
    request: Any,
    *,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    ttl_days: int = DEFAULT_UPLOAD_TTL_DAYS,
    max_file_bytes: int = MAX_UPLOAD_FILE_BYTES,
    max_request_bytes: int = MAX_UPLOAD_REQUEST_BYTES,
    max_files: int = MAX_UPLOAD_FILES,
    chunk_size: int = UPLOAD_CHUNK_SIZE,
) -> list[dict[str, Any]]:
    """Stream multipart file parts to ``<workspace>/.uploads/`` atomically."""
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

    uploads_dir = ensure_uploads_dir(workspace_root)
    if ttl_days > 0:
        await asyncio.to_thread(prune_expired_uploads, uploads_dir, ttl_days)

    try:
        reader = await request.multipart()
    except (AssertionError, KeyError, ValueError) as exc:
        raise UploadError(f"Invalid multipart upload: {exc}") from exc

    pending: list[tuple[Path, Path, dict[str, Any]]] = []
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
            normalized_ct = _normalize_mime(raw_ct) or "application/octet-stream"

            final_name, final_path = _allocate_unique_target(
                workspace_root,
                part_filename,
                raw_ct,
                reserved_targets,
            )

            fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=uploads_dir)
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
            os.chmod(current_tmp, 0o644)

            meta = {
                "name": final_name,
                "original_name": part_filename or "",
                "path": str(final_path),
                "size": file_bytes,
                "content_type": normalized_ct,
                "is_media": is_claude_media(final_name, raw_ct),
            }
            pending.append((current_tmp, final_path, meta))
            current_tmp = None

        if not pending:
            raise UploadError("No files provided in upload")

        uploaded: list[dict[str, Any]] = []
        for idx, (tmp_path, final_path, meta) in enumerate(pending):
            os.replace(tmp_path, final_path)
            pending[idx] = (final_path, final_path, meta)
            uploaded.append(meta)
        pending.clear()
        return uploaded
    finally:
        if current_fh is not None:
            try:
                current_fh.close()
            except OSError:
                pass
        if current_tmp is not None:
            _unlink_quietly(current_tmp)
        for tmp_path, final_path, _ in pending:
            if tmp_path != final_path:
                _unlink_quietly(tmp_path)


async def handle_upload_request(
    request: Any,
    *,
    target: str,
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    ttl_days: int = DEFAULT_UPLOAD_TTL_DAYS,
    max_file_bytes: int = MAX_UPLOAD_FILE_BYTES,
    max_request_bytes: int = MAX_UPLOAD_REQUEST_BYTES,
) -> Any:
    """Handle ``POST /claude/upload`` or ``POST /shell/upload`` and return an aiohttp JSON response."""
    from aiohttp import web

    def _error_response(payload: dict[str, Any], *, status: int, extra_headers: dict[str, str] | None = None) -> Any:
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        resp = web.json_response(payload, status=status, headers=headers)
        # Early rejection may leave unread request bytes on the wire; close
        # the connection cleanly per RFC 9112 §9.6 so clients do not reuse it.
        if hasattr(resp, "force_close"):
            resp.force_close()
        return resp

    method = request.method.upper()
    if method != "POST":
        return _error_response(
            {"ok": False, "error": "Method not allowed"},
            status=405,
            extra_headers={"Allow": "POST"},
        )

    try:
        validate_request_csrf(method, request)
    except CsrfError as exc:
        return _error_response(
            {"ok": False, "error": str(exc)},
            status=exc.status,
        )

    try:
        files = await stream_multipart_uploads(
            request,
            workspace_root=workspace_root,
            ttl_days=ttl_days,
            max_file_bytes=max_file_bytes,
            max_request_bytes=max_request_bytes,
        )
    except UploadTooLargeError as exc:
        return _error_response(
            {
                "ok": False,
                "error": str(exc),
                "scope": exc.scope,
                "limit_bytes": exc.limit_bytes,
            },
            status=413,
        )
    except (UploadError, WorkspacePathError) as exc:
        return _error_response(
            {"ok": False, "error": str(exc)},
            status=exc.status,
        )
    except OSError as exc:
        return _error_response(
            {"ok": False, "error": f"Failed to store upload: {exc}"},
            status=500,
        )

    return web.json_response(
        {
            "ok": True,
            "target": target,
            "files": files,
        },
        status=200,
        headers={"Cache-Control": "no-store"},
    )
