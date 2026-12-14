"""Tests for the authenticated noVNC browser surface and image contract."""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
import asyncio
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import yaml
from aiohttp import ClientSession, WSServerHandshakeError, WSMsgType, web
from multidict import CIMultiDict

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holyclauder_router.apps import AppsService, DetectedApp  # noqa: E402
from holyclauder_router.browser import (  # noqa: E402
    BROWSER_DISABLED_MESSAGE,
    BROWSER_UNAVAILABLE_MESSAGE,
    browser_reserved_ports,
    browser_surface_url,
    build_browser_request_headers,
    build_browser_surface_url,
    build_browser_websocket_headers,
    create_browser_app,
    navigate_remote_browser,
)
from holyclauder_router.browser_picker import (  # noqa: E402
    BROWSER_PICKER_MARKER,
    PICKER_ADDRESS_NORMALIZER_JS,
    create_browser_picker_app,
    render_browser_picker_html,
    request_is_private,
)
from holyclauder_router.i18n import UI_STRINGS  # noqa: E402
from holyclauder_router.config import (  # noqa: E402
    DEFAULT_BROWSER_DOWNLOAD_DIR,
    DEFAULT_BROWSER_HOST_PORT,
    DEFAULT_BROWSER_PICKER_PORT,
    DEFAULT_WORKSPACE_ROOT,
    RouterConfig,
)
from holyclauder_router.dashboard import render_dashboard_html  # noqa: E402
from holyclauder_router.preview import (  # noqa: E402
    PREVIEW_RESERVED_PORTS,
    PreviewService,
    is_reserved_preview_port,
)
from holyclauder_router.security import expected_basic_credentials  # noqa: E402
from holyclauder_router.studio import render_studio_html  # noqa: E402


