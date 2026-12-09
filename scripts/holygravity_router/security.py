"""Shared security contract for the HolyGravity terminal router.

This module is intentionally stdlib-only so it can be unit-tested on any host
and reused uniformly across every terminal router module:

- Constant-time HTTP Basic Auth verification (``verify_basic_auth``)
- Uniform mutating-endpoint CSRF & same-origin validation
  (``validate_mutating_request``, ``validate_request_csrf``)
- Canonical ``realpath``-based workspace containment
  (``resolve_workspace_path``)
- Space-free, shell-safe filename sanitization with deterministic
  MIME-to-extension inference (``sanitize_filename``, ``infer_extension_from_mime``)
"""
from __future__ import annotations

import base64
import binascii
import errno
import hmac
import os
import re
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .config import DEFAULT_WORKSPACE_ROOT

REQUIRED_CSRF_HEADER = "X-Requested-With"
REQUIRED_CSRF_VALUE = "holygravity"
ALLOWED_SEC_FETCH_SITES = frozenset({"same-origin", "none"})
SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

_DEFAULT_PORTS = {"http": 80, "https": 443}
_UNSAFE_HOST_CHARS = re.compile(r"[\s/?#@\\]")
_DISALLOWED_STEM_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
_COLLAPSE_UNDERSCORES = re.compile(r"_{2,}")
_COLLAPSE_DOTS = re.compile(r"\.{2,}")
_VALID_EXT_RE = re.compile(r"^[a-z0-9]{1,16}$")

# Deterministic MIME-to-extension map for unnamed clipboard blobs and
# extensionless uploads (independent of host /etc/mime.types).
MIME_EXTENSION_MAP: dict[str, str] = {
    # Images
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/x-ms-bmp": ".bmp",
    "image/tiff": ".tiff",
    "image/svg+xml": ".svg",
    "image/avif": ".avif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
    # Video
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
    # Audio
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/ogg": ".ogg",
    "audio/webm": ".weba",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/flac": ".flac",
    # Documents, text, and structured data
    "application/pdf": ".pdf",
    "text/csv": ".csv",
    "application/csv": ".csv",
    "text/tab-separated-values": ".tsv",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/x-markdown": ".md",
    "text/html": ".html",
    "text/css": ".css",
    "text/javascript": ".js",
    "application/javascript": ".js",
    "application/json": ".json",
    "application/xml": ".xml",
    "text/xml": ".xml",
    "application/yaml": ".yaml",
    "text/yaml": ".yaml",
    "application/x-yaml": ".yaml",
    "text/x-yaml": ".yaml",
    "application/sql": ".sql",
    "text/sql": ".sql",
    # Office documents
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/msword": ".doc",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.oasis.opendocument.text": ".odt",
    "application/vnd.oasis.opendocument.spreadsheet": ".ods",
    "application/vnd.oasis.opendocument.presentation": ".odp",
    "application/rtf": ".rtf",
    "text/rtf": ".rtf",
    # Archives
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "application/gzip": ".gz",
    "application/x-gzip": ".gz",
    "application/x-tar": ".tar",
    "application/x-7z-compressed": ".7z",
}


class SecurityError(ValueError):
    """Base error raised when a request violates the router security contract."""

    status: int = 403


class CsrfError(SecurityError):
    """Raised when a mutating request fails CSRF or same-origin validation."""

    status: int = 403


class WorkspacePathError(SecurityError):
    """Raised when a path escapes or cannot be contained within /workspace."""

    status: int = 400


def expected_basic_credentials(password: bytes | str) -> bytes:
    """Build the expected ``:<password>`` byte payload matching ``ttyd -c :pw``."""
    raw = password.encode("utf-8") if isinstance(password, str) else bytes(password)
    return b":" + raw


def verify_basic_auth(
    authorization_header: str | None, expected_credentials: bytes
) -> bool:
    """Verify an HTTP Basic Authorization header in constant time."""
    if not authorization_header:
        return False
    scheme, _, encoded = authorization_header.partition(" ")
    if scheme.lower() != "basic" or not encoded:
        return False
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return False
    return hmac.compare_digest(decoded, expected_credentials)


def is_request_authenticated(
    request: Any, expected_credentials: bytes
) -> bool:
    """Validate an aiohttp-like request's HTTP Basic credential."""
    headers = getattr(request, "headers", None)
    if headers is None:
        return False
    values = _get_header_values(headers, "Authorization")
    if len(values) != 1:
        return False
    return verify_basic_auth(values[0], expected_credentials)


def _extract_headers(request_or_headers: Any) -> Mapping[str, str]:
    headers = (
        request_or_headers.headers
        if hasattr(request_or_headers, "headers")
        else request_or_headers
    )
    if headers is None:
        raise CsrfError("Missing request headers")
    return headers


