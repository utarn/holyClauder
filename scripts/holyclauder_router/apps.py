"""Running Apps detector for the HolyClauder terminal router (GET /api/apps).

Discovers active web applications from two sources:
  1. In-container listening TCP servers owned by the runtime ``dev`` user via
     Linux ``/proc/net/tcp``, ``/proc/net/tcp6``, and ``/proc/<pid>/fd``
     (IPv4 and IPv6-only aware).
  2. Sibling Docker Compose containers via ``GET /containers/json`` over the
     Docker Unix socket (``aiohttp.UnixConnector(..., force_close=True)``),
     degrading cleanly to an empty sibling list when unmounted or inaccessible.

The module also exposes structured ``DetectedApp`` metadata and
``AppsService.find_app_by_port`` so the ``/preview/<port>/`` proxy can reuse
discovered targets without duplicating detection logic.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
import ipaddress
import os
from pathlib import Path
import re
import stat
import struct
import time
from typing import Any
from urllib.parse import quote

try:
    import aiohttp
except ImportError:  # pragma: no cover - aiohttp is pinned in runtime image
    aiohttp = None  # type: ignore[assignment]

from .config import DEFAULT_LISTEN_PORT, DEFAULT_WORKSPACE_ROOT
from .self_id import resolve_self_container
from .status import DEFAULT_DOCKER_SOCKET

APPS_CACHE_TTL_SECONDS = 2.0

# Linux TCP_LISTEN state in /proc/net/tcp and /proc/net/tcp6.
TCP_LISTEN_STATE = 0x0A

# Reserved HolyClauder core ports inside the container.
RESERVED_CORE_PORTS = frozenset({22, 7681, 7682, 7683})

# Common database, message-broker, and debugger ports excluded from web app detection.
EXCLUDED_INFRA_PORTS = frozenset({5432, 3306, 6379, 27017, 5672, 9229})

# Additional broker / DB ports excluded for sibling container published mappings.
EXCLUDED_SIBLING_EXTRA_PORTS = frozenset({1433, 1883, 2181, 4222, 9092, 11211})

EXCLUDED_CONTAINER_PORTS = RESERVED_CORE_PORTS | EXCLUDED_INFRA_PORTS
EXCLUDED_SIBLING_PORTS = EXCLUDED_CONTAINER_PORTS | EXCLUDED_SIBLING_EXTRA_PORTS

# Core stack service/container identifiers always excluded from sibling app cards.
CORE_STACK_SERVICES = frozenset({"holyclauder", "postgres", "pgadmin"})

# Docker bridge networks HolyClauder itself joins. A sibling app attached to one
# of these can be reached by Compose service name (or its bridge IP), which is
# what the in-container remote browser must use as its native origin.
HOLYCLAUDER_NETWORK_TOKENS = frozenset({"holyclauder", "holyclauder-preview"})

# Host gateway name Docker resolves via ``extra_hosts`` on Linux. Used for
# published sibling apps that do not share a HolyClauder network.
HOST_GATEWAY_HOST = "host.docker.internal"

# Values for DetectedApp.browser_source: where the remote browser reaches the
# app from inside the HolyClauder container.
BROWSER_SOURCE_CONTAINER = "container"
BROWSER_SOURCE_HOST = "host"
BROWSER_SOURCE_SIBLING = "sibling"

# Common database and message-broker Compose service names excluded from sibling cards.
EXCLUDED_DB_BROKER_SERVICES = frozenset(
    {
        "postgres",
        "postgresql",
        "mysql",
        "mariadb",
        "redis",
        "valkey",
        "memcached",
        "mongo",
        "mongodb",
        "rabbitmq",
        "kafka",
        "zookeeper",
        "nats",
        "mosquitto",
        "cockroach",
        "cockroachdb",
        "cassandra",
        "scylladb",
        "mssql",
        "sqlserver",
        "influxdb",
        "timescaledb",
        "pgbouncer",
        "etcd",
    }
)

# Common database, broker, and core-stack image repository basenames.
EXCLUDED_DB_BROKER_IMAGES = frozenset(
    {
        "holyclauder",
        "pgadmin4",
        "postgres",
        "postgresql",
        "postgis",
        "pgvector",
        "timescaledb",
        "mysql",
        "mariadb",
        "redis",
        "valkey",
        "memcached",
        "mongo",
        "mongodb",
        "rabbitmq",
        "kafka",
        "cp-kafka",
        "zookeeper",
        "nats",
        "mosquitto",
        "eclipse-mosquitto",
        "pgbouncer",
        "cassandra",
        "cockroach",
        "etcd",
        "clickhouse-server",
    }
)

_SOCKET_INODE_RE = re.compile(r"^socket:\[(\d+)\]$")

# Well-known web server / framework names extracted safely from argv without leaking flags.
_KNOWN_JS_TOOLS = (
    "vite",
    "next",
    "astro",
    "nuxt",
    "remix",
    "svelte-kit",
    "storybook",
    "webpack",
    "webpack-dev-server",
    "parcel",
    "esbuild",
    "http-server",
    "serve",
    "live-server",
    "nodemon",
    "tsx",
    "ts-node",
    "nestjs",
    "strapi",
    "gatsby",
    "eleventy",
    "docusaurus",
    "express",
    "fastify",
    "hono",
)

_JS_RUNTIMES = frozenset({"node", "nodejs", "bun", "deno", "npx", "npm", "pnpm", "yarn"})
_PYTHON_BIN_RE = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")

# Compose labels recording where a project lives on the Docker host. Running
# Apps uses them to decide whether a sibling Compose project is reachable via
# the ``/workspace`` bind mount.
COMPOSE_WORKING_DIR_LABEL = "com.docker.compose.project.working_dir"
# Docker Compose stamps the project-wide label (pkg/api/labels.go
# ``ConfigFilesLabel``) when it loads a project. Older Compose versions used
# the un-namespaced ``com.docker.compose.config_files``; accept it too.
COMPOSE_CONFIG_FILES_LABEL = "com.docker.compose.project.config_files"
COMPOSE_CONFIG_FILES_LABELS = (
    COMPOSE_CONFIG_FILES_LABEL,
    "com.docker.compose.config_files",
)


def _collapse_path_parts(
    parts: Iterable[str], *, preserve_leading_parent: bool = False
) -> list[str]:
    """Collapse ``.``, ``..``, and duplicate separators in path segments.

    An absolute path can never escape its root, so leading ``..`` segments
    are dropped. A relative path has no root to clamp to; with
    *preserve_leading_parent* those leading ``..`` segments are kept so
    normalization stays lossless.
    """
    collapsed: list[str] = []
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            if collapsed and collapsed[-1] != "..":
                collapsed.pop()
            elif preserve_leading_parent:
                collapsed.append("..")
            continue
        collapsed.append(part)
    return collapsed


def normalize_posix_path(path: str | None) -> str | None:
    """Normalize a POSIX path: collapse ``.``/``..``/duplicate ``/``.

    A leading ``/`` is preserved (absolute stays absolute). Returns ``None``
    for non-string or empty input.
    """
    if not isinstance(path, str):
        return None
    text = path.strip()
    if not text:
        return None
    absolute = text.startswith("/")
    joined = "/".join(
        _collapse_path_parts(
            text.split("/"), preserve_leading_parent=not absolute
        )
    )
    if absolute:
        return "/" + joined
    return joined or None


def _is_windows_drive_path(path: str | None) -> bool:
    """Return True for an absolute Windows drive path such as ``C:\\proj``."""
    if not isinstance(path, str):
        return False
    text = path.strip()
    return (
        len(text) >= 3
        and text[0].isalpha()
        and text[1] == ":"
        and text[2] in "\\/"
    )


def normalize_windows_path(path: str | None) -> str | None:
    """Normalize an absolute Windows drive path to forward slashes.

    ``\\`` becomes ``/``, ``.``/``..``/duplicate separators collapse, and the
    drive letter is uppercased. Case is otherwise preserved for display; the
    mapper compares Windows paths case-insensitively. Returns ``None`` when
    *path* is not an absolute drive path.
    """
    if not _is_windows_drive_path(path):
        return None
    text = path.strip()  # type: ignore[union-attr]
    drive = text[0].upper()
    parts = _collapse_path_parts(text[2:].replace("\\", "/").split("/"))
    return drive + ":/" + "/".join(parts)


@dataclass(frozen=True)
class _NormalizedPath:
    """Normalized path plus the key used for platform-appropriate comparison."""

    display: str
    key: str


def _normalize_any_path(path: str | None) -> _NormalizedPath | None:
    if _is_windows_drive_path(path):
        normalized = normalize_windows_path(path)
        if normalized is None:
            return None
        return _NormalizedPath(normalized, normalized.lower())
    normalized = normalize_posix_path(path)
    if normalized is None:
        return None
    return _NormalizedPath(normalized, normalized)


def _path_is_under(child: _NormalizedPath, parent: _NormalizedPath) -> bool:
    """Return True when *child* equals *parent* or sits below it (boundary-safe)."""
    if child.key == parent.key:
        return True
    return child.key.startswith(parent.key.rstrip("/") + "/")


def _normalized_workspace_root(workspace_root: str) -> str:
    root = normalize_posix_path(workspace_root) or DEFAULT_WORKSPACE_ROOT
    if not root.startswith("/"):
        root = "/" + root
    return root


def is_workspace_container_path(
    path: str | None, workspace_root: str = DEFAULT_WORKSPACE_ROOT
) -> bool:
    """Return True when *path* is the container workspace root or below it."""
    if _is_windows_drive_path(path):
        return False
    ref = _normalize_any_path(path)
    if ref is None:
        return False
    root = _normalized_workspace_root(workspace_root)
    return _path_is_under(ref, _NormalizedPath(root, root))


def map_compose_dir_to_workspace(
    recorded: str | None,
    *,
    workspace_host_source: str | None = None,
    workspace_root: str = DEFAULT_WORKSPACE_ROOT,
) -> str | None:
    """Map a recorded Compose project directory to its container workspace path.

    Resolution order, per the workspace-scoped Running Apps contract:

    1. A directory already recorded as the container workspace root or a path
       under it (Compose run inside the container) is kept normalized.
    2. A host directory under *workspace_host_source* (the host source of the
       ``/workspace`` bind mount) has that source stripped and is re-prefixed
       with *workspace_root*.
    3. Anything else is ``None`` and must be hidden. Paths are never guessed;
       POSIX paths compare case-sensitively, Windows drive paths
       case-insensitively with ``\\`` unified to ``/``.
    """
    if not isinstance(recorded, str) or not recorded.strip():
        return None

    root = _normalized_workspace_root(workspace_root)
    recorded_ref = _normalize_any_path(recorded)
    if recorded_ref is None:
        return None

    # Compose-in-container paths are already expressed against /workspace.
    if not _is_windows_drive_path(recorded):
        root_ref = _NormalizedPath(root, root)
        if _path_is_under(recorded_ref, root_ref):
            return recorded_ref.display

    if not workspace_host_source:
        return None

    source_ref = _normalize_any_path(workspace_host_source)
    if source_ref is None or not _path_is_under(recorded_ref, source_ref):
        return None

    suffix = recorded_ref.display[len(source_ref.display) :].lstrip("/")
    mapped = root if not suffix else f"{root.rstrip('/')}/{suffix}"
    return normalize_posix_path(mapped)


def compose_project_dir_from_labels(
    labels: Mapping[str, Any] | None,
) -> str | None:
    """Read the Compose project directory from container labels.

    Prefers ``com.docker.compose.project.working_dir``; when that is absent,
    falls back to the directory of the first
    ``com.docker.compose.project.config_files`` entry (also accepting the
    legacy ``com.docker.compose.config_files``). Returns ``None`` when neither
    yields a directory.
    """
    if not isinstance(labels, Mapping):
        return None

    working_dir = labels.get(COMPOSE_WORKING_DIR_LABEL)
    if isinstance(working_dir, str) and working_dir.strip():
        return working_dir.strip()

    config_files: Any = None
    for label in COMPOSE_CONFIG_FILES_LABELS:
        value = labels.get(label)
        if isinstance(value, str) and value.strip():
            config_files = value
            break
    if config_files is None:
        return None
    first = config_files.split(",", 1)[0].strip()
    if not first:
        return None
    normalized = first.replace("\\", "/") if "\\" in first else first
    if "/" not in normalized:
        return None
    head = normalized.rsplit("/", 1)[0]
    if not head:
        return "/"
    if re.fullmatch(r"[A-Za-z]:", head):
        return head + "/"
    return head


def _extract_workspace_mount_source(
    payload: Any, *, workspace_root: str = DEFAULT_WORKSPACE_ROOT
) -> str | None:
    """Return the host ``Source`` of the mount whose ``Destination`` is the workspace."""
    if not isinstance(payload, Mapping):
        return None
    mounts = payload.get("Mounts")
    if not isinstance(mounts, list):
        return None
    target = _normalized_workspace_root(workspace_root)
    for mount in mounts:
        if not isinstance(mount, Mapping):
            continue
        destination = mount.get("Destination")
        if normalize_posix_path(destination) != target:
            continue
        source = mount.get("Source")
        if isinstance(source, str) and source.strip():
            return source.strip()
    return None



@dataclass(frozen=True)
class DetectedApp:
    """Normalized metadata for one detected running web app.

    Stores both the safe public fields returned by ``GET /api/apps`` and
    internal routing hints (such as ``target_host`` and ``networks``) reused by
    the ``/preview/<port>/`` proxy.
    """

    port: int
    source: str  # "container" | "docker"
    label: str
    family: str  # "ipv4" | "ipv6" | "dual"
    target_host: str
    preview_url: str
    studio_url: str
    direct_url: str
    # Native origin the in-container Chromium must open. This intentionally
    # differs from ``direct_url`` for sibling/host apps: the browser runs inside
    # the HolyClauder container, so it uses localhost, service DNS, or the host
    # gateway rather than the host-side 127.0.0.1 mapping.
    browser_url: str = ""
    browser_source: str = ""  # container | host | sibling
    project: str | None = None
    process: str | None = None
    pid: int | None = None
    bind: str | None = None
    ipv6_only: bool = False
    service: str | None = None
    container_id: str | None = None
    container_name: str | None = None
    private_port: int | None = None
    public_port: int | None = None
    host_ip: str | None = None
    networks: Mapping[str, str] = field(default_factory=dict)
    # Container path of the app's project for the agent (``/workspace/<project>``
    # or ``/workspace``). Internal routing hint; never serialized publicly.
    agent_cwd: str | None = None

    def _effective_browser_url(self) -> str:
        if self.browser_url:
            return self.browser_url
        if self.source == "container":
            return f"http://localhost:{self.port}/"
        base = self.direct_url.rstrip("/")
        return f"{base}/"

    def _effective_browser_source(self) -> str:
        if self.browser_source:
            return self.browser_source
        return (
            BROWSER_SOURCE_CONTAINER
            if self.source == "container"
            else BROWSER_SOURCE_HOST
        )

    def to_public_dict(self) -> dict[str, Any]:
        """Serialize non-secret public fields for ``GET /api/apps``."""
        data: dict[str, Any] = {
            "port": self.port,
            "source": self.source,
            "label": self.label,
            "family": self.family,
            "preview_url": self.preview_url,
            "studio_url": self.studio_url,
            "direct_url": self.direct_url,
            "browser_url": self._effective_browser_url(),
            "browser_source": self._effective_browser_source(),
        }
        if self.project is not None:
            data["project"] = self.project
        if self.source == "container":
            if self.process is not None:
                data["process"] = self.process
            if self.bind is not None:
                data["bind"] = self.bind
            if self.ipv6_only:
                data["ipv6_only"] = True
        elif self.source == "docker":
            if self.service is not None:
                data["service"] = self.service
            if self.container_name is not None:
                data["container_name"] = self.container_name
            if self.private_port is not None:
                data["private_port"] = self.private_port
            if self.public_port is not None:
                data["public_port"] = self.public_port
            if self.host_ip is not None:
                data["host_ip"] = self.host_ip
        return data


@dataclass(frozen=True)
class AppsSnapshot:
    """Cached point-in-time snapshot of detected running apps."""

    checked_at: str
    docker_status: str
    docker_available: bool
    apps: tuple[DetectedApp, ...]

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "checked_at": self.checked_at,
            "docker": {
                "available": self.docker_available,
                "status": self.docker_status,
            },
            "apps": [app.to_public_dict() for app in self.apps],
        }


def _parse_proc_ipv4(hex_ip: str) -> ipaddress.IPv4Address | None:
    if len(hex_ip) != 8:
        return None
    try:
        word = int(hex_ip, 16)
    except ValueError:
        return None
    return ipaddress.IPv4Address(struct.pack("=I", word))


def _parse_proc_ipv6(hex_ip: str) -> ipaddress.IPv6Address | None:
    if len(hex_ip) != 32:
        return None
    try:
        words = tuple(int(hex_ip[idx : idx + 8], 16) for idx in range(0, 32, 8))
    except ValueError:
        return None
    return ipaddress.IPv6Address(struct.pack("=4I", *words))


def parse_proc_net_tcp(
    text: str,
    *,
    ipv6: bool = False,
    owner_uid: int | None = None,
    excluded_ports: frozenset[int] = EXCLUDED_CONTAINER_PORTS,
) -> list[dict[str, Any]]:
    """Parse ``/proc/net/tcp`` or ``/proc/net/tcp6`` for listening TCP sockets."""
    listeners: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("sl"):
            continue
        cols = line.split()
        if len(cols) < 10:
            continue
        local_addr = cols[1]
        state_hex = cols[3]
        uid_str = cols[7]
        inode_str = cols[9]

        try:
            state = int(state_hex, 16)
        except ValueError:
            continue
        if state != TCP_LISTEN_STATE:
            continue

        try:
            uid = int(uid_str)
        except ValueError:
            continue
        if owner_uid is not None and uid != owner_uid:
            continue

        if not inode_str.isdigit() or inode_str == "0":
            continue

        ip_hex, sep, port_hex = local_addr.partition(":")
        if not sep:
            continue
        try:
            port = int(port_hex, 16)
        except ValueError:
            continue
        if not (1 <= port <= 65535) or port in excluded_ports:
            continue

        if ipv6:
            addr6 = _parse_proc_ipv6(ip_hex)
            if addr6 is None or addr6.is_multicast:
                continue
            mapped = addr6.ipv4_mapped
            if mapped is not None:
                if mapped.is_multicast:
                    continue
                listeners.append(
                    {
                        "port": port,
                        "ip": str(mapped),
                        "family": "ipv4",
                        "uid": uid,
                        "inode": inode_str,
                    }
                )
            else:
                listeners.append(
                    {
                        "port": port,
                        "ip": str(addr6),
                        "family": "ipv6",
                        "uid": uid,
                        "inode": inode_str,
                    }
                )
        else:
            addr4 = _parse_proc_ipv4(ip_hex)
            if addr4 is None or addr4.is_multicast:
                continue
            listeners.append(
                {
                    "port": port,
                    "ip": str(addr4),
                    "family": "ipv4",
                    "uid": uid,
                    "inode": inode_str,
                }
            )
    return listeners


def _extract_workspace_project(
    path_str: str | None, workspace_root: str
) -> str | None:
    """Return ``<project>`` when *path_str* is inside ``<workspace_root>/<project>``."""
    if not path_str:
        return None
    root_norm = os.path.normpath(workspace_root)
    path_norm = os.path.normpath(path_str)
    if path_norm == root_norm:
        return None
    prefix = root_norm.rstrip("/") + "/"
    if not path_norm.startswith(prefix):
        return None
    remainder = path_norm[len(prefix) :]
    project = remainder.split("/", 1)[0].strip()
    if not project or project.startswith(".") or project in (".", ".."):
        return None
    return project


def _clean_label_token(raw: str, max_len: int = 32) -> str | None:
    cleaned = raw.strip().strip("\x00")
    if not cleaned:
        return None
    # Strip any control characters and bound length.
    cleaned = "".join(ch for ch in cleaned if 32 <= ord(ch) < 127)
    cleaned = cleaned.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len]
    return cleaned


def _extract_process_label(argv: list[str], comm: str | None) -> str | None:
    """Extract a clean, secret-free tool/runtime label from process argv/comm."""
    if argv:
        exe = os.path.basename(argv[0].strip())
        exe_lower = exe.lower()

        # Python runtimes: detect `-m <module>` or `manage.py`.
        if _PYTHON_BIN_RE.match(exe_lower):
            for idx in range(1, len(argv)):
                arg = argv[idx]
                if arg == "-m" and idx + 1 < len(argv):
                    mod = argv[idx + 1].strip()
                    if mod:
                        if mod == "http.server":
                            return "http.server"
                        return _clean_label_token(mod.split(".", 1)[0])
                if not arg.startswith("-"):
                    base = os.path.basename(arg)
                    if base == "manage.py":
                        return "django"
                    if base.endswith(".py") and len(base) > 3:
                        stem = base[:-3]
                        if stem in ("uvicorn", "gunicorn", "flask", "fastapi", "streamlit", "gradio"):
                            return stem
                    break
            return "python"

        # JS/TS runtimes: detect known dev-server tool in script path without exposing flags.
        if exe_lower in _JS_RUNTIMES:
            for arg in argv[1:]:
                if not arg or arg.startswith("-"):
                    continue
                lower_arg = arg.lower()
                base = os.path.basename(lower_arg)
                for tool in _KNOWN_JS_TOOLS:
                    if (
                        base == tool
                        or base == f"{tool}.js"
                        or base == f"{tool}.mjs"
                        or base == f"{tool}.cjs"
                        or f"/{tool}/" in lower_arg
                        or f"/.bin/{tool}" in lower_arg
                    ):
                        return tool
                break
            return "node" if exe_lower == "nodejs" else _clean_label_token(exe_lower)

        # Known standalone binaries (go, ruby, php, caddy, nginx, uvicorn, etc.)
        if exe_lower:
            return _clean_label_token(exe)

    if comm:
        return _clean_label_token(comm)
    return None


def _inspect_pid_metadata(
    pid_dir: Path, workspace_root: str
) -> dict[str, Any]:
    """Read cmdline, comm, and cwd for a single PID safely."""
    argv: list[str] = []
    try:
        raw_cmd = (pid_dir / "cmdline").read_bytes()
        if raw_cmd:
            argv = [
                part.decode("utf-8", errors="replace")
                for part in raw_cmd.split(b"\x00")
                if part
            ]
    except OSError:
        pass

    comm: str | None = None
    try:
        comm = (pid_dir / "comm").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        pass

    cwd: str | None = None
    try:
        cwd = os.readlink(pid_dir / "cwd")
    except OSError:
        pass

    project = _extract_workspace_project(cwd, workspace_root)
    if project is None:
        # Fallback: check if a positional script path in argv lives under /workspace/<project>.
        for arg in argv[1:]:
            if not arg or arg.startswith("-"):
                continue
            candidate = _extract_workspace_project(arg, workspace_root)
            if candidate is not None:
                project = candidate
                break

    process = _extract_process_label(argv, comm)
    return {
        "pid": int(pid_dir.name),
        "project": project,
        "process": process,
    }


def _map_inodes_to_processes(
    proc_root: Path, target_inodes: set[str], workspace_root: str
) -> dict[str, dict[str, Any]]:
    """Scan ``/proc/<pid>/fd`` to map listening socket inodes to process metadata."""
    if not target_inodes:
        return {}
    remaining = set(target_inodes)
    inode_map: dict[str, dict[str, Any]] = {}

    try:
        pid_entries = sorted(
            (entry for entry in os.scandir(proc_root) if entry.name.isdigit()),
            key=lambda e: int(e.name),
        )
    except OSError:
        return inode_map

    for pid_entry in pid_entries:
        if not remaining:
            break
        fd_dir = Path(pid_entry.path) / "fd"
        matched: list[str] = []
        try:
            with os.scandir(fd_dir) as fd_iter:
                for fd_entry in fd_iter:
                    try:
                        link_target = os.readlink(fd_entry.path)
                    except OSError:
                        continue
                    match = _SOCKET_INODE_RE.match(link_target)
                    if match and match.group(1) in remaining:
                        matched.append(match.group(1))
        except OSError:
            continue

        if matched:
            meta = _inspect_pid_metadata(Path(pid_entry.path), workspace_root)
            for inode in matched:
                inode_map[inode] = meta
                remaining.discard(inode)

    return inode_map


def _format_app_label(
    primary: str | None, secondary: str | None, fallback: str
) -> str:
    if primary and secondary:
        if primary.lower() == secondary.lower():
            return primary
        return f"{primary} ({secondary})"
    if primary:
        return primary
    if secondary:
        return secondary
    return fallback


def detect_in_container_apps(
    *,
    proc_root: str | Path = "/proc",
    workspace_root: str = DEFAULT_WORKSPACE_ROOT,
    owner_uid: int | None = None,
    router_port: int = DEFAULT_LISTEN_PORT,
    excluded_ports: frozenset[int] | None = None,
) -> list[DetectedApp]:
    """Discover listening ``dev``-owned TCP servers inside the container."""
    effective_uid = os.geteuid() if owner_uid is None else owner_uid
    effective_excluded = (
        EXCLUDED_CONTAINER_PORTS | {router_port}
        if excluded_ports is None
        else excluded_ports | {router_port}
    )
    proc_path = Path(proc_root)

    raw_listeners: list[dict[str, Any]] = []
    for rel_path, is_v6 in (("net/tcp", False), ("net/tcp6", True)):
        tcp_file = proc_path / rel_path
        try:
            content = tcp_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        raw_listeners.extend(
            parse_proc_net_tcp(
                content,
                ipv6=is_v6,
                owner_uid=effective_uid,
                excluded_ports=effective_excluded,
            )
        )

    if not raw_listeners:
        return []

    by_port: dict[int, dict[str, Any]] = {}
    all_inodes: set[str] = set()
    for row in raw_listeners:
        port = row["port"]
        all_inodes.add(row["inode"])
        bucket = by_port.setdefault(
            port,
            {
                "ipv4_ips": [],
                "ipv6_ips": [],
                "inodes": [],
            },
        )
        if row["family"] == "ipv4":
            if row["ip"] not in bucket["ipv4_ips"]:
                bucket["ipv4_ips"].append(row["ip"])
        else:
            if row["ip"] not in bucket["ipv6_ips"]:
                bucket["ipv6_ips"].append(row["ip"])
        if row["inode"] not in bucket["inodes"]:
            bucket["inodes"].append(row["inode"])

    inode_meta = _map_inodes_to_processes(proc_path, all_inodes, workspace_root)

    detected: list[DetectedApp] = []
    for port in sorted(by_port.keys()):
        bucket = by_port[port]
        ipv4_ips: list[str] = bucket["ipv4_ips"]
        ipv6_ips: list[str] = bucket["ipv6_ips"]

        meta: dict[str, Any] | None = None
        for inode in bucket["inodes"]:
            if inode in inode_meta:
                meta = inode_meta[inode]
                break

        has_v4 = bool(ipv4_ips)
        has_v6 = bool(ipv6_ips)

        if has_v4 and has_v6:
            family = "dual"
            bind = "0.0.0.0" if "0.0.0.0" in ipv4_ips else ipv4_ips[0]
            target_host = "127.0.0.1" if bind == "0.0.0.0" else bind
            ipv6_only = False
        elif has_v4:
            family = "ipv4"
            bind = "0.0.0.0" if "0.0.0.0" in ipv4_ips else ipv4_ips[0]
            target_host = "127.0.0.1" if bind == "0.0.0.0" else bind
            ipv6_only = False
        else:
            family = "ipv6"
            bind = "::" if "::" in ipv6_ips else ipv6_ips[0]
            target_host = "::1" if bind in ("::", "::1") else bind
            ipv6_only = True

        project = meta["project"] if meta else None
        process = meta["process"] if meta else None
        pid = meta["pid"] if meta else None
        label = _format_app_label(project, process, f"Port {port}")
        agent_cwd = (
            normalize_posix_path(
                f"{_normalized_workspace_root(workspace_root).rstrip('/')}/{project}"
            )
            if project
            else _normalized_workspace_root(workspace_root)
        )

        detected.append(
            DetectedApp(
                port=port,
                source="container",
                label=label,
                family=family,
                target_host=target_host,
                preview_url=f"/preview/{port}/",
                studio_url=f"/studio?port={port}",
                direct_url=f"http://127.0.0.1:{port}",
                # Chromium runs in the same container, so the app's native
                # origin is its loopback listener.
                browser_url=f"http://localhost:{port}/",
                browser_source=BROWSER_SOURCE_CONTAINER,
                project=project,
                process=process,
                pid=pid,
                bind=bind,
                ipv6_only=ipv6_only,
                agent_cwd=agent_cwd,
            )
        )
    return detected


def _image_repo_basename(image: str) -> str:
    """Extract lowercase repository basename from a Docker image reference."""
    cleaned = image.strip()
    if not cleaned:
        return ""
    # Strip digest (`@sha256:...`).
    cleaned = cleaned.split("@", 1)[0]
    # Take last path segment, then strip `:tag`.
    segment = cleaned.rsplit("/", 1)[-1]
    name = segment.split(":", 1)[0]
    return name.strip().lower()


def _is_excluded_sibling_container(
    container: Mapping[str, Any],
    *,
    self_container_id: str | None = None,
    self_hostname: str | None = None,
    self_container_name: str | None = None,
) -> bool:
    """Return True if *container* is part of HolyClauder's core stack or a DB/broker."""
    state = str(container.get("State") or "").strip().lower()
    if state and state != "running":
        return True

    cid = str(container.get("Id") or "").strip().lower()
    if self_container_id:
        self_id = self_container_id.strip().lower()
        if self_id and cid == self_id:
            return True
    if self_hostname:
        host_lower = self_hostname.strip().lower()
        if host_lower and len(host_lower) >= 12 and cid.startswith(host_lower):
            return True

    raw_names = container.get("Names")
    names: list[str] = []
    if isinstance(raw_names, list):
        for raw in raw_names:
            if isinstance(raw, str) and raw.strip():
                names.append(raw.strip().lstrip("/").lower())

    if self_container_name:
        target_self = self_container_name.strip().lstrip("/").lower()
        if target_self and target_self in names:
            return True

    for name in names:
        if name in CORE_STACK_SERVICES or name in EXCLUDED_DB_BROKER_SERVICES:
            return True
        if name.startswith("holyclauder-"):
            for core_name in CORE_STACK_SERVICES:
                if name == f"holyclauder-{core_name}" or name.startswith(
                    f"holyclauder-{core_name}-"
                ):
                    return True

    labels = container.get("Labels")
    if isinstance(labels, Mapping):
        compose_service = str(
            labels.get("com.docker.compose.service") or ""
        ).strip().lower()
        if compose_service in CORE_STACK_SERVICES:
            return True
        if compose_service in EXCLUDED_DB_BROKER_SERVICES:
            return True

    image = str(container.get("Image") or "")
    repo_base = _image_repo_basename(image)
    if repo_base in EXCLUDED_DB_BROKER_IMAGES:
        return True

    return False


