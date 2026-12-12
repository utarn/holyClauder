"""Streaming ``/preview/<port>/`` HTTP/WebSocket proxy and sibling bridge.

Implements ADR-0002 for the HolyClauder terminal router:

1. Strict port parsing and validation (rejects invalid syntax, external
   hostnames, reserved ports ``{22, 5432, 7681, 7682, 7683}``, and undiscovered
   ports; redirects ``/preview/<port>`` to ``/preview/<port>/``).
2. Layered target resolution order:
   a. Active in-container loopback listener (``127.0.0.1`` / ``[::1]``)
   b. Shared Docker bridge IP (including ``holyclauder-preview``)
   c. ``host.docker.internal:<PublicPort>`` with a 500 ms connect timeout
   d. Native-Linux lazy attach of ONLY the sibling web container to the
      dedicated ``holyclauder-preview`` bridge network via Docker Engine API
      (never attaching ``holyclauder`` to ``<app>_default``).
3. Streaming HTTP proxying (``web.StreamResponse`` with chunk-by-chunk
   flushing for SSE and streaming SSR), Basic Auth stripping (preserving
   app-level ``Bearer`` / custom ``Authorization`` headers), normalized
   upstream ``Host`` + ``X-Forwarded-*``, ``Location`` rewriting, relaxed
   framing headers (``X-Frame-Options: SAMEORIGIN`` & CSP
   ``frame-ancestors 'self'``), downgraded ``Referrer-Policy: no-referrer``,
   plain-HTTP ``Set-Cookie`` sanitization, and ``hg_preview_port`` cookie
   issuance on HTML responses.
4. Bidirectional WebSocket proxying with exact upstream subprotocol
   negotiation (e.g. ``vite-hmr``).
5. Bounded SPA / HMR root-relative fallback via ``Referer`` first and
   ``hg_preview_port`` cookie second (including ``/`` WebSocket upgrades
   carrying ``vite-hmr``), without ever hijacking HolyClauder-owned routes.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
import ipaddress
import logging
import os
import re
import socket
import stat
import time
from typing import Any
from urllib.parse import quote, urlsplit

try:
    import aiohttp
    from aiohttp import (
        ClientConnectionError,
        ClientConnectorError,
        ClientError,
        ClientSession,
        ClientTimeout,
        UnixConnector,
        WSMsgType,
        web,
    )
except ImportError:  # pragma: no cover - aiohttp is pinned in runtime image
    aiohttp = None  # type: ignore[assignment]
    ClientConnectionError = OSError  # type: ignore[assignment,misc]
    ClientConnectorError = OSError  # type: ignore[assignment,misc]
    ClientError = Exception  # type: ignore[assignment,misc]
    ClientSession = Any  # type: ignore[assignment,misc]
    ClientTimeout = Any  # type: ignore[assignment,misc]
    UnixConnector = Any  # type: ignore[assignment,misc]
    WSMsgType = Any  # type: ignore[assignment,misc]
    web = Any  # type: ignore[assignment,misc]

try:
    from multidict import CIMultiDict
except ImportError:  # pragma: no cover - multidict ships with aiohttp in runtime image
    CIMultiDict = None  # type: ignore[assignment,misc]

from .apps import (
    CORE_STACK_SERVICES,
    RESERVED_CORE_PORTS,
    AppsService,
    DetectedApp,
)
from .config import (
    DEFAULT_BROWSER_CDP_PORT,
    DEFAULT_BROWSER_CONTAINER_PORT,
    DEFAULT_BROWSER_NOVNC_PORT,
    DEFAULT_BROWSER_VNC_PORT,
    DEFAULT_LISTEN_PORT,
)
from .proxy import (
    REQUEST_EXCLUDE,
    RESPONSE_EXCLUDE,
    WS_EXCLUDE,
    is_websocket_upgrade,
    websocket_protocols,
)
from .routing import PREVIEW_PREFIX, is_router_owned_path
from .security import verify_basic_auth
from .status import DEFAULT_DOCKER_SOCKET

LOGGER = logging.getLogger("terminal-router")

PREVIEW_COOKIE_NAME = "hg_preview_port"
PREVIEW_NETWORK_NAME = "holyclauder-preview"

# Preview HTML/CSS rewriting. Apps served under a subpath commonly emit
# root-absolute URLs ("/assets/app.js", "/api/me"); without rewriting those,
# the browser resolves them against the router root instead of the preview app.
PREVIEW_SHIM_PATH = "/__hc_preview__.js"
PREVIEW_REWRITE_MAX_BYTES = 8 * 1024 * 1024

# Runs before the app's own scripts. It rewrites same-origin root-absolute
# requests made from JavaScript to the current preview prefix.
PREVIEW_SHIM_JS = r"""
(() => {
  const match = location.pathname.match(/^\/preview\/(\d+)(?:\/|$)/);
  if (!match) return;
  const P = "/preview/" + match[1];
  const isRoot = (u) =>
    typeof u === "string" &&
    u.startsWith("/") &&
    !u.startsWith("//") &&
    !u.startsWith(P + "/") &&
    u !== P &&
    !u.startsWith("/preview/");
  const fix = (u) => (isRoot(u) ? P + u : u);
  const fixUrl = (u) => {
    if (typeof u === "string") return fix(u);
    if (u instanceof URL && u.origin === location.origin && isRoot(u.pathname))
      return new URL(P + u.pathname + u.search + u.hash, location.origin);
    return u;
  };
  const fetchOriginal = window.fetch;
  if (fetchOriginal) {
    window.fetch = function (input, init) {
      if (input instanceof Request) {
        const u = new URL(input.url);
        if (u.origin === location.origin && isRoot(u.pathname))
          input = new Request(P + u.pathname + u.search, input);
      } else {
        input = fixUrl(input);
      }
      return fetchOriginal.call(this, input, init);
    };
  }
  const xhrOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    return xhrOpen.call(this, method, fixUrl(url), ...rest);
  };
  const NativeWebSocket = window.WebSocket;
  if (NativeWebSocket) {
    const WrappedWebSocket = function (url, protocols) {
      if (typeof url === "string") {
        if (isRoot(url)) {
          url = (location.protocol === "https:" ? "wss:" : "ws:") + "//" + location.host + P + url;
        } else if (url.startsWith("ws://") || url.startsWith("wss://")) {
          try {
            const u = new URL(url);
            const local = u.host === location.host || u.hostname === "localhost" || u.hostname === "127.0.0.1";
            if (local && isRoot(u.pathname)) {
              u.protocol = location.protocol === "https:" ? "wss:" : "ws:";
              u.host = location.host;
              u.pathname = P + u.pathname;
              url = u.toString();
            }
          } catch (_e) {}
        }
      }
      return protocols === undefined ? new NativeWebSocket(url) : new NativeWebSocket(url, protocols);
    };
    WrappedWebSocket.prototype = NativeWebSocket.prototype;
    Object.assign(WrappedWebSocket, {
      CONNECTING: NativeWebSocket.CONNECTING,
      OPEN: NativeWebSocket.OPEN,
      CLOSING: NativeWebSocket.CLOSING,
      CLOSED: NativeWebSocket.CLOSED,
    });
    window.WebSocket = WrappedWebSocket;
  }
  const NativeEventSource = window.EventSource;
  if (NativeEventSource) {
    const WrappedEventSource = function (url, config) {
      return new NativeEventSource(fixUrl(url), config);
    };
    WrappedEventSource.prototype = NativeEventSource.prototype;
    Object.assign(WrappedEventSource, {
      CONNECTING: NativeEventSource.CONNECTING,
      OPEN: NativeEventSource.OPEN,
      CLOSED: NativeEventSource.CLOSED,
    });
    window.EventSource = WrappedEventSource;
  }
  const pushState = history.pushState;
  const replaceState = history.replaceState;
  history.pushState = function (state, title, url) {
    return pushState.call(this, state, title, fixUrl(url));
  };
  history.replaceState = function (state, title, url) {
    return replaceState.call(this, state, title, fixUrl(url));
  };
  if (navigator.sendBeacon) {
    const sendBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = (url, data) => sendBeacon(fixUrl(url), data);
  }
})();
"""

_HTML_ATTR_RE = re.compile(
    r'(\b(?:href|src|action|poster|data)\s*=\s*)(["\'])(/(?!/|(?:preview/[0-9]+/)))',
    re.IGNORECASE,
)
_SRCSET_RE = re.compile(r'(\bsrcset\s*=\s*)(["\'])(.*?)\2', re.IGNORECASE | re.DOTALL)
_CSS_URL_RE = re.compile(r'url\(\s*(["\']?)/(?!/|(?:preview/[0-9]+/))', re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r'(@import\s+["\'])/(?!/|(?:preview/[0-9]+/))', re.IGNORECASE)


# Reserved ports that /preview/<port>/ must always refuse (defense in depth).
# The browser stack (VNC, noVNC, the router browser surface, and Chromium CDP)
# binds loopback-only and must never be reachable through the Preview route.
PREVIEW_RESERVED_PORTS = frozenset(
    {
        22,
        5432,
        7681,
        7682,
        7683,
        DEFAULT_BROWSER_VNC_PORT,
        DEFAULT_BROWSER_NOVNC_PORT,
        DEFAULT_BROWSER_CONTAINER_PORT,
        DEFAULT_BROWSER_CDP_PORT,
    }
) | RESERVED_CORE_PORTS

HOST_GATEWAY_HOST = "host.docker.internal"
HOST_GATEWAY_CONNECT_TIMEOUT = 0.5
DOCKER_API_TIMEOUT = 2.0
TARGET_CACHE_TTL_SECONDS = 10.0
SELF_NETWORKS_CACHE_TTL_SECONDS = 10.0
STREAM_REQUEST_CHUNK_SIZE = 65536

# Root "/" WebSocket upgrades are forwarded ONLY when carrying one of these
# dev-server HMR subprotocols so normal "/" traffic is never hijacked.
ROOT_HMR_WS_PROTOCOLS = frozenset({"vite-hmr", "vite-ping"})

PREVIEW_FORWARDED_OVERRIDES = frozenset(
    {
        "host",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-forwarded-for",
        "x-forwarded-port",
        "x-forwarded-prefix",
    }
)

_DEFAULT_PORTS = {"http": 80, "https": 443}
_LOCAL_REDIRECT_HOSTS = frozenset(
    {"localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"}
)
_CONTAINER_ID_RE = re.compile(r"/containers/([0-9a-f]{64})/")
_CGROUP_CID_RE = re.compile(r"(?:docker[-/]|containerd[-/])([0-9a-f]{64})(?:\.scope)?")
_PORT_DIGITS_RE = re.compile(r"^[1-9][0-9]{0,4}$")


class PreviewTargetError(RuntimeError):
    """Raised when a preview upstream target cannot be resolved or attached."""

    def __init__(self, message: str, *, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class PreviewTarget:
    """Resolved upstream endpoint for a ``/preview/<port>/`` request."""

    host: str
    port: int
    strategy: str  # "loopback" | "shared_bridge" | "host_gateway" | "lazy_attach"
    ipv6: bool = False

    @property
    def url_authority(self) -> str:
        if self.ipv6 or ":" in self.host:
            return f"[{self.host}]:{self.port}"
        return f"{self.host}:{self.port}"

    @property
    def http_base_url(self) -> str:
        return f"http://{self.url_authority}"

    @property
    def ws_base_url(self) -> str:
        return f"ws://{self.url_authority}"


def parse_preview_port(raw: str | None) -> int | None:
    """Strictly parse a decimal TCP port ``1..65535`` (no hostnames/leading zeros)."""
    if not raw or not isinstance(raw, str):
        return None
    if not _PORT_DIGITS_RE.match(raw):
        return None
    port = int(raw)
    if 1 <= port <= 65535:
        return port
    return None


def is_reserved_preview_port(
    port: int, *, router_port: int = DEFAULT_LISTEN_PORT
) -> bool:
    """Return True when *port* is reserved and must never be preview-proxied."""
    return port in PREVIEW_RESERVED_PORTS or port == router_port


def parse_preview_path(raw_path: str) -> tuple[str, int | None, str]:
    """Parse ``/preview...`` into ``(kind, port, target_or_redirect)``.

    Returns:
      - ``("redirect", port, "/preview/<port>/[?query]")`` for ``/preview/<port>``
      - ``("proxy", port, "/<rest>[?query]")`` for ``/preview/<port>/<rest>``
      - ``("invalid", None, "")`` for missing/malformed port or hostname attempts
    """
    path, sep, query = raw_path.partition("?")
    suffix = f"?{query}" if sep else ""

    if path == PREVIEW_PREFIX or path == PREVIEW_PREFIX + "/":
        return "invalid", None, ""
    if not path.startswith(PREVIEW_PREFIX + "/"):
        return "invalid", None, ""

    remainder = path[len(PREVIEW_PREFIX) + 1 :]
    segment, has_slash, rest = remainder.partition("/")
    port = parse_preview_port(segment)
    if port is None:
        return "invalid", None, ""
    if not has_slash:
        return "redirect", port, f"{PREVIEW_PREFIX}/{port}/{suffix}"
    return "proxy", port, f"/{rest}{suffix}"


def _parse_host_port(
    host_header: str | None, default_scheme: str = "http"
) -> tuple[str, int, int | None] | None:
    """Parse a Host header into ``(lower_host, effective_port, explicit_port)``."""
    if not host_header:
        return None
    cleaned = host_header.strip()
    if not cleaned or any(ch in cleaned for ch in (" ", "\t", "/", "?", "#", "@", "\\")):
        return None
    scheme = default_scheme.lower() if default_scheme.lower() in _DEFAULT_PORTS else "http"
    try:
        parts = urlsplit(f"{scheme}://{cleaned}")
        explicit_port = parts.port
    except ValueError:
        return None
    if not parts.hostname or parts.path or parts.query or parts.fragment:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    effective_port = explicit_port if explicit_port is not None else _DEFAULT_PORTS[scheme]
    return parts.hostname.lower(), effective_port, explicit_port


def is_client_https(request: Any) -> bool:
    """Return True when the client connected over HTTPS or ``X-Forwarded-Proto: https``."""
    scheme = str(getattr(request, "scheme", "http") or "http").strip().lower()
    if scheme == "https":
        return True
    headers = getattr(request, "headers", None)
    if headers is None:
        return False
    xfp = str(headers.get("X-Forwarded-Proto", "") or "").split(",", 1)[0].strip().lower()
    return xfp == "https"


def is_root_hmr_websocket(request: Any) -> bool:
    """Return True for a WebSocket upgrade on ``/`` carrying an HMR subprotocol."""
    raw_path = getattr(request, "raw_path", "") or ""
    if raw_path.partition("?")[0] != "/":
        return False
    if not is_websocket_upgrade(request):
        return False
    protocols = {proto.lower() for proto in websocket_protocols(request)}
    return bool(protocols & ROOT_HMR_WS_PROTOCOLS)


def extract_preview_port_from_referer(
    referer: str | None,
    *,
    request_host: str | None = None,
    request_scheme: str = "http",
) -> tuple[bool, int | None]:
    """Extract a preview port from a same-origin ``Referer`` header.

    Returns ``(matched_preview_prefix, port)``:
      - ``(True, port)`` when ``Referer`` points to same-origin ``/preview/<port>/...``
      - ``(True, None)`` when ``Referer`` points to same-origin ``/preview/<invalid>``
      - ``(False, None)`` when absent, cross-origin, or not a ``/preview/`` path
    """
    if not referer:
        return False, None
    try:
        parts = urlsplit(referer.strip())
        ref_port = parts.port
    except ValueError:
        return False, None

    if parts.scheme or parts.netloc:
        scheme = parts.scheme.lower()
        if scheme not in _DEFAULT_PORTS or not parts.hostname:
            return False, None
        if request_host:
            parsed_req = _parse_host_port(request_host, request_scheme)
            if parsed_req is None:
                return False, None
            req_host, req_eff_port, _ = parsed_req
            ref_eff_port = ref_port if ref_port is not None else _DEFAULT_PORTS[scheme]
            if parts.hostname.lower() != req_host or ref_eff_port != req_eff_port:
                return False, None

    path = parts.path or ""
    if path == PREVIEW_PREFIX or path.startswith(PREVIEW_PREFIX + "/"):
        if path in (PREVIEW_PREFIX, PREVIEW_PREFIX + "/"):
            return True, None
        segment = path[len(PREVIEW_PREFIX) + 1 :].split("/", 1)[0]
        return True, parse_preview_port(segment)
    return False, None


def extract_preview_port_from_cookie(request: Any) -> int | None:
    """Extract and validate ``hg_preview_port`` from request cookies."""
    cookies = getattr(request, "cookies", None)
    if cookies is None:
        return None
    raw = cookies.get(PREVIEW_COOKIE_NAME)
    return parse_preview_port(raw)


def resolve_fallback_preview_port(request: Any) -> tuple[int | None, bool]:
    """Resolve fallback preview port via ``Referer`` first, then ``hg_preview_port`` cookie.

    Returns ``(port, invalid_preview_referer)``.
    """
    headers = getattr(request, "headers", {})
    referer = headers.get("Referer") if hasattr(headers, "get") else None
    request_host = headers.get("Host") if hasattr(headers, "get") else None
    request_scheme = "https" if is_client_https(request) else "http"

    matched_preview, ref_port = extract_preview_port_from_referer(
        referer,
        request_host=request_host,
        request_scheme=request_scheme,
    )
    if matched_preview:
        return ref_port, (ref_port is None)

    cookie_port = extract_preview_port_from_cookie(request)
    return cookie_port, False


def strip_preview_cookie_from_header(cookie_header: str) -> str | None:
    """Remove ``hg_preview_port`` from a ``Cookie`` header while preserving app cookies."""
    kept: list[str] = []
    for raw_item in cookie_header.split(";"):
        item = raw_item.strip()
        if not item:
            continue
        name, sep, _ = item.partition("=")
        if sep and name.strip() == PREVIEW_COOKIE_NAME:
            continue
        kept.append(item)
    return "; ".join(kept) if kept else None


def _should_strip_authorization(
    value: str, expected_credentials: bytes | None
) -> bool:
    """Return True if *value* is HolyClauder's Basic Auth header (never Bearer/custom)."""
    if expected_credentials is not None:
        return verify_basic_auth(value, expected_credentials)
    scheme, _, _ = value.lstrip().partition(" ")
    return scheme.lower() == "basic"


