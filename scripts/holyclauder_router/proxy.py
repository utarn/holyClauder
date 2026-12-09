"""HTTP/WebSocket proxy header rules and WebSocket framing helpers."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from .config import PGADMIN_PREFIX

# Hop-by-hop headers must not be forwarded by an HTTP proxy.
HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)
REQUEST_EXCLUDE = HOP_BY_HOP | {"content-length"}
RESPONSE_EXCLUDE = HOP_BY_HOP | {"content-length"}

# Headers the WebSocket client session generates itself.
WS_EXCLUDE = HOP_BY_HOP | {
    "content-length",
    "sec-websocket-key",
    "sec-websocket-version",
    "sec-websocket-extensions",
    "sec-websocket-protocol",
}

# pgAdmin trusts these upstream headers unconditionally, so the router must
# overwrite (never forward) any client-supplied value. X-Script-Name and
# SCRIPT_NAME must agree, and the path must stay prefixed for Gunicorn.
PGADMIN_HEADER_OVERRIDES = frozenset(
    {
        "x-script-name",
        "x-scheme",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-port",
        "x-forwarded-prefix",
        "x-forwarded-proto",
    }
)


def forward_request_headers(request: Any) -> dict[str, str]:
    headers: dict[str, str] = {}
    for name, value in request.headers.items():
        if name.lower() in REQUEST_EXCLUDE:
            continue
        headers[name] = value
    return headers


def pgadmin_headers(
    request: Any,
    headers: dict[str, str],
    *,
    prefix: str = PGADMIN_PREFIX,
) -> dict[str, str]:
    """Add the subpath/reverse-proxy contract pgAdmin expects."""
    for name in list(headers):
        if name.lower() in PGADMIN_HEADER_OVERRIDES:
            del headers[name]
    headers["X-Script-Name"] = prefix
    headers["X-Scheme"] = request.scheme
    headers["X-Forwarded-Proto"] = request.scheme
    if request.remote:
        headers["X-Forwarded-For"] = request.remote
    host = request.headers.get("Host", "")
    _, _, port = host.rpartition(":")
    if port.isdigit():
        headers["X-Forwarded-Port"] = port
    return headers


def forward_websocket_headers(request: Any) -> dict[str, str]:
    headers: dict[str, str] = {}
    for name, value in request.headers.items():
        if name.lower() in WS_EXCLUDE:
            continue
        headers[name] = value
    return headers


def websocket_protocols(request: Any) -> list[str]:
    value = request.headers.get("Sec-WebSocket-Protocol", "")
    return [item.strip() for item in value.split(",") if item.strip()]


def is_websocket_upgrade(request: Any) -> bool:
    upgrade = request.headers.get("Upgrade", "").lower()
    connection = request.headers.get("Connection", "").lower()
    return upgrade == "websocket" and "upgrade" in connection


async def proxy_websocket(
    session: Any,
    request: Any,
    backend: str,
    target: str,
    *,
    logger: logging.Logger | None = None,
) -> Any:
    """Proxy a WebSocket connection frame by frame to an upstream backend."""
    from aiohttp import WSMsgType, web

    log = logger or logging.getLogger("terminal-router")
    ws_url = "ws://" + backend.split("://", 1)[1] + target
    protocols = websocket_protocols(request)
    headers = forward_websocket_headers(request)

    try:
        upstream = await session.ws_connect(
            ws_url,
            headers=headers,
            protocols=protocols,
            max_msg_size=0,
            autoping=True,
            compress=0,
        )
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - surface as 502 to the client
        log.warning("websocket upstream %s failed: %s", ws_url, error)
        return web.Response(status=502, text="Bad Gateway\n")

    downstream = web.WebSocketResponse(
        protocols=protocols, max_msg_size=0, autoping=True, compress=True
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
                log.debug("websocket pump ended with %r", exception)
    finally:
        await downstream.close()
        await upstream.close()
    return downstream