def _load_terminal_router_module():
    previous_pw = os.environ.get("TTYD_PASSWORD")
    os.environ["TTYD_PASSWORD"] = "browser-pw"
    try:
        spec = importlib.util.spec_from_file_location(
            "terminal_router_browser_test",
            SCRIPTS_DIR / "terminal-router.py",
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if previous_pw is None:
            os.environ.pop("TTYD_PASSWORD", None)
        else:
            os.environ["TTYD_PASSWORD"] = previous_pw


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


class TestBrowserConfigAndHeaders(unittest.TestCase):
    def test_defaults_and_port_overrides(self) -> None:
        config = RouterConfig.from_env({"TTYD_PASSWORD": "pw"})
        self.assertEqual(config.browser_mode, "remote")
        self.assertTrue(config.browser_runtime_enabled)
        self.assertTrue(config.browser_affordances_visible)
        self.assertEqual(config.browser_listen_host, "0.0.0.0")
        self.assertEqual(config.browser_listen_port, 7684)
        self.assertEqual(config.browser_backend, "http://127.0.0.1:6080")
        self.assertEqual(config.browser_novnc_port, 6080)
        self.assertEqual(config.browser_vnc_port, 5900)
        self.assertEqual(config.browser_cdp_port, 9222)
        self.assertEqual(config.browser_display, ":99")
        self.assertEqual(config.browser_resolution, "1440x900x24")
        self.assertEqual(
            config.browser_profile_dir, "/home/dev/.config/holyclauder/browser"
        )
        self.assertEqual(
            config.browser_download_dir,
            "/workspace/.downloads",
        )

        custom = RouterConfig.from_env(
            {
                "TTYD_PASSWORD": "pw",
                "HOLYCLAUDER_BROWSER_NOVNC_PORT": "16080",
                "HOLYCLAUDER_BROWSER_VNC_PORT": "15900",
                "HOLYCLAUDER_BROWSER_CONTAINER_PORT": "17684",
                "HOLYCLAUDER_BROWSER_CDP_PORT": "19222",
                "HOLYCLAUDER_BROWSER_RESOLUTION": "1280x720x24",
            }
        )
        self.assertEqual(custom.browser_backend, "http://127.0.0.1:16080")
        self.assertEqual(custom.browser_novnc_port, 16080)
        self.assertEqual(custom.browser_vnc_port, 15900)
        self.assertEqual(custom.browser_listen_port, 17684)
        self.assertEqual(custom.browser_cdp_port, 19222)
        self.assertEqual(custom.browser_resolution, "1280x720x24")
        self.assertEqual(custom.browser_host_port, 27683)
        self.assertEqual(custom.browser_picker_port, 7685)

    def test_browser_mode_resolution_and_derived_flags(self) -> None:
        expected = {
            "remote": (True, True),
            "local": (False, True),
            "off": (False, False),
        }
        for mode, (runtime, affordances) in expected.items():
            with self.subTest(mode=mode):
                config = RouterConfig.from_env(
                    {
                        "TTYD_PASSWORD": "pw",
                        "HOLYCLAUDER_BROWSER_MODE": mode,
                    }
                )
                self.assertEqual(config.browser_mode, mode)
                self.assertIs(
                    config.browser_runtime_enabled, runtime, mode
                )
                self.assertIs(
                    config.browser_affordances_visible, affordances, mode
                )

    def test_browser_mode_precedence_matrix(self) -> None:
        cases = {
            # Unset/empty mode falls back to the legacy alias.
            (): "remote",
            (("HOLYCLAUDER_BROWSER_ENABLED", ""),): "remote",
            (("HOLYCLAUDER_BROWSER_ENABLED", "1"),): "remote",
            (("HOLYCLAUDER_BROWSER_ENABLED", "true"),): "remote",
            (("HOLYCLAUDER_BROWSER_ENABLED", "0"),): "off",
            (("HOLYCLAUDER_BROWSER_ENABLED", "FALSE"),): "off",
            (("HOLYCLAUDER_BROWSER_ENABLED", "no"),): "off",
            (("HOLYCLAUDER_BROWSER_ENABLED", "off"),): "off",
            (("HOLYCLAUDER_BROWSER_ENABLED", " 0 "),): "off",
            (("HOLYCLAUDER_BROWSER_ENABLED", " TRUE "),): "remote",
            (("HOLYCLAUDER_BROWSER_MODE", ""),): "remote",
            (
                ("HOLYCLAUDER_BROWSER_MODE", ""),
                ("HOLYCLAUDER_BROWSER_ENABLED", "0"),
            ): "off",
            # The mode wins when both are set.
            (("HOLYCLAUDER_BROWSER_MODE", "remote"),): "remote",
            (("HOLYCLAUDER_BROWSER_MODE", "local"),): "local",
            (("HOLYCLAUDER_BROWSER_MODE", "off"),): "off",
            # Case and surrounding whitespace are ignored.
            (("HOLYCLAUDER_BROWSER_MODE", "  LoCaL  "),): "local",
            (("HOLYCLAUDER_BROWSER_MODE", "OFF"),): "off",
            (
                ("HOLYCLAUDER_BROWSER_MODE", "local"),
                ("HOLYCLAUDER_BROWSER_ENABLED", "0"),
            ): "local",
            (
                ("HOLYCLAUDER_BROWSER_MODE", "remote"),
                ("HOLYCLAUDER_BROWSER_ENABLED", "0"),
            ): "remote",
            (
                ("HOLYCLAUDER_BROWSER_MODE", "off"),
                ("HOLYCLAUDER_BROWSER_ENABLED", "1"),
            ): "off",
        }
        for pairs, expected in cases.items():
            env = {"TTYD_PASSWORD": "pw", **dict(pairs)}
            with self.subTest(env=env, expected=expected):
                config = RouterConfig.from_env(env)
                self.assertEqual(config.browser_mode, expected)

    def test_unknown_browser_mode_warns_and_falls_back_to_legacy(self) -> None:
        with self.assertLogs("terminal-router", level="WARNING") as captured:
            config = RouterConfig.from_env(
                {
                    "TTYD_PASSWORD": "pw",
                    "HOLYCLAUDER_BROWSER_MODE": "sideways",
                }
            )
        self.assertEqual(config.browser_mode, "remote")
        self.assertTrue(
            any(
                "HOLYCLAUDER_BROWSER_MODE" in message
                for message in captured.output
            ),
            captured.output,
        )

        with self.assertLogs("terminal-router", level="WARNING"):
            disabled = RouterConfig.from_env(
                {
                    "TTYD_PASSWORD": "pw",
                    "HOLYCLAUDER_BROWSER_MODE": "sideways",
                    "HOLYCLAUDER_BROWSER_ENABLED": "0",
                }
            )
        self.assertEqual(disabled.browser_mode, "off")

        # A whitespace-only mode is empty, not unrecognized, and does not warn.
        with self.assertNoLogs("terminal-router", level="WARNING"):
            blank = RouterConfig.from_env(
                {
                    "TTYD_PASSWORD": "pw",
                    "HOLYCLAUDER_BROWSER_MODE": "   ",
                }
            )
        self.assertEqual(blank.browser_mode, "remote")

    def test_legacy_disable_parsing_is_explicit_and_defaults_enabled(self) -> None:
        for disabled in ("0", "false", "FALSE", "no", "off"):
            config = RouterConfig.from_env(
                {
                    "TTYD_PASSWORD": "pw",
                    "HOLYCLAUDER_BROWSER_ENABLED": disabled,
                }
            )
            self.assertEqual(config.browser_mode, "off", disabled)
        for enabled in ("1", "true", "yes", "on", ""):
            config = RouterConfig.from_env(
                {
                    "TTYD_PASSWORD": "pw",
                    "HOLYCLAUDER_BROWSER_ENABLED": enabled,
                }
            )
            self.assertEqual(config.browser_mode, "remote", enabled)

    def test_request_headers_strip_router_basic_and_preserve_bearer(self) -> None:
        creds = expected_basic_credentials("browser-pw")
        request = SimpleNamespace(
            scheme="http",
            remote="10.1.2.3",
            headers=CIMultiDict(
                [
                    ("Host", "127.0.0.1:27683"),
                    ("Authorization", _basic_header("browser-pw")),
                    ("Upgrade", "websocket"),
                    ("Connection", "Upgrade"),
                    ("Sec-WebSocket-Key", "key"),
                ]
            ),
        )
        headers = build_browser_request_headers(
            request, "http://127.0.0.1:6080", creds
        )
        self.assertNotIn("Authorization", headers)
        self.assertEqual(headers["Host"], "127.0.0.1:6080")
        self.assertEqual(headers["X-Forwarded-Proto"], "http")
        self.assertEqual(headers["X-Forwarded-For"], "10.1.2.3")

        bearer = SimpleNamespace(
            scheme="http",
            remote=None,
            headers=CIMultiDict(
                [
                    ("Host", "127.0.0.1:27683"),
                    ("Authorization", "Bearer app-token"),
                ]
            ),
        )
        out = build_browser_request_headers(
            bearer, "http://127.0.0.1:6080", creds
        )
        self.assertEqual(out["Authorization"], "Bearer app-token")

        ws_headers = build_browser_websocket_headers(
            request, "http://127.0.0.1:6080", creds
        )
        self.assertNotIn("Authorization", ws_headers)
        self.assertNotIn("Sec-WebSocket-Key", ws_headers)
        self.assertNotIn("Upgrade", ws_headers)
        self.assertEqual(ws_headers["Host"], "127.0.0.1:6080")

    def test_browser_ports_are_reserved_from_the_preview_route(self) -> None:
        for port in (5900, 6080, 7684, 9222):
            self.assertIn(port, PREVIEW_RESERVED_PORTS)
            self.assertTrue(is_reserved_preview_port(port))
        config = RouterConfig.from_env(
            {
                "TTYD_PASSWORD": "pw",
                "HOLYCLAUDER_BROWSER_NOVNC_PORT": "16080",
                "HOLYCLAUDER_BROWSER_VNC_PORT": "15900",
                "HOLYCLAUDER_BROWSER_CONTAINER_PORT": "17684",
                "HOLYCLAUDER_BROWSER_CDP_PORT": "19222",
            }
        )
        self.assertEqual(
            browser_reserved_ports(config), {16080, 15900, 17684, 19222, 7685}
        )
        service = PreviewService(
            AppsService(),
            reserved_ports=frozenset(browser_reserved_ports(config)),
        )
        for port in (16080, 15900, 17684, 19222, 7685):
            self.assertTrue(service.is_reserved_port(port))

    def test_custom_backend_and_router_ports_are_reserved(self) -> None:
        config = RouterConfig.from_env(
            {
                "TTYD_PASSWORD": "pw",
                "HOLYCLAUDER_ROUTER_PORT": "18381",
                "HOLYCLAUDER_BROWSER_BACKEND": "http://127.0.0.1:17080",
                "HOLYCLAUDER_BROWSER_NOVNC_PORT": "16080",
            }
        )
        self.assertIn(17080, browser_reserved_ports(config))
        self.assertIn(16080, config.reserved_app_ports)
        for port in (16080, 17080, 5900, 7684, 9222, 18381):
            self.assertIn(port, config.reserved_app_ports, port)
        preview = PreviewService(
            AppsService(),
            router_port=config.listen_port,
            reserved_ports=PREVIEW_RESERVED_PORTS | config.reserved_app_ports,
        )
        for port in (16080, 17080, 5900, 7684, 9222, 18381):
            self.assertTrue(preview.is_reserved_port(port), port)

    def test_dashboard_and_studio_embed_the_configured_reserved_ports(self) -> None:
        ports = frozenset({17684, 18381, 19222})
        expected = "var RESERVED_PORTS = [17684, 18381, 19222];"
        self.assertIn(expected, render_dashboard_html(reserved_ports=ports))
        self.assertIn(expected, render_studio_html(reserved_ports=ports))
        # The default render still protects the static well-known ports.
        for port in (5900, 6080, 7684, 9222):
            self.assertIn(str(port), render_dashboard_html())


class TestBrowserSurfaceIntegration(unittest.IsolatedAsyncioTestCase):
    async def _start_server(
        self, app: web.Application, *, host: str = "127.0.0.1"
    ) -> tuple[web.AppRunner, int]:
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, host, 0)
        await site.start()
        sockets = site._server.sockets
        assert sockets
        return runner, sockets[0].getsockname()[1]

    async def _start_upstream(self) -> tuple[web.AppRunner, int, dict]:
        state: dict[str, object] = {
            "http_auth": [],
            "http_host": [],
            "ws_auth": None,
        }
        app = web.Application()

        async def index(request: web.Request) -> web.Response:
            state["http_auth"].append(request.headers.get("Authorization"))
            state["http_host"].append(request.headers.get("Host"))
            return web.Response(
                text="<html><title>noVNC</title><body>remote browser</body></html>",
                content_type="text/html",
            )

        async def vnc(request: web.Request) -> web.Response:
            state["http_auth"].append(request.headers.get("Authorization"))
            state["http_host"].append(request.headers.get("Host"))
            return web.Response(text="vnc page", content_type="text/html")

        async def websockify(request: web.Request) -> web.WebSocketResponse:
            state["ws_auth"] = request.headers.get("Authorization")
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            async for message in ws:
                if message.type == WSMsgType.TEXT:
                    await ws.send_str(f"echo:{message.data}")
                elif message.type in (
                    WSMsgType.CLOSE,
                    WSMsgType.CLOSING,
                    WSMsgType.CLOSED,
                    WSMsgType.ERROR,
                ):
                    break
            return ws

        app.router.add_get("/", index)
        app.router.add_get("/vnc.html", vnc)
        app.router.add_get("/websockify", websockify)
        runner, port = await self._start_server(app)
        return runner, port, state

    def _config(self, backend: str, *, mode: str = "remote", password: str = "browser-pw") -> RouterConfig:
        return RouterConfig(
            password=password.encode("utf-8"),
            browser_mode=mode,
            browser_backend=backend,
        )

    async def test_http_surface_auth_stripping_disabled_and_outage(self) -> None:
        upstream_runner, upstream_port, state = await self._start_upstream()
        backend = f"http://127.0.0.1:{upstream_port}"
        surface_runner, surface_port = await self._start_server(
            create_browser_app(self._config(backend))
        )
        try:
            auth = {"Authorization": _basic_header("browser-pw")}
            base = f"http://127.0.0.1:{surface_port}"
            async with ClientSession() as client:
                async with client.get(base + "/", allow_redirects=False) as resp:
                    self.assertEqual(resp.status, 401)
                    self.assertIn("Basic", resp.headers.get("WWW-Authenticate", ""))

                async with client.get(base + "/", headers=auth) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("noVNC", await resp.text())
                self.assertEqual(state["http_auth"], [None])
                self.assertEqual(
                    state["http_host"], [f"127.0.0.1:{upstream_port}"]
                )
        finally:
            await surface_runner.cleanup()
            await upstream_runner.cleanup()

        # Disabled configuration: authenticated request gets a clear 503.
        disabled_runner, disabled_port = await self._start_server(
            create_browser_app(self._config(backend, mode="off"))
        )
        try:
            async with ClientSession() as client:
                async with client.get(
                    f"http://127.0.0.1:{disabled_port}/",
                    headers={"Authorization": _basic_header("browser-pw")},
                ) as resp:
                    self.assertEqual(resp.status, 503)
                    self.assertIn("disabled", (await resp.text()).lower())
        finally:
            await disabled_runner.cleanup()

        # Local configuration: every surface path explains local mode and no
        # noVNC asset or WebSocket is proxied.
        local_runner, local_port = await self._start_server(
            create_browser_app(self._config(backend, mode="local"))
        )
        try:
            async with ClientSession() as client:
                for path in ("/", "/vnc.html", "/websockify"):
                    with self.subTest(path=path):
                        async with client.get(
                            f"http://127.0.0.1:{local_port}{path}",
                            headers={
                                "Authorization": _basic_header("browser-pw")
                            },
                        ) as resp:
                            self.assertEqual(resp.status, 503)
                            text = await resp.text()
                            self.assertIn("local mode", text.lower())
                            self.assertIn(
                                "HOLYCLAUDER_BROWSER_MODE=remote", text
                            )
                            self.assertNotIn("noVNC", text)
        finally:
            await local_runner.cleanup()

        # Backend not running: authenticated request gets a clear 503.
        outage_runner, outage_port = await self._start_server(
            create_browser_app(self._config("http://127.0.0.1:1"))
        )
        try:
            async with ClientSession() as client:
                async with client.get(
                    f"http://127.0.0.1:{outage_port}/",
                    headers={"Authorization": _basic_header("browser-pw")},
                ) as resp:
                    self.assertEqual(resp.status, 503)
                    self.assertIn("not running", (await resp.text()).lower())
        finally:
            await outage_runner.cleanup()

    async def test_websocket_requires_auth_and_proxies_bidirectionally(self) -> None:
        upstream_runner, upstream_port, state = await self._start_upstream()
        backend = f"http://127.0.0.1:{upstream_port}"
        surface_runner, surface_port = await self._start_server(
            create_browser_app(self._config(backend))
        )
        base = f"ws://127.0.0.1:{surface_port}/websockify"
        try:
            async with ClientSession() as client:
                with self.assertRaises(WSServerHandshakeError) as ctx:
                    await client.ws_connect(base)
                self.assertEqual(ctx.exception.status, 401)

                ws = await client.ws_connect(
                    base,
                    headers={"Authorization": _basic_header("browser-pw")},
                )
                await ws.send_str("hello")
                message = await ws.receive(timeout=5)
                self.assertEqual(message.type, WSMsgType.TEXT)
                self.assertEqual(message.data, "echo:hello")
                await ws.close()
            self.assertIsNone(state["ws_auth"])
        finally:
            await surface_runner.cleanup()
            await upstream_runner.cleanup()