def _normalize_origin_header(
    origin: str,
    *,
    request_host: str | None,
    request_scheme: str,
    upstream_port: int,
) -> str:
    """Rewrite same-origin ``Origin`` to upstream loopback; keep cross-origin intact."""
    if not request_host:
        return origin
    parsed_req = _parse_host_port(request_host, request_scheme)
    if parsed_req is None:
        return origin
    req_host, req_port, _ = parsed_req
    try:
        parts = urlsplit(origin.strip())
        orig_port = parts.port
    except ValueError:
        return origin
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return origin
    orig_eff_port = orig_port if orig_port is not None else _DEFAULT_PORTS[scheme]
    if parts.hostname.lower() == req_host and orig_eff_port == req_port:
        return f"http://127.0.0.1:{upstream_port}"
    return origin


def _normalize_referer_header(
    referer: str,
    *,
    request_host: str | None,
    request_scheme: str,
    preview_port: int,
    upstream_port: int,
) -> str:
    """Rewrite same-origin ``/preview/<port>/...`` ``Referer`` for upstream CSRF checks."""
    if not request_host:
        return referer
    parsed_req = _parse_host_port(request_host, request_scheme)
    if parsed_req is None:
        return referer
    req_host, req_port, _ = parsed_req
    try:
        parts = urlsplit(referer.strip())
        ref_port = parts.port
    except ValueError:
        return referer
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return referer
    ref_eff_port = ref_port if ref_port is not None else _DEFAULT_PORTS[scheme]
    if parts.hostname.lower() != req_host or ref_eff_port != req_port:
        return referer
    prefix = f"{PREVIEW_PREFIX}/{preview_port}"
    path = parts.path or "/"
    if path == prefix:
        upstream_path = "/"
    elif path.startswith(prefix + "/"):
        upstream_path = path[len(prefix) :]
    else:
        return referer
    query = f"?{parts.query}" if parts.query else ""
    return f"http://127.0.0.1:{upstream_port}{upstream_path}{query}"


