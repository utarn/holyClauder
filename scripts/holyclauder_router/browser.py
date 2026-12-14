"""Authenticated browser surface: proxy noVNC at the origin root.

The remote browser is a real Chromium process on an Xvfb display inside the
``holyclauder`` container. x11vnc and websockify/noVNC bind loopback only. The
terminal router exposes this module on a dedicated container listener (mapped
to a configurable loopback host port) so noVNC is served at the origin root:

    http://<host>:<HOLYCLAUDER_BROWSER_PORT>/          -> /usr/share/novnc/
    ws://<host>:<HOLYCLAUDER_BROWSER_PORT>/websockify  -> noVNC -> x11vnc

Every HTTP and WebSocket request is authenticated with the router's HTTP Basic
credential. The router's own ``Authorization`` header is stripped before the
upstream noVNC request while app-level ``Bearer``/custom headers are preserved.

A disabled browser (``HOLYCLAUDER_BROWSER_ENABLED=0``) does not start Chromium
or bind the VNC/noVNC/CDP ports. The surface stays reachable solely to return a
clear 503 explaining how to enable it. In ``local`` mode the surface stays up
too, returning a 503 that explains the browser lives on the host instead.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional
from urllib.parse import quote, urlsplit

try:
    import aiohttp
    from aiohttp import ClientSession, ClientTimeout, WSMsgType, web
except ImportError:  # pragma: no cover - aiohttp is pinned in the runtime image
    aiohttp = None  # type: ignore[assignment]
    ClientSession = Any  # type: ignore[assignment,misc]
    ClientTimeout = Any  # type: ignore[assignment,misc]
    WSMsgType = Any  # type: ignore[assignment,misc]
    web = Any  # type: ignore[assignment,misc]

try:
    from multidict import CIMultiDict
except ImportError:  # pragma: no cover - multidict ships with aiohttp
    CIMultiDict = None  # type: ignore[assignment,misc]

from .config import (
    BROWSER_MODE_LOCAL,
    BROWSER_MODE_OFF,
    WWW_AUTHENTICATE,
    RouterConfig,
)
from .proxy import (
    REQUEST_EXCLUDE,
    RESPONSE_EXCLUDE,
    WS_EXCLUDE,
    is_websocket_upgrade,
    websocket_protocols,
)
from .security import (
    expected_basic_credentials,
    is_request_authenticated,
    verify_basic_auth,
)

LOGGER = logging.getLogger("terminal-router")

BROWSER_DISABLED_MESSAGE = (
    "Remote browser is disabled.\n"
    "Set HOLYCLAUDER_BROWSER_ENABLED=1 in .env and restart the stack "
    "(docker compose up -d) to enable Chromium and noVNC.\n"
)

BROWSER_LOCAL_MODE_MESSAGE = (
    "Remote browser is not used in local mode.\n"
    "Open apps in your own browser at http://127.0.0.1:<port>. "
    "To enable the in-container browser, set "
    "HOLYCLAUDER_BROWSER_MODE=remote and restart the stack "
    "(docker compose up -d).\n"
)

BROWSER_UNAVAILABLE_MESSAGE = (
    "Remote browser is not running.\n"
    "The terminal-browser service (Xvfb/Chromium/noVNC) is unavailable. "
    "Check the container logs for terminal-browser errors and retry.\n"
)


def browser_reserved_ports(config: RouterConfig) -> frozenset[int]:
    """Return the browser stack ports that the Preview route must never proxy."""
    return config.browser_reserved_ports


def browser_surface_url(
    host_header: str, host_port: int, scheme: str = "http"
) -> str:
    """Build the host-facing authenticated browser URL from a request Host.

    The session's request host is reused (a tunnel or LAN hostname keeps
    working) while the port switches to the configured published browser port.
    ``scheme`` defaults to ``http`` and only ``https`` is honored as an
    alternative.
    """
    raw = (host_header or "").strip()
    try:
        hostname = urlsplit("//" + raw).hostname if raw else None
    except ValueError:
        hostname = None
    effective_host = hostname or "127.0.0.1"
    if ":" in effective_host and not effective_host.startswith("["):
        effective_host = f"[{effective_host}]"
    effective_scheme = "https" if str(scheme).strip().lower() == "https" else "http"
    return f"{effective_scheme}://{effective_host}:{host_port}/"


def _request_scheme(request: Any) -> str:
    """Return ``https`` when the request or a proxy forwarded HTTPS."""
    headers = getattr(request, "headers", None)
    forwarded = ""
    if headers is not None:
        try:
            forwarded = str(headers.get("X-Forwarded-Proto", "") or "")
        except AttributeError:
            forwarded = ""
    candidate = forwarded.split(",")[0].strip().lower()
    if candidate in ("http", "https"):
        return candidate
    scheme = str(getattr(request, "scheme", "") or "").strip().lower()
    return "https" if scheme == "https" else "http"


def build_browser_surface_url(request: Any, config: RouterConfig) -> str:
    """Derive the published browser-surface URL for a Dashboard/Studio link."""
    host_header = str(getattr(request, "host", "") or "127.0.0.1")
    return browser_surface_url(
        host_header,
        config.browser_host_port,
        scheme=_request_scheme(request),
    )


async def navigate_remote_browser(
    session: ClientSession,
    config: RouterConfig,
    url: str,
    *,
    logger: logging.Logger | None = None,
) -> bool:
    """Ask the in-container Chromium to open *url* via its loopback CDP port.

    Only server-resolved native app URLs are passed here, never client input.
    Returns ``True`` when a new CDP target was accepted, ``False`` on any
    unavailable/disabled backend failure so callers can still open the surface.
    """
    log = logger or LOGGER
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    if session is None:
        return False
    cdp_url = (
        f"http://127.0.0.1:{config.browser_cdp_port}/json/new?"
        f"{quote(url, safe='')}"
    )
    try:
        async with session.put(
            cdp_url, timeout=ClientTimeout(total=5, connect=2)
        ) as response:
            if 200 <= response.status < 300:
                # Drain the small JSON target document to release the socket.
                await response.read()
                return True
            log.debug("CDP navigation returned HTTP %s", response.status)
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - optional enhancement
        log.debug("CDP navigation to %s failed: %s", url, error)
    return False


def _split_backend(backend: str) -> tuple[str, str, str]:
    parts = urlsplit(backend)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"invalid browser backend URL: {backend!r}")
    return parts.scheme, parts.netloc, parts.path.rstrip("/")


def _build_headers(
    request: Any,
    backend: str,
    expected_credentials: bytes | None,
    *,
    websocket: bool,
) -> dict[str, str]:
    """Copy request headers, dropping hop-by-hop and the router Basic credential."""
    exclude = WS_EXCLUDE if websocket else REQUEST_EXCLUDE
    _, authority, _ = _split_backend(backend)
    headers: dict[str, str] = {}
    for name, value in request.headers.items():
        lower = name.lower()
        if lower in exclude or lower == "host":
            continue
        if lower == "authorization" and expected_credentials is not None:
            if verify_basic_auth(value, expected_credentials):
                continue
        headers[name] = value
    headers["Host"] = authority
    headers["X-Forwarded-Proto"] = (
        "https" if getattr(request, "scheme", "http") == "https" else "http"
    )
    remote = getattr(request, "remote", None)
    if remote:
        headers["X-Forwarded-For"] = str(remote)
    return headers


def build_browser_request_headers(
    request: Any,
    backend: str,
    expected_credentials: bytes | None = None,
) -> dict[str, str]:
    """Build sanitized upstream HTTP headers for the browser surface."""
    return _build_headers(
        request,
        backend,
        expected_credentials,
        websocket=False,
    )


def build_browser_websocket_headers(
    request: Any,
    backend: str,
    expected_credentials: bytes | None = None,
) -> dict[str, str]:
    """Build sanitized upstream WebSocket headers for the browser surface."""
    return _build_headers(
        request,
        backend,
        expected_credentials,
        websocket=True,
    )


def _websocket_url(backend: str, raw_path: str) -> str:
    scheme, authority, base_path = _split_backend(backend)
    ws_scheme = "wss" if scheme == "https" else "ws"
    return f"{ws_scheme}://{authority}{base_path}{raw_path}"


async def proxy_browser_http(
    session: ClientSession,
    request: web.Request,
    *,
    backend: str,
    expected_credentials: bytes | None = None,
    logger: logging.Logger | None = None,
) -> web.StreamResponse:
    """Proxy an authenticated HTTP request to noVNC at the origin root."""
    log = logger or LOGGER
    try:
        scheme, authority, base_path = _split_backend(backend)
    except ValueError as error:
        log.warning("invalid browser backend: %s", error)
        return web.Response(status=503, text=BROWSER_UNAVAILABLE_MESSAGE)

    url = f"{scheme}://{authority}{base_path}{request.raw_path}"
    headers = build_browser_request_headers(
        request, backend, expected_credentials
    )
    has_accept_encoding = any(
        name.lower() == "accept-encoding" for name in request.headers
    )
    skip_auto_headers: tuple[str, ...] = (
        () if has_accept_encoding else ("Accept-Encoding",)
    )
    body = await request.read() if request.can_read_body else None

    try:
        async with session.request(
            request.method,
            url,
            headers=headers,
            data=body,
            allow_redirects=False,
            skip_auto_headers=skip_auto_headers,
        ) as upstream:
            response_headers = CIMultiDict()
            for name, value in upstream.headers.items():
                if name.lower() in RESPONSE_EXCLUDE:
                    continue
                response_headers.add(name, value)
            payload = await upstream.read()
            return web.Response(
                status=upstream.status,
                reason=upstream.reason,
                headers=response_headers,
                body=payload,
            )
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - surface as a clear 503
        log.warning("browser backend %s failed: %s", url, error)
        return web.Response(status=503, text=BROWSER_UNAVAILABLE_MESSAGE)


async def proxy_browser_websocket(
    session: ClientSession,
    request: web.Request,
    *,
    backend: str,
    expected_credentials: bytes | None = None,
    logger: logging.Logger | None = None,
) -> web.StreamResponse:
    """Proxy an authenticated noVNC WebSocket to the loopback websockify."""
    log = logger or LOGGER
    try:
        ws_url = _websocket_url(backend, request.raw_path)
    except ValueError as error:
        log.warning("invalid browser backend: %s", error)
        return web.Response(status=503, text=BROWSER_UNAVAILABLE_MESSAGE)

    client_protocols = websocket_protocols(request)
    headers = build_browser_websocket_headers(
        request, backend, expected_credentials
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
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - surface as a clear 503
        log.warning("browser websocket %s failed: %s", ws_url, error)
        return web.Response(status=503, text=BROWSER_UNAVAILABLE_MESSAGE)

    chosen_protocol = upstream.protocol
    downstream = web.WebSocketResponse(
        protocols=(chosen_protocol,) if chosen_protocol else (),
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
                log.debug("browser websocket pump ended with %r", exception)
    finally:
        await downstream.close()
        await upstream.close()
    return downstream


def _unauthorized() -> web.Response:
    return web.Response(
        status=401,
        headers={"WWW-Authenticate": WWW_AUTHENTICATE},
        text="401: Unauthorized\n",
    )


async def handle_browser_surface(request: web.Request) -> web.StreamResponse:
    """Authenticate and proxy one browser-surface HTTP or WebSocket request."""
    app = request.app
    expected_credentials = (
        app.get("expected_credentials") if hasattr(app, "get") else None
    )
    if expected_credentials is None or not is_request_authenticated(
        request, expected_credentials
    ):
        return _unauthorized()

    config: Optional[RouterConfig] = (
        app.get("config") if hasattr(app, "get") else None
    )
    if config is None:
        return web.Response(status=503, text=BROWSER_UNAVAILABLE_MESSAGE)
    if config.browser_mode == BROWSER_MODE_OFF:
        return web.Response(status=503, text=BROWSER_DISABLED_MESSAGE)
    if config.browser_mode == BROWSER_MODE_LOCAL:
        # No noVNC asset or WebSocket exists behind this listener in local
        # mode; every path (including /websockify) explains the state instead.
        return web.Response(status=503, text=BROWSER_LOCAL_MODE_MESSAGE)

    session = app.get("session") if hasattr(app, "get") else None
    if session is None:
        return web.Response(status=503, text=BROWSER_UNAVAILABLE_MESSAGE)

    if is_websocket_upgrade(request):
        return await proxy_browser_websocket(
            session,
            request,
            backend=config.browser_backend,
            expected_credentials=expected_credentials,
            logger=LOGGER,
        )
    return await proxy_browser_http(
        session,
        request,
        backend=config.browser_backend,
        expected_credentials=expected_credentials,
        logger=LOGGER,
    )


async def browser_session_startup(app: web.Application) -> None:
    # noVNC HTTP responses are small, but the /websockify VNC stream is
    # long-lived: never apply an aiohttp total timeout to it.
    app["session"] = ClientSession(
        auto_decompress=False,
        timeout=ClientTimeout(total=None, connect=10, sock_connect=10),
    )


async def browser_session_cleanup(app: web.Application) -> None:
    await app["session"].close()


def create_browser_app(
    config: RouterConfig | None = None,
    *,
    expected_credentials: bytes | None = None,
) -> web.Application:
    """Create the authenticated noVNC browser-surface aiohttp application."""
    effective_config = config or RouterConfig.from_env()
    app = web.Application(client_max_size=16 * 1024 * 1024)
    app["config"] = effective_config
    app["expected_credentials"] = (
        expected_credentials
        if expected_credentials is not None
        else expected_basic_credentials(effective_config.password)
    )
    app.router.add_route("*", "/{tail:.*}", handle_browser_surface)
    app.on_startup.append(browser_session_startup)
    app.on_cleanup.append(browser_session_cleanup)
    return app
