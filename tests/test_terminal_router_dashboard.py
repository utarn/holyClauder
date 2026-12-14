"""Tests for the Variant A Dashboard, 40px Mission Control Strip, and EN/TH chrome."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holyclauder_router.chrome import (  # noqa: E402
    MISSION_CONTROL_HEIGHT_PX,
    MISSION_CONTROL_MARKER,
    NAV_ITEMS,
    mission_control_css,
    render_mission_control_bar,
)
from holyclauder_router.config import RouterConfig  # noqa: E402
from holyclauder_router.dashboard import (  # noqa: E402
    CHECKLIST_COLLAPSE_STORAGE_KEY,
    DASHBOARD_MARKER,
    render_dashboard_html,
)
from holyclauder_router.studio import render_studio_html  # noqa: E402
from holyclauder_router.i18n import (  # noqa: E402
    KEYBOARD_LANG_STORAGE_KEY,
    THEME_PREFERENCES,
    THEME_STORAGE_KEY,
    UI_LANG_STORAGE_KEY,
    UI_STRINGS,
    translate,
    ui_strings_json,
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
        r'data-i18n(?:-(?:title|aria-label|page-title))?="([^"]+)"'
    )
    return set(pattern.findall(html))


class TestDashboardAndChromeRendering(unittest.TestCase):
    def test_dashboard_renders_variant_a_structure_and_slots(self) -> None:
        html = render_dashboard_html()
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn(f'class="{DASHBOARD_MARKER} hc-dash-main"', html)
        self.assertIn(f'class="{MISSION_CONTROL_MARKER}"', html)
        self.assertIn('data-hc-active="home"', html)
        self.assertIn(
            'class="hc-mc-tab active" href="/" data-hc-nav="home" aria-current="page"',
            html,
        )

        # Collapsible First-Run Status Checklist slot
        self.assertIn('id="hc-checklist-slot"', html)
        self.assertIn('data-hc-slot="checklist"', html)
        self.assertIn('id="hc-checklist-toggle"', html)
        self.assertIn('aria-controls="hc-checklist-body"', html)
        self.assertIn('id="hc-checklist-body"', html)
        self.assertIn(CHECKLIST_COLLAPSE_STORAGE_KEY, html)

        # Hero launch actions for /claude and /studio
        self.assertIn('data-hc-slot="hero"', html)
        self.assertIn('href="/claude"', html)
        self.assertIn('href="/studio"', html)

        # Responsive two-column grid with Running Apps and Workspace Projects slots
        self.assertIn('class="hc-grid"', html)
        self.assertIn("grid-template-columns:repeat(2,minmax(0,1fr))", html)
        self.assertIn("@media (max-width:760px)", html)
        self.assertIn('id="hc-apps-slot"', html)
        self.assertIn('data-hc-slot="running-apps"', html)
        self.assertIn('id="hc-projects-slot"', html)
        self.assertIn('data-hc-slot="workspace-projects"', html)

    def test_dashboard_remote_browser_action_opens_surface_and_disables_cleanly(
        self,
    ) -> None:
        surface = "http://myhost.example:27683/"
        html = render_dashboard_html(browser_url=surface)
        self.assertIn('id="hc-open-browser"', html)
        self.assertIn('data-hc-action="open-browser"', html)
        self.assertIn(f'href="{surface}"', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('rel="noopener noreferrer"', html)
        self.assertIn('data-i18n="browser.open"', html)
        self.assertIn(UI_STRINGS["en"]["browser.open"], html)
        self.assertIn("apps.browser", html)

        https_surface = "https://myhost.example:27683/"
        self.assertIn(
            f'href="{https_surface}"',
            render_dashboard_html(browser_url=https_surface),
        )

        for lang in ("en", "th", "zh"):
            localized = render_dashboard_html(lang=lang, browser_url=surface)
            self.assertIn(UI_STRINGS[lang]["browser.open"], localized)

        disabled = render_dashboard_html(
            browser_url=surface, browser_mode="off"
        )
        self.assertIn('data-hc-browser-state="disabled"', disabled)
        self.assertIn('data-i18n="browser.disabled"', disabled)
        self.assertIn(UI_STRINGS["en"]["browser.disabled"], disabled)
        self.assertNotIn('data-hc-action="open-browser"', disabled)
        self.assertNotIn(f'href="{surface}"', disabled)
        self.assertIn('id="hc-open-browser"', disabled)
        self.assertIn('id="hc-apps-open-browser"', disabled)
        self.assertIn("BROWSER_ENABLED = false", disabled)
        self.assertIn("DIRECT_PRIMARY = false", disabled)

        # Remote mode is today's behavior: both global actions are enabled
        # links and the per-app Browser action stays available.
        remote = render_dashboard_html(browser_url=surface, browser_mode="remote")
        self.assertIn('id="hc-open-browser"', remote)
        self.assertIn('id="hc-apps-open-browser"', remote)
        self.assertEqual(remote.count('data-hc-action="open-browser"'), 2)
        self.assertNotIn('data-hc-browser-state="disabled"', remote)
        self.assertIn("BROWSER_ENABLED = true", remote)
        self.assertIn("DIRECT_PRIMARY = false", remote)
        self.assertIn('studioBtn.className = DIRECT_PRIMARY ? "hc-btn xs" : "hc-btn primary xs"', remote)
        self.assertIn('directBtn.className = DIRECT_PRIMARY ? "hc-btn primary xs" : "hc-btn xs"', remote)

        # Local mode omits the remote-browser surface actions entirely (no
        # disabled span), hides the per-app Browser action, and promotes the
        # direct Open action inside the scripts.
        local = render_dashboard_html(browser_url=surface, browser_mode="local")
        self.assertNotIn('id="hc-open-browser"', local)
        self.assertNotIn('id="hc-apps-open-browser"', local)
        self.assertNotIn('data-hc-browser-state="disabled"', local)
        self.assertNotIn(f'href="{surface}"', local)
        self.assertIn("BROWSER_ENABLED = false", local)
        self.assertIn("DIRECT_PRIMARY = true", local)

    def test_mission_control_strip_contains_all_six_routes_and_database_new_tab(
        self,
    ) -> None:
        self.assertEqual(MISSION_CONTROL_HEIGHT_PX, 40)
        self.assertEqual(
            [item.href for item in NAV_ITEMS],
            ["/", "/claude", "/studio", "/files", "/shell", "/database"],
        )
        bar = render_mission_control_bar(active_tab="home")
        for href in ("/", "/claude", "/studio", "/files", "/shell", "/database"):
            self.assertIn(f'href="{href}"', bar)
        self.assertRegex(
            bar,
            r'href="/database"[^>]*target="_blank"[^>]*rel="noopener noreferrer"',
        )
        css = mission_control_css(terminal_mode=False)
        self.assertIn("height:calc(40px + env(safe-area-inset-top,0px))", css)
        self.assertIn("min-height:40px", css)

    def test_i18n_catalog_covers_every_dashboard_and_strip_key_in_en_and_th(
        self,
    ) -> None:
        self.assertEqual(set(UI_STRINGS.keys()), {"en", "th", "zh"})
        self.assertEqual(set(UI_STRINGS["en"].keys()), set(UI_STRINGS["th"].keys()))
        self.assertEqual(set(UI_STRINGS["en"].keys()), set(UI_STRINGS["zh"].keys()))

        dashboard_html = render_dashboard_html()
        terminal_bar = render_mission_control_bar(
            active_tab="claude", include_terminal_controls=True
        )
        used_keys = _extract_i18n_keys(dashboard_html) | _extract_i18n_keys(
            terminal_bar
        )
        self.assertGreater(len(used_keys), 15)

        for key in used_keys:
            self.assertIn(key, UI_STRINGS["en"], f"missing EN translation for {key}")
            self.assertIn(key, UI_STRINGS["th"], f"missing TH translation for {key}")
            self.assertIn(key, UI_STRINGS["zh"], f"missing ZH translation for {key}")
            self.assertTrue(UI_STRINGS["en"][key].strip(), f"blank EN for {key}")
            self.assertTrue(UI_STRINGS["th"][key].strip(), f"blank TH for {key}")
            self.assertTrue(UI_STRINGS["zh"][key].strip(), f"blank ZH for {key}")

        # Verify Thai strings omit obsolete Kedmanee letters and JSON serializes safely
        serialized = ui_strings_json()
        parsed = json.loads(serialized.replace("<\\/", "</"))
        self.assertEqual(parsed, UI_STRINGS)
        for text in UI_STRINGS["th"].values():
            self.assertNotIn("ฃ", text)
            self.assertNotIn("ฅ", text)

        self.assertEqual(translate("nav.home", "en"), "Home")
        self.assertEqual(translate("nav.home", "th"), "หน้าหลัก")
        self.assertEqual(translate("nav.home", "zh"), "主页")
        self.assertEqual(UI_LANG_STORAGE_KEY, "holyclauder.lang")
        self.assertEqual(KEYBOARD_LANG_STORAGE_KEY, "holyclauder.keyboard.lang")
        self.assertEqual(THEME_STORAGE_KEY, "holyclauder.theme")
        self.assertEqual(THEME_PREFERENCES, ("system", "light", "dark"))

        html = render_dashboard_html()
        self.assertLess(html.index(THEME_STORAGE_KEY), html.index("<style>"))
        self.assertIn('data-hc-lang-select="1"', html)
        self.assertIn('data-hc-theme-select="1"', html)
        self.assertIn("html[data-hc-theme='light']", html)
        self.assertIn('<option value="zh"', html)

    def test_router_ui_copy_is_claude_native_in_en_th_zh(self) -> None:
        forbidden = re.compile(
            r"antigravity|gemini|google oauth|application default credentials|"
            r"\bADC\b|GOOGLE_APPLICATION_CREDENTIALS|CLAUDE_ADC_AUTH|modelProvider|/agy\b",
            re.IGNORECASE,
        )
        obsolete_keys = {
            "apps.startAgy",
            "upload.dropHintAgy",
            "checklist.item.claude.okAdc",
            "checklist.item.claude.corruptedRace",
            "checklist.item.claude.adcMissing",
            "checklist.item.claude.missingClaudeKey",
            "checklist.item.claude.ignoredClaudeKey",
            "checklist.item.claude.mismatchWarn",
        }
        for lang, catalog in UI_STRINGS.items():
            for key, value in catalog.items():
                self.assertNotRegex(value, forbidden, f"{lang}:{key}")
            self.assertFalse(obsolete_keys & set(catalog), lang)
            for key in (
                "checklist.item.claude.name",
                "checklist.item.claude.okOauth",
                "checklist.item.claude.okApiKey",
                "checklist.item.claude.missing",
                "checklist.item.claude.placeholder",
                "checklist.item.claude.unreadable",
                "apps.startClaude",
                "upload.dropHintClaude",
            ):
                self.assertIn(key, catalog, f"{lang} missing {key}")

        sample = b"<html><head><title>ttyd</title></head><body><div id='terminal-container'></div></body></html>"
        rendered = render_dashboard_html() + render_studio_html()
        for target in ("/claude/", "/shell/"):
            body, _ = terminal_router_html.rewrite_response(
                "GET", target, sample, "text/html; charset=utf-8", ""
            )
            rendered += body.decode("utf-8")
        self.assertNotRegex(rendered, forbidden)
        self.assertIn('data-i18n="apps.startClaude"', rendered)
        self.assertIn("upload.dropHintClaude", rendered)

    def test_terminal_rewriter_injects_bar_on_shell_and_claude_but_not_database(
        self,
    ) -> None:
        sample = b"<html><head><title>ttyd</title></head><body><div id='terminal-container'></div></body></html>"
        for target, active_tab in (("/shell/", "shell"), ("/claude/", "claude")):
            rewritten, removed = terminal_router_html.rewrite_response(
                "GET", target, sample, "text/html; charset=utf-8", ""
            )
            self.assertFalse(removed)
            text = rewritten.decode("utf-8")
            self.assertIn(f'class="{MISSION_CONTROL_MARKER}"', text)
            self.assertIn(f'data-hc-active="{active_tab}"', text)
            self.assertIn("top:calc(40px + env(safe-area-inset-top,0px))!important", text)
            self.assertIn("height:calc(100% - 40px - env(safe-area-inset-top,0px))!important", text)
            # Keyboard toggle & language buttons live inside the top bar, not position:fixed
            bar_match = re.search(
                r'<header class="hc-mc-bar"[\s\S]*?</header>', text
            )
            self.assertIsNotNone(bar_match)
            assert bar_match is not None
            self.assertIn('class="hc-kb-toggle"', bar_match.group(0))
            self.assertIn('class="hc-kb-lang"', bar_match.group(0))
            self.assertIn('data-hc-lang-select', bar_match.group(0))
            self.assertIn('data-hc-theme-select', bar_match.group(0))
            self.assertNotIn(".hc-kb-toggle{position:fixed", text)
            self.assertNotIn(".hc-kb-lang{position:fixed", text)

        # pgAdmin /database responses must remain untouched
        pgadmin_html = b"<html><head><title>pgAdmin 4</title></head><body><h1>pgAdmin</h1></body></html>"
        unchanged, removed = terminal_router_html.rewrite_response(
            "GET", "/database/", pgadmin_html, "text/html; charset=utf-8", ""
        )
        self.assertFalse(removed)
        self.assertEqual(unchanged, pgadmin_html)


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed in this Python interpreter")
class TestRouterHttpIntegration(unittest.TestCase):
    def test_real_http_requests_across_dashboard_shell_claude_and_database(self) -> None:
        async def scenario() -> None:
            previous_pw = os.environ.get("TTYD_PASSWORD")
            os.environ["TTYD_PASSWORD"] = "test-pass"
            try:
                spec = importlib.util.spec_from_file_location(
                    "terminal_router_live_test", SCRIPTS_DIR / "terminal-router.py"
                )
                assert spec is not None and spec.loader is not None
                router_mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(router_mod)
            finally:
                if previous_pw is None:
                    os.environ.pop("TTYD_PASSWORD", None)
                else:
                    os.environ["TTYD_PASSWORD"] = previous_pw

            shell_hits: list[str] = []
            claude_hits: list[str] = []
            pgadmin_hits: list[tuple[str, str]] = []

            async def shell_handler(request: web.Request) -> web.Response:
                shell_hits.append(request.raw_path)
                return web.Response(
                    text="<html><head><title>shell</title></head><body><div id='terminal-container'>shell-body</div></body></html>",
                    content_type="text/html",
                )

            async def claude_handler(request: web.Request) -> web.Response:
                claude_hits.append(request.raw_path)
                return web.Response(
                    text="<html><head><title>claude</title></head><body><div id='terminal-container'>claude-body</div></body></html>",
                    content_type="text/html",
                )

            pgadmin_markup = (
                "<html><head><title>pgAdmin 4</title></head>"
                "<body><div id='pgadmin-root'>untouched</div></body></html>"
            )

            async def pgadmin_handler(request: web.Request) -> web.Response:
                pgadmin_hits.append(
                    (request.raw_path, request.headers.get("X-Script-Name", ""))
                )
                return web.Response(text=pgadmin_markup, content_type="text/html")

            runners: list[web.AppRunner] = []

            async def start_server(app: web.Application) -> tuple[str, web.AppRunner]:
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                sockets = site._server.sockets  # type: ignore[union-attr]
                port = sockets[0].getsockname()[1]
                runners.append(runner)
                return f"http://127.0.0.1:{port}", runner

            try:
                shell_app = web.Application()
                shell_app.router.add_route("*", "/{tail:.*}", shell_handler)
                shell_url, _ = await start_server(shell_app)

                claude_app = web.Application()
                claude_app.router.add_route("*", "/{tail:.*}", claude_handler)
                claude_url, _ = await start_server(claude_app)

                pg_app = web.Application()
                pg_app.router.add_route("*", "/{tail:.*}", pgadmin_handler)
                pg_url, _ = await start_server(pg_app)

                cfg = RouterConfig(
                    password=b"test-pass",
                    shell_backend=shell_url,
                    claude_backend=claude_url,
                    pgadmin_backend=pg_url,
                )
                router_app = router_mod.create_app(cfg)
                router_url, _ = await start_server(router_app)

                auth_headers = {"Authorization": _basic_header("test-pass")}
                bad_headers = {"Authorization": _basic_header("wrong-pass")}

                async with ClientSession() as client:
                    # 1. Unauthenticated & bad-password requests receive 401 Basic Auth challenge
                    for path in ("/", "/shell", "/claude", "/database"):
                        async with client.get(router_url + path) as resp:
                            self.assertEqual(resp.status, 401, f"{path} unauth")
                            self.assertEqual(
                                resp.headers.get("WWW-Authenticate"),
                                'Basic realm="holyclauder"',
                            )
                    async with client.get(router_url + "/", headers=bad_headers) as resp:
                        self.assertEqual(resp.status, 401)

                    # 2. Authenticated GET / serves Variant A Dashboard without touching shell backend
                    async with client.get(router_url + "/", headers=auth_headers) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertTrue(
                            resp.headers.get("Content-Type", "").startswith("text/html")
                        )
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                        body = await resp.text()
                        self.assertIn(f'class="{DASHBOARD_MARKER} hc-dash-main"', body)
                        self.assertIn(f'class="{MISSION_CONTROL_MARKER}"', body)
                        self.assertIn('data-hc-active="home"', body)
                        self.assertIn('href="/claude"', body)
                        self.assertIn('href="/studio"', body)
                        self.assertEqual(shell_hits, [])

                    # 3. Authenticated HEAD / returns 200 with empty body; POST / returns 405
                    async with client.head(router_url + "/", headers=auth_headers) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(await resp.read(), b"")
                    async with client.post(router_url + "/", headers=auth_headers) as resp:
                        self.assertEqual(resp.status, 405)
                        self.assertEqual(resp.headers.get("Allow"), "GET, HEAD")

                    # 4. Authenticated /shell serves shell terminal with Mission Control Strip & bar controls
                    async with client.get(
                        router_url + "/shell", headers=auth_headers
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                        body = await resp.text()
                        self.assertIn("shell-body", body)
                        self.assertIn('data-hc-active="shell"', body)
                        self.assertIn('class="hc-kb-toggle"', body)
                        self.assertIn('class="hc-kb-lang"', body)
                    self.assertEqual(shell_hits, ["/shell/"])

                    # 5. Authenticated /claude serves claude terminal with Mission Control Strip & bar controls
                    async with client.get(
                        router_url + "/claude", headers=auth_headers
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                        body = await resp.text()
                        self.assertIn("claude-body", body)
                        self.assertIn('data-hc-active="claude"', body)
                        self.assertIn('class="hc-kb-toggle"', body)
                        self.assertIn('class="hc-kb-lang"', body)
                    self.assertEqual(claude_hits, ["/claude/"])

                    # 6. Authenticated /database serves pgAdmin markup untouched with X-Script-Name
                    async with client.get(
                        router_url + "/database", headers=auth_headers
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                        body = await resp.text()
                        self.assertEqual(body, pgadmin_markup)
                        self.assertNotIn(MISSION_CONTROL_MARKER, body)
                        self.assertNotIn("hc-kb-toggle", body)
                    self.assertEqual(pgadmin_hits, [("/database/", "/database")])

                    # 7. Unknown route returns 404
                    async with client.get(
                        router_url + "/does-not-exist", headers=auth_headers
                    ) as resp:
                        self.assertEqual(resp.status, 404)
            finally:
                for runner in reversed(runners):
                    await runner.cleanup()

        asyncio.run(scenario())

    def test_dashboard_http_output_reflects_each_browser_mode(self) -> None:
        async def scenario() -> None:
            previous_pw = os.environ.get("TTYD_PASSWORD")
            os.environ["TTYD_PASSWORD"] = "test-pass"
            try:
                spec = importlib.util.spec_from_file_location(
                    "terminal_router_mode_http_test",
                    SCRIPTS_DIR / "terminal-router.py",
                )
                assert spec is not None and spec.loader is not None
                router_mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(router_mod)
            finally:
                if previous_pw is None:
                    os.environ.pop("TTYD_PASSWORD", None)
                else:
                    os.environ["TTYD_PASSWORD"] = previous_pw

            auth_headers = {"Authorization": _basic_header("test-pass")}
            runners: list[web.AppRunner] = []
            try:
                async with ClientSession() as client:
                    for mode in ("remote", "off", "local"):
                        with self.subTest(mode=mode):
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
                            url = f"http://127.0.0.1:{port}"

                            async with client.get(
                                url + "/", headers=auth_headers
                            ) as resp:
                                self.assertEqual(resp.status, 200)
                                body = await resp.text()
                            self.assertIn(
                                f'class="{DASHBOARD_MARKER} hc-dash-main"',
                                body,
                            )

                            if mode == "remote":
                                self.assertIn(
                                    'id="hc-open-browser"', body
                                )
                                self.assertIn(
                                    'id="hc-apps-open-browser"', body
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
                                self.assertIn(
                                    "DIRECT_PRIMARY = false", body
                                )
                            elif mode == "off":
                                self.assertIn(
                                    'id="hc-open-browser"', body
                                )
                                self.assertIn(
                                    'id="hc-apps-open-browser"', body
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
                                self.assertIn(
                                    "DIRECT_PRIMARY = false", body
                                )
                            else:  # local
                                self.assertNotIn(
                                    'id="hc-open-browser"', body
                                )
                                self.assertNotIn(
                                    'id="hc-apps-open-browser"', body
                                )
                                self.assertNotIn(
                                    'data-hc-browser-state="disabled"', body
                                )
                                self.assertIn(
                                    "BROWSER_ENABLED = false", body
                                )
                                self.assertIn(
                                    "DIRECT_PRIMARY = true", body
                                )
            finally:
                for runner in reversed(runners):
                    await runner.cleanup()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