class TestBrowserSurfaceResilience(unittest.IsolatedAsyncioTestCase):
    async def test_bind_failure_is_contained_and_returns_none(self) -> None:
        module = _load_terminal_router_module()

        class FailingSite:
            def __init__(self, *args, **kwargs) -> None:
                pass

            async def start(self) -> None:
                raise OSError(98, "Address already in use")

        # A browser-surface bind error must not propagate to the caller: the
        # main router listener keeps serving and only this surface is absent.
        config = RouterConfig(
            password=b"browser-pw",
            browser_listen_host="127.0.0.1",
            browser_listen_port=18381,
        )
        runner = await module.start_browser_surface(config, site_factory=FailingSite)
        self.assertIsNone(runner)

    async def test_picker_bind_failure_is_contained_and_returns_none(self) -> None:
        module = _load_terminal_router_module()

        class FailingSite:
            def __init__(self, *args, **kwargs) -> None:
                pass

            async def start(self) -> None:
                raise OSError(98, "Address already in use")

        # The picker is optional: a bind failure must return None so the main
        # router keeps serving instead of failing startup.
        runner = await module.start_browser_picker(
            RouterConfig(password=b"browser-pw"),
            AppsService(),
            site_factory=FailingSite,
        )
        self.assertIsNone(runner)

    async def test_real_port_collision_is_caught(self) -> None:
        module = _load_terminal_router_module()
        occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        port = occupied.getsockname()[1]
        try:
            config = RouterConfig(
                password=b"browser-pw",
                browser_listen_host="127.0.0.1",
                browser_listen_port=port,
            )
            runner = await module.start_browser_surface(config)
            self.assertIsNone(runner)
        finally:
            occupied.close()


class TestPickerBrowserModeGate(unittest.IsolatedAsyncioTestCase):
    async def _start_picker(self, *, mode: str):
        module = _load_terminal_router_module()
        state = {"app_kwargs": None, "sites": []}

        class FakeRunner:
            def __init__(self, app, access_log=None) -> None:
                self.app = app
                self.set_up = False
                self.cleaned_up = False

            async def setup(self) -> None:
                self.set_up = True

            async def cleanup(self) -> None:
                self.cleaned_up = True

        class FakeSite:
            def __init__(self, runner, host, port) -> None:
                self.runner = runner
                self.host = host
                self.port = port
                self.started = False

            async def start(self) -> None:
                self.started = True
                state["sites"].append(self)

        def app_factory(apps_service, **kwargs):
            state["app_kwargs"] = kwargs
            return object()

        config = RouterConfig(password=b"browser-pw", browser_mode=mode)
        runner = await module.start_browser_picker(
            config,
            AppsService(),
            app_factory=app_factory,
            runner_factory=FakeRunner,
            site_factory=FakeSite,
        )
        return runner, state

    async def test_local_and_off_modes_do_not_bind_the_picker(self) -> None:
        # Only remote starts the picker. local and off leave the port unbound.
        for mode in ("local", "off"):
            with self.subTest(mode=mode):
                runner, state = await self._start_picker(mode=mode)
                self.assertIsNone(runner)
                self.assertIsNone(state["app_kwargs"])
                self.assertEqual(state["sites"], [])

    async def test_remote_mode_binds_picker_with_enabled_affordances(self) -> None:
        runner, state = await self._start_picker(mode="remote")
        self.assertIsNotNone(runner)
        self.assertEqual(len(state["sites"]), 1)
        self.assertEqual(state["app_kwargs"], {"browser_enabled": True})