def _is_ipv6_host_ip(ip_str: str) -> bool:
    return ":" in ip_str


def _matches_holyclauder_network(
    name: str, shared_networks: frozenset[str] | None = None
) -> bool:
    """Return True when *name* is a Docker network HolyClauder is attached to."""
    normalized = name.strip().lower()
    if not normalized:
        return False
    if shared_networks is not None:
        return normalized in {item.strip().lower() for item in shared_networks}
    if normalized in HOLYCLAUDER_NETWORK_TOKENS:
        return True
    # Compose prefixes user-defined networks with the project name, e.g.
    # ``holyclauder_holyclauder`` or ``custom_holyclauder-preview``.
    return any(
        segment in HOLYCLAUDER_NETWORK_TOKENS for segment in normalized.split("_")
    )


def _docker_browser_target(
    *,
    service: str | None,
    private_port: int,
    public_port: int | None,
    networks: Mapping[str, str],
    shared_networks: frozenset[str] | None = None,
    host_gateway: str = HOST_GATEWAY_HOST,
) -> tuple[str, str]:
    """Choose the native origin Chromium inside HolyClauder should use.

    Returns ``(browser_url, browser_source)``. Priority:
      1. A sibling container sharing a HolyClauder bridge network -> Compose
         service DNS name (or the sibling's bridge IP).
      2. A published sibling that is not on a shared network -> the Docker host
         gateway at its published port.

    Discovery only reports siblings that publish a port, so the final
    bridge-IP fallback below is defensive and normally unreachable.
    """
    shared_ip: str | None = None
    for net_name, ip_addr in networks.items():
        if _matches_holyclauder_network(net_name, shared_networks):
            shared_ip = ip_addr
            break

    if shared_ip is not None:
        host = (service or "").strip() or shared_ip
        if host:
            return (
                f"http://{host}:{private_port}/",
                BROWSER_SOURCE_SIBLING,
            )

    if public_port is not None:
        return (
            f"http://{host_gateway}:{public_port}/",
            BROWSER_SOURCE_HOST,
        )

    for ip_addr in networks.values():
        if ip_addr:
            return (
                f"http://{ip_addr}:{private_port}/",
                BROWSER_SOURCE_SIBLING,
            )

    # Last resort: loop through the container's own private port.
    return f"http://localhost:{private_port}/", BROWSER_SOURCE_SIBLING


