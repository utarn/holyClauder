"""Configuration primitives for the HolyClauder terminal router."""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_SHELL_BACKEND = "http://127.0.0.1:7682"
DEFAULT_CLAUDE_BACKEND = "http://127.0.0.1:7683"
DEFAULT_PGADMIN_BACKEND = "http://pgadmin:80"
PGADMIN_PREFIX = "/database"

DEFAULT_LISTEN_HOST = "0.0.0.0"
DEFAULT_LISTEN_PORT = 7681
DEFAULT_WORKSPACE_ROOT = "/workspace"
DEFAULT_UPLOAD_TTL_DAYS = 7

# Remote browser (Chromium on Xvfb streamed through noVNC). The browser stack
# binds its VNC/noVNC/CDP ports to loopback inside the container; only the
# terminal router's authenticated browser surface is published on the host.
DEFAULT_BROWSER_ENABLED = True
DEFAULT_BROWSER_LISTEN_HOST = "0.0.0.0"
DEFAULT_BROWSER_CONTAINER_PORT = 7684
# Host-side port Compose publishes the authenticated browser surface on. The
# router derives Dashboard/Studio links from the current request host plus this
# port; it is never bound inside the container.
DEFAULT_BROWSER_HOST_PORT = 27683
# Loopback-only in-container port for the Chromium start-page app picker. It is
# never published; only Chromium inside the container can reach it.
DEFAULT_BROWSER_PICKER_PORT = 7685
DEFAULT_BROWSER_NOVNC_PORT = 6080
DEFAULT_BROWSER_VNC_PORT = 5900
DEFAULT_BROWSER_CDP_PORT = 9222
DEFAULT_BROWSER_DISPLAY = ":99"
DEFAULT_BROWSER_RESOLUTION = "1440x900x24"
DEFAULT_BROWSER_PROFILE_DIR = "/home/dev/.config/holyclauder/browser"
# Downloads land in a workspace path so the authenticated Files route can list
# and retrieve them. The hidden `.downloads` directory is excluded from project
# discovery and mirrors the existing `.uploads` convention; the Files route
# surfaces it through its Show Hidden toggle and a dedicated shortcut.
DEFAULT_BROWSER_DOWNLOAD_DIR = "/workspace/.downloads"

WWW_AUTHENTICATE = 'Basic realm="holyclauder"'

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


def parse_upload_ttl_days(raw: str | None) -> int:
    """Parse ``HOLYCLAUDER_UPLOAD_TTL_DAYS`` safely (default 7, ``0`` disables)."""
    if raw is None:
        return DEFAULT_UPLOAD_TTL_DAYS
    stripped = raw.strip()
    if not stripped:
        return DEFAULT_UPLOAD_TTL_DAYS
    try:
        value = int(stripped)
    except ValueError:
        return DEFAULT_UPLOAD_TTL_DAYS
    if value < 0:
        return DEFAULT_UPLOAD_TTL_DAYS
    return value


def parse_bool(raw: str | None, default: bool) -> bool:
    """Parse a boolean environment value (``1/true/yes/on``, ``0/false/no/off``)."""
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if not normalized:
        return default
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    return default


def parse_port(raw: str | None, default: int) -> int:
    """Parse a TCP port, falling back to *default* for missing/invalid values."""
    if raw is None:
        return default
    stripped = raw.strip()
    if not stripped.isdigit():
        return default
    value = int(stripped)
    if 1 <= value <= 65535:
        return value
    return default


