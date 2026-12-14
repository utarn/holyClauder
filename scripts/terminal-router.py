#!/usr/bin/env python3
# ==============================================================================
# HolyClauder — terminal router
#
# ttyd serves exactly one command per process, so HolyClauder runs two ttyd
# instances on loopback and exposes a single public port:
#
#   0.0.0.0:7681 (this router)
#     /                   -> Variant A Dashboard HTML (after authentication)
#     /studio             -> Split-screen Agent (/claude) & live Preview workspace
#     /files              -> Lightweight workspace file browser & .env editor
#     /api/files/*        -> Workspace-contained file & .env API endpoints
#     /api/apps           -> Active in-container & sibling Docker web apps
#     /api/projects       -> Workspace project status & checkpoint metadata
#     /api/checkpoints/*  -> Git-backed Time Machine checkpoint endpoints
#     /shell[/...]        -> 127.0.0.1:7682  ttyd -b /shell bash -l
#     /claude[/...]          -> 127.0.0.1:7683  ttyd -b /claude  holyclauder-claude (per-project tmux sessions)
#     /database[/...]     -> pgadmin:80       pgAdmin 4 (server mode, SCRIPT_NAME)
#     /preview/<port>/... -> Streaming HTTP/WS preview proxy (in-container & sibling)
#
# Every request is authenticated here with HTTP Basic auth (username empty,
# password TTYD_PASSWORD) before it is proxied. Each ttyd keeps its own
# credential as defense in depth. The original Host and Origin headers are
# preserved so ttyd's --check-origin WebSocket guard keeps working behind the
# router. WebSocket upgrades are proxied frame by frame.
# ==============================================================================
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import sys
from typing import Any, Callable, Optional

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from aiohttp import ClientSession, ClientTimeout, web
from multidict import CIMultiDict

from holyclauder_router.apps import AppsService
from holyclauder_router.browser import (
    build_browser_surface_url,
    create_browser_app,
    navigate_remote_browser,
)
from holyclauder_router.browser_picker import create_browser_picker_app
from holyclauder_router.config import (
    BROWSER_MODE_LOCAL,
    BROWSER_MODE_OFF,
    PGADMIN_PREFIX,
    WWW_AUTHENTICATE,
    RouterConfig,
    load_password,
)
from holyclauder_router.proxy import (
    HOP_BY_HOP,
    PGADMIN_HEADER_OVERRIDES,
    REQUEST_EXCLUDE,
    RESPONSE_EXCLUDE,
    WS_EXCLUDE,
    forward_request_headers,
    forward_websocket_headers,
    is_websocket_upgrade,
    pgadmin_headers,
    proxy_websocket as _proxy_websocket,
    websocket_protocols,
)
from holyclauder_router.dashboard import render_dashboard_html
from holyclauder_router.files import (
    MAX_TEXT_FILE_BYTES,
    MAX_ZIP_BYTES,
    handle_files_api_request,
)
from holyclauder_router.files_ui import render_files_html
from holyclauder_router.studio import render_studio_html
from holyclauder_router.preview import (
    PREVIEW_RESERVED_PORTS,
    PreviewService,
    handle_preview_fallback_request,
    handle_preview_request,
    is_root_hmr_websocket,
)
from holyclauder_router.projects import (
    handle_checkpoints_api_request,
    handle_projects_api_request,
)
from holyclauder_router.routing import (
    is_apps_api_path,
    is_browser_open_api_path,
    is_checkpoints_api_path,
    is_dashboard_path,
    is_files_api_path,
    is_files_page_path,
    is_preview_path,
    is_projects_api_path,
    is_router_owned_path,
    is_status_api_path,
    is_studio_page_path,
    is_upload_path,
    resolve_proxy_route,
    upload_target_for_path,
)
from holyclauder_router.security import (
    CsrfError,
    expected_basic_credentials,
    is_request_authenticated,
    validate_mutating_request,
)
from holyclauder_router.status import StatusService
from holyclauder_router.uploads import (
    MAX_UPLOAD_FILE_BYTES,
    MAX_UPLOAD_REQUEST_BYTES,
    handle_upload_request,
)
from terminal_router_html import is_terminal_index, rewrite_response

LOGGER = logging.getLogger("terminal-router")

CONFIG = RouterConfig.from_env()