def parse_docker_containers_json(
    containers: Any,
    *,
    self_container_id: str | None = None,
    self_hostname: str | None = None,
    self_container_name: str | None = None,
    excluded_ports: frozenset[int] = EXCLUDED_SIBLING_PORTS,
    shared_networks: frozenset[str] | None = None,
    host_gateway: str = HOST_GATEWAY_HOST,
    workspace_host_source: str | None = None,
    workspace_root: str = DEFAULT_WORKSPACE_ROOT,
) -> list[DetectedApp]:
    """Convert Docker Engine ``GET /containers/json`` payloads to ``DetectedApp`` entries.

    Only Compose containers whose recorded project directory maps inside the
    container workspace are included. Containers with no Compose labels
    (plain ``docker run``) and projects outside the ``/workspace`` bind mount
    are hidden. Included apps carry the mapped container path in ``agent_cwd``.
    """
    if not isinstance(containers, list):
        return []

    detected: list[DetectedApp] = []
    for container in containers:
        if not isinstance(container, Mapping):
            continue
        if _is_excluded_sibling_container(
            container,
            self_container_id=self_container_id,
            self_hostname=self_hostname,
            self_container_name=self_container_name,
        ):
            continue

        raw_ports = container.get("Ports")
        if not isinstance(raw_ports, list) or not raw_ports:
            continue

        cid = str(container.get("Id") or "").strip()
        raw_names = container.get("Names")
        container_name: str | None = None
        if isinstance(raw_names, list):
            for item in raw_names:
                if isinstance(item, str) and item.strip():
                    container_name = item.strip().lstrip("/")
                    break

        labels = container.get("Labels")
        compose_project: str | None = None
        compose_service: str | None = None
        if isinstance(labels, Mapping):
            raw_proj = labels.get("com.docker.compose.project")
            raw_svc = labels.get("com.docker.compose.service")
            if isinstance(raw_proj, str) and raw_proj.strip():
                compose_project = raw_proj.strip()
            if isinstance(raw_svc, str) and raw_svc.strip():
                compose_service = raw_svc.strip()

        # Workspace-scoped filter: a sibling must be a Compose container and its
        # project directory must map inside the /workspace bind mount.
        if compose_project is None:
            continue
        agent_cwd = map_compose_dir_to_workspace(
            compose_project_dir_from_labels(labels),
            workspace_host_source=workspace_host_source,
            workspace_root=workspace_root,
        )
        if agent_cwd is None:
            continue

        networks: dict[str, str] = {}
        net_settings = container.get("NetworkSettings")
        if isinstance(net_settings, Mapping):
            raw_nets = net_settings.get("Networks")
            if isinstance(raw_nets, Mapping):
                for net_name, net_data in raw_nets.items():
                    if not isinstance(net_name, str) or not isinstance(net_data, Mapping):
                        continue
                    ip_addr = str(net_data.get("IPAddress") or "").strip()
                    if ip_addr:
                        networks[net_name] = ip_addr

        # Deduplicate IPv4/IPv6 published bindings sharing (PublicPort, PrivatePort).
        grouped_ports: dict[tuple[int, int], dict[str, Any]] = {}
        for port_entry in raw_ports:
            if not isinstance(port_entry, Mapping):
                continue
            proto = str(port_entry.get("Type") or "tcp").strip().lower()
            if proto != "tcp":
                continue
            pub_raw = port_entry.get("PublicPort")
            priv_raw = port_entry.get("PrivatePort")
            if not isinstance(pub_raw, int) or isinstance(pub_raw, bool):
                continue
            if not isinstance(priv_raw, int) or isinstance(priv_raw, bool):
                continue
            if not (1 <= pub_raw <= 65535) or not (1 <= priv_raw <= 65535):
                continue
            if pub_raw in excluded_ports or priv_raw in excluded_ports:
                continue

            host_ip = str(port_entry.get("IP") or "0.0.0.0").strip()
            key = (pub_raw, priv_raw)
            group = grouped_ports.setdefault(
                key, {"ipv4_ips": [], "ipv6_ips": []}
            )
            if _is_ipv6_host_ip(host_ip):
                if host_ip not in group["ipv6_ips"]:
                    group["ipv6_ips"].append(host_ip)
            else:
                if host_ip not in group["ipv4_ips"]:
                    group["ipv4_ips"].append(host_ip)

        fallback_name = container_name or (cid[:12] if cid else "docker-app")
        label = _format_app_label(compose_project, compose_service, fallback_name)

        for (public_port, private_port) in sorted(grouped_ports.keys()):
            group = grouped_ports[(public_port, private_port)]
            v4_ips: list[str] = group["ipv4_ips"]
            v6_ips: list[str] = group["ipv6_ips"]
            if v4_ips and v6_ips:
                family = "dual"
                host_ip = "127.0.0.1" if "127.0.0.1" in v4_ips else v4_ips[0]
                direct_url = f"http://127.0.0.1:{public_port}"
                ipv6_only = False
            elif v4_ips:
                family = "ipv4"
                host_ip = "127.0.0.1" if "127.0.0.1" in v4_ips else v4_ips[0]
                direct_url = f"http://127.0.0.1:{public_port}"
                ipv6_only = False
            else:
                family = "ipv6"
                host_ip = "::1" if "::1" in v6_ips else v6_ips[0]
                direct_url = (
                    f"http://[::1]:{public_port}"
                    if host_ip == "::1"
                    else f"http://127.0.0.1:{public_port}"
                )
                ipv6_only = True

            browser_url, browser_source = _docker_browser_target(
                service=compose_service,
                private_port=private_port,
                public_port=public_port,
                networks=networks,
                shared_networks=shared_networks,
                host_gateway=host_gateway,
            )

            detected.append(
                DetectedApp(
                    port=public_port,
                    source="docker",
                    label=label,
                    family=family,
                    target_host=host_ip,
                    preview_url=f"/preview/{public_port}/",
                    studio_url=f"/studio?port={public_port}",
                    direct_url=direct_url,
                    browser_url=browser_url,
                    browser_source=browser_source,
                    project=compose_project,
                    service=compose_service,
                    container_id=cid or None,
                    container_name=container_name,
                    private_port=private_port,
                    public_port=public_port,
                    host_ip=host_ip,
                    ipv6_only=ipv6_only,
                    networks=networks,
                    agent_cwd=agent_cwd,
                )
            )
    return detected


