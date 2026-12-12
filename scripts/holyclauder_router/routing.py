"""Route resolution for the HolyClauder terminal router."""
from __future__ import annotations

from typing import Optional

from .config import (
    DEFAULT_CLAUDE_BACKEND,
    DEFAULT_PGADMIN_BACKEND,
    DEFAULT_SHELL_BACKEND,
)


UPLOAD_PATHS: dict[str, str] = {
    "/claude/upload": "claude",
    "/shell/upload": "shell",
}

PREVIEW_PREFIX = "/preview"

# All path prefixes owned by HolyClauder itself; SPA/HMR fallback must never
# hijack these routes.
ROUTER_OWNED_PREFIXES: tuple[str, ...] = (
    "/shell",
    "/claude",
    "/database",
    "/files",
    "/studio",
    "/preview",
    "/api",
    "/healthz",
)


def is_dashboard_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets the router-owned Dashboard at ``/``."""
    return raw_path.partition("?")[0] == "/"


def is_preview_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets ``/preview`` or ``/preview/...``."""
    path = raw_path.partition("?")[0]
    return path == PREVIEW_PREFIX or path.startswith(PREVIEW_PREFIX + "/")


def is_studio_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets ``/studio`` or ``/studio/...``."""
    path = raw_path.partition("?")[0]
    return path == "/studio" or path.startswith("/studio/")


def is_studio_page_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets the router-owned Studio route at ``/studio``."""
    return raw_path.partition("?")[0] in ("/studio", "/studio/")


def is_router_owned_path(raw_path: str) -> bool:
    """Return True when *raw_path* is owned by HolyClauder and must not fall back."""
    path = raw_path.partition("?")[0]
    if path == "/":
        return True
    for prefix in ROUTER_OWNED_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def is_status_api_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets the router-owned ``/api/status`` endpoint."""
    return raw_path.partition("?")[0] == "/api/status"


def is_apps_api_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets the router-owned ``/api/apps`` endpoint."""
    return raw_path.partition("?")[0] == "/api/apps"


def is_browser_open_api_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets ``/api/browser/open``."""
    return raw_path.partition("?")[0] == "/api/browser/open"


def is_upload_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets a router-owned terminal upload endpoint."""
    return raw_path.partition("?")[0] in UPLOAD_PATHS


def is_files_page_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets the router-owned Files route at ``/files``."""
    return raw_path.partition("?")[0] in ("/files", "/files/")


def is_files_api_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets a router-owned ``/api/files/*`` endpoint."""
    path = raw_path.partition("?")[0]
    return path == "/api/files" or path.startswith("/api/files/")


def is_projects_api_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets the router-owned ``/api/projects`` endpoint."""
    return raw_path.partition("?")[0] == "/api/projects"


def is_checkpoints_api_path(raw_path: str) -> bool:
    """Return True when *raw_path* targets a router-owned ``/api/checkpoints/*`` endpoint."""
    path = raw_path.partition("?")[0]
    return path == "/api/checkpoints" or path.startswith("/api/checkpoints/")


def upload_target_for_path(raw_path: str) -> Optional[str]:
    """Return ``'claude'`` or ``'shell'`` for upload paths, else ``None``."""
    return UPLOAD_PATHS.get(raw_path.partition("?")[0])


def resolve_proxy_route(
    raw_path: str,
    *,
    shell_backend: str = DEFAULT_SHELL_BACKEND,
    claude_backend: str = DEFAULT_CLAUDE_BACKEND,
    pgadmin_backend: str = DEFAULT_PGADMIN_BACKEND,
) -> Optional[tuple[str, str]]:
    """Map an encoded request target to ``(backend_url, target_path)``.

    ``raw_path`` is the encoded request target, e.g. ``/claude/ws?arg=x``.
    Router-owned routes such as the Dashboard at ``/`` and terminal upload
    endpoints return ``None``.
    """
    path, separator, query = raw_path.partition("?")
    if path in UPLOAD_PATHS:
        return None
    suffix = f"?{query}" if separator else ""

    if path in ("/shell", "/shell/"):
        return shell_backend, "/shell/" + suffix
    if path.startswith("/shell/"):
        return shell_backend, raw_path
    if path in ("/claude", "/claude/"):
        return claude_backend, "/claude/" + suffix
    if path.startswith("/claude/"):
        return claude_backend, raw_path
    if path in ("/database", "/database/"):
        return pgadmin_backend, "/database/" + suffix
    if path.startswith("/database/"):
        # pgAdmin runs with SCRIPT_NAME=/database, so Gunicorn requires the
        # prefix on every upstream request: forward the path unchanged.
        return pgadmin_backend, raw_path
    return None