class TestBrowserOpenEndpointIntegration(unittest.IsolatedAsyncioTestCase):
    async def _start_router(
        self,
        config: RouterConfig,
        target: DetectedApp,
        *,
        session: object | None = None,
        apps: list[dict] | None = None,
    ):
        module = _load_terminal_router_module()

        class FakeAppsService:
            def __init__(self) -> None:
                self.target = target

            async def find_app_by_port(self, port: int):
                return self.target if port == self.target.port else None

            async def get_apps(self, refresh: bool = False):
                return {"ok": True, "apps": list(apps or [])}

        app = module.create_app(config, apps_service=FakeAppsService())
        runner = web.AppRunner(app)
        await runner.setup()
        if session is not None:
            # The app's startup hook installs a real ClientSession; replace it
            # so a local-mode request cannot reach a CDP endpoint unnoticed.
            existing = app.get("session")
            if existing is not None:
                await existing.close()
            app["session"] = session
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        return runner, port

    async def test_open_endpoint_csrf_native_url_and_disabled_state(self) -> None:
        target = DetectedApp(
            port=5173,
            source="container",
            label="todo (vite)",
            family="ipv4",
            target_host="127.0.0.1",
            preview_url="/preview/5173/",
            studio_url="/studio?port=5173",
            direct_url="http://127.0.0.1:5173",
            browser_url="http://localhost:5173/",
            browser_source="container",
        )
        config = RouterConfig(
            password=b"open-pw",
            browser_host_port=27683,
            browser_cdp_port=1,  # closed port: navigation fails gracefully
        )
        runner, port = await self._start_router(config, target)
        auth = {"Authorization": _basic_header("open-pw")}
        try:
            async with ClientSession() as client:
                url = f"http://127.0.0.1:{port}/api/browser/open"
                # Missing CSRF header -> 403, no navigation attempt.
                async with client.post(
                    url, json={"port": 5173}, headers=auth
                ) as response:
                    self.assertEqual(response.status, 403)

                async with client.post(
                    url,
                    json={"port": 5173},
                    headers={**auth, "X-Requested-With": "holyclauder"},
                ) as response:
                    self.assertEqual(response.status, 200)
                    payload = await response.json()
                    self.assertTrue(payload["ok"])
                    self.assertEqual(
                        payload["browser_url"], "http://127.0.0.1:27683/"
                    )
                    self.assertEqual(
                        payload["app_url"], "http://localhost:5173/"
                    )
                    self.assertEqual(payload["browser_source"], "container")
                    self.assertFalse(payload["navigated"])

                # A proxied HTTPS request yields an https surface URL.
                async with client.post(
                    url,
                    json={"port": 5173},
                    headers={
                        **auth,
                        "X-Requested-With": "holyclauder",
                        "X-Forwarded-Proto": "https",
                    },
                ) as response:
                    self.assertEqual(response.status, 200)
                    payload = await response.json()
                    self.assertEqual(
                        payload["browser_url"], "https://127.0.0.1:27683/"
                    )

                async with client.post(
                    url,
                    json={"port": 9999},
                    headers={**auth, "X-Requested-With": "holyclauder"},
                ) as response:
                    self.assertEqual(response.status, 404)

                async with client.get(url, headers=auth) as response:
                    self.assertEqual(response.status, 405)
        finally:
            await runner.cleanup()

        disabled_config = RouterConfig(
            password=b"open-pw", browser_mode="off"
        )
        disabled_runner, disabled_port = await self._start_router(
            disabled_config, target
        )
        try:
            async with ClientSession() as client:
                async with client.post(
                    f"http://127.0.0.1:{disabled_port}/api/browser/open",
                    json={"port": 5173},
                    headers={**auth, "X-Requested-With": "holyclauder"},
                ) as response:
                    self.assertEqual(response.status, 503)
                    payload = await response.json()
                    self.assertFalse(payload["ok"])
                    self.assertEqual(payload["error"], "disabled")
        finally:
            await disabled_runner.cleanup()

    async def test_apps_api_reports_the_active_browser_mode(self) -> None:
        target = DetectedApp(
            port=5173,
            source="container",
            label="todo",
            family="ipv4",
            target_host="127.0.0.1",
            preview_url="/preview/5173/",
            studio_url="/studio?port=5173",
            direct_url="http://127.0.0.1:5173",
        )
        auth = {"Authorization": _basic_header("open-pw")}
        app_entry = {
            "port": 5173,
            "source": "container",
            "label": "todo",
            "family": "ipv4",
            "preview_url": "/preview/5173/",
            "studio_url": "/studio?port=5173",
            "direct_url": "http://127.0.0.1:5173",
            "browser_url": "http://localhost:5173/",
            "browser_source": "container",
        }
        for mode in ("remote", "local", "off"):
            with self.subTest(mode=mode):
                config = RouterConfig(password=b"open-pw", browser_mode=mode)
                runner, port = await self._start_router(
                    config, target, apps=[app_entry]
                )
                try:
                    async with ClientSession() as client:
                        async with client.get(
                            f"http://127.0.0.1:{port}/api/apps",
                            headers=auth,
                        ) as response:
                            self.assertEqual(response.status, 200)
                            payload = await response.json()
                            self.assertEqual(payload["browser_mode"], mode)
                            # Adding browser_mode at the top level must not
                            # change the per-app fields the dashboard reads.
                            self.assertEqual(payload["apps"], [app_entry])
                            self.assertTrue(payload["ok"])
                finally:
                    await runner.cleanup()

    async def test_local_open_returns_direct_url_and_never_calls_cdp(self) -> None:
        target = DetectedApp(
            port=5173,
            source="container",
            label="todo (vite)",
            family="ipv4",
            target_host="127.0.0.1",
            preview_url="/preview/5173/",
            studio_url="/studio?port=5173",
            direct_url="http://127.0.0.1:5173",
            browser_url="http://localhost:5173/",
            browser_source="container",
        )

        class _FakeCDPResponse:
            status = 500

            async def read(self) -> bytes:
                return b""

        class _FakeCDPRequest:
            async def __aenter__(self) -> _FakeCDPResponse:
                return _FakeCDPResponse()

            async def __aexit__(self, *exc: object) -> bool:
                return False

        class RecordingSession:
            def __init__(self) -> None:
                self.calls: list[tuple] = []

            def put(self, *args, **kwargs):
                # Plain method: ``navigate_remote_browser`` does
                # ``async with session.put(...)``, so the returned object (not
                # this call) is what must be an async context manager. An
                # ``async def put`` would only create a coroutine and fail in
                # ``async with`` before recording, making the assertion below
                # vacuous.
                self.calls.append((args, kwargs))
                return _FakeCDPRequest()

            async def close(self) -> None:
                pass

        recorder = RecordingSession()
        config = RouterConfig(
            password=b"open-pw",
            browser_mode="local",
            browser_host_port=27683,
            browser_cdp_port=1,  # never reached: local mode must not call CDP
        )
        runner, port = await self._start_router(
            config, target, session=recorder
        )
        auth = {"Authorization": _basic_header("open-pw")}
        try:
            async with ClientSession() as client:
                async with client.post(
                    f"http://127.0.0.1:{port}/api/browser/open",
                    json={"port": 5173},
                    headers={**auth, "X-Requested-With": "holyclauder"},
                ) as response:
                    self.assertEqual(response.status, 200)
                    payload = await response.json()
                    self.assertTrue(payload["ok"])
                    self.assertEqual(payload["mode"], "local")
                    self.assertEqual(payload["port"], 5173)
                    self.assertFalse(payload["navigated"])
                    self.assertEqual(
                        payload["direct_url"], target.direct_url
                    )
                    # The app URL is the same server-derived direct URL; a
                    # client-supplied URL is never echoed.
                    self.assertEqual(payload["app_url"], target.direct_url)
                self.assertEqual(recorder.calls, [])
        finally:
            await runner.cleanup()

        # Positive control: the fake must record a call when navigation is
        # actually attempted, otherwise the empty-calls assertion above would
        # pass even if local mode regressed and hit CDP.
        module = _load_terminal_router_module()
        control = RecordingSession()
        navigated = await module.navigate_remote_browser(
            control, config, "http://127.0.0.1:5173/"
        )
        self.assertFalse(navigated)
        self.assertEqual(len(control.calls), 1)

    async def test_local_open_validation_matches_other_modes(self) -> None:
        target = DetectedApp(
            port=5173,
            source="container",
            label="todo",
            family="ipv4",
            target_host="127.0.0.1",
            preview_url="/preview/5173/",
            studio_url="/studio?port=5173",
            direct_url="http://127.0.0.1:5173",
        )
        config = RouterConfig(password=b"open-pw", browser_mode="local")
        runner, port = await self._start_router(config, target)
        auth = {"Authorization": _basic_header("open-pw")}
        url = f"http://127.0.0.1:{port}/api/browser/open"
        try:
            async with ClientSession() as client:
                async with client.post(
                    url, data=b"{not json", headers={**auth, "X-Requested-With": "holyclauder"}
                ) as response:
                    self.assertEqual(response.status, 400)
                    self.assertEqual(
                        (await response.json())["error"], "invalid_json"
                    )
                async with client.post(
                    url,
                    json={"port": 70000},
                    headers={**auth, "X-Requested-With": "holyclauder"},
                ) as response:
                    self.assertEqual(response.status, 400)
                    self.assertEqual(
                        (await response.json())["error"], "invalid_port"
                    )
                async with client.post(
                    url,
                    json={"port": 9999},
                    headers={**auth, "X-Requested-With": "holyclauder"},
                ) as response:
                    self.assertEqual(response.status, 404)
                async with client.post(
                    url,
                    json={"port": 5173},
                    headers=auth,
                ) as response:
                    self.assertEqual(response.status, 403)
        finally:
            await runner.cleanup()


