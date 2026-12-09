"""Configuration primitives for the HolyClauder terminal router."""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_SHELL_BACKEND = "http://127.0.0.1:7682"
DEFAULT_CLAUDE_BACKEND = "http://127.0.0.1:7683"
DEFAULT_PGADMIN_BACKEND = "http://pgadmin:80"
PGADMIN_PREFIX = "/database"

DEFAULT_LISTEN_HOST = "0.0.0.0"
DEFAULT_LISTEN_PORT = 7681
DEFAULT_WORKSPACE_ROOT = "/workspace"
DEFAULT_UPLOAD_TTL_DAYS = 7

WWW_AUTHENTICATE = 'Basic realm="holyclauder"'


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

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> RouterConfig:
        source = os.environ if env is None else env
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
        )
