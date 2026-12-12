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
    STUDIO_DEFAULT_SPLIT_RATIO,
    STUDIO_MAX_SPLIT_RATIO,
    STUDIO_MIN_SPLIT_RATIO,
    STUDIO_MOBILE_BREAKPOINT_PX,
    STUDIO_MOBILE_FRAME_HEIGHT_PX,
    STUDIO_MOBILE_FRAME_WIDTH_PX,
    STUDIO_PAGE_MARKER,
    STUDIO_SPLIT_STORAGE_KEY,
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
            browser_url=surface, browser_enabled=False
        )
        self.assertIn('data-hc-browser-state="disabled"', disabled)
        self.assertIn('data-i18n="browser.disabled"', disabled)
        self.assertNotIn('data-hc-action="open-browser"', disabled)
        self.assertNotIn(f'href="{surface}"', disabled)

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


if __name__ == "__main__":
    unittest.main()
