"""Tests for the authenticated /studio split-screen Agent and live Preview route."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import os
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import holyclauder_router  # noqa: E402
from holyclauder_router.apps import AppsService, DetectedApp  # noqa: E402
from holyclauder_router.chrome import MISSION_CONTROL_MARKER  # noqa: E402
from holyclauder_router.config import RouterConfig  # noqa: E402
from holyclauder_router.i18n import UI_STRINGS  # noqa: E402
from holyclauder_router.preview import PREVIEW_COOKIE_NAME, PreviewService  # noqa: E402
from holyclauder_router.routing import (  # noqa: E402
    is_router_owned_path,
    is_studio_page_path,
    is_studio_path,
    resolve_proxy_route,
)
from holyclauder_router.studio import (  # noqa: E402
    STUDIO_DEFAULT_AGENT_DIR,
    STUDIO_DEFAULT_SPLIT_RATIO,
    STUDIO_MAX_SPLIT_RATIO,
    STUDIO_MIN_SPLIT_RATIO,
    STUDIO_MOBILE_BREAKPOINT_PX,
    STUDIO_MOBILE_FRAME_HEIGHT_PX,
    STUDIO_MOBILE_FRAME_WIDTH_PX,
    STUDIO_PAGE_MARKER,
    STUDIO_SPLIT_STORAGE_KEY,
    agent_iframe_src,
    render_studio_html,
)
import terminal_router_html  # noqa: E402

try:
    import aiohttp  # noqa: F401
    from aiohttp import ClientSession, web

    HAS_AIOHTTP = True
except ImportError:
    HAS_AIOHTTP = False


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _extract_i18n_keys(html: str) -> set[str]:
    pattern = re.compile(
        r'data-i18n(?:-(?:title|aria-label|placeholder|page-title))?="([^"]+)"'
    )
    return set(pattern.findall(html))


def _agent_frame_src(html: str) -> str:
    match = re.search(
        r'id="hc-studio-claude-frame"[^>]*\bsrc="([^"]*)"', html
    )
    assert match is not None, "agent iframe must render an explicit src"
    return match.group(1)


def _load_router_module(name: str, password: str):
    previous_pw = os.environ.get("TTYD_PASSWORD")
    os.environ["TTYD_PASSWORD"] = password
    try:
        spec = importlib.util.spec_from_file_location(
            name, SCRIPTS_DIR / "terminal-router.py"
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


class TestStudioRenderingAndRouting(unittest.TestCase):
    def test_studio_html_structure_chrome_toolbar_splitter_mobile_tabs_and_empty_state(
        self,
    ) -> None:
        html = render_studio_html()
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn(f'class="{STUDIO_PAGE_MARKER} hc-studio-shell"', html)
        self.assertIn(f'class="{MISSION_CONTROL_MARKER}"', html)
        self.assertIn('data-hc-active="studio"', html)
        self.assertIn(
            'class="hc-mc-tab active" href="/studio" data-hc-nav="studio" aria-current="page"',
            html,
        )

        # Agent iframe & Preview iframe both mounted in initial DOM
        self.assertIn('id="hc-studio-claude-frame"', html)
        self.assertIn('src="/claude/"', html)
        self.assertIn('id="hc-studio-preview-frame"', html)

        # Draggable splitter with accessibility attributes and localStorage persistence
        self.assertIn('id="hc-studio-splitter"', html)
        self.assertIn('role="separator"', html)
        self.assertIn('aria-orientation="vertical"', html)
        self.assertIn('tabindex="0"', html)
        self.assertIn(STUDIO_SPLIT_STORAGE_KEY, html)
        self.assertIn(".hc-studio-workspace.is-resizing iframe{pointer-events:none}", html)

        # Preview toolbar controls
        self.assertIn('id="hc-studio-app-select"', html)
        self.assertIn('id="hc-studio-refresh-apps"', html)
        self.assertIn('id="hc-studio-path-form"', html)
        self.assertIn('id="hc-studio-path-input"', html)
        self.assertIn('id="hc-studio-reload"', html)
        self.assertIn('id="hc-studio-vp-desktop"', html)
        self.assertIn('id="hc-studio-vp-mobile"', html)
        self.assertIn(
            f"{STUDIO_MOBILE_FRAME_WIDTH_PX}×{STUDIO_MOBILE_FRAME_HEIGHT_PX}", html
        )
        self.assertIn(f"width:{STUDIO_MOBILE_FRAME_WIDTH_PX}px", html)
        self.assertIn(f"height:{STUDIO_MOBILE_FRAME_HEIGHT_PX}px", html)
        self.assertIn('id="hc-studio-open-preview"', html)
        self.assertIn('id="hc-studio-open-direct"', html)
        self.assertIn("http://127.0.0.1:", html)

        # Narrow viewport (< 900px) Agent / Preview tab switcher keeping panes mounted
        self.assertEqual(STUDIO_MOBILE_BREAKPOINT_PX, 900)
        self.assertIn("@media (max-width:899px)", html)
        self.assertIn('id="hc-studio-tab-agent"', html)
        self.assertIn('id="hc-studio-tab-preview"', html)
        self.assertIn("visibility:hidden;opacity:0;pointer-events:none", html)

        # Empty state guidance
        self.assertIn('id="hc-studio-empty"', html)
        self.assertIn('id="hc-studio-empty-refresh"', html)
        self.assertIn('href="/"', html)

    def test_studio_remote_browser_action_and_disabled_state(self) -> None:
        surface = "http://myhost.example:27683/"
        html = render_studio_html(browser_url=surface)
        self.assertIn('id="hc-studio-open-browser"', html)
        self.assertIn('data-hc-action="open-browser"', html)
        self.assertIn(f'href="{surface}"', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('rel="noopener noreferrer"', html)
        self.assertIn('data-i18n="studio.openBrowser"', html)
        self.assertIn(UI_STRINGS["en"]["studio.openBrowser"], html)
        https_surface = "https://myhost.example:27683/"
        self.assertIn(
            f'href="{https_surface}"',
            render_studio_html(browser_url=https_surface),
        )
        for lang in ("en", "th", "zh"):
            localized = render_studio_html(lang=lang, browser_url=surface)
            self.assertIn(UI_STRINGS[lang]["studio.openBrowser"], localized)

        disabled = render_studio_html(
            browser_url=surface, browser_mode="off"
        )
        self.assertIn('data-hc-browser-state="disabled"', disabled)
        self.assertIn('data-i18n="browser.disabled"', disabled)
        self.assertNotIn('data-hc-action="open-browser"', disabled)
        self.assertNotIn(f'href="{surface}"', disabled)
        self.assertIn("var BROWSER_ENABLED = false;", disabled)

        # Local mode omits the remote-browser action entirely (the browser
        # lives on the Docker host) while keeping the local preview affordances
        # and the rest of the workspace.
        local = render_studio_html(browser_url=surface, browser_mode="local")
        self.assertNotIn('id="hc-studio-open-browser"', local)
        self.assertNotIn('data-hc-action="open-browser"', local)
        self.assertNotIn('data-hc-browser-state="disabled"', local)
        self.assertIn('id="hc-studio-open-preview"', local)
        self.assertIn('id="hc-studio-open-direct"', local)
        self.assertIn("var BROWSER_ENABLED = false;", local)
        self.assertIn('id="hc-studio-app-select"', local)
        self.assertIn('id="hc-studio-path-input"', local)
        self.assertIn('id="hc-studio-vp-desktop"', local)
        self.assertIn('id="hc-studio-vp-mobile"', local)
        self.assertIn('id="hc-studio-agent-pane"', local)

        # Remote mode keeps the enabled anchor and browser plumbing.
        self.assertIn("var BROWSER_ENABLED = true;", html)

    def test_studio_agent_frame_uses_raw_selected_app_directory(self) -> None:
        html = render_studio_html(agent_cwd="/workspace/vite-demo")
        self.assertEqual(
            _agent_frame_src(html), "/claude/?arg=/workspace/vite-demo"
        )
        # ttyd-mobile 1.7.9 does not percent-decode URL arguments, so the path
        # is embedded raw. Encoded forms such as %20/%26/%2B reach the launcher
        # literally and fail; the router's yarl proxy normalizes %2F before
        # ttyd, but raw is still the robust choice.
        self.assertNotIn("%2F", html)

        nested = render_studio_html(
            agent_cwd="/workspace/group/npm-app@1.2+dev_x~y"
        )
        self.assertEqual(
            _agent_frame_src(nested),
            "/claude/?arg=/workspace/group/npm-app@1.2+dev_x~y",
        )
        # One iframe src, fixed for the page load: the client never re-points it.
        self.assertEqual(
            html.count('id="hc-studio-claude-frame"'), 1
        )
        self.assertNotIn('hc-studio-claude-frame").src', html)
        self.assertNotIn("claudeFrame.src", html)

    def test_studio_agent_frame_defaults_for_workspace_none_and_unsafe_paths(
        self,
    ) -> None:
        for value in (
            None,
            "",
            STUDIO_DEFAULT_AGENT_DIR,
            "/workspace/",
            "/",
            "relative/path",
            "C:\\workspace\\proj",
        ):
            with self.subTest(value=value):
                self.assertEqual(agent_iframe_src(value), "/claude/")
                self.assertEqual(
                    _agent_frame_src(render_studio_html(agent_cwd=value)),
                    "/claude/",
                )

        self.assertEqual(
            agent_iframe_src("/workspace/proj/"),
            "/claude/?arg=/workspace/proj",
        )

        unsafe = [
            "/workspace/my project",  # browser turns the space into %20
            "/workspace/100%",  # percent escapes travel literally
            "/workspace/a&b",  # splits the ttyd query fragment
            "/workspace/a#b",  # fragment delimiter
            "/workspace/a?b",  # would start a second query
            "/workspace/a<b>",
            '/workspace/a"b',
            "/workspace/a'b",
            "/workspace/a\\b",
            "/workspace/a\nb",
            "/workspace/../etc",
            "/workspace/a/../../etc",
            "/workspace//double",
            "/workspace/โปรเจกต์",
        ]
        for value in unsafe:
            with self.subTest(value=value):
                self.assertEqual(agent_iframe_src(value), "/claude/")

        # Attribute-breakout / XSS attempts never reach the iframe src.
        injection = '/workspace/x"><script>alert(1)</script>'
        self.assertEqual(agent_iframe_src(injection), "/claude/")
        self.assertNotIn("<script>alert(1)</script>", render_studio_html(agent_cwd=injection))

    def test_studio_agent_frame_requires_workspace_containment(self) -> None:
        # Defense in depth: only /workspace and its descendants may reach the
        # iframe, even though the launcher also enforces containment. Paths
        # that merely share the prefix (``/workspacefoo``) are not descendants.
        for value in (
            "/etc/passwd",
            "/tmp/x",
            "/workspacefoo",
            "/workspacefoo/proj",
            "/workspace-other/proj",
        ):
            with self.subTest(value=value):
                self.assertEqual(agent_iframe_src(value), "/claude/")
                self.assertEqual(
                    _agent_frame_src(render_studio_html(agent_cwd=value)),
                    "/claude/",
                )

        self.assertEqual(
            agent_iframe_src("/workspace/proj"),
            "/claude/?arg=/workspace/proj",
        )
        self.assertEqual(
            _agent_frame_src(render_studio_html(agent_cwd="/workspace/proj")),
            "/claude/?arg=/workspace/proj",
        )

    def test_studio_i18n_keys_complete_in_en_th_and_zh(self) -> None:
        html = render_studio_html()
        used_keys = _extract_i18n_keys(html)
        self.assertGreater(len(used_keys), 20)
        for key in used_keys:
            self.assertIn(key, UI_STRINGS["en"], f"missing EN translation for {key}")
            self.assertIn(key, UI_STRINGS["th"], f"missing TH translation for {key}")
            self.assertIn(key, UI_STRINGS["zh"], f"missing ZH translation for {key}")
            self.assertTrue(UI_STRINGS["en"][key].strip(), f"blank EN for {key}")
            self.assertTrue(UI_STRINGS["th"][key].strip(), f"blank TH for {key}")
            self.assertTrue(UI_STRINGS["zh"][key].strip(), f"blank ZH for {key}")
        for text in UI_STRINGS["th"].values():
            self.assertNotIn("ฃ", text)
            self.assertNotIn("ฅ", text)

        th_html = render_studio_html(lang="th")
        self.assertIn('lang="th"', th_html)
        self.assertIn(UI_STRINGS["th"]["studio.emptyTitle"], th_html)
        self.assertIn(UI_STRINGS["th"]["studio.tabPreview"], th_html)

        zh_html = render_studio_html(lang="zh")
        self.assertIn('lang="zh"', zh_html)
        self.assertIn(UI_STRINGS["zh"]["studio.emptyTitle"], zh_html)
        self.assertIn(UI_STRINGS["zh"]["studio.tabPreview"], zh_html)

    def test_studio_routing_predicates_and_exports(self) -> None:
        self.assertTrue(is_studio_page_path("/studio"))
        self.assertTrue(is_studio_page_path("/studio/"))
        self.assertTrue(is_studio_page_path("/studio?port=5173"))
        self.assertTrue(is_studio_page_path("/studio/?port=5173"))
        self.assertFalse(is_studio_page_path("/studio/extra"))
        self.assertFalse(is_studio_page_path("/studio-assets/app.js"))

        self.assertTrue(is_studio_path("/studio/extra"))
        self.assertTrue(is_router_owned_path("/studio"))
        self.assertTrue(is_router_owned_path("/studio/"))
        self.assertTrue(is_router_owned_path("/studio/extra"))
        self.assertIsNone(resolve_proxy_route("/studio"))
        self.assertIsNone(resolve_proxy_route("/studio/"))

        self.assertEqual(STUDIO_MIN_SPLIT_RATIO, 0.2)
        self.assertEqual(STUDIO_MAX_SPLIT_RATIO, 0.8)
        self.assertEqual(STUDIO_DEFAULT_SPLIT_RATIO, 0.5)
        self.assertIs(holyclauder_router.render_studio_html, render_studio_html)
        self.assertIs(holyclauder_router.is_studio_page_path, is_studio_page_path)
        self.assertEqual(
            holyclauder_router.STUDIO_SPLIT_STORAGE_KEY, STUDIO_SPLIT_STORAGE_KEY
        )

    def test_terminal_embed_mode_chrome_present_for_claude(self) -> None:
        sample = b"<html><head><title>claude</title></head><body><div id='terminal-container'></div></body></html>"
        rewritten, removed = terminal_router_html.rewrite_response(
            "GET", "/claude/", sample, "text/html; charset=utf-8", ""
        )
        self.assertFalse(removed)
        text = rewritten.decode("utf-8")
        self.assertIn("html.hc-embed-mode .hc-mc-tabs{display:none}", text)
        self.assertIn('class="hc-embed-title"', text)
        self.assertIn("window.self !== window.top", text)
        self.assertIn('class="hc-mc-bar"', text)
        self.assertIn('class="hc-kb-toggle"', text)

    def test_dockerfile_imports_studio_module(self) -> None:
        dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("holyclauder_router.studio", dockerfile)


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed in this Python interpreter")
class TestStudioHttpIntegration(unittest.TestCase):
    def test_studio_auth_methods_html_and_preview_fallback_protection(self) -> None:
        async def scenario() -> None:
            router_mod = _load_router_module(
                "terminal_router_studio_test", "studio-secret"
            )
            preview_hits: list[str] = []

            async def fake_preview_app(request: web.Request) -> web.Response:
                preview_hits.append(request.raw_path)
                return web.Response(text="preview-app-body", content_type="text/html")

            runners: list[web.AppRunner] = []

            async def start_server(app: web.Application) -> tuple[str, int]:
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
                runners.append(runner)
                return f"http://127.0.0.1:{port}", port

            try:
                app_backend = web.Application()
                app_backend.router.add_route("*", "/{tail:.*}", fake_preview_app)
                _, app_port = await start_server(app_backend)

                detected = DetectedApp(
                    port=app_port,
                    source="container",
                    label="vite-demo",
                    family="ipv4",
                    target_host="127.0.0.1",
                    preview_url=f"/preview/{app_port}/",
                    studio_url=f"/studio?port={app_port}",
                    direct_url=f"http://127.0.0.1:{app_port}",
                    project="vite-demo",
                    process="vite",
                    agent_cwd="/workspace/vite-demo",
                )
                apps_service = AppsService(
                    container_detector=lambda: [detected],
                    sibling_detector=lambda: asyncio.sleep(0, result=([], "unmounted")),
                )
                preview_service = PreviewService(apps_service)
                cfg = RouterConfig(
                    password="studio-secret",
                    shell_backend="http://127.0.0.1:1",
                    claude_backend="http://127.0.0.1:1",
                    pgadmin_backend="http://127.0.0.1:1",
                )
                router_app = router_mod.create_app(
                    config=cfg,
                    apps_service=apps_service,
                    preview_service=preview_service,
                )
                base_url, _ = await start_server(router_app)
                auth = {"Authorization": _basic_header("studio-secret")}

                async with ClientSession() as client:
                    # 1. Unauthenticated /studio and /studio/ return 401
                    for path in ("/studio", "/studio/", "/studio?port=3000"):
                        async with client.get(f"{base_url}{path}") as resp:
                            self.assertEqual(resp.status, 401, path)
                            self.assertIn("Basic", resp.headers.get("WWW-Authenticate", ""))

                    # 2. Authenticated GET /studio, /studio/, and /studio?port=...
                    for path in ("/studio", "/studio/", f"/studio?port={app_port}"):
                        async with client.get(f"{base_url}{path}", headers=auth) as resp:
                            self.assertEqual(resp.status, 200, path)
                            self.assertEqual(resp.content_type, "text/html")
                            self.assertEqual(resp.charset, "utf-8")
                            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                            body = await resp.text()
                            self.assertIn(STUDIO_PAGE_MARKER, body)
                            self.assertIn('data-hc-active="studio"', body)
                            self.assertIn('id="hc-studio-claude-frame"', body)
                            self.assertIn('id="hc-studio-preview-frame"', body)
                            self.assertIn('id="hc-studio-splitter"', body)
                            self.assertIn('id="hc-studio-open-direct"', body)
                            self.assertIn('id="hc-studio-tab-preview"', body)
                            if path.endswith(f"port={app_port}"):
                                # The selected app's Compose directory reaches
                                # the agent iframe, raw (ttyd does not decode).
                                self.assertIn(
                                    'src="/claude/?arg=/workspace/vite-demo"',
                                    body,
                                )
                            else:
                                self.assertIn('src="/claude/"', body)

                    # 3. Authenticated HEAD /studio returns 200 with empty body
                    async with client.head(f"{base_url}/studio", headers=auth) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                        self.assertEqual(await resp.read(), b"")

                    # 4. Unsupported methods return 405
                    for method, path in (("POST", "/studio"), ("DELETE", "/studio/")):
                        async with client.request(
                            method, f"{base_url}{path}", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 405)
                            self.assertEqual(resp.headers.get("Allow"), "GET, HEAD")

                    # 5. Preview cookie must never hijack /studio, /studio/, or /studio/unknown
                    cookie_hdr = {
                        **auth,
                        "Cookie": f"{PREVIEW_COOKIE_NAME}={app_port}",
                    }
                    for path in ("/studio", "/studio/"):
                        async with client.get(
                            f"{base_url}{path}", headers=cookie_hdr
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            body = await resp.text()
                            self.assertIn(STUDIO_PAGE_MARKER, body)
                            self.assertNotIn("preview-app-body", body)

                    async with client.get(
                        f"{base_url}/studio/unknown", headers=cookie_hdr
                    ) as resp:
                        self.assertEqual(resp.status, 404)

                    self.assertEqual(preview_hits, [])
            finally:
                for runner in reversed(runners):
                    await runner.cleanup()

        asyncio.run(scenario())

    def test_studio_http_output_reflects_each_browser_mode(self) -> None:
        async def scenario() -> None:
            auth_headers = {"Authorization": _basic_header("test-pass")}
            runners: list[web.AppRunner] = []
            try:
                async with ClientSession() as client:
                    for mode in ("remote", "off", "local"):
                        with self.subTest(mode=mode):
                            router_mod = _load_router_module(
                                f"terminal_router_studio_mode_http_{mode}",
                                "test-pass",
                            )
                            cfg = RouterConfig(
                                password=b"test-pass", browser_mode=mode
                            )
                            runner = web.AppRunner(router_mod.create_app(cfg))
                            await runner.setup()
                            runners.append(runner)
                            site = web.TCPSite(runner, "127.0.0.1", 0)
                            await site.start()
                            sockets = site._server.sockets  # type: ignore[union-attr]
                            port = sockets[0].getsockname()[1]
                            base_url = f"http://127.0.0.1:{port}"

                            async with client.get(
                                f"{base_url}/studio", headers=auth_headers
                            ) as resp:
                                self.assertEqual(resp.status, 200, mode)
                                body = await resp.text()
                            self.assertIn(STUDIO_PAGE_MARKER, body)

                            if mode == "remote":
                                self.assertIn(
                                    'id="hc-studio-open-browser"', body
                                )
                                self.assertIn(
                                    'data-hc-action="open-browser"', body
                                )
                                self.assertNotIn(
                                    'data-hc-browser-state="disabled"', body
                                )
                                self.assertIn(
                                    "BROWSER_ENABLED = true", body
                                )
                            elif mode == "off":
                                self.assertIn(
                                    'id="hc-studio-open-browser"', body
                                )
                                self.assertNotIn(
                                    'data-hc-action="open-browser"', body
                                )
                                self.assertIn(
                                    'data-hc-browser-state="disabled"', body
                                )
                                self.assertIn(
                                    "BROWSER_ENABLED = false", body
                                )
                            else:  # local
                                self.assertNotIn(
                                    'id="hc-studio-open-browser"', body
                                )
                                self.assertNotIn(
                                    'data-hc-action="open-browser"', body
                                )
                                self.assertNotIn(
                                    'data-hc-browser-state="disabled"', body
                                )
                                self.assertIn(
                                    "BROWSER_ENABLED = false", body
                                )
                                self.assertIn(
                                    'id="hc-studio-open-preview"', body
                                )
                                self.assertIn(
                                    'id="hc-studio-open-direct"', body
                                )
            finally:
                for runner in reversed(runners):
                    await runner.cleanup()

        asyncio.run(scenario())


class _StubAppsService:
    """Minimal lookup surface for Studio router fallback tests."""

    def __init__(self, apps_by_port=None, *, error: Exception | None = None):
        self._apps_by_port = apps_by_port or {}
        self._error = error

    async def find_app_by_port(self, port, *, refresh=False):  # noqa: ANN001
        if self._error is not None:
            raise self._error
        return self._apps_by_port.get(port)


def _detected(port: int, agent_cwd: str) -> DetectedApp:
    return DetectedApp(
        port=port,
        source="docker",
        label=f"app-{port}",
        family="ipv4",
        target_host="127.0.0.1",
        preview_url=f"/preview/{port}/",
        studio_url=f"/studio?port={port}",
        direct_url=f"http://127.0.0.1:{port}",
        project=f"app-{port}",
        agent_cwd=agent_cwd,
    )


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed in this Python interpreter")
class TestStudioPortParsing(unittest.TestCase):
    def test_parse_studio_port_accepts_only_ascii_decimal_digits(self) -> None:
        router_mod = _load_router_module(
            "terminal_router_studio_port_test", "studio-secret"
        )
        parse = router_mod._parse_studio_port

        valid = {"1": 1, "80": 80, "3000": 3000, "65535": 65535, "00080": 80}
        for raw, expected in valid.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse(raw), expected)

        invalid = (
            "",
            " ",
            " 5000",
            "5000 ",
            "\t5000",
            "5000\n",
            "+5000",
            "-5000",
            "1_000",
            "5_000",
            "1,000",
            "５０００",  # fullwidth digits
            "٥٠٠٠",  # Arabic-Indic digits
            "5000abc",
            "abc",
            "1.5",
            "0",
            "65536",
            "99999",
            "100000",
            None,
            5000,
            5000.0,
            b"5000",
        )
        for raw in invalid:
            with self.subTest(raw=raw):
                self.assertIsNone(parse(raw))

    def test_router_proxy_normalization_justifies_raw_arg(self) -> None:
        # Documents why the renderer leaves ``arg=`` raw: the aiohttp/yarl
        # proxy normalizes ``%2F`` to ``/`` on the way to ttyd, while other
        # encoded forms (``%20``/``%26``/``%2B``) survive untouched and fail
        # the launcher's directory check because ttyd does not decode them.
        try:
            from yarl import URL
        except ImportError:  # pragma: no cover - yarl ships with aiohttp
            self.skipTest("yarl not installed")

        def upstream_query(raw_path: str) -> str:
            destination = resolve_proxy_route(
                raw_path,
                shell_backend="http://shell",
                claude_backend="http://claude",
                pgadmin_backend="http://pgadmin",
            )
            assert destination is not None, raw_path
            backend, target = destination
            return URL(backend + target).raw_query_string

        self.assertEqual(
            upstream_query("/claude/?arg=/workspace%2Fproj"),
            "arg=/workspace/proj",
        )
        for encoded in ("%20", "%26", "%2B"):
            with self.subTest(encoded=encoded):
                self.assertEqual(
                    upstream_query(f"/claude/?arg=/workspace{encoded}proj"),
                    f"arg=/workspace{encoded}proj",
                )


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed in this Python interpreter")
class TestStudioAgentDirectoryLookup(unittest.TestCase):
    def test_selected_app_directory_reaches_iframe_and_fallbacks_default(self) -> None:
        async def scenario() -> None:
            router_mod = _load_router_module(
                "terminal_router_studio_agent_test", "studio-secret"
            )

            apps_service = _StubAppsService(
                {
                    5000: _detected(5000, "/workspace/proj"),
                    6000: _detected(6000, "/workspace/unsafe proj"),
                    7000: _detected(7000, "/workspace"),
                    7681: _detected(7681, "/workspace/reserved"),
                }
            )
            cfg = RouterConfig(password="studio-secret")
            auth = {"Authorization": _basic_header("studio-secret")}

            async def start(app: web.Application) -> tuple[str, web.AppRunner]:
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
                return f"http://127.0.0.1:{port}", runner

            runner_failure = None
            runner = None
            try:
                base_url, runner = await start(
                    router_mod.create_app(
                        config=cfg, apps_service=apps_service
                    )
                )
                async with ClientSession() as client:
                    async def body_for(path: str) -> str:
                        async with client.get(
                            f"{base_url}{path}", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200, path)
                            return await resp.text()

                    self.assertIn(
                        'src="/claude/?arg=/workspace/proj"',
                        await body_for("/studio?port=5000"),
                    )
                    for path in (
                        "/studio",
                        "/studio/",
                        "/studio?port=9999",  # unknown
                        "/studio?port=6000",  # unsafe dir -> renderer default
                        "/studio?port=7000",  # workspace root -> default
                        "/studio?port=7681",  # reserved port -> default
                        "/studio?port=0",
                        "/studio?port=-1",
                        "/studio?port=65536",
                        "/studio?port=notaport",
                        "/studio?port=1.5",
                    ):
                        with self.subTest(path=path):
                            self.assertIn(
                                'src="/claude/"', await body_for(path)
                            )

                failure_base, runner_failure = await start(
                    router_mod.create_app(
                        config=cfg,
                        apps_service=_StubAppsService(
                            error=RuntimeError("docker detection failed")
                        ),
                    )
                )
                async with ClientSession() as client:
                    async with client.get(
                        f"{failure_base}/studio?port=5000", headers=auth
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertIn('src="/claude/"', await resp.text())
            finally:
                for runner in (runner, runner_failure):
                    if runner is not None:
                        await runner.cleanup()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