def _get_header_values(headers: Mapping[str, str], name: str) -> list[str]:
    if hasattr(headers, "getall"):
        return list(headers.getall(name, ()))
    target = name.lower()
    return [value for key, value in headers.items() if key.lower() == target]


def _get_optional_single_header(
    headers: Mapping[str, str], name: str, *, reject_duplicate: bool = True
) -> str | None:
    values = _get_header_values(headers, name)
    if not values:
        return None
    if reject_duplicate and len(values) > 1:
        raise CsrfError(f"Duplicate {name} headers are not allowed")
    return values[0]


def _parse_origin_authority(origin: str) -> tuple[str, str, int]:
    """Parse an Origin header into ``(scheme, lower_host, effective_port)``."""
    if (
        not origin
        or origin != origin.strip()
        or "?" in origin
        or "#" in origin
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in origin)
    ):
        raise CsrfError("Invalid Origin header")
    if origin.lower() == "null":
        raise CsrfError("Opaque Origin 'null' is rejected")
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError as exc:
        raise CsrfError("Invalid Origin header") from exc
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise CsrfError(f"Unsupported Origin scheme: {parts.scheme!r}")
    if not parts.netloc or parts.path or parts.query or parts.fragment:
        raise CsrfError("Origin header must contain only scheme and authority")
    if parts.username is not None or parts.password is not None:
        raise CsrfError("Origin header must not contain credentials")
    host = parts.hostname
    if not host:
        raise CsrfError("Missing host in Origin header")
    effective_port = port if port is not None else _DEFAULT_PORTS[scheme]
    return scheme, host.lower(), effective_port


def _parse_host_authority(host_header: str, default_scheme: str) -> tuple[str, int]:
    """Parse a Host header into ``(lower_host, effective_port)``."""
    if (
        not host_header
        or host_header != host_header.strip()
        or _UNSAFE_HOST_CHARS.search(host_header)
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in host_header)
    ):
        raise CsrfError("Invalid Host header")
    try:
        parts = urlsplit(f"{default_scheme}://{host_header}")
        port = parts.port
    except ValueError as exc:
        raise CsrfError("Invalid Host header") from exc
    if parts.path or parts.query or parts.fragment:
        raise CsrfError("Invalid Host header")
    if parts.username is not None or parts.password is not None:
        raise CsrfError("Host header must not contain credentials")
    host = parts.hostname
    if not host:
        raise CsrfError("Missing host in Host header")
    effective_port = port if port is not None else _DEFAULT_PORTS[default_scheme]
    return host.lower(), effective_port


def is_mutating_method(method: str) -> bool:
    """Return True for any HTTP method outside the safe read-only set."""
    return method.upper() not in SAFE_HTTP_METHODS


def validate_mutating_request(request_or_headers: Any) -> None:
    """Enforce the uniform CSRF & same-origin contract for mutating endpoints.

    Checks:
    1. ``X-Requested-With`` must be present and equal ``holygravity``.
    2. When ``Sec-Fetch-Site`` is present, it must be ``same-origin`` or ``none``.
    3. When ``Origin`` is present, it must be a valid HTTP(S) origin whose host
       and effective port match the request's ``Host`` header.
    """
    headers = _extract_headers(request_or_headers)

    requested_with = _get_optional_single_header(headers, REQUIRED_CSRF_HEADER)
    if requested_with is None or requested_with.strip() != REQUIRED_CSRF_VALUE:
        raise CsrfError(
            f"Missing or invalid {REQUIRED_CSRF_HEADER} header; "
            f"expected {REQUIRED_CSRF_VALUE!r}"
        )

    sec_fetch_site = _get_optional_single_header(headers, "Sec-Fetch-Site")
    if sec_fetch_site is not None:
        normalized_site = sec_fetch_site.strip().lower()
        if normalized_site not in ALLOWED_SEC_FETCH_SITES:
            raise CsrfError(
                f"Rejected cross-site Sec-Fetch-Site: {sec_fetch_site!r}"
            )

    origin = _get_optional_single_header(headers, "Origin")
    if origin is not None:
        origin_scheme, origin_host, origin_port = _parse_origin_authority(origin)
        host_header = _get_optional_single_header(headers, "Host")
        if host_header is None:
            raise CsrfError("Missing Host header for Origin validation")
        host_name, host_port = _parse_host_authority(host_header, origin_scheme)
        if origin_host != host_name or origin_port != host_port:
            raise CsrfError(
                f"Origin {origin!r} does not match Host {host_header!r}"
            )


def validate_request_csrf(method: str, request_or_headers: Any) -> None:
    """Enforce ``validate_mutating_request`` when ``method`` is mutating."""
    if is_mutating_method(method):
        validate_mutating_request(request_or_headers)