SHELL_BACKEND = CONFIG.shell_backend
CLAUDE_BACKEND = CONFIG.claude_backend
# pgAdmin is a sibling container on the `holyclauder` bridge network. It is
# never published to the host; the authenticated router is the only way in.
PGADMIN_BACKEND = CONFIG.pgadmin_backend

LISTEN_HOST = CONFIG.listen_host
LISTEN_PORT = CONFIG.listen_port

EXPECTED_CREDENTIALS = expected_basic_credentials(CONFIG.password)


def _reserved_ports_for(config: RouterConfig) -> frozenset[int]:
    """Union of static preview reservations and the configured browser/router ports.

    ``config.reserved_app_ports`` tracks ``HOLYCLAUDER_BROWSER_*`` overrides,
    a custom ``HOLYCLAUDER_BROWSER_BACKEND`` port, and the router listener. The
    static ``PREVIEW_RESERVED_PORTS`` set remains as defense in depth for the
    well-known core/browser defaults.
    """
    return PREVIEW_RESERVED_PORTS | config.reserved_app_ports


def _password() -> bytes:
    return load_password()


def is_authenticated(request: web.Request) -> bool:
    """Validate an HTTP Basic credential exactly like ttyd's ``-c :password``."""
    return is_request_authenticated(request, EXPECTED_CREDENTIALS)


def route(raw_path: str) -> Optional[tuple[str, str]]:
    """Map a request path (including query string) to a backend and target URL.

    ``raw_path`` is the encoded request target, e.g. ``/claude/ws?arg=x``.
    """
    return resolve_proxy_route(
        raw_path,
        shell_backend=SHELL_BACKEND,
        claude_backend=CLAUDE_BACKEND,
        pgadmin_backend=PGADMIN_BACKEND,
    )


async def proxy_http(
    session: ClientSession, request: web.Request, backend: str, target: str
) -> web.StreamResponse:
    url = backend + target
    body = await request.read()
    headers = forward_request_headers(request)
    app = getattr(request, "app", None)
    cfg = app.get("config") if hasattr(app, "get") else None
    pgadmin_backend = (
        cfg.pgadmin_backend
        if cfg is not None and cfg is not CONFIG
        else PGADMIN_BACKEND
    )
    pgadmin_prefix = cfg.pgadmin_prefix if cfg is not None else PGADMIN_PREFIX
    if backend == pgadmin_backend:
        headers = pgadmin_headers(request, headers, prefix=pgadmin_prefix)
    index_request = is_terminal_index(request.method, target)
    if index_request:
        # The client may accept gzip, but the index must reach us uncompressed
        # so the keyboard toggle can be injected. Strip its header and tell
        # aiohttp not to add its own default Accept-Encoding.
        headers = {
            name: value
            for name, value in headers.items()
            if name.lower() != "accept-encoding"
        }

    try:
        async with session.request(
            request.method,
            url,
            headers=headers,
            data=body,
            allow_redirects=False,
            skip_auto_headers=("Accept-Encoding",) if index_request else (),
        ) as upstream:
            response_headers = CIMultiDict()
            for name, value in upstream.headers.items():
                if name.lower() in RESPONSE_EXCLUDE:
                    continue
                response_headers.add(name, value)
            payload = await upstream.read()
            payload, encoding_removed = rewrite_response(
                request.method,
                target,
                payload,
                upstream.headers.get("Content-Type", ""),
                upstream.headers.get("Content-Encoding", ""),
            )
            if encoding_removed and "Content-Encoding" in response_headers:
                del response_headers["Content-Encoding"]
            return web.Response(
                status=upstream.status,
                headers=response_headers,
                body=payload,
            )
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - surface as 502 to the client
        LOGGER.warning("upstream %s failed: %s", url, error)
        return web.Response(status=502, text="Bad Gateway\n")


async def proxy_websocket(
    session: ClientSession, request: web.Request, backend: str, target: str
) -> web.StreamResponse:
    return await _proxy_websocket(
        session, request, backend, target, logger=LOGGER
    )


def _get_apps_service(app: object) -> AppsService:
    service = app.get("apps_service") if hasattr(app, "get") else None
    if service is not None:
        return service
    cfg = app.get("config") if hasattr(app, "get") else None
    effective_cfg = cfg if cfg is not None else CONFIG
    return AppsService(
        workspace_root=effective_cfg.workspace_root,
        router_port=effective_cfg.listen_port,
        reserved_ports=effective_cfg.reserved_app_ports,
    )