class TestBrowserSurfaceUrlAndPicker(unittest.TestCase):
    def test_surface_url_uses_request_host_and_published_browser_port(self) -> None:
        self.assertEqual(
            DEFAULT_BROWSER_HOST_PORT, 27683
        )
        self.assertEqual(DEFAULT_BROWSER_PICKER_PORT, 7685)
        self.assertEqual(
            browser_surface_url("127.0.0.1:7681", 27683),
            "http://127.0.0.1:27683/",
        )
        self.assertEqual(
            browser_surface_url("myhost.example:7681", 27683),
            "http://myhost.example:27683/",
        )
        self.assertEqual(
            browser_surface_url("[::1]:7681", 27683),
            "http://[::1]:27683/",
        )
        self.assertEqual(
            browser_surface_url("", 27683), "http://127.0.0.1:27683/"
        )
        # The request scheme (or a forwarded HTTPS request) is honored while
        # http remains the default.
        self.assertEqual(
            browser_surface_url("myhost.example:7681", 27683, scheme="https"),
            "https://myhost.example:27683/",
        )
        self.assertEqual(
            browser_surface_url("[::1]:7681", 27683, scheme="HTTPS"),
            "https://[::1]:27683/",
        )
        config = RouterConfig(password=b"pw")
        request = SimpleNamespace(host="localhost:7681")
        self.assertEqual(
            build_browser_surface_url(request, config),
            "http://localhost:27683/",
        )
        https_request = SimpleNamespace(
            host="localhost:7681", scheme="https", headers={}
        )
        self.assertEqual(
            build_browser_surface_url(https_request, config),
            "https://localhost:27683/",
        )
        forwarded_request = SimpleNamespace(
            host="tunnel.example:7681",
            scheme="http",
            headers={"X-Forwarded-Proto": "https"},
        )
        self.assertEqual(
            build_browser_surface_url(forwarded_request, config),
            "https://tunnel.example:27683/",
        )
        forwarded_http = SimpleNamespace(
            host="tunnel.example:7681",
            scheme="http",
            headers={"X-Forwarded-Proto": "http, https"},
        )
        self.assertEqual(
            build_browser_surface_url(forwarded_http, config),
            "http://tunnel.example:27683/",
        )

    def test_picker_lists_native_origins_per_source_without_preview_prefix(
        self,
    ) -> None:
        apps = [
            {
                "port": 5173,
                "label": "todo (vite)",
                "browser_url": "http://localhost:5173/",
                "browser_source": "container",
            },
            {
                "port": 9000,
                "label": "shop <script>alert(1)</script>",
                "browser_url": "http://web:3000/",
                "browser_source": "sibling",
            },
            {
                "port": 9080,
                "label": "host-app",
                "browser_url": "http://host.docker.internal:9080/",
                "browser_source": "host",
            },
        ]
        html = render_browser_picker_html(apps)
        self.assertIn(BROWSER_PICKER_MARKER, html)
        self.assertIn('data-hc-browser-address-form="1"', html)
        self.assertIn('id="hc-browser-picker-address"', html)
        # Native origins, never the authenticated /preview proxy prefix.
        self.assertIn('href="http://localhost:5173/"', html)
        self.assertIn('href="http://web:3000/"', html)
        self.assertIn('href="http://host.docker.internal:9080/"', html)
        self.assertNotIn("/preview/", html)
        self.assertIn('data-hc-browser-source="container"', html)
        self.assertIn('data-hc-browser-source="sibling"', html)
        self.assertIn('data-hc-browser-source="host"', html)
        self.assertIn("In-container · localhost", html)
        self.assertIn("Host gateway", html)
        self.assertIn("Sibling container", html)
        # The port badge mirrors the linked origin: the sibling card's public
        # port is shown alongside the private port the link actually uses.
        self.assertIn('class="hc-picker-badge port">:5173</span>', html)
        self.assertIn('class="hc-picker-badge port">:9000 → :3000</span>', html)
        self.assertIn('class="hc-picker-badge port">:9080</span>', html)
        # A visible, localized error region backs aria-invalid on bad input.
        self.assertIn('id="hc-browser-picker-error"', html)
        self.assertIn('role="alert"', html)
        self.assertIn('data-i18n="browser.pickerAddressInvalid"', html)
        self.assertIn(PICKER_ADDRESS_NORMALIZER_JS.strip(), html)
        # Labels are HTML-escaped; no injected script element from app text.
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

        for lang in ("en", "th", "zh"):
            localized = render_browser_picker_html(apps, lang=lang)
            self.assertIn(f'lang="{lang}"', localized)
            self.assertIn(
                f'data-i18n="browser.pickerTitle"', localized
            )
            self.assertIn(
                f'data-i18n="browser.pickerSourceContainer"', localized
            )
            self.assertIn(
                f'data-i18n="browser.pickerSourceSibling"', localized
            )
            self.assertIn(UI_STRINGS[lang]["browser.pickerAddressInvalid"], localized)

        disabled = render_browser_picker_html(apps, browser_enabled=False)
        self.assertIn('data-hc-browser-state="disabled"', disabled)
        self.assertIn('data-i18n="browser.disabledTitle"', disabled)
        self.assertNotIn("data-hc-browser-open=", disabled)

    def test_picker_private_guard_requires_loopback_peer_and_host(self) -> None:
        ok = SimpleNamespace(remote="127.0.0.1", host="127.0.0.1:7685")
        self.assertTrue(request_is_private(ok))
        wrong_host = SimpleNamespace(remote="127.0.0.1", host="evil.example")
        self.assertFalse(request_is_private(wrong_host))
        wrong_peer = SimpleNamespace(remote="10.1.2.3", host="127.0.0.1:7685")
        self.assertFalse(request_is_private(wrong_peer))

    def test_picker_app_rejects_foreign_host_and_serves_native_links(self) -> None:
        async def scenario() -> None:
            class FakeAppsService:
                async def get_apps(self) -> dict:
                    return {
                        "ok": True,
                        "apps": [
                            {
                                "port": 5173,
                                "label": "todo (vite)",
                                "browser_url": "http://localhost:5173/",
                                "browser_source": "container",
                            }
                        ],
                    }

            app = create_browser_picker_app(FakeAppsService())
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = site._server.sockets[0].getsockname()[1]
            try:
                async with ClientSession() as client:
                    async with client.get(
                        f"http://127.0.0.1:{port}/"
                    ) as response:
                        self.assertEqual(response.status, 200)
                        body = await response.text()
                        self.assertIn(
                            'href="http://localhost:5173/"', body
                        )
                        self.assertIn("data-hc-browser-address-form", body)
                    async with client.get(
                        f"http://127.0.0.1:{port}/api/apps"
                    ) as response:
                        self.assertEqual(response.status, 200)
                        payload = await response.json()
                        self.assertEqual(
                            payload["apps"][0]["browser_url"],
                            "http://localhost:5173/",
                        )
                    async with client.get(
                        f"http://127.0.0.1:{port}/",
                        headers={"Host": "evil.example"},
                    ) as response:
                        self.assertEqual(response.status, 403)
            finally:
                await runner.cleanup()

        asyncio.run(scenario())

    def test_picker_inherits_the_workspace_filtered_app_inventory(self) -> None:
        def container_app() -> DetectedApp:
            return DetectedApp(
                port=5173,
                source="container",
                label="todo (vite)",
                family="ipv4",
                target_host="127.0.0.1",
                preview_url="/preview/5173/",
                studio_url="/studio?port=5173",
                direct_url="http://127.0.0.1:5173",
                browser_url="http://localhost:5173/",
                browser_source="container",
                project="todo",
                agent_cwd="/workspace/todo",
            )

        def docker_app(
            port: int, label: str, agent_cwd: str | None
        ) -> DetectedApp:
            return DetectedApp(
                port=port,
                source="docker",
                label=label,
                family="ipv4",
                target_host="127.0.0.1",
                preview_url=f"/preview/{port}/",
                studio_url=f"/studio?port={port}",
                direct_url=f"http://127.0.0.1:{port}",
                browser_url="http://web:3000/",
                browser_source="sibling",
                project=label,
                service="web",
                private_port=3000,
                public_port=port,
                host_ip="127.0.0.1",
                agent_cwd=agent_cwd,
            )

        async def sibling_apps() -> tuple[list[DetectedApp], str]:
            return (
                [
                    docker_app(19101, "visible-sibling", "/workspace/visible"),
                    docker_app(19102, "hidden-sibling", None),
                    docker_app(19103, "outside-sibling", "/elsewhere/app"),
                ],
                "ok",
            )

        service = AppsService(
            container_detector=lambda: [container_app()],
            sibling_detector=sibling_apps,
        )

        async def scenario() -> None:
            picker = create_browser_picker_app(service)
            runner = web.AppRunner(picker)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = site._server.sockets[0].getsockname()[1]
            try:
                async with ClientSession() as client:
                    async with client.get(
                        f"http://127.0.0.1:{port}/api/apps"
                    ) as response:
                        self.assertEqual(response.status, 200)
                        payload = await response.json()
                    self.assertEqual(
                        [app["port"] for app in payload["apps"]],
                        [5173, 19101],
                    )
                    async with client.get(
                        f"http://127.0.0.1:{port}/"
                    ) as response:
                        body = await response.text()
                    self.assertIn("visible-sibling", body)
                    self.assertNotIn("hidden-sibling", body)
                    self.assertNotIn("outside-sibling", body)
            finally:
                await runner.cleanup()

        asyncio.run(scenario())

    def test_navigate_remote_browser_uses_loopback_cdp_and_rejects_non_http(
        self,
    ) -> None:
        async def scenario() -> None:
            hits: list[str] = []

            async def new_target(request: web.Request) -> web.Response:
                hits.append(request.raw_path)
                return web.json_response({"id": "target-1"})

            cdp = web.Application()
            cdp.router.add_put("/json/new", new_target)
            runner = web.AppRunner(cdp)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = site._server.sockets[0].getsockname()[1]
            config = RouterConfig(password=b"pw", browser_cdp_port=port)
            try:
                async with ClientSession() as client:
                    self.assertTrue(
                        await navigate_remote_browser(
                            client, config, "http://localhost:5173/"
                        )
                    )
                    self.assertEqual(len(hits), 1)
                    self.assertTrue(
                        "localhost:5173" in hits[0]
                        or "localhost%3A5173" in hits[0],
                        hits[0],
                    )
                    self.assertFalse(
                        await navigate_remote_browser(
                            client, config, "javascript:alert(1)"
                        )
                    )
                    self.assertEqual(len(hits), 1)
            finally:
                await runner.cleanup()

        asyncio.run(scenario())