def build_preview_request_headers(
    request: Any,
    *,
    preview_port: int,
    upstream_port: int,
    expected_credentials: bytes | None = None,
    websocket: bool = False,
    include_content_length: int | None = None,
) -> dict[str, str]:
    """Build sanitized upstream HTTP or WebSocket request headers for ``/preview/<port>/``."""
    exclude = WS_EXCLUDE if websocket else REQUEST_EXCLUDE
    client_https = is_client_https(request)
    forwarded_proto = "https" if client_https else "http"
    orig_host = request.headers.get("Host", "") if hasattr(request, "headers") else ""

    headers: dict[str, str] = {}
    cookie_parts: list[str] = []
    for name, value in request.headers.items():
        lower = name.lower()
        if lower in exclude or lower in PREVIEW_FORWARDED_OVERRIDES:
            continue
        if lower == "authorization":
            if _should_strip_authorization(value, expected_credentials):
                continue
            headers[name] = value
            continue
        if lower == "cookie":
            cleaned_cookie = strip_preview_cookie_from_header(value)
            if cleaned_cookie:
                cookie_parts.append(cleaned_cookie)
            continue
        if lower == "origin":
            headers[name] = _normalize_origin_header(
                value,
                request_host=orig_host,
                request_scheme=forwarded_proto,
                upstream_port=upstream_port,
            )
            continue
        if lower == "referer":
            headers[name] = _normalize_referer_header(
                value,
                request_host=orig_host,
                request_scheme=forwarded_proto,
                preview_port=preview_port,
                upstream_port=upstream_port,
            )
            continue
        headers[name] = value

    if cookie_parts:
        headers["Cookie"] = "; ".join(cookie_parts)

    headers["Host"] = f"127.0.0.1:{upstream_port}"
    if orig_host:
        headers["X-Forwarded-Host"] = orig_host
    headers["X-Forwarded-Proto"] = forwarded_proto
    remote = getattr(request, "remote", None)
    if remote:
        headers["X-Forwarded-For"] = str(remote)
    parsed_host = _parse_host_port(orig_host, forwarded_proto)
    if parsed_host is not None:
        _, eff_port, _ = parsed_host
        headers["X-Forwarded-Port"] = str(eff_port)
    else:
        headers["X-Forwarded-Port"] = "443" if client_https else "80"
    headers["X-Forwarded-Prefix"] = f"{PREVIEW_PREFIX}/{preview_port}"

    if include_content_length is not None and include_content_length > 0 and not websocket:
        headers["Content-Length"] = str(include_content_length)

    return headers


def rewrite_preview_location(
    location: str,
    *,
    preview_port: int,
    upstream_port: int,
    upstream_host: str | None = None,
) -> str:
    """Rewrite root-relative and same-app ``Location`` redirects under ``/preview/<port>/``."""
    stripped = location.strip()
    if not stripped:
        return location

    prefix = f"{PREVIEW_PREFIX}/{preview_port}"

    # Protocol-relative external URL (e.g. //example.com/foo) must stay untouched.
    if stripped.startswith("//"):
        return location

    # Root-relative redirect (e.g. /login -> /preview/3000/login).
    if stripped.startswith("/"):
        if stripped == prefix:
            return prefix + "/"
        if stripped.startswith(prefix + "/"):
            return stripped
        return f"{prefix}{stripped}"

    # Absolute URL: rewrite only if targeting the same local/upstream app.
    try:
        parts = urlsplit(stripped)
        loc_port = parts.port
    except ValueError:
        return location

    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return location

    allowed_hosts = set(_LOCAL_REDIRECT_HOSTS)
    if upstream_host:
        allowed_hosts.add(upstream_host.strip().strip("[]").lower())

    eff_port = loc_port if loc_port is not None else _DEFAULT_PORTS[scheme]
    allowed_ports = {preview_port, upstream_port}
    if parts.hostname.lower() not in allowed_hosts or eff_port not in allowed_ports:
        return location

    path = parts.path or "/"
    if not path.startswith("/"):
        path = "/" + path
    if path == prefix:
        rewritten_path = prefix + "/"
    elif path.startswith(prefix + "/"):
        rewritten_path = path
    else:
        rewritten_path = f"{prefix}{path}"

    query = f"?{parts.query}" if parts.query else ""
    fragment = f"#{parts.fragment}" if parts.fragment else ""
    return f"{rewritten_path}{query}{fragment}"