# ASCII decimal digits only: ``[0-9]`` rejects ``+``, ``_``, signs,
# surrounding whitespace, and non-ASCII/fullwidth digits that ``int()`` would
# otherwise accept.
_STUDIO_PORT_DIGITS = re.compile(r"[0-9]{1,5}")


def _parse_studio_port(raw_port: object) -> int | None:
    """Parse a Studio ``?port=`` value strictly (ASCII digits, 1..65535)."""
    if not isinstance(raw_port, str):
        return None
    if _STUDIO_PORT_DIGITS.fullmatch(raw_port) is None:
        return None
    port = int(raw_port, 10)
    if not (1 <= port <= 65535):
        return None
    return port


async def _studio_agent_cwd(
    app: object, request: web.Request, reserved_ports: frozenset[int]
) -> str | None:
    """Resolve the Studio agent directory for the requested app port.

    Absent, malformed, reserved, unknown, filtered, or failed lookups return
    ``None`` so the renderer keeps the default ``/claude/`` workspace session.
    The detection service's filtered inventory already excludes non-workspace
    apps and reserved ports; the explicit checks here are defense in depth.
    """
    port = _parse_studio_port(request.query.get("port"))
    if port is None or port in reserved_ports:
        return None
    try:
        target = await _get_apps_service(app).find_app_by_port(port)
    except Exception:  # noqa: BLE001 - a detection failure must not break Studio
        LOGGER.warning("studio app lookup for port %s failed", port)
        return None
    return getattr(target, "agent_cwd", None) if target is not None else None


def _get_preview_service(app: object) -> PreviewService:
    service = app.get("preview_service") if hasattr(app, "get") else None
    if service is not None:
        return service
    cfg = app.get("config") if hasattr(app, "get") else None
    effective_cfg = cfg if cfg is not None else CONFIG
    apps_service = app.get("apps_service") if hasattr(app, "get") else None
    if apps_service is None:
        apps_service = AppsService(
            workspace_root=effective_cfg.workspace_root,
            router_port=effective_cfg.listen_port,
            reserved_ports=effective_cfg.reserved_app_ports,
        )
    return PreviewService(
        apps_service,
        router_port=effective_cfg.listen_port,
        reserved_ports=_reserved_ports_for(effective_cfg),
    )