async def _inspect_workspace_host_source(
    session: Any,
    candidates: Iterable[str],
    *,
    workspace_root: str = DEFAULT_WORKSPACE_ROOT,
    budget: float | None = None,
) -> str | None:
    """Inspect our own container and return the host source of the workspace mount.

    Tries each ``resolve_self_container`` candidate via
    ``GET /containers/<candidate>/json``. Any failure (404, timeout, transport
    error) degrades to ``None`` instead of breaking sibling detection.

    *budget* bounds the whole candidate loop, not each request, so a hung
    daemon cannot multiply the per-request timeout by the candidate count.
    """

    async def _inspect() -> str | None:
        for candidate in candidates:
            if not candidate:
                continue
            url = f"http://localhost/containers/{quote(candidate, safe='')}/json"
            try:
                async with session.get(url) as resp:
                    if resp.status != 200:
                        continue
                    payload = await resp.json(content_type=None)
            except (
                aiohttp.ClientError,
                OSError,
                asyncio.TimeoutError,
                TimeoutError,
                ValueError,
            ):
                continue
            source = _extract_workspace_mount_source(
                payload, workspace_root=workspace_root
            )
            if source is not None:
                return source
        return None

    if budget is None:
        return await _inspect()
    try:
        async with asyncio.timeout(budget):
            return await _inspect()
    except (asyncio.TimeoutError, TimeoutError):
        return None


