"""Shared self-container identification for the terminal router.

Both the **Preview route** (native-Linux sibling attach) and the **Running Apps**
detector need to answer "which Docker container am I?" so they can ignore their
own container among the siblings reported by ``GET /containers/json``. This
module is the single implementation of that question; the two call sites resolve
their identity through it instead of reading environment variables and
``/proc`` separately.

Resolution order (highest precedence first):

1. The Docker container ID embedded in ``/proc/self/mountinfo``
   (``/containers/<id>/``) or, failing that, ``/proc/self/cgroup``
   (``docker-<id>`` / ``containerd-<id>``).
2. ``HOLYCLAUDER_CONTAINER_NAME`` (Compose exports the effective container name
   into the environment, so renamed/parallel stacks identify themselves by name
   when ID detection is unavailable, e.g. under rootless Docker).
3. ``HOSTNAME`` from the environment.
4. ``socket.gethostname()``.
5. The default container name ``holyclauder``.

The result is parameterized (env mapping, injectable container ID, and
``/proc`` paths) so callers and tests can supply Docker socket data and inspect
the self container's mounts later without reading the host's real ``/proc``.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import os
import re
import socket

DEFAULT_CONTAINER_NAME = "holyclauder"

_CONTAINER_ID_RE = re.compile(r"/containers/([0-9a-f]{64})/")
_CGROUP_CID_RE = re.compile(r"(?:docker[-/]|containerd[-/])([0-9a-f]{64})(?:\.scope)?")


def detect_self_container_id(
    mountinfo_path: str = "/proc/self/mountinfo",
    cgroup_path: str = "/proc/self/cgroup",
) -> str | None:
    """Best-effort detection of our own 64-hex Docker container ID on Linux."""
    for path, pattern in (
        (mountinfo_path, _CONTAINER_ID_RE),
        (cgroup_path, _CGROUP_CID_RE),
    ):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


@dataclass(frozen=True)
class SelfContainer:
    """Resolved identity of the container running the terminal router."""

    #: 64-hex Docker container ID, when mountinfo/cgroup exposed one.
    container_id: str | None
    #: Effective container name (``HOLYCLAUDER_CONTAINER_NAME`` or the default).
    container_name: str
    #: Effective hostname (environment ``HOSTNAME`` or the system hostname).
    hostname: str | None
    #: Ordered Docker inspect candidates: ID first, then name/hostname/default.
    candidates: tuple[str, ...]


def resolve_self_container(
    *,
    env: Mapping[str, str] | None = None,
    container_id: str | None = None,
    mountinfo_path: str = "/proc/self/mountinfo",
    cgroup_path: str = "/proc/self/cgroup",
    default_name: str = DEFAULT_CONTAINER_NAME,
    gethostname: Callable[[], str] = socket.gethostname,
) -> SelfContainer:
    """Resolve our own container identity for the Preview and app-detection paths.

    ``container_id`` bypasses ``/proc`` detection when supplied (tests and
    callers that already know the ID); otherwise the mountinfo/cgroup ID is read
    first. ``mountinfo_path`` / ``cgroup_path`` / ``gethostname`` are injectable
    so tests never depend on the host's real ``/proc``.
    """
    source_env = os.environ if env is None else env

    configured_name = (source_env.get("HOLYCLAUDER_CONTAINER_NAME") or "").strip()
    env_hostname = (source_env.get("HOSTNAME") or "").strip()
    system_hostname = (gethostname() or "").strip()

    detected_id = container_id or detect_self_container_id(
        mountinfo_path, cgroup_path
    )

    candidates: list[str] = []
    for item in (
        detected_id,
        configured_name,
        env_hostname,
        system_hostname,
        default_name,
    ):
        if item and item not in candidates:
            candidates.append(item)

    return SelfContainer(
        container_id=detected_id or None,
        container_name=configured_name or default_name,
        hostname=env_hostname or system_hostname or None,
        candidates=tuple(candidates),
    )
