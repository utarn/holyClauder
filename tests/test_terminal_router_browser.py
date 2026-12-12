"""Tests for the authenticated noVNC browser surface and image contract."""
from __future__ import annotations

import base64
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml
from aiohttp import ClientSession, WSServerHandshakeError, WSMsgType, web
from multidict import CIMultiDict

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holyclauder_router.apps import AppsService  # noqa: E402
from holyclauder_router.browser import (  # noqa: E402
    BROWSER_DISABLED_MESSAGE,
    BROWSER_UNAVAILABLE_MESSAGE,
    browser_reserved_ports,
    build_browser_request_headers,
    build_browser_websocket_headers,
    create_browser_app,
)
from holyclauder_router.config import RouterConfig  # noqa: E402
from holyclauder_router.preview import (  # noqa: E402
    PREVIEW_RESERVED_PORTS,
    PreviewService,
    is_reserved_preview_port,
)
from holyclauder_router.security import expected_basic_credentials  # noqa: E402


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


class TestBrowserConfigAndHeaders(unittest.TestCase):
    def test_defaults_and_port_overrides(self) -> None:
        config = RouterConfig.from_env({"TTYD_PASSWORD": "pw"})
        self.assertTrue(config.browser_enabled)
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
            "/home/dev/.local/state/browser/downloads",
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

    def test_disable_parsing_is_explicit_and_defaults_enabled(self) -> None:
        for disabled in ("0", "false", "FALSE", "no", "off"):
            config = RouterConfig.from_env(
                {
                    "TTYD_PASSWORD": "pw",
                    "HOLYCLAUDER_BROWSER_ENABLED": disabled,
                }
            )
            self.assertFalse(config.browser_enabled, disabled)
        for enabled in ("1", "true", "yes", "on", ""):
            config = RouterConfig.from_env(
                {
                    "TTYD_PASSWORD": "pw",
                    "HOLYCLAUDER_BROWSER_ENABLED": enabled,
                }
            )
            self.assertTrue(config.browser_enabled, enabled)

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
            browser_reserved_ports(config), {16080, 15900, 17684, 19222}
        )
        service = PreviewService(
            AppsService(),
            reserved_ports=frozenset(browser_reserved_ports(config)),
        )
        for port in (16080, 15900, 17684, 19222):
            self.assertTrue(service.is_reserved_port(port))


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

    def _config(self, backend: str, *, enabled: bool = True, password: str = "browser-pw") -> RouterConfig:
        return RouterConfig(
            password=password.encode("utf-8"),
            browser_enabled=enabled,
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
            create_browser_app(self._config(backend, enabled=False))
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
        self.assertIn(
            "s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-browser",
            dockerfile,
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
            "HOLYCLAUDER_BROWSER_ENABLED=${HOLYCLAUDER_BROWSER_ENABLED:-1}",
            "HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR="
            "/home/dev/.config/holyclauder/browser",
        ):
            self.assertIn(expected, env, expected)

    def test_env_example_documents_every_browser_knob(self) -> None:
        env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        for name in (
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


if __name__ == "__main__":
    unittest.main()