async def detect_sibling_apps(
    *,
    env: Mapping[str, str] | None = None,
    default_socket: str = DEFAULT_DOCKER_SOCKET,
    timeout: float = 1.5,
    self_hostname: str | None = None,
    excluded_ports: frozenset[int] = EXCLUDED_SIBLING_PORTS,
    shared_networks: frozenset[str] | None = None,
    host_gateway: str = HOST_GATEWAY_HOST,
    workspace_root: str = DEFAULT_WORKSPACE_ROOT,
) -> tuple[list[DetectedApp], str]:
    """Query ``GET /containers/json`` over Docker's Unix socket with graceful degradation.

    Returns ``(apps, docker_status)`` where ``docker_status`` is ``"ok"`` on
    success or a clean non-fatal code (``"unmounted"``, ``"permission_denied"``,
    ``"external_host"``, ``"unreachable"``, ``"timeout"``, ``"error"``).

    The sibling list is workspace-scoped: only Compose projects whose recorded
    directory maps inside the container workspace are returned. The host source
    of the ``/workspace`` bind mount comes from
    ``HOLYCLAUDER_WORKSPACE_HOST_PATH`` when set, otherwise from inspecting our
    own container through the same socket. Self-inspection failures leave
    ``/workspace``-recorded siblings intact.
    """
    source_env = os.environ if env is None else env
    docker_host = (source_env.get("DOCKER_HOST") or "").strip()

    if not docker_host:
        socket_path = default_socket
    elif docker_host.startswith("unix://"):
        socket_path = docker_host[len("unix://") :]
        if not socket_path:
            return [], "error"
    else:
        return [], "external_host"

    try:
        st = os.stat(socket_path)
    except FileNotFoundError:
        return [], "unmounted"
    except PermissionError:
        return [], "permission_denied"
    except OSError:
        return [], "unreachable"

    if not stat.S_ISSOCK(st.st_mode):
        return [], "error"

    if not os.access(socket_path, os.R_OK | os.W_OK):
        return [], "permission_denied"

    if aiohttp is None:
        return [], "unreachable"

    identity = resolve_self_container(env=source_env)
    effective_hostname = (
        self_hostname if self_hostname is not None else identity.hostname
    )
    self_container_name = identity.container_name

    workspace_host_source = (
        source_env.get("HOLYCLAUDER_WORKSPACE_HOST_PATH") or ""
    ).strip() or None

    connector = aiohttp.UnixConnector(path=socket_path, force_close=True)
    client_timeout = aiohttp.ClientTimeout(
        total=timeout,
        sock_connect=min(0.5, timeout),
        sock_read=min(1.0, timeout),
    )
    try:
        async with aiohttp.ClientSession(
            connector=connector, timeout=client_timeout
        ) as session:
            if workspace_host_source is None:
                workspace_host_source = await _inspect_workspace_host_source(
                    session,
                    identity.candidates,
                    workspace_root=workspace_root,
                    budget=timeout,
                )
            async with session.get("http://localhost/containers/json") as resp:
                if resp.status != 200:
                    return [], "unreachable"
                payload = await resp.json(content_type=None)
    except PermissionError:
        return [], "permission_denied"
    except FileNotFoundError:
        return [], "unmounted"
    except aiohttp.ClientConnectorError as exc:
        if isinstance(exc.os_error, PermissionError):
            return [], "permission_denied"
        if isinstance(exc.os_error, FileNotFoundError):
            return [], "unmounted"
        return [], "unreachable"
    except (asyncio.TimeoutError, TimeoutError):
        return [], "timeout"
    except (aiohttp.ClientError, OSError, ValueError):
        return [], "unreachable"

    apps = parse_docker_containers_json(
        payload,
        self_container_id=identity.container_id,
        self_hostname=effective_hostname,
        self_container_name=self_container_name,
        excluded_ports=excluded_ports,
        shared_networks=shared_networks,
        host_gateway=host_gateway,
        workspace_host_source=workspace_host_source,
        workspace_root=workspace_root,
    )
    return apps, "ok"