def resolve_workspace_path(
    relative_path: str | os.PathLike[str],
    workspace_root: str | os.PathLike[str] = DEFAULT_WORKSPACE_ROOT,
    *,
    allow_root: bool = False,
) -> Path:
    """Canonicalize a relative path strictly inside ``workspace_root``.

    Rejects:
    - Non-string inputs or NUL bytes
    - Absolute paths (including ``/workspace/...``)
    - Any ``..`` traversal segment
    - Symlinks (including ancestor or dangling symlinks) resolving outside
      ``workspace_root``
    - Symlink loops
    - The workspace root itself unless ``allow_root=True``
    """
    try:
        raw = os.fspath(relative_path)
    except TypeError as exc:
        raise WorkspacePathError("Workspace path must be a string") from exc
    if not isinstance(raw, str):
        raise WorkspacePathError("Workspace path must be a string")
    if "\x00" in raw:
        raise WorkspacePathError("Workspace path must not contain NUL bytes")
    if raw.startswith("/") or os.path.isabs(raw):
        raise WorkspacePathError("Absolute paths are not allowed")

    raw_parts = raw.split("/")
    if any(part == ".." for part in raw_parts):
        raise WorkspacePathError("Parent directory traversal ('..') is not allowed")

    clean_parts = [part for part in raw_parts if part not in ("", ".")]

    canonical_root = Path(os.path.realpath(os.fspath(workspace_root)))
    candidate = (
        canonical_root.joinpath(*clean_parts) if clean_parts else canonical_root
    )

    try:
        resolved_str = os.path.realpath(candidate, strict=True)
    except FileNotFoundError:
        resolved_str = os.path.realpath(candidate, strict=False)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise WorkspacePathError("Path contains a symlink loop") from exc
        if exc.errno == errno.ENOTDIR:
            resolved_str = os.path.realpath(candidate, strict=False)
        else:
            raise WorkspacePathError(f"Cannot resolve workspace path: {exc}") from exc

    canonical_target = Path(resolved_str)
    if canonical_target == canonical_root:
        if not allow_root:
            raise WorkspacePathError("Path must refer to an entry inside workspace")
        return canonical_target

    if not canonical_target.is_relative_to(canonical_root):
        raise WorkspacePathError("Path resolves outside workspace")
    return canonical_target


def infer_extension_from_mime(content_type: str | None) -> str:
    """Infer a leading-dot extension from a MIME Content-Type, or ``""``."""
    if not content_type:
        return ""
    mime = content_type.split(";", 1)[0].strip().lower()
    if not mime:
        return ""
    return MIME_EXTENSION_MAP.get(mime, "")


def _clean_stem(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = _DISALLOWED_STEM_CHARS.sub("_", ascii_only)
    cleaned = _COLLAPSE_UNDERSCORES.sub("_", cleaned)
    cleaned = _COLLAPSE_DOTS.sub(".", cleaned)
    return cleaned.strip("._-")


def _clean_extension(raw_ext: str) -> str:
    if not raw_ext.startswith("."):
        return ""
    suffix = raw_ext[1:].strip().lower()
    if not _VALID_EXT_RE.match(suffix):
        return ""
    return f".{suffix}"


def sanitize_filename(
    filename: str | None,
    *,
    content_type: str | None = None,
    default_stem: str = "upload",
    max_length: int = 128,
) -> str:
    """Produce a space-free, shell-safe filename with MIME extension inference.

    Guarantees that the returned filename:
    - Contains no directory separators (``/`` or ``\\``), whitespace, or shell
      metacharacters
    - Matches ``^[A-Za-z0-9][A-Za-z0-9._-]*$`` (never starts with ``-`` or ``.``,
      never contains ``..``)
    - Infers an extension from ``content_type`` when the filename has none
      (e.g., unnamed clipboard blobs or ``"blob"``)
    - Respects ``max_length`` while keeping its extension intact
    """
    if max_length < 18:
        raise ValueError("max_length must be at least 18")

    safe_default = _clean_stem(default_stem) or "upload"

    raw_name = (filename or "").replace("\x00", "")
    # Strip any Unix or Windows directory components, preserving leading spaces
    # before splitext so names like "   .png" keep their extension.
    basename = re.split(r"[/\\]+", raw_name)[-1].rstrip()

    if basename.strip() in ("", ".", ".."):
        stem = ""
        ext = ""
    else:
        raw_stem, raw_ext = os.path.splitext(basename)
        ext = _clean_extension(raw_ext)
        if ext:
            stem = _clean_stem(raw_stem)
        else:
            # No valid extension (e.g., dotfiles like ".env", "blob", or
            # invalid extension characters): treat the whole basename as stem.
            stem = _clean_stem(basename)

    if not stem:
        stem = safe_default

    if not ext:
        ext = infer_extension_from_mime(content_type)

    max_stem_len = max(1, max_length - len(ext))
    if len(stem) > max_stem_len:
        stem = (
            stem[:max_stem_len].rstrip("._-")
            or safe_default[:max_stem_len].rstrip("._-")
            or "u"
        )

    return f"{stem}{ext}"