class TestBrowserImageContract(unittest.TestCase):
    def test_dockerfile_installs_and_supervises_the_browser_stack(self) -> None:
        dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        installer = (REPO_ROOT / "scripts/install-developer-tools.sh").read_text(
            encoding="utf-8"
        )
        for package in (
            "xvfb",
            "x11vnc",
            "novnc",
            "python3-websockify",
            "openbox",
            "xdotool",
        ):
            self.assertIn(package, installer, package)
        self.assertIn("cat > /usr/share/novnc/index.html", installer)
        self.assertIn("vnc.html?autoconnect=1", installer)
        self.assertIn(
            "s6-overlay/s6-rc.d/terminal-browser/type", dockerfile
        )
        self.assertIn("s6-overlay/s6-rc.d/terminal-browser/run", dockerfile)
        self.assertIn("holyclauder-browser-stack", dockerfile)
        self.assertIn("/contents.d/terminal-browser", dockerfile)
        # The router must not depend on the browser service: a browser startup
        # failure cannot delay or fail the main listener, which already serves
        # a 503 when the browser backend is down.
        self.assertNotIn(
            "s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-browser",
            dockerfile,
        )
        self.assertFalse(
            (
                REPO_ROOT
                / "s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-browser"
            ).exists()
        )
        # Xvfb is now a required browser-stack package, not an excluded extra.
        self.assertNotIn("libvips-dev imagemagick xvfb", dockerfile)

    def test_s6_service_runs_as_dev_and_browser_stack_binds_loopback(self) -> None:
        run_path = REPO_ROOT / "s6-overlay/s6-rc.d/terminal-browser/run"
        self.assertTrue(run_path.is_file())
        run_text = run_path.read_text(encoding="utf-8")
        self.assertIn("/command/s6-setuidgid dev", run_text)
        self.assertIn("/usr/local/bin/holyclauder-browser-stack", run_text)

        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        for needle in (
            "HOLYCLAUDER_BROWSER_ENABLED",
            "exec sleep infinity",
            "-listen 127.0.0.1",
            '"127.0.0.1:${NOVNC_PORT}"',
            '"127.0.0.1:${VNC_PORT}"',
            "--remote-debugging-address=127.0.0.1",
            "--user-data-dir=",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--web=/usr/share/novnc",
        ):
            self.assertIn(needle, stack, needle)
        disabled_at = stack.index("HOLYCLAUDER_BROWSER_ENABLED")
        xvfb_at = stack.index("Xvfb \"$DISPLAY_NUM\"")
        self.assertLess(disabled_at, xvfb_at, "disabled branch must run first")

    def test_browser_stack_gates_every_non_remote_mode_before_xvfb(self) -> None:
        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        match = re.search(
            r"# BEGIN browser-mode gate\n(.*?)\n# END browser-mode gate",
            stack,
            re.S,
        )
        self.assertIsNotNone(match, "browser-mode gate block not found")
        block = match.group(1)
        # The gate must resolve the mode and block before Xvfb/Chromium.
        self.assertLess(
            stack.index("# BEGIN browser-mode gate"),
            stack.index('Xvfb "$DISPLAY_NUM"'),
        )
        self.assertLess(
            stack.index("exec sleep infinity"),
            stack.index('Xvfb "$DISPLAY_NUM"'),
            "local/off must block before the browser stack starts",
        )
        self.assertLess(
            stack.index("exec sleep infinity"),
            stack.index('command -v "$command"'),
        )

        source = (
            "log() { printf '%s\\n' \"$*\" >&2; }\n"
            f"{block}\n"
            'mode="$(resolve_browser_mode)"\n'
            'printf "mode=%s\\n" "$mode"\n'
            'if browser_mode_starts_stack "$mode"; then\n'
            "    printf 'start\\n'\n"
            "else\n"
            "    printf 'blocked\\n'\n"
            "fi\n"
        )
        base_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        cases = {
            (): ("remote", "start", False),
            (("HOLYCLAUDER_BROWSER_MODE", "remote"),): (
                "remote",
                "start",
                False,
            ),
            (("HOLYCLAUDER_BROWSER_MODE", "local"),): (
                "local",
                "blocked",
                False,
            ),
            (("HOLYCLAUDER_BROWSER_MODE", "off"),): ("off", "blocked", False),
            (("HOLYCLAUDER_BROWSER_MODE", " OFF "),): (
                "off",
                "blocked",
                False,
            ),
            (
                ("HOLYCLAUDER_BROWSER_MODE", "local"),
                ("HOLYCLAUDER_BROWSER_ENABLED", "1"),
            ): ("local", "blocked", False),
            (
                ("HOLYCLAUDER_BROWSER_MODE", "remote"),
                ("HOLYCLAUDER_BROWSER_ENABLED", "0"),
            ): ("remote", "start", False),
            (("HOLYCLAUDER_BROWSER_ENABLED", "0"),): (
                "off",
                "blocked",
                False,
            ),
            (("HOLYCLAUDER_BROWSER_ENABLED", "false"),): (
                "off",
                "blocked",
                False,
            ),
            (("HOLYCLAUDER_BROWSER_ENABLED", " 0 "),): (
                "off",
                "blocked",
                False,
            ),
            (("HOLYCLAUDER_BROWSER_ENABLED", "1"),): (
                "remote",
                "start",
                False,
            ),
            (
                ("HOLYCLAUDER_BROWSER_MODE", ""),
                ("HOLYCLAUDER_BROWSER_ENABLED", "0"),
            ): ("off", "blocked", False),
            (
                ("HOLYCLAUDER_BROWSER_MODE", "   "),
                ("HOLYCLAUDER_BROWSER_ENABLED", "0"),
            ): ("off", "blocked", False),
            (("HOLYCLAUDER_BROWSER_MODE", "sideways"),): (
                "remote",
                "start",
                True,
            ),
            (
                ("HOLYCLAUDER_BROWSER_MODE", "sideways"),
                ("HOLYCLAUDER_BROWSER_ENABLED", "0"),
            ): ("off", "blocked", True),
        }
        for pairs, (mode, decision, warns) in cases.items():
            with self.subTest(env=dict(pairs)):
                env = {**base_env, **dict(pairs)}
                result = subprocess.run(
                    ["bash", "-c", source],
                    capture_output=True,
                    text=True,
                    env=env,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    result.stdout.splitlines(), [f"mode={mode}", decision]
                )
                self.assertEqual(
                    "unrecognized HOLYCLAUDER_BROWSER_MODE" in result.stderr,
                    warns,
                    result.stderr,
                )

    def test_browser_stack_picker_port_falls_back_without_exiting(self) -> None:
        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        # Only the picker port is non-fatal; the VNC/noVNC/CDP ports stay fatal.
        self.assertIn(
            'for port in "$VNC_PORT" "$NOVNC_PORT" "$CDP_PORT"; do', stack
        )
        match = re.search(
            r"# BEGIN picker-port fallback\n(.*?)\n# END picker-port fallback",
            stack,
            re.S,
        )
        self.assertIsNotNone(match, "picker-port fallback block not found")
        block = match.group(1)

        cases = {
            "abc": "7685",
            "0": "7685",
            "70000": "7685",
            "": "7685",
            "7686": "7686",
            "65535": "65535",
        }
        for raw, expected in cases.items():
            source = (
                "log() { printf '%s' \"$*\" >&2; }\n"
                f"PICKER_PORT='{raw}'\n"
                f"{block}\n"
                'printf %s "$PICKER_PORT"\n'
            )
            result = subprocess.run(
                ["bash", "-c", source],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, (raw, result.stderr))
            self.assertEqual(result.stdout, expected, raw)
            if expected == "7685":
                self.assertIn("falling back to 7685", result.stderr, raw)
            else:
                self.assertNotIn("falling back", result.stderr, raw)

    def test_compose_publishes_only_the_authenticated_browser_surface(self) -> None:
        compose = yaml.safe_load(
            (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        )
        service = compose["services"]["holyclauder"]
        browser_mapping = (
            "127.0.0.1:${HOLYCLAUDER_BROWSER_PORT:-27683}:"
            "${HOLYCLAUDER_BROWSER_CONTAINER_PORT:-7684}"
        )
        self.assertIn(browser_mapping, service["ports"])
        for mapping in service["ports"]:
            self.assertNotIn("5900", mapping)
            self.assertNotIn("6080", mapping)
            self.assertNotIn("9222", mapping)
            self.assertTrue(
                mapping.startswith("127.0.0.1:"), f"not loopback: {mapping}"
            )
        self.assertIn(
            "${HOLYCLAUDER_BROWSER_PROFILE_DIR:-./data/browser}:"
            "/home/dev/.config/holyclauder/browser",
            service["volumes"],
        )
        env = service["environment"]
        for expected in (
            "HOLYCLAUDER_BROWSER_MODE=${HOLYCLAUDER_BROWSER_MODE:-}",
            "HOLYCLAUDER_BROWSER_ENABLED=${HOLYCLAUDER_BROWSER_ENABLED:-1}",
            "HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR="
            "/home/dev/.config/holyclauder/browser",
        ):
            self.assertIn(expected, env, expected)

    def test_env_example_documents_every_browser_knob(self) -> None:
        env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        for name in (
            "HOLYCLAUDER_BROWSER_MODE",
            "HOLYCLAUDER_BROWSER_ENABLED",
            "HOLYCLAUDER_BROWSER_PORT",
            "HOLYCLAUDER_BROWSER_CONTAINER_PORT",
            "HOLYCLAUDER_BROWSER_PROFILE_DIR",
            "HOLYCLAUDER_BROWSER_RESOLUTION",
            "HOLYCLAUDER_BROWSER_DISPLAY",
            "HOLYCLAUDER_BROWSER_DOWNLOAD_DIR",
            "HOLYCLAUDER_BROWSER_VNC_PORT",
            "HOLYCLAUDER_BROWSER_NOVNC_PORT",
            "HOLYCLAUDER_BROWSER_CDP_PORT",
        ):
            self.assertIn(name, env_example, name)
        self.assertIn(
            "HOLYCLAUDER_BROWSER_DOWNLOAD_DIR=/workspace/.downloads", env_example
        )
        # The three modes and the desktop/server recommendation are documented.
        for token in ("remote", "local", "off"):
            self.assertIn(token, env_example, token)
        for token in ("Windows", "macOS", "servers", "headless", "LAN", "tunnels"):
            self.assertIn(token, env_example, token)
        self.assertIn("HOLYCLAUDER_BROWSER_ENABLED", env_example)

    def test_download_dir_defaults_inside_the_workspace_mount(self) -> None:
        self.assertEqual(DEFAULT_BROWSER_DOWNLOAD_DIR, "/workspace/.downloads")
        self.assertTrue(
            DEFAULT_BROWSER_DOWNLOAD_DIR.startswith(DEFAULT_WORKSPACE_ROOT + "/")
        )
        config = RouterConfig.from_env({"TTYD_PASSWORD": "pw"})
        self.assertEqual(config.browser_download_dir, DEFAULT_BROWSER_DOWNLOAD_DIR)

    def test_entrypoint_owns_private_profile_and_workspace_downloads(self) -> None:
        entrypoint = (REPO_ROOT / "scripts/entrypoint.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            'BROWSER_DOWNLOAD_DIR="${HOLYCLAUDER_BROWSER_DOWNLOAD_DIR:-'
            '$WORKSPACE_DIR/.downloads}"',
            entrypoint,
        )
        self.assertIn('prepare_dir "$BROWSER_PROFILE_DIR"', entrypoint)
        self.assertIn('chmod 0700 "$BROWSER_PROFILE_DIR"', entrypoint)
        self.assertIn('prepare_dir "$BROWSER_DOWNLOAD_DIR"', entrypoint)
        # prepare_dir chowns only the mount root, never its contents.
        self.assertIn('chown "$PUID:$PGID" "$path"', entrypoint)
        self.assertNotIn(
            'chown -R "$PUID:$PGID" "$BROWSER_PROFILE_DIR"', entrypoint
        )

    def test_entrypoint_honors_browser_download_dir_override(self) -> None:
        # Execute the real assignment so the override and workspace default stay
        # in sync with the value browser-stack.sh consumes.
        entrypoint = (REPO_ROOT / "scripts/entrypoint.sh").read_text(
            encoding="utf-8"
        )
        match = re.search(r"^BROWSER_DOWNLOAD_DIR=.*$", entrypoint, re.MULTILINE)
        self.assertIsNotNone(match, "BROWSER_DOWNLOAD_DIR assignment not found")
        assignment = match.group(0)
        script = (
            "WORKSPACE_DIR=/workspace\n"
            f"{assignment}\n"
            'printf %s "$BROWSER_DOWNLOAD_DIR"\n'
        )
        base_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}

        default = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            env=base_env,
            check=False,
        )
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertEqual(default.stdout, "/workspace/.downloads")

        override = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            env={
                **base_env,
                "HOLYCLAUDER_BROWSER_DOWNLOAD_DIR": "/custom/downloads",
            },
            check=False,
        )
        self.assertEqual(override.returncode, 0, override.stderr)
        self.assertEqual(override.stdout, "/custom/downloads")

    def test_browser_stack_seeds_chromium_download_preferences(self) -> None:
        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        for needle in (
            "/workspace/.downloads",
            'prefs_dir="$PROFILE_DIR/Default"',
            'prefs_file="$prefs_dir/Preferences"',
            '"default_directory"',
            '"prompt_for_download"',
            '"directory_upgrade"',
            '"savefile"',
            "os.replace(tmp_path, prefs_path)",
            "XDG_DOWNLOAD_DIR",
            "Browser.setDownloadBehavior",
            '"downloadPath": download_dir',
        ):
            self.assertIn(needle, stack, needle)
        # Downloads are redirected without weakening Safe Browsing or granting
        # blanket automatic downloads.
        self.assertNotIn('safebrowsing["enabled"] = False', stack)
        self.assertNotIn("automatic_downloads", stack)
        # Preferences are seeded before Chromium starts, and the merge is
        # non-destructive (loads existing JSON rather than truncating it).
        self.assertLess(
            stack.index("seed_download_preferences\n"),
            stack.index('"$CHROMIUM_BIN" ${CHROMIUM_FLAGS'),
        )
        self.assertIn('json.load(handle)', stack)
        # A fresh profile and an existing profile both stay possible.
        self.assertIn("except FileNotFoundError:", stack)

    def test_browser_stack_preferences_seed_merges_without_data_loss(self) -> None:
        # Execute the embedded Preferences-seeding program against a temporary
        # profile. This catches shell/Python variable mismatches that a string
        # assertion cannot, while staying image-independent.
        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        match = re.search(
            r"<<'PY'(?: \|\| log [^\n]*)?\n(.*?)\nPY\n", stack, re.S
        )
        self.assertIsNotNone(match, "Preferences seeding heredoc not found")
        snippet = match.group(1)

        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "Default"
            profile.mkdir()
            preferences = profile / "Preferences"
            preferences.write_text(
                json.dumps(
                    {
                        "unrelated": True,
                        "download": {"other": 1},
                        "safebrowsing": {"enabled": True},
                    }
                ),
                encoding="utf-8",
            )

            def seed() -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        snippet,
                        str(preferences),
                        "/workspace/.downloads",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )

            first = seed()
            self.assertEqual(first.returncode, 0, first.stderr)
            data = json.loads(preferences.read_text(encoding="utf-8"))
            self.assertTrue(data["unrelated"])
            self.assertEqual(data["download"]["other"], 1)
            self.assertEqual(
                data["download"]["default_directory"], "/workspace/.downloads"
            )
            self.assertIs(data["download"]["prompt_for_download"], False)
            self.assertIs(data["download"]["directory_upgrade"], True)
            self.assertEqual(
                data["savefile"]["default_directory"], "/workspace/.downloads"
            )
            self.assertIs(data["safebrowsing"]["enabled"], True)
            self.assertNotIn(
                "automatic_downloads",
                (data.get("profile") or {}).get(
                    "default_content_setting_values", {}
                ),
            )
            self.assertEqual(preferences.stat().st_mode & 0o777, 0o600)

            # Idempotent: an unchanged file is not rewritten.
            first_text = preferences.read_text(encoding="utf-8")
            first_mtime = preferences.stat().st_mtime_ns
            second = seed()
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(preferences.read_text(encoding="utf-8"), first_text)
            self.assertEqual(preferences.stat().st_mtime_ns, first_mtime)

    def test_browser_stack_corrupt_preferences_backups_are_unique(self) -> None:
        # Repeated corruption in the same wall-clock second must not clobber an
        # earlier recovery copy.
        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        match = re.search(
            r"<<'PY'(?: \|\| log [^\n]*)?\n(.*?)\nPY\n", stack, re.S
        )
        self.assertIsNotNone(match, "Preferences seeding heredoc not found")
        snippet = match.group(1)

        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "Default"
            profile.mkdir()
            preferences = profile / "Preferences"

            def seed() -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        snippet,
                        str(preferences),
                        "/workspace/.downloads",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )

            for _ in range(2):
                preferences.write_text("{not valid json", encoding="utf-8")
                result = seed()
                self.assertEqual(result.returncode, 0, result.stderr)

            backups = sorted(profile.glob("Preferences.corrupt-*"))
            self.assertEqual(len(backups), 2, backups)
            for backup in backups:
                self.assertEqual(
                    backup.read_text(encoding="utf-8"), "{not valid json"
                )

    def test_image_bakes_no_profile_or_workspace_state(self) -> None:
        dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
        for excluded in ("data/", "workspace/", ".env", ".env.*"):
            self.assertIn(excluded, dockerignore, excluded)
        dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        for forbidden in (
            "COPY data",
            "COPY ./data",
            "COPY workspace",
            "COPY ./workspace",
            "ADD data",
            "ADD workspace",
        ):
            self.assertNotIn(forbidden, dockerfile, forbidden)
        # The browser contract explicitly documents a runtime bind mount.
        self.assertIn(
            "no\n# Chromium profile, cookie, or credential state is baked into the image",
            dockerfile,
        )

    def test_docs_explain_profile_persistence_downloads_and_clearing(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        configuration = (REPO_ROOT / "docs/configuration.md").read_text(
            encoding="utf-8"
        )
        context = (REPO_ROOT / "CONTEXT.md").read_text(encoding="utf-8")
        combined = "\n".join((readme, configuration, context))
        for needle in (
            "data/browser",
            "0700",
            "/workspace/.downloads",
            "rm -rf",
            "survive",
            "Show Hidden",
        ):
            self.assertIn(needle, combined, needle)
        self.assertIn("credential", combined.lower())

    def test_files_route_surfaces_the_downloads_directory(self) -> None:
        files = (REPO_ROOT / "scripts/holyclauder_router/files.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('DOWNLOADS_SUBDIR = ".downloads"', files)
        self.assertIn('"has_downloads_dir": has_downloads_dir', files)
        self.assertIn('"downloads_path": DOWNLOADS_SUBDIR', files)
        ui = (REPO_ROOT / "scripts/holyclauder_router/files_ui.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('id="hc-files-downloads-btn"', ui)
        self.assertIn('loadDirectory(".downloads")', ui)


class _ClientPageParser(HTMLParser):
    """Collect the meta tags and links from the generated noVNC wrapper."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.metas: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "meta":
            self.metas.append(values)
        elif tag == "a":
            self.links.append(values)


def _generated_client_index() -> str:
    installer = (REPO_ROOT / "scripts/install-developer-tools.sh").read_text(
        encoding="utf-8"
    )
    match = re.search(
        r"cat > /usr/share/novnc/index\.html <<'HTML'\n(.*?)\nHTML\n",
        installer,
        re.S,
    )
    assert match is not None, "generated noVNC index.html heredoc not found"
    return match.group(1)


def _client_query(link: str) -> dict[str, list[str]]:
    parts = urlsplit(link)
    return parse_qs(parts.query, keep_blank_values=True)


class TestBrowserClientHardening(unittest.TestCase):
    """Structural contracts for the origin-root noVNC client page."""

    def test_generated_client_page_is_responsive_and_auto_connects(self) -> None:
        page = _generated_client_index()
        parser = _ClientPageParser()
        parser.feed(page)

        viewports = [
            meta["content"]
            for meta in parser.metas
            if meta.get("name") == "viewport"
        ]
        self.assertEqual(len(viewports), 1, viewports)
        self.assertIn("width=device-width", viewports[0])
        self.assertIn("initial-scale=1.0", viewports[0])
        self.assertIn("viewport-fit=cover", viewports[0])

        # Both the meta refresh and the visible fallback link must point at
        # the relative vnc.html client (never an absolute origin), so the
        # authenticated origin-root proxy keeps carrying every request.
        refresh = [
            meta["content"]
            for meta in parser.metas
            if meta.get("http-equiv", "").lower() == "refresh"
        ]
        self.assertEqual(len(refresh), 1, refresh)
        match = re.search(r"url=(\S+)$", refresh[0])
        self.assertIsNotNone(match, refresh[0])
        refresh_href = match.group(1)

        candidate_links = [
            link.get("href", "")
            for link in parser.links
            if link.get("href", "").startswith("vnc.html")
        ]
        self.assertEqual(len(candidate_links), 1, parser.links)

        for href in (refresh_href, candidate_links[0]):
            self.assertFalse(
                urlsplit(href).netloc,
                f"client link must stay origin-root relative: {href}",
            )
            self.assertEqual(urlsplit(href).path, "vnc.html")
            query = _client_query(href)
            self.assertEqual(query.get("autoconnect"), ["1"])
            self.assertEqual(query.get("resize"), ["scale"])
            self.assertEqual(query.get("path"), ["websockify"])
            self.assertEqual(query.get("reconnect"), ["1"])
            self.assertEqual(query.get("reconnect_delay"), ["1000"])
            self.assertEqual(query.get("show_dot"), ["1"])

        # Client-side scaling must be the configured mode; remote resizing is
        # explicitly out of scope for the fixed Xvfb display.
        self.assertNotIn("resize=remote", page)
        self.assertNotIn("resize=off", page)

    def test_generated_client_page_has_readable_mobile_layout(self) -> None:
        page = _generated_client_index()
        self.assertIn("viewport-fit=cover", page)
        self.assertIn("env(safe-area-inset-top)", page)
        self.assertIn("env(safe-area-inset-bottom)", page)
        self.assertIn("system-ui", page)
        self.assertIn("clamp(", page)
        # The wrapper must not hard-code a pixel width that would overflow a
        # phone viewport.
        self.assertNotIn("width: 1440px", page)
        self.assertNotIn("width:1440px", page)

    def test_vnc_stack_enables_text_clipboard_without_weakening_loopback(
        self,
    ) -> None:
        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        start = stack.index('x11vnc -display "$DISPLAY_NUM"')
        end = stack.index('pids+=("$!")', start)
        invocation = stack[start:end]
        self.assertIn("-seldir send,recv", invocation)
        self.assertIn("-listen 127.0.0.1", invocation)
        self.assertIn("-localhost", invocation)
        for disabled in ("-noclipboard", "-nosetclipboard", "-viewonly"):
            self.assertNotIn(disabled, invocation, disabled)
        # Clipboard rides the existing loopback-only VNC port; no new listener
        # or host binding is introduced for it.
        self.assertEqual(invocation.count("-rfbport"), 1)
        self.assertNotIn("0.0.0.0:", invocation)

    def test_chromium_keeps_normal_window_for_picker_and_toolbar(self) -> None:
        stack = (REPO_ROOT / "scripts/browser-stack.sh").read_text(
            encoding="utf-8"
        )
        for forbidden in ("--kiosk", "--app=", "--start-fullscreen"):
            self.assertNotIn(forbidden, stack, forbidden)
        self.assertIn("--new-window", stack)
        self.assertIn("$PICKER_URL", stack)

    def test_docs_document_input_clipboard_scaling_mobile_and_limits(
        self,
    ) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        configuration = (REPO_ROOT / "docs/configuration.md").read_text(
            encoding="utf-8"
        )
        env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        combined = "\n".join((readme, configuration, env_example))
        for needle in (
            "HOLYCLAUDER_BROWSER_RESOLUTION",
            "resize=scale",
            "text only",
            "Clipboard",
            "touch",
            "fixed resolution",
            "drag-and-drop",
            "Files route",
            "secure context",
        ):
            self.assertIn(needle, combined, needle)
        self.assertIn("HOLYCLAUDER_BROWSER_RESOLUTION", env_example)
        self.assertIn("never resized", env_example)


if __name__ == "__main__":
    unittest.main()