def relax_csp_frame_ancestors(csp: str) -> str:
    """Rewrite CSP ``frame-ancestors`` to ``'self'`` while keeping all other directives."""
    rewritten: list[str] = []
    changed = False
    for raw_directive in csp.split(";"):
        directive = raw_directive.strip()
        if not directive:
            continue
        name = directive.split(None, 1)[0].lower()
        if name == "frame-ancestors":
            rewritten.append("frame-ancestors 'self'")
            changed = True
        else:
            rewritten.append(directive)
    if not changed:
        return csp
    return "; ".join(rewritten)


def downgrade_referrer_policy(value: str) -> str:
    """Downgrade ``Referrer-Policy: no-referrer`` to ``same-origin``."""
    tokens = [token.strip() for token in value.split(",") if token.strip()]
    if not tokens:
        return value
    changed = False
    out: list[str] = []
    for token in tokens:
        if token.lower() == "no-referrer":
            out.append("same-origin")
            changed = True
        else:
            out.append(token)
    return ", ".join(out) if changed else value


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _domain_matches_client_host(cookie_domain: str, client_hostname: str | None) -> bool:
    if not client_hostname:
        return False
    client_clean = client_hostname.strip("[]").lower()
    if not client_clean or client_clean == "localhost" or _is_ip_literal(client_clean):
        return False
    domain_clean = cookie_domain.strip().lstrip(".").lower()
    if not domain_clean or _is_ip_literal(domain_clean):
        return False
    return client_clean == domain_clean or client_clean.endswith("." + domain_clean)


def sanitize_preview_set_cookie(
    cookie_value: str,
    *,
    client_host: str | None = None,
    is_https: bool = False,
) -> str | None:
    """Sanitize an upstream ``Set-Cookie`` header for ``/preview/<port>/``.

    - Drops mismatched ``Domain=...`` attributes (making cookies host-only).
    - On plain HTTP (``is_https=False``), strips ``Secure`` and rewrites
      ``SameSite=None`` to ``SameSite=Lax``.
    - Prevents an upstream app from spoofing ``hg_preview_port``.
    """
    parts = [part.strip() for part in cookie_value.split(";") if part.strip()]
    if not parts:
        return None
    name_val = parts[0]
    cookie_name, sep, _ = name_val.partition("=")
    if not sep:
        return cookie_value
    if cookie_name.strip().lower() == PREVIEW_COOKIE_NAME:
        return None

    client_hostname: str | None = None
    if client_host:
        parsed = _parse_host_port(client_host, "https" if is_https else "http")
        if parsed is not None:
            client_hostname = parsed[0]

    kept_attrs: list[str] = [name_val]
    for attr in parts[1:]:
        attr_name, attr_sep, attr_val = attr.partition("=")
        attr_lower = attr_name.strip().lower()
        if attr_lower == "domain" and attr_sep:
            if _domain_matches_client_host(attr_val, client_hostname):
                kept_attrs.append(attr)
            continue
        if attr_lower == "secure" and not attr_sep:
            if is_https:
                kept_attrs.append(attr)
            continue
        if attr_lower == "samesite" and attr_sep:
            if not is_https and attr_val.strip().lower() == "none":
                kept_attrs.append("SameSite=Lax")
            else:
                kept_attrs.append(attr)
            continue
        kept_attrs.append(attr)
    return "; ".join(kept_attrs)


def _is_html_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type in ("text/html", "application/xhtml+xml")


def _rewritable_kind(content_type: str | None) -> str | None:
    if not content_type:
        return None
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type in ("text/html", "application/xhtml+xml"):
        return "html"
    if media_type == "text/css":
        return "css"
    return None


def _preview_prefix(preview_port: int) -> str:
    return f"{PREVIEW_PREFIX}/{preview_port}"


def _rewrite_srcset(value: str, prefix: str) -> str:
    parts: list[str] = []
    for part in value.split(","):
        tokens = part.strip().split()
        if tokens:
            url = tokens[0]
            if (
                url.startswith("/")
                and not url.startswith("//")
                and not url.startswith("/preview/")
                and url != prefix
                and not url.startswith(prefix + "/")
            ):
                tokens[0] = prefix + url
        parts.append(" ".join(tokens))
    return ", ".join(parts)


def rewrite_preview_css(text: str, preview_port: int) -> str:
    """Prefix root-absolute CSS ``url()``/``@import`` targets for a preview."""
    prefix = _preview_prefix(preview_port)
    text = _CSS_URL_RE.sub(lambda m: f"url({m.group(1)}{prefix}/", text)
    text = _CSS_IMPORT_RE.sub(lambda m: m.group(1) + prefix + "/", text)
    return text


def rewrite_preview_html(text: str, preview_port: int) -> str:
    """Prefix root-absolute HTML URLs and inject the preview JS shim.

    Apps mounted under ``/preview/<port>/`` often emit ``/assets/app.js`` and
    ``/api/...``; a browser resolves those against the registry/router origin.
    This rewrites attributes, ``srcset``, inline CSS, and injects a base plus a
    small shim that prefixes same-origin requests made from JavaScript.
    """
    prefix = _preview_prefix(preview_port)
    injection = (
        f'<base href="{prefix}/">'
        f'<script src="{prefix}{PREVIEW_SHIM_PATH}"></script>'
    )

    lower = text.lower()
    insert_at: int | None = None
    head = lower.find("<head")
    if head != -1:
        close = text.find(">", head)
        if close != -1:
            insert_at = close + 1
    if insert_at is None:
        html = lower.find("<html")
        if html != -1:
            close = text.find(">", html)
            insert_at = close + 1 if close != -1 else 0
        else:
            insert_at = 0
    text = text[:insert_at] + injection + text[insert_at:]

    text = _HTML_ATTR_RE.sub(
        lambda m: m.group(1) + m.group(2) + prefix + m.group(3), text
    )
    text = _SRCSET_RE.sub(
        lambda m: m.group(1)
        + m.group(2)
        + _rewrite_srcset(m.group(3), prefix)
        + m.group(2),
        text,
    )
    text = rewrite_preview_css(text, preview_port)
    return text


def _drop_header(headers: Any, name: str) -> None:
    if headers is None:
        return
    if hasattr(headers, "popall"):
        headers.popall(name, None)
        return
    if isinstance(headers, list):
        lowered = name.lower()
        headers[:] = [(k, v) for k, v in headers if k.lower() != lowered]


def _charset_from_content_type(content_type: str | None) -> str:
    if content_type:
        for part in content_type.split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.strip().lower() == "charset" and value.strip():
                return value.strip().strip("\"'")
    return "utf-8"