def backend_port(backend: str | None) -> int | None:
    """Return the effective TCP port of an HTTP backend URL, if parseable."""
    if not backend:
        return None
    try:
        parts = urlsplit(backend.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if port is None:
        if scheme == "http":
            port = 80
        elif scheme == "https":
            port = 443
        else:
            return None
    if not (1 <= port <= 65535):
        return None
    return port


def load_password(env: Mapping[str, str] | None = None) -> bytes:
    """Return the required TTYD_PASSWORD as UTF-8 bytes or exit closed."""
    source = os.environ if env is None else env
    value = source.get("TTYD_PASSWORD")
    if not value:
        raise SystemExit(
            "[terminal-router] ERROR: TTYD_PASSWORD is empty; "
            "Compose defaults it to mdmt."
        )
    return value.encode("utf-8")


@dataclass(frozen=True)
class RouterConfig:
    """Immutable runtime settings for the terminal router."""

    password: bytes
    shell_backend: str = DEFAULT_SHELL_BACKEND
    claude_backend: str = DEFAULT_CLAUDE_BACKEND
    pgadmin_backend: str = DEFAULT_PGADMIN_BACKEND
    pgadmin_prefix: str = PGADMIN_PREFIX
    listen_host: str = DEFAULT_LISTEN_HOST
    listen_port: int = DEFAULT_LISTEN_PORT
    workspace_root: str = DEFAULT_WORKSPACE_ROOT
    upload_ttl_days: int = DEFAULT_UPLOAD_TTL_DAYS
    browser_enabled: bool = DEFAULT_BROWSER_ENABLED
    browser_backend: str = f"http://127.0.0.1:{DEFAULT_BROWSER_NOVNC_PORT}"
    browser_listen_host: str = DEFAULT_BROWSER_LISTEN_HOST
    browser_listen_port: int = DEFAULT_BROWSER_CONTAINER_PORT
    browser_host_port: int = DEFAULT_BROWSER_HOST_PORT
    browser_picker_port: int = DEFAULT_BROWSER_PICKER_PORT
    browser_novnc_port: int = DEFAULT_BROWSER_NOVNC_PORT
    browser_vnc_port: int = DEFAULT_BROWSER_VNC_PORT
    browser_cdp_port: int = DEFAULT_BROWSER_CDP_PORT
    browser_display: str = DEFAULT_BROWSER_DISPLAY
    browser_resolution: str = DEFAULT_BROWSER_RESOLUTION
    browser_profile_dir: str = DEFAULT_BROWSER_PROFILE_DIR
    browser_download_dir: str = DEFAULT_BROWSER_DOWNLOAD_DIR

    @property
    def browser_reserved_ports(self) -> frozenset[int]:
        """Ports owned by the browser stack that no other route may expose.

        Derived from the configured VNC, noVNC/websockify, CDP, and
        browser-surface listener ports plus the effective backend port. This
        tracks ``HOLYCLAUDER_BROWSER_*`` overrides (including a custom
        ``HOLYCLAUDER_BROWSER_BACKEND``) instead of a static default list, and
        it stays in force when the browser is disabled so the surface listener
        is never mistaken for a user app.
        """
        ports = {
            self.browser_listen_port,
            self.browser_picker_port,
            self.browser_novnc_port,
            self.browser_vnc_port,
            self.browser_cdp_port,
        }
        effective_backend_port = backend_port(self.browser_backend)
        if effective_backend_port is not None:
            ports.add(effective_backend_port)
        return frozenset(ports)

    @property
    def reserved_app_ports(self) -> frozenset[int]:
        """Browser-stack ports plus the router's own listener port."""
        return self.browser_reserved_ports | {self.listen_port}

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> RouterConfig:
        source = os.environ if env is None else env
        novnc_port = parse_port(
            source.get("HOLYCLAUDER_BROWSER_NOVNC_PORT"),
            DEFAULT_BROWSER_NOVNC_PORT,
        )
        browser_backend = (
            source.get("HOLYCLAUDER_BROWSER_BACKEND")
            or f"http://127.0.0.1:{novnc_port}"
        )
        return cls(
            password=load_password(source),
            shell_backend=source.get(
                "HOLYCLAUDER_SHELL_BACKEND", DEFAULT_SHELL_BACKEND
            ),
            claude_backend=source.get(
                "HOLYCLAUDER_CLAUDE_BACKEND", DEFAULT_CLAUDE_BACKEND
            ),
            pgadmin_backend=source.get(
                "HOLYCLAUDER_PGADMIN_BACKEND", DEFAULT_PGADMIN_BACKEND
            ),
            pgadmin_prefix=PGADMIN_PREFIX,
            listen_host=source.get(
                "HOLYCLAUDER_ROUTER_HOST", DEFAULT_LISTEN_HOST
            ),
            listen_port=int(
                source.get(
                    "HOLYCLAUDER_ROUTER_PORT", str(DEFAULT_LISTEN_PORT)
                )
            ),
            workspace_root=source.get(
                "HOLYCLAUDER_WORKSPACE_ROOT", DEFAULT_WORKSPACE_ROOT
            ),
            upload_ttl_days=parse_upload_ttl_days(
                source.get("HOLYCLAUDER_UPLOAD_TTL_DAYS")
            ),
            browser_enabled=parse_bool(
                source.get("HOLYCLAUDER_BROWSER_ENABLED"),
                DEFAULT_BROWSER_ENABLED,
            ),
            browser_backend=browser_backend,
            browser_listen_host=source.get(
                "HOLYCLAUDER_BROWSER_LISTEN_HOST",
                DEFAULT_BROWSER_LISTEN_HOST,
            ),
            browser_listen_port=parse_port(
                source.get("HOLYCLAUDER_BROWSER_CONTAINER_PORT"),
                DEFAULT_BROWSER_CONTAINER_PORT,
            ),
            browser_host_port=parse_port(
                source.get("HOLYCLAUDER_BROWSER_PORT"),
                DEFAULT_BROWSER_HOST_PORT,
            ),
            browser_picker_port=parse_port(
                source.get("HOLYCLAUDER_BROWSER_PICKER_PORT"),
                DEFAULT_BROWSER_PICKER_PORT,
            ),
            browser_novnc_port=novnc_port,
            browser_vnc_port=parse_port(
                source.get("HOLYCLAUDER_BROWSER_VNC_PORT"),
                DEFAULT_BROWSER_VNC_PORT,
            ),
            browser_cdp_port=parse_port(
                source.get("HOLYCLAUDER_BROWSER_CDP_PORT"),
                DEFAULT_BROWSER_CDP_PORT,
            ),
            browser_display=source.get(
                "HOLYCLAUDER_BROWSER_DISPLAY", DEFAULT_BROWSER_DISPLAY
            ),
            browser_resolution=source.get(
                "HOLYCLAUDER_BROWSER_RESOLUTION",
                DEFAULT_BROWSER_RESOLUTION,
            ),
            browser_profile_dir=source.get(
                "HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR",
                DEFAULT_BROWSER_PROFILE_DIR,
            ),
            browser_download_dir=source.get(
                "HOLYCLAUDER_BROWSER_DOWNLOAD_DIR",
                DEFAULT_BROWSER_DOWNLOAD_DIR,
            ),
        )