async def handle(request: web.Request) -> web.StreamResponse:
    app = getattr(request, "app", None)
    expected_credentials = (
        app.get("expected_credentials")
        if hasattr(app, "get")
        else None
    )
    authenticated = (
        is_request_authenticated(request, expected_credentials)
        if expected_credentials is not None
        else is_authenticated(request)
    )
    if not authenticated:
        return web.Response(
            status=401,
            headers={"WWW-Authenticate": WWW_AUTHENTICATE},
            text="401: Unauthorized\n",
        )

    if is_status_api_path(request.raw_path):
        method = request.method.upper()
        if method == "GET":
            status_service = (
                app.get("status_service") if hasattr(app, "get") else None
            )
            if status_service is None:
                status_service = StatusService()
            refresh_raw = (request.query.get("refresh") or "").strip().lower()
            refresh = refresh_raw in ("1", "true", "yes")
            payload = await status_service.get_status(refresh=refresh)
            return web.json_response(
                payload,
                headers={"Cache-Control": "no-store"},
            )
        if method == "HEAD":
            return web.Response(
                status=200,
                body=b"",
                content_type="application/json",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        return web.Response(
            status=405,
            headers={"Allow": "GET, HEAD"},
            text="Method Not Allowed\n",
        )

    if is_apps_api_path(request.raw_path):
        method = request.method.upper()
        if method == "GET":
            cfg = app.get("config") if hasattr(app, "get") else None
            effective_cfg = cfg if cfg is not None else CONFIG
            apps_service = (
                app.get("apps_service") if hasattr(app, "get") else None
            )
            if apps_service is None:
                apps_service = AppsService(
                    workspace_root=effective_cfg.workspace_root,
                    router_port=effective_cfg.listen_port,
                    reserved_ports=effective_cfg.reserved_app_ports,
                )
            refresh_raw = (request.query.get("refresh") or "").strip().lower()
            refresh = refresh_raw in ("1", "true", "yes")
            payload = await apps_service.get_apps(refresh=refresh)
            body = dict(payload)
            body["browser_mode"] = effective_cfg.browser_mode
            return web.json_response(
                body,
                headers={"Cache-Control": "no-store"},
            )
        if method == "HEAD":
            return web.Response(
                status=200,
                body=b"",
                content_type="application/json",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        return web.Response(
            status=405,
            headers={"Allow": "GET, HEAD"},
            text="Method Not Allowed\n",
        )

    if is_browser_open_api_path(request.raw_path):
        method = request.method.upper()
        if method != "POST":
            return web.Response(
                status=405,
                headers={"Allow": "POST"},
                text="Method Not Allowed\n",
            )
        cfg = app.get("config") if hasattr(app, "get") else None
        effective_cfg = cfg if cfg is not None else CONFIG
        try:
            validate_mutating_request(request)
        except CsrfError as error:
            return web.json_response(
                {"ok": False, "error": "csrf", "detail": str(error)},
                status=403,
                headers={"Cache-Control": "no-store"},
            )
        if effective_cfg.browser_mode == BROWSER_MODE_OFF:
            return web.json_response(
                {"ok": False, "error": "disabled"},
                status=503,
                headers={"Cache-Control": "no-store"},
            )
        try:
            payload = await request.json()
        except (ValueError, json.JSONDecodeError):
            return web.json_response(
                {"ok": False, "error": "invalid_json"},
                status=400,
                headers={"Cache-Control": "no-store"},
            )
        raw_port = payload.get("port") if isinstance(payload, dict) else None
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            port = 0
        if not (1 <= port <= 65535):
            return web.json_response(
                {"ok": False, "error": "invalid_port"},
                status=400,
                headers={"Cache-Control": "no-store"},
            )
        target = await _get_apps_service(app).find_app_by_port(port)
        if target is None:
            return web.json_response(
                {"ok": False, "error": "not_found", "port": port},
                status=404,
                headers={"Cache-Control": "no-store"},
            )
        public_target = target.to_public_dict()
        if effective_cfg.browser_mode == BROWSER_MODE_LOCAL:
            # Local mode opens the app in the host browser. Return the same
            # server-derived direct URL that /api/apps exposes; never a
            # client-supplied URL, and never touch the CDP endpoint.
            direct_url = public_target.get("direct_url")
            return web.json_response(
                {
                    "ok": True,
                    "port": port,
                    "mode": BROWSER_MODE_LOCAL,
                    "direct_url": direct_url,
                    "app_url": direct_url,
                    "browser_source": public_target.get("browser_source"),
                    "navigated": False,
                },
                headers={"Cache-Control": "no-store"},
            )
        session = app.get("session") if hasattr(app, "get") else None
        navigated = await navigate_remote_browser(
            session,
            effective_cfg,
            str(public_target.get("browser_url") or ""),
            logger=LOGGER,
        )
        return web.json_response(
            {
                "ok": True,
                "port": port,
                "browser_url": build_browser_surface_url(request, effective_cfg),
                "app_url": public_target.get("browser_url"),
                "browser_source": public_target.get("browser_source"),
                "navigated": navigated,
            },
            headers={"Cache-Control": "no-store"},
        )

    if is_upload_path(request.raw_path):
        cfg = app.get("config") if hasattr(app, "get") else None
        effective_cfg = cfg if cfg is not None else CONFIG
        max_file_bytes = (
            app.get("max_upload_file_bytes", MAX_UPLOAD_FILE_BYTES)
            if hasattr(app, "get")
            else MAX_UPLOAD_FILE_BYTES
        )
        max_request_bytes = (
            app.get("max_upload_request_bytes", MAX_UPLOAD_REQUEST_BYTES)
            if hasattr(app, "get")
            else MAX_UPLOAD_REQUEST_BYTES
        )
        target = upload_target_for_path(request.raw_path) or "claude"
        return await handle_upload_request(
            request,
            target=target,
            workspace_root=effective_cfg.workspace_root,
            ttl_days=effective_cfg.upload_ttl_days,
            max_file_bytes=max_file_bytes,
            max_request_bytes=max_request_bytes,
        )

    if is_projects_api_path(request.raw_path):
        cfg = app.get("config") if hasattr(app, "get") else None
        effective_cfg = cfg if cfg is not None else CONFIG
        checkpoint_env = app.get("checkpoint_env") if hasattr(app, "get") else None
        return await handle_projects_api_request(
            request,
            workspace_root=effective_cfg.workspace_root,
            env=checkpoint_env,
        )

    if is_checkpoints_api_path(request.raw_path):
        cfg = app.get("config") if hasattr(app, "get") else None
        effective_cfg = cfg if cfg is not None else CONFIG
        project_locks = app.get("project_locks") if hasattr(app, "get") else None
        checkpoint_env = app.get("checkpoint_env") if hasattr(app, "get") else None
        return await handle_checkpoints_api_request(
            request,
            workspace_root=effective_cfg.workspace_root,
            project_locks=project_locks,
            env=checkpoint_env,
        )

    if is_files_api_path(request.raw_path):
        cfg = app.get("config") if hasattr(app, "get") else None
        effective_cfg = cfg if cfg is not None else CONFIG
        max_file_bytes = (
            app.get("max_upload_file_bytes", MAX_UPLOAD_FILE_BYTES)
            if hasattr(app, "get")
            else MAX_UPLOAD_FILE_BYTES
        )
        max_request_bytes = (
            app.get("max_upload_request_bytes", MAX_UPLOAD_REQUEST_BYTES)
            if hasattr(app, "get")
            else MAX_UPLOAD_REQUEST_BYTES
        )
        max_text_bytes = (
            app.get("max_text_file_bytes", MAX_TEXT_FILE_BYTES)
            if hasattr(app, "get")
            else MAX_TEXT_FILE_BYTES
        )
        max_zip_bytes = (
            app.get("max_zip_bytes", MAX_ZIP_BYTES)
            if hasattr(app, "get")
            else MAX_ZIP_BYTES
        )
        zip_temp_dir = app.get("zip_temp_dir") if hasattr(app, "get") else None
        return await handle_files_api_request(
            request,
            workspace_root=effective_cfg.workspace_root,
            max_file_bytes=max_file_bytes,
            max_request_bytes=max_request_bytes,
            max_text_bytes=max_text_bytes,
            max_zip_bytes=max_zip_bytes,
            zip_temp_dir=zip_temp_dir,
        )

    if is_files_page_path(request.raw_path):
        method = request.method.upper()
        if method == "GET":
            return web.Response(
                status=200,
                text=render_files_html(),
                content_type="text/html",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        if method == "HEAD":
            return web.Response(
                status=200,
                body=b"",
                content_type="text/html",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        return web.Response(
            status=405,
            headers={"Allow": "GET, HEAD"},
            text="Method Not Allowed\n",
        )

    if is_studio_page_path(request.raw_path):
        method = request.method.upper()
        if method == "GET":
            cfg = app.get("config") if hasattr(app, "get") else None
            effective_cfg = cfg if cfg is not None else CONFIG
            reserved_ports = _reserved_ports_for(effective_cfg)
            agent_cwd = await _studio_agent_cwd(app, request, reserved_ports)
            return web.Response(
                status=200,
                text=render_studio_html(
                    reserved_ports=reserved_ports,
                    browser_url=build_browser_surface_url(
                        request, effective_cfg
                    ),
                    browser_mode=effective_cfg.browser_mode,
                    agent_cwd=agent_cwd,
                ),
                content_type="text/html",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        if method == "HEAD":
            return web.Response(
                status=200,
                body=b"",
                content_type="text/html",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        return web.Response(
            status=405,
            headers={"Allow": "GET, HEAD"},
            text="Method Not Allowed\n",
        )

    effective_expected_creds = (
        expected_credentials
        if expected_credentials is not None
        else EXPECTED_CREDENTIALS
    )

    if is_preview_path(request.raw_path):
        session = app.get("session") if hasattr(app, "get") else None
        return await handle_preview_request(
            session,
            request,
            preview_service=_get_preview_service(app),
            expected_credentials=effective_expected_creds,
            logger=LOGGER,
        )

    if is_root_hmr_websocket(request):
        session = app.get("session") if hasattr(app, "get") else None
        hmr_response = await handle_preview_fallback_request(
            session,
            request,
            preview_service=_get_preview_service(app),
            expected_credentials=effective_expected_creds,
            logger=LOGGER,
        )
        if hmr_response is not None:
            return hmr_response

    if is_dashboard_path(request.raw_path):
        method = request.method.upper()
        if method == "GET":
            cfg = app.get("config") if hasattr(app, "get") else None
            effective_cfg = cfg if cfg is not None else CONFIG
            return web.Response(
                status=200,
                text=render_dashboard_html(
                    reserved_ports=_reserved_ports_for(effective_cfg),
                    browser_url=build_browser_surface_url(
                        request, effective_cfg
                    ),
                    browser_mode=effective_cfg.browser_mode,
                ),
                content_type="text/html",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        if method == "HEAD":
            return web.Response(
                status=200,
                body=b"",
                content_type="text/html",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )
        return web.Response(
            status=405,
            headers={"Allow": "GET, HEAD"},
            text="Method Not Allowed\n",
        )

    cfg = app.get("config") if hasattr(app, "get") else None
    if cfg is not None and cfg is not CONFIG:
        destination = resolve_proxy_route(
            request.raw_path,
            shell_backend=cfg.shell_backend,
            claude_backend=cfg.claude_backend,
            pgadmin_backend=cfg.pgadmin_backend,
        )
    else:
        destination = route(request.raw_path)
    if destination is None:
        if not is_router_owned_path(request.raw_path):
            session = request.app.get("session") if hasattr(request.app, "get") else None
            if session is not None:
                fallback_response = await handle_preview_fallback_request(
                    session,
                    request,
                    preview_service=_get_preview_service(app),
                    expected_credentials=effective_expected_creds,
                    logger=LOGGER,
                )
                if fallback_response is not None:
                    return fallback_response
        return web.Response(status=404, text="Not Found\n")

    backend, target = destination
    session = request.app["session"]
    if is_websocket_upgrade(request):
        return await proxy_websocket(session, request, backend, target)
    return await proxy_http(session, request, backend, target)


async def session_startup(app: web.Application) -> None:
    app["session"] = ClientSession(
        auto_decompress=False,
        timeout=ClientTimeout(total=None, connect=10, sock_connect=10),
    )


async def session_cleanup(app: web.Application) -> None:
    await app["session"].close()


def create_app(
    config: RouterConfig | None = None,
    *,
    status_service: StatusService | None = None,
    apps_service: AppsService | None = None,
    preview_service: PreviewService | None = None,
) -> web.Application:
    effective_config = config or CONFIG
    app = web.Application(client_max_size=16 * 1024 * 1024)
    app["config"] = effective_config
    app["expected_credentials"] = expected_basic_credentials(
        effective_config.password
    )
    app["status_service"] = status_service or StatusService()
    resolved_apps_service = apps_service or AppsService(
        workspace_root=effective_config.workspace_root,
        router_port=effective_config.listen_port,
        reserved_ports=effective_config.reserved_app_ports,
    )
    app["apps_service"] = resolved_apps_service
    app["preview_service"] = preview_service or PreviewService(
        resolved_apps_service,
        router_port=effective_config.listen_port,
        reserved_ports=_reserved_ports_for(effective_config),
    )
    app["project_locks"] = {}
    app.router.add_route("*", "/{tail:.*}", handle)
    app.on_startup.append(session_startup)
    app.on_cleanup.append(session_cleanup)
    return app


async def start_browser_surface(
    config: RouterConfig,
    *,
    app_factory: Callable[..., web.Application] = create_browser_app,
    runner_factory: Callable[..., Any] | None = None,
    site_factory: Callable[..., Any] | None = None,
) -> Optional[web.AppRunner]:
    """Start the optional browser-surface listener, tolerating bind failures.

    ``serve`` starts the main router listener first. If this dedicated listener
    cannot bind (for example, its container port collides with the router
    port), the router logs a warning and keeps serving, so ``/api/apps`` and
    every other route remain reachable; only the browser surface is unavailable.
    """
    # Resolve the aiohttp classes lazily so importing this module never touches
    # attributes that a lightweight test harness may not stub.
    if runner_factory is None:
        runner_factory = web.AppRunner
    if site_factory is None:
        site_factory = web.TCPSite
    runner: Optional[web.AppRunner] = None
    try:
        runner = runner_factory(app_factory(config), access_log=None)
        await runner.setup()
        await site_factory(
            runner, config.browser_listen_host, config.browser_listen_port
        ).start()
    except (OSError, RuntimeError) as error:
        LOGGER.warning(
            "browser surface unavailable on %s:%s (%s); continuing without it",
            config.browser_listen_host,
            config.browser_listen_port,
            error,
        )
        if runner is not None:
            try:
                await runner.cleanup()
            except (OSError, RuntimeError):
                LOGGER.debug("browser surface cleanup failed", exc_info=True)
        return None
    LOGGER.info(
        "browser surface listening on %s:%s (mode=%s backend=%s)",
        config.browser_listen_host,
        config.browser_listen_port,
        config.browser_mode,
        config.browser_backend,
    )
    return runner


async def start_browser_picker(
    config: RouterConfig,
    apps_service: AppsService,
    *,
    host: str = "127.0.0.1",
    app_factory: Callable[..., web.Application] = create_browser_picker_app,
    runner_factory: Callable[..., Any] | None = None,
    site_factory: Callable[..., Any] | None = None,
) -> Optional[web.AppRunner]:
    """Start the loopback-only Chromium start-page picker.

    The listener binds container loopback only and is never published. Only
    ``remote`` mode starts it: ``local`` and ``off`` leave the port unbound.
    A bind failure is contained like the browser surface: the router keeps
    serving and Chromium simply falls back to its normal start page.
    """
    if not config.browser_runtime_enabled:
        LOGGER.info(
            "browser picker not started (mode=%s); %s:%s stays unbound",
            config.browser_mode,
            host,
            config.browser_picker_port,
        )
        return None
    if runner_factory is None:
        runner_factory = web.AppRunner
    if site_factory is None:
        site_factory = web.TCPSite
    runner: Optional[web.AppRunner] = None
    try:
        runner = runner_factory(
            app_factory(
                apps_service,
                browser_enabled=config.browser_runtime_enabled,
            ),
            access_log=None,
        )
        await runner.setup()
        await site_factory(runner, host, config.browser_picker_port).start()
    except (OSError, RuntimeError) as error:
        LOGGER.warning(
            "browser picker unavailable on %s:%s (%s); continuing without it",
            host,
            config.browser_picker_port,
            error,
        )
        if runner is not None:
            try:
                await runner.cleanup()
            except (OSError, RuntimeError):
                LOGGER.debug("browser picker cleanup failed", exc_info=True)
        return None
    LOGGER.info(
        "browser picker listening on %s:%s (mode=%s)",
        host,
        config.browser_picker_port,
        config.browser_mode,
    )
    return runner


async def serve() -> None:
    """Run the authenticated terminal router, picker, and browser surface."""
    router_app = create_app()
    runner = web.AppRunner(router_app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, LISTEN_HOST, LISTEN_PORT).start()
    LOGGER.info(
        "listening on %s:%s (shell=%s, claude=%s, database=%s)",
        LISTEN_HOST,
        LISTEN_PORT,
        SHELL_BACKEND,
        CLAUDE_BACKEND,
        PGADMIN_BACKEND,
    )

    # The browser surface is a dedicated listener so noVNC is proxied at the
    # origin root (no subpath rewriting). It stays reachable when the browser is
    # disabled so it can explain the disabled state; it never binds the VNC,
    # noVNC, or CDP ports itself. A bind failure here must not take the whole
    # router down, so it is caught and reported as a warning.
    browser_runner: Optional[web.AppRunner] = None
    picker_runner: Optional[web.AppRunner] = None

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed_signals: list[signal.Signals] = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
            installed_signals.append(sig)
        except (NotImplementedError, RuntimeError):
            LOGGER.debug("signal handler for %s is unavailable", sig)

    try:
        picker_runner = await start_browser_picker(
            CONFIG, router_app["apps_service"]
        )
        browser_runner = await start_browser_surface(CONFIG)
        await stop_event.wait()
    finally:
        for sig in installed_signals:
            try:
                loop.remove_signal_handler(sig)
            except (NotImplementedError, RuntimeError):
                pass
        if picker_runner is not None:
            await picker_runner.cleanup()
        if browser_runner is not None:
            await browser_runner.cleanup()
        await runner.cleanup()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="[terminal-router] %(levelname)s %(message)s",
    )
    asyncio.run(serve())


if __name__ == "__main__":
    main()