def build_preview_response_headers(
    upstream_headers: Any,
    *,
    preview_port: int,
    upstream_port: int,
    upstream_host: str | None = None,
    client_host: str | None = None,
    is_https: bool = False,
) -> Any:
    """Build sanitized downstream response headers for ``/preview/<port>/``."""
    pairs: list[tuple[str, str]] = []
    saw_x_frame_options = False
    content_type = ""

    for name, value in upstream_headers.items():
        lower = name.lower()
        if lower in RESPONSE_EXCLUDE:
            continue
        if lower == "content-type" and not content_type:
            content_type = value
        if lower == "location":
            pairs.append(
                (
                    name,
                    rewrite_preview_location(
                        value,
                        preview_port=preview_port,
                        upstream_port=upstream_port,
                        upstream_host=upstream_host,
                    ),
                )
            )
            continue
        if lower == "x-frame-options":
            if not saw_x_frame_options:
                pairs.append(("X-Frame-Options", "SAMEORIGIN"))
                saw_x_frame_options = True
            continue
        if lower == "content-security-policy":
            pairs.append((name, relax_csp_frame_ancestors(value)))
            continue
        if lower == "referrer-policy":
            pairs.append((name, downgrade_referrer_policy(value)))
            continue
        if lower == "set-cookie":
            sanitized = sanitize_preview_set_cookie(
                value, client_host=client_host, is_https=is_https
            )
            if sanitized is not None:
                pairs.append((name, sanitized))
            continue
        pairs.append((name, value))

    if _is_html_content_type(content_type):
        pairs.append(
            (
                "Set-Cookie",
                f"{PREVIEW_COOKIE_NAME}={preview_port}; Path=/; SameSite=Lax",
            )
        )

    if CIMultiDict is not None:
        return CIMultiDict(pairs)
    return pairs


def _is_preview_network_name(
    net_name: str, preview_network: str = PREVIEW_NETWORK_NAME
) -> bool:
    cleaned = net_name.strip()
    if not cleaned:
        return False
    return (
        cleaned == preview_network
        or cleaned.endswith("_" + preview_network)
        or cleaned.endswith("-" + preview_network)
    )


def _detect_self_container_id(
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


def _resolve_docker_socket_path(
    env: Mapping[str, str] | None, default_socket: str
) -> tuple[str | None, str | None]:
    """Validate Docker Unix socket availability without blocking."""
    source_env = os.environ if env is None else env
    docker_host = (source_env.get("DOCKER_HOST") or "").strip()

    if not docker_host:
        socket_path = default_socket
    elif docker_host.startswith("unix://"):
        socket_path = docker_host[len("unix://") :]
        if not socket_path:
            return None, "error"
    else:
        return None, "external_host"

    try:
        st = os.stat(socket_path)
    except FileNotFoundError:
        return None, "unmounted"
    except PermissionError:
        return None, "permission_denied"
    except OSError:
        return None, "unreachable"

    if not stat.S_ISSOCK(st.st_mode):
        return None, "error"
    if not os.access(socket_path, os.R_OK | os.W_OK):
        return None, "permission_denied"
    return socket_path, None


async def _default_tcp_probe(host: str, port: int, timeout: float) -> bool:
    """Attempt a bounded TCP connect to ``host:port`` within *timeout* seconds."""
    writer = None
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=timeout
        )
        return True
    except (OSError, asyncio.TimeoutError, TimeoutError):
        return False
    finally:
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except OSError:
                pass


def _validate_ip_address(raw_ip: str | None) -> str | None:
    if not raw_ip:
        return None
    cleaned = raw_ip.strip().strip("[]")
    if not cleaned:
        return None
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError:
        return None


def _extract_networks_from_inspect(payload: Any) -> dict[str, tuple[str, str]]:
    """Extract ``{net_name: (net_id, ip_address)}`` from Docker container inspect JSON."""
    if not isinstance(payload, Mapping):
        return {}
    net_settings = payload.get("NetworkSettings")
    if not isinstance(net_settings, Mapping):
        return {}
    raw_nets = net_settings.get("Networks")
    if not isinstance(raw_nets, Mapping):
        return {}
    result: dict[str, tuple[str, str]] = {}
    for net_name, net_data in raw_nets.items():
        if not isinstance(net_name, str) or not isinstance(net_data, Mapping):
            continue
        net_id = str(net_data.get("NetworkID") or "").strip() or net_name
        ip = str(net_data.get("IPAddress") or "").strip()
        if not ip:
            ip = str(net_data.get("GlobalIPv6Address") or "").strip()
        result[net_name] = (net_id, ip)
    return result


TcpProbe = Callable[[str, int, float], Awaitable[bool]]