ContainerDetector = Callable[[], list[DetectedApp]]
SiblingDetector = Callable[[], Awaitable[tuple[list[DetectedApp], str]]]


class AppsService:
    """Running Apps detector with 2-second TTL caching and single-flight locking."""

    def __init__(
        self,
        *,
        workspace_root: str = DEFAULT_WORKSPACE_ROOT,
        router_port: int = DEFAULT_LISTEN_PORT,
        reserved_ports: frozenset[int] | None = None,
        proc_root: str | Path = "/proc",
        owner_uid: int | None = None,
        env: Mapping[str, str] | None = None,
        default_socket: str = DEFAULT_DOCKER_SOCKET,
        container_detector: ContainerDetector | None = None,
        sibling_detector: SiblingDetector | None = None,
        ttl_seconds: float = APPS_CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        now_utc: Callable[[], datetime] | None = None,
    ) -> None:
        self._workspace_root = workspace_root
        self._router_port = router_port
        self._reserved_ports = frozenset(reserved_ports or ())
        self._proc_root = proc_root
        self._owner_uid = owner_uid
        self._env = env
        self._default_socket = default_socket
        self._container_detector = container_detector
        self._sibling_detector = sibling_detector
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._now_utc = now_utc or (lambda: datetime.now(timezone.utc))
        self._lock: asyncio.Lock | None = None
        self._cached_snapshot: AppsSnapshot | None = None
        self._cached_monotonic: float = 0.0

    @property
    def reserved_ports(self) -> frozenset[int]:
        """Ports excluded from app detection (browser stack + router listener)."""
        return self._reserved_ports

    def is_reserved_port(self, port: int) -> bool:
        """Return True when *port* belongs to HolyClauder, not a user app."""
        return port in self._reserved_ports or port == self._router_port

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _run_container_detector(self) -> list[DetectedApp]:
        if self._container_detector is not None:
            return list(self._container_detector())
        return detect_in_container_apps(
            proc_root=self._proc_root,
            workspace_root=self._workspace_root,
            owner_uid=self._owner_uid,
            router_port=self._router_port,
            excluded_ports=EXCLUDED_CONTAINER_PORTS | self._reserved_ports,
        )

    async def _run_sibling_detector(self) -> tuple[list[DetectedApp], str]:
        if self._sibling_detector is not None:
            apps, status = await self._sibling_detector()
            return list(apps), status
        return await detect_sibling_apps(
            env=self._env,
            default_socket=self._default_socket,
            excluded_ports=EXCLUDED_SIBLING_PORTS
            | self._reserved_ports
            | {self._router_port},
            workspace_root=self._workspace_root,
        )

    def _is_workspace_reachable_app(self, app: DetectedApp) -> bool:
        """Defense in depth: never surface a sibling outside the workspace.

        The default detector already filters by Compose project directory, but
        an injected sibling detector must not bypass the workspace-scoped rule.
        Docker apps without a container ``agent_cwd`` under the workspace root
        are dropped.
        """
        if app.source != "docker":
            return True
        return is_workspace_container_path(app.agent_cwd, self._workspace_root)

    async def detect(self, *, refresh: bool = False) -> AppsSnapshot:
        """Return a cached or freshly detected ``AppsSnapshot``."""
        async with self._get_lock():
            now_mono = self._clock()
            if (
                not refresh
                and self._cached_snapshot is not None
                and (now_mono - self._cached_monotonic) < self._ttl_seconds
            ):
                return self._cached_snapshot

            container_task = asyncio.to_thread(self._run_container_detector)
            sibling_task = self._run_sibling_detector()
            container_outcome, sibling_outcome = await asyncio.gather(
                container_task, sibling_task, return_exceptions=True
            )

            if isinstance(container_outcome, asyncio.CancelledError):
                raise container_outcome
            if isinstance(sibling_outcome, asyncio.CancelledError):
                raise sibling_outcome

            container_apps: list[DetectedApp] = (
                list(container_outcome)
                if isinstance(container_outcome, list)
                else []
            )
            if isinstance(sibling_outcome, tuple) and len(sibling_outcome) == 2:
                sibling_apps_raw, docker_status = sibling_outcome
                sibling_apps = (
                    list(sibling_apps_raw)
                    if isinstance(sibling_apps_raw, list)
                    else []
                )
            else:
                sibling_apps = []
                docker_status = "error"

            # Merge deterministically by port; in-container listeners take precedence on tie.
            # Reserved ports are filtered here as defense in depth so a detector
            # (including a custom one) can never surface HolyClauder's own
            # browser stack or router listener as a user app.
            merged: dict[int, DetectedApp] = {}
            for app in container_apps:
                if self.is_reserved_port(app.port):
                    continue
                merged.setdefault(app.port, app)
            for app in sibling_apps:
                if self.is_reserved_port(app.port):
                    continue
                if not self._is_workspace_reachable_app(app):
                    continue
                merged.setdefault(app.port, app)

            ordered_apps = tuple(merged[port] for port in sorted(merged.keys()))
            snapshot = AppsSnapshot(
                checked_at=self._now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
                docker_status=docker_status,
                docker_available=(docker_status == "ok"),
                apps=ordered_apps,
            )
            self._cached_snapshot = snapshot
            self._cached_monotonic = self._clock()
            return snapshot

    async def get_apps(self, *, refresh: bool = False) -> dict[str, Any]:
        """Return the public JSON payload for ``GET /api/apps``."""
        snapshot = await self.detect(refresh=refresh)
        return snapshot.to_public_dict()

    async def find_app_by_port(
        self, port: int, *, refresh: bool = False
    ) -> DetectedApp | None:
        """Look up a detected app by port for ``/preview/<port>/`` routing."""
        snapshot = await self.detect(refresh=refresh)
        for app in snapshot.apps:
            if app.port == port:
                return app
        return None