class PreviewService:
    """Resolves ``/preview/<port>/`` targets and manages the ``holyclauder-preview`` bridge."""

    def __init__(
        self,
        apps_service: AppsService,
        *,
        router_port: int = DEFAULT_LISTEN_PORT,
        env: Mapping[str, str] | None = None,
        default_socket: str = DEFAULT_DOCKER_SOCKET,
        preview_network: str = PREVIEW_NETWORK_NAME,
        host_gateway_host: str = HOST_GATEWAY_HOST,
        host_gateway_timeout: float = HOST_GATEWAY_CONNECT_TIMEOUT,
        docker_timeout: float = DOCKER_API_TIMEOUT,
        self_container_id: str | None = None,
        self_networks_override: Mapping[str, str] | None = None,
        tcp_probe: TcpProbe | None = None,
        clock: Callable[[], float] = time.monotonic,
        reserved_ports: frozenset[int] | None = None,
    ) -> None:
        self._apps_service = apps_service
        self._router_port = router_port
        self._reserved_ports = (
            PREVIEW_RESERVED_PORTS
            if reserved_ports is None
            else frozenset(reserved_ports)
        )
        self._env = env
        self._default_socket = default_socket
        self._preview_network = preview_network
        self._host_gateway_host = host_gateway_host
        self._host_gateway_timeout = host_gateway_timeout
        self._docker_timeout = docker_timeout
        self._self_container_id = self_container_id
        self._self_networks_override = self_networks_override
        self._tcp_probe = tcp_probe or _default_tcp_probe
        self._clock = clock

        self._self_networks_cache: dict[str, str] | None = None
        self._self_networks_mono: float = 0.0
        self._self_networks_lock: asyncio.Lock | None = None
        self._sibling_cache: dict[tuple[str, int, int], tuple[PreviewTarget, float]] = {}
        self._container_locks: dict[str, asyncio.Lock] = {}

    @property
    def router_port(self) -> int:
        return self._router_port

    @property
    def reserved_ports(self) -> frozenset[int]:
        return self._reserved_ports

    def is_reserved_port(self, port: int) -> bool:
        """Return True when *port* is reserved and must never be preview-proxied."""
        return port in self._reserved_ports or port == self._router_port

    def _get_self_networks_lock(self) -> asyncio.Lock:
        if self._self_networks_lock is None:
            self._self_networks_lock = asyncio.Lock()
        return self._self_networks_lock

    def _get_container_lock(self, container_id: str) -> asyncio.Lock:
        lock = self._container_locks.get(container_id)
        if lock is None:
            lock = asyncio.Lock()
            self._container_locks[container_id] = lock
        return lock

    def evict_sibling_target(self, app: DetectedApp) -> None:
        """Evict any cached resolved target for *app* (e.g. after a connect error)."""
        if app.source != "docker":
            return
        key = (
            app.container_id or "",
            app.public_port or app.port,
            app.private_port or app.port,
        )
        self._sibling_cache.pop(key, None)

    async def lookup_app(
        self, port: int, *, force_refresh: bool = False
    ) -> DetectedApp | None:
        """Find a discovered app on *port*, refreshing once on cache miss."""
        if self.is_reserved_port(port):
            return None
        if force_refresh:
            return await self._apps_service.find_app_by_port(port, refresh=True)
        app = await self._apps_service.find_app_by_port(port, refresh=False)
        if app is not None:
            return app
        return await self._apps_service.find_app_by_port(port, refresh=True)

    def _docker_session(self, socket_path: str) -> ClientSession:
        if aiohttp is None:
            raise PreviewTargetError("aiohttp is unavailable for Docker API calls", status=503)
        connector = UnixConnector(path=socket_path, force_close=True)
        timeout = ClientTimeout(
            total=self._docker_timeout,
            sock_connect=min(0.5, self._docker_timeout),
            sock_read=min(1.5, self._docker_timeout),
        )
        return ClientSession(connector=connector, timeout=timeout)

    def _self_inspect_candidates(self) -> list[str]:
        source_env = os.environ if self._env is None else self._env
        candidates: list[str] = []
        cid = self._self_container_id or _detect_self_container_id()
        for item in (
            cid,
            (source_env.get("HOLYCLAUDER_CONTAINER_NAME") or "").strip(),
            (source_env.get("HOSTNAME") or "").strip(),
            socket.gethostname().strip(),
            "holyclauder",
        ):
            if item and item not in candidates:
                candidates.append(item)
        return candidates

    async def _discover_self_networks(self, *, refresh: bool = False) -> dict[str, str]:
        """Return ``{network_name: network_id}`` for the ``holyclauder`` container."""
        if self._self_networks_override is not None:
            return dict(self._self_networks_override)

        async with self._get_self_networks_lock():
            now = self._clock()
            if (
                not refresh
                and self._self_networks_cache is not None
                and (now - self._self_networks_mono) < SELF_NETWORKS_CACHE_TTL_SECONDS
            ):
                return dict(self._self_networks_cache)

            socket_path, sock_err = _resolve_docker_socket_path(
                self._env, self._default_socket
            )
            if socket_path is None or sock_err is not None:
                return {}

            discovered: dict[str, str] = {}
            try:
                async with self._docker_session(socket_path) as session:
                    for candidate in self._self_inspect_candidates():
                        url = f"http://localhost/containers/{quote(candidate, safe='')}/json"
                        async with session.get(url) as resp:
                            if resp.status == 200:
                                payload = await resp.json(content_type=None)
                                nets = _extract_networks_from_inspect(payload)
                                if nets:
                                    discovered = {
                                        name: net_id
                                        for name, (net_id, _) in nets.items()
                                    }
                                    break
                    if not discovered:
                        async with session.get("http://localhost/containers/json") as resp:
                            if resp.status == 200:
                                containers = await resp.json(content_type=None)
                                discovered = self._extract_self_networks_from_list(
                                    containers
                                )
            except (ClientError, OSError, asyncio.TimeoutError, TimeoutError, ValueError):
                return {}

            self._self_networks_cache = dict(discovered)
            self._self_networks_mono = self._clock()
            return discovered

    def _extract_self_networks_from_list(self, containers: Any) -> dict[str, str]:
        if not isinstance(containers, list):
            return {}
        source_env = os.environ if self._env is None else self._env
        target_name = (source_env.get("HOLYCLAUDER_CONTAINER_NAME") or "holyclauder").strip().lower()
        best: dict[str, str] = {}
        for container in containers:
            if not isinstance(container, Mapping):
                continue
            labels = container.get("Labels")
            compose_service = (
                str(labels.get("com.docker.compose.service") or "").strip().lower()
                if isinstance(labels, Mapping)
                else ""
            )
            raw_names = container.get("Names") or []
            names = {
                str(n).strip().lstrip("/").lower()
                for n in raw_names
                if isinstance(n, str) and n.strip()
            }
            if compose_service != "holyclauder" and target_name not in names:
                continue
            nets = _extract_networks_from_inspect(container)
            mapped = {name: net_id for name, (net_id, _) in nets.items()}
            if any(_is_preview_network_name(n, self._preview_network) for n in mapped):
                return mapped
            if mapped and not best:
                best = mapped
        return best

    def _select_shared_bridge_ip(
        self, app: DetectedApp, self_networks: Mapping[str, str]
    ) -> str | None:
        if not app.networks:
            return None

        if self_networks:
            shared_names = [
                net_name for net_name in app.networks if net_name in self_networks
            ]
        else:
            # When self-network inspection is unavailable, only trust an explicit
            # holyclauder-preview network entry already present on the sibling.
            shared_names = [
                net_name
                for net_name in app.networks
                if _is_preview_network_name(net_name, self._preview_network)
            ]

        if not shared_names:
            return None

        # Prefer the dedicated holyclauder-preview bridge over any other shared net.
        ordered = sorted(
            shared_names,
            key=lambda name: (
                0 if _is_preview_network_name(name, self._preview_network) else 1,
                name,
            ),
        )
        for net_name in ordered:
            valid_ip = _validate_ip_address(app.networks.get(net_name))
            if valid_ip is not None:
                return valid_ip
        return None

    async def _find_preview_network(
        self, session: ClientSession
    ) -> tuple[str, str] | None:
        """Locate ``(network_name, network_id)`` for ``holyclauder-preview``."""
        self_nets = await self._discover_self_networks(refresh=False)
        for net_name, net_id in self_nets.items():
            if _is_preview_network_name(net_name, self._preview_network):
                return net_name, net_id

        self_nets = await self._discover_self_networks(refresh=True)
        for net_name, net_id in self_nets.items():
            if _is_preview_network_name(net_name, self._preview_network):
                return net_name, net_id

        # Fallback: query GET /networks directly for a matching bridge network.
        async with session.get("http://localhost/networks") as resp:
            if resp.status != 200:
                return None
            networks = await resp.json(content_type=None)
        if not isinstance(networks, list):
            return None
        for entry in networks:
            if not isinstance(entry, Mapping):
                continue
            net_name = str(entry.get("Name") or "").strip()
            net_id = str(entry.get("Id") or "").strip() or net_name
            labels = entry.get("Labels")
            compose_net = (
                str(labels.get("com.docker.compose.network") or "").strip()
                if isinstance(labels, Mapping)
                else ""
            )
            if _is_preview_network_name(net_name, self._preview_network) or (
                compose_net == self._preview_network
            ):
                return net_name, net_id
        return None

    async def _attach_sibling_to_preview_network(self, app: DetectedApp) -> str:
        """Lazily attach ONLY *app*'s sibling container to ``holyclauder-preview``."""
        cid = (app.container_id or "").strip()
        if not cid:
            raise PreviewTargetError(
                "Sibling container ID is missing; cannot attach to preview bridge",
                status=502,
            )
        if (app.service or "").strip().lower() in CORE_STACK_SERVICES:
            raise PreviewTargetError(
                "Refusing to attach core stack service to holyclauder-preview",
                status=403,
            )

        socket_path, sock_err = _resolve_docker_socket_path(
            self._env, self._default_socket
        )
        if socket_path is None or sock_err is not None:
            raise PreviewTargetError(
                f"Docker socket unavailable ({sock_err}) for sibling preview bridge attach",
                status=503,
            )

        try:
            async with self._docker_session(socket_path) as session:
                preview_net = await self._find_preview_network(session)
                if preview_net is None:
                    raise PreviewTargetError(
                        f"Docker network '{self._preview_network}' not found",
                        status=503,
                    )
                preview_net_name, preview_net_id = preview_net
                connect_ref = preview_net_id or preview_net_name
                connect_url = (
                    f"http://localhost/networks/{quote(connect_ref, safe='')}/connect"
                )
                async with session.post(
                    connect_url, json={"Container": cid}
                ) as resp:
                    if resp.status in (200, 204):
                        pass
                    elif resp.status in (403, 409):
                        body = await resp.text()
                        if "already" not in body.lower():
                            raise PreviewTargetError(
                                f"Docker refused connecting sibling container to {preview_net_name}: {resp.status}",
                                status=502,
                            )
                    else:
                        raise PreviewTargetError(
                            f"Docker failed connecting sibling container to {preview_net_name}: {resp.status}",
                            status=502,
                        )

                inspect_url = f"http://localhost/containers/{quote(cid, safe='')}/json"
                async with session.get(inspect_url) as resp:
                    if resp.status != 200:
                        raise PreviewTargetError(
                            f"Docker failed inspecting attached sibling container: {resp.status}",
                            status=502,
                        )
                    payload = await resp.json(content_type=None)
        except PreviewTargetError:
            raise
        except (ClientError, OSError, asyncio.TimeoutError, TimeoutError, ValueError) as exc:
            raise PreviewTargetError(
                f"Docker API error while attaching sibling container: {exc}",
                status=502,
            ) from exc

        nets = _extract_networks_from_inspect(payload)
        # Match exact network name, network ID, or holyclauder-preview suffix.
        for net_name, (net_id, ip_str) in nets.items():
            if (
                net_name == preview_net_name
                or net_id == preview_net_id
                or _is_preview_network_name(net_name, self._preview_network)
            ):
                valid_ip = _validate_ip_address(ip_str)
                if valid_ip is not None:
                    return valid_ip

        raise PreviewTargetError(
            f"Sibling container attached to {preview_net_name} has no IP address",
            status=502,
        )

    async def resolve_target(self, app: DetectedApp) -> PreviewTarget:
        """Resolve an upstream ``PreviewTarget`` in ADR-0002 priority order.

        Order:
          1. In-container loopback (``127.0.0.1`` / ``[::1]``)
          2. Shared bridge IP (``<sibling_ip>:<PrivatePort>``)
          3. ``host.docker.internal:<PublicPort>`` (500 ms connect timeout)
          4. Native-Linux lazy attach of sibling container to ``holyclauder-preview``
        """
        # Step 1: In-container listener
        if app.source == "container":
            raw_host = app.target_host or ("::1" if app.ipv6_only else "127.0.0.1")
            valid_ip = _validate_ip_address(raw_host)
            if valid_ip is None:
                raise PreviewTargetError(
                    f"Refusing non-IP in-container target {raw_host!r}", status=403
                )
            return PreviewTarget(
                host=valid_ip,
                port=app.port,
                strategy="loopback",
                ipv6=(":" in valid_ip),
            )

        # Sibling Docker container (Steps 2 -> 3 -> 4)
        public_port = app.public_port or app.port
        private_port = app.private_port or app.port
        cache_key = (app.container_id or "", public_port, private_port)
        cached = self._sibling_cache.get(cache_key)
        if cached is not None:
            cached_target, cached_mono = cached
            if (self._clock() - cached_mono) < TARGET_CACHE_TTL_SECONDS:
                return cached_target
            self._sibling_cache.pop(cache_key, None)

        # Step 2: Shared bridge IP
        self_nets = await self._discover_self_networks(refresh=False)
        shared_ip = self._select_shared_bridge_ip(app, self_nets)
        if shared_ip is not None:
            target = PreviewTarget(
                host=shared_ip,
                port=private_port,
                strategy="shared_bridge",
                ipv6=(":" in shared_ip),
            )
            self._sibling_cache[cache_key] = (target, self._clock())
            return target

        # Step 3: host.docker.internal:<PublicPort> with 500 ms connect timeout
        if await self._tcp_probe(
            self._host_gateway_host, public_port, self._host_gateway_timeout
        ):
            target = PreviewTarget(
                host=self._host_gateway_host,
                port=public_port,
                strategy="host_gateway",
                ipv6=(":" in self._host_gateway_host),
            )
            self._sibling_cache[cache_key] = (target, self._clock())
            return target

        # Step 4: Native-Linux lazy attach to holyclauder-preview
        lock = self._get_container_lock(app.container_id or f"port:{public_port}")
        async with lock:
            # Re-check cache in case a sibling request just finished attaching.
            cached_after = self._sibling_cache.get(cache_key)
            if cached_after is not None:
                cached_target, cached_mono = cached_after
                if (self._clock() - cached_mono) < TARGET_CACHE_TTL_SECONDS:
                    return cached_target

            attached_ip = await self._attach_sibling_to_preview_network(app)
            target = PreviewTarget(
                host=attached_ip,
                port=private_port,
                strategy="lazy_attach",
                ipv6=(":" in attached_ip),
            )
            self._sibling_cache[cache_key] = (target, self._clock())
            return target


async def proxy_preview_http(
    session: ClientSession,
    request: web.Request,
    *,
    preview_service: PreviewService,
    app: DetectedApp,
    preview_port: int,
    upstream_path: str,
    expected_credentials: bytes | None = None,
    logger: logging.Logger | None = None,
) -> web.StreamResponse:
    """Stream an HTTP request/response through ``/preview/<port>/``."""
    log = logger or LOGGER
    if not upstream_path.startswith("/"):
        return web.Response(status=400, text="Invalid preview path\n")

    client_https = is_client_https(request)
    client_host = request.headers.get("Host", "")
    has_accept_encoding = any(
        name.lower() == "accept-encoding" for name in request.headers
    )
    skip_auto_headers: tuple[str, ...] = () if has_accept_encoding else ("Accept-Encoding",)

    content_length = request.content_length
    has_body = (
        request.can_read_body
        and not (content_length is not None and content_length == 0)
    )
    body_consumed = False

    async def _body_stream() -> AsyncIterator[bytes]:
        nonlocal body_consumed
        async for chunk in request.content.iter_chunked(STREAM_REQUEST_CHUNK_SIZE):
            if chunk:
                body_consumed = True
                yield chunk

    current_app = app
    for attempt in range(2):
        try:
            target = await preview_service.resolve_target(current_app)
        except PreviewTargetError as err:
            log.warning("preview port %s target resolution failed: %s", preview_port, err)
            return web.Response(status=err.status, text=f"{err}\n")

        url = target.http_base_url + upstream_path
        headers = build_preview_request_headers(
            request,
            preview_port=preview_port,
            upstream_port=target.port,
            expected_credentials=expected_credentials,
            websocket=False,
            include_content_length=content_length if has_body else None,
        )
        connect_timeout = (
            preview_service._host_gateway_timeout
            if target.strategy == "host_gateway"
            else 5.0
        )
        req_timeout = ClientTimeout(
            total=None,
            connect=connect_timeout,
            sock_connect=connect_timeout,
            sock_read=None,
        )

        try:
            async with session.request(
                request.method,
                url,
                headers=headers,
                data=_body_stream() if has_body else None,
                allow_redirects=False,
                skip_auto_headers=skip_auto_headers,
                timeout=req_timeout,
            ) as upstream:
                response_headers = build_preview_response_headers(
                    upstream.headers,
                    preview_port=preview_port,
                    upstream_port=target.port,
                    upstream_host=target.host,
                    client_host=client_host,
                    is_https=client_https,
                )
                send_body = (
                    request.method.upper() != "HEAD"
                    and upstream.status not in (204, 304)
                    and not (100 <= upstream.status < 200)
                )
                rewrite_kind = _rewritable_kind(
                    upstream.headers.get("Content-Type")
                )
                if rewrite_kind and send_body and upstream.status == 200:
                    raw = await upstream.read()
                    if len(raw) <= PREVIEW_REWRITE_MAX_BYTES:
                        charset = _charset_from_content_type(
                            upstream.headers.get("Content-Type")
                        )
                        try:
                            text = raw.decode(charset)
                        except (LookupError, UnicodeDecodeError):
                            text = None
                        if text is not None:
                            if rewrite_kind == "html":
                                text = rewrite_preview_html(text, preview_port)
                            else:
                                text = rewrite_preview_css(text, preview_port)
                            for header_name in (
                                "Content-Encoding",
                                "ETag",
                                "Content-MD5",
                            ):
                                _drop_header(response_headers, header_name)
                            return web.Response(
                                status=upstream.status,
                                reason=upstream.reason,
                                headers=response_headers,
                                body=text.encode(charset),
                            )
                    response = web.StreamResponse(
                        status=upstream.status,
                        reason=upstream.reason,
                        headers=response_headers,
                    )
                    await response.prepare(request)
                    await response.write(raw)
                    await response.write_eof()
                    return response
                response = web.StreamResponse(
                    status=upstream.status,
                    reason=upstream.reason,
                    headers=response_headers,
                )
                await response.prepare(request)
                if send_body:
                    try:
                        async for chunk in upstream.content.iter_any():
                            if chunk:
                                await response.write(chunk)
                    except (ConnectionResetError, ClientConnectionError):
                        return response
                try:
                    await response.write_eof()
                except (ConnectionResetError, ClientConnectionError):
                    pass
                return response
        except asyncio.CancelledError:
            raise
        except (ClientConnectorError, OSError, asyncio.TimeoutError, TimeoutError) as error:
            if attempt == 0 and current_app.source == "docker" and not body_consumed:
                preview_service.evict_sibling_target(current_app)
                refreshed = await preview_service.lookup_app(
                    preview_port, force_refresh=True
                )
                if refreshed is not None:
                    current_app = refreshed
                    continue
            log.warning("preview upstream %s failed: %s", url, error)
            return web.Response(status=502, text="Bad Gateway\n")
        except Exception as error:  # noqa: BLE001 - surface as 502 to the client
            log.warning("preview upstream %s failed: %s", url, error)
            return web.Response(status=502, text="Bad Gateway\n")

    return web.Response(status=502, text="Bad Gateway\n")


async def proxy_preview_websocket(
    session: ClientSession,
    request: web.Request,
    *,
    preview_service: PreviewService,
    app: DetectedApp,
    preview_port: int,
    upstream_path: str,
    expected_credentials: bytes | None = None,
    logger: logging.Logger | None = None,
) -> web.StreamResponse:
    """Proxy a WebSocket connection through ``/preview/<port>/`` with exact subprotocol negotiation."""
    log = logger or LOGGER
    if not upstream_path.startswith("/"):
        return web.Response(status=400, text="Invalid preview path\n")

    client_protocols = websocket_protocols(request)
    upstream = None
    current_app = app
    ws_url = ""

    for attempt in range(2):
        try:
            target = await preview_service.resolve_target(current_app)
        except PreviewTargetError as err:
            log.warning("preview ws port %s target resolution failed: %s", preview_port, err)
            return web.Response(status=err.status, text=f"{err}\n")

        ws_url = target.ws_base_url + upstream_path
        headers = build_preview_request_headers(
            request,
            preview_port=preview_port,
            upstream_port=target.port,
            expected_credentials=expected_credentials,
            websocket=True,
        )
        try:
            upstream = await session.ws_connect(
                ws_url,
                headers=headers,
                protocols=client_protocols,
                max_msg_size=0,
                autoping=True,
                compress=0,
            )
            break
        except asyncio.CancelledError:
            raise
        except (ClientConnectorError, OSError, asyncio.TimeoutError, TimeoutError) as error:
            if attempt == 0 and current_app.source == "docker":
                preview_service.evict_sibling_target(current_app)
                refreshed = await preview_service.lookup_app(
                    preview_port, force_refresh=True
                )
                if refreshed is not None:
                    current_app = refreshed
                    continue
            log.warning("preview websocket upstream %s failed: %s", ws_url, error)
            return web.Response(status=502, text="Bad Gateway\n")
        except Exception as error:  # noqa: BLE001 - surface as 502 to the client
            log.warning("preview websocket upstream %s failed: %s", ws_url, error)
            return web.Response(status=502, text="Bad Gateway\n")

    if upstream is None:
        return web.Response(status=502, text="Bad Gateway\n")

    # Negotiate the exact subprotocol chosen by upstream (e.g. "vite-hmr").
    chosen_protocol = upstream.protocol
    downstream_protocols: tuple[str, ...] = (
        (chosen_protocol,) if chosen_protocol else ()
    )
    downstream = web.WebSocketResponse(
        protocols=downstream_protocols,
        max_msg_size=0,
        autoping=True,
        compress=True,
    )
    try:
        await downstream.prepare(request)
    except Exception:
        await upstream.close()
        raise

    async def downstream_to_upstream() -> None:
        async for message in downstream:
            if message.type == WSMsgType.TEXT:
                await upstream.send_str(message.data)
            elif message.type == WSMsgType.BINARY:
                await upstream.send_bytes(message.data)
            elif message.type in (
                WSMsgType.CLOSE,
                WSMsgType.CLOSING,
                WSMsgType.CLOSED,
                WSMsgType.ERROR,
            ):
                break

    async def upstream_to_downstream() -> None:
        async for message in upstream:
            if message.type == WSMsgType.TEXT:
                await downstream.send_str(message.data)
            elif message.type == WSMsgType.BINARY:
                await downstream.send_bytes(message.data)
            elif message.type in (
                WSMsgType.CLOSE,
                WSMsgType.CLOSING,
                WSMsgType.CLOSED,
                WSMsgType.ERROR,
            ):
                break

    tasks = [
        asyncio.create_task(downstream_to_upstream()),
        asyncio.create_task(upstream_to_downstream()),
    ]
    try:
        done, pending = await asyncio.wait(
            tasks, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.cancelled():
                continue
            exception = task.exception()
            if exception is not None:
                log.debug("preview websocket pump ended with %r", exception)
    finally:
        await downstream.close()
        await upstream.close()
    return downstream


async def handle_preview_request(
    session: ClientSession | None,
    request: web.Request,
    *,
    preview_service: PreviewService,
    expected_credentials: bytes | None = None,
    logger: logging.Logger | None = None,
) -> web.StreamResponse:
    """Handle an explicit ``/preview/...`` HTTP or WebSocket request."""
    kind, port, target_or_redirect = parse_preview_path(request.raw_path)
    if kind == "invalid" or port is None:
        return web.Response(status=400, text="Invalid preview port\n")

    if preview_service.is_reserved_port(port):
        return web.Response(status=403, text="Preview port is reserved\n")

    if kind == "redirect":
        return web.Response(
            status=307,
            headers={"Location": target_or_redirect},
            text="Temporary Redirect\n",
        )

    if target_or_redirect.split("?", 1)[0] == PREVIEW_SHIM_PATH:
        return web.Response(
            text=PREVIEW_SHIM_JS,
            content_type="application/javascript",
            headers={"Cache-Control": "no-store"},
        )

    app = await preview_service.lookup_app(port)
    if app is None:
        return web.Response(
            status=404,
            text=f"No running app discovered on port {port}\n",
        )

    if session is None:
        return web.Response(status=502, text="Bad Gateway\n")

    if is_websocket_upgrade(request):
        return await proxy_preview_websocket(
            session,
            request,
            preview_service=preview_service,
            app=app,
            preview_port=port,
            upstream_path=target_or_redirect,
            expected_credentials=expected_credentials,
            logger=logger,
        )
    return await proxy_preview_http(
        session,
        request,
        preview_service=preview_service,
        app=app,
        preview_port=port,
        upstream_path=target_or_redirect,
        expected_credentials=expected_credentials,
        logger=logger,
    )


async def handle_preview_fallback_request(
    session: ClientSession | None,
    request: web.Request,
    *,
    preview_service: PreviewService,
    expected_credentials: bytes | None = None,
    logger: logging.Logger | None = None,
) -> web.StreamResponse | None:
    """Handle SPA / HMR fallback for non-HolyClauder paths (and root ``vite-hmr`` WS).

    Returns ``None`` when the route is router-owned (unless it is a root HMR
    WebSocket upgrade) or when no preview context (``Referer`` /
    ``hg_preview_port`` cookie) is present.
    """
    allow_root_ws = is_root_hmr_websocket(request)
    if not allow_root_ws and is_router_owned_path(request.raw_path):
        return None

    port, invalid_preview_referer = resolve_fallback_preview_port(request)
    if invalid_preview_referer:
        return web.Response(status=400, text="Invalid preview port\n")
    if port is None:
        return None

    if preview_service.is_reserved_port(port):
        return web.Response(status=403, text="Preview port is reserved\n")

    app = await preview_service.lookup_app(port)
    if app is None:
        return web.Response(status=404, text="Not Found\n")

    upstream_path = request.raw_path
    if not upstream_path.startswith("/"):
        return web.Response(status=400, text="Invalid preview path\n")

    if session is None:
        return web.Response(status=502, text="Bad Gateway\n")

    if is_websocket_upgrade(request):
        return await proxy_preview_websocket(
            session,
            request,
            preview_service=preview_service,
            app=app,
            preview_port=port,
            upstream_path=upstream_path,
            expected_credentials=expected_credentials,
            logger=logger,
        )
    return await proxy_preview_http(
        session,
        request,
        preview_service=preview_service,
        app=app,
        preview_port=port,
        upstream_path=upstream_path,
        expected_credentials=expected_credentials,
        logger=logger,
    )
