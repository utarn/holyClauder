"""Tests for the streaming /preview/<port>/ proxy, sibling bridge, and SPA/HMR fallback."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from aiohttp import ClientSession, WSMsgType, web
from multidict import CIMultiDict

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import holyclauder_router  # noqa: E402
from holyclauder_router.apps import AppsService, DetectedApp  # noqa: E402
from holyclauder_router.config import RouterConfig  # noqa: E402
from holyclauder_router.preview import (  # noqa: E402
    HOST_GATEWAY_CONNECT_TIMEOUT,
    PREVIEW_COOKIE_NAME,
    PREVIEW_NETWORK_NAME,
    PREVIEW_RESERVED_PORTS,
    PREVIEW_SHIM_JS,
    PREVIEW_SHIM_PATH,
    PreviewService,
    PreviewTargetError,
    build_preview_request_headers,
    build_preview_response_headers,
    downgrade_referrer_policy,
    extract_preview_port_from_referer,
    is_reserved_preview_port,
    parse_preview_path,
    parse_preview_port,
    relax_csp_frame_ancestors,
    rewrite_preview_css,
    rewrite_preview_html,
    rewrite_preview_location,
    sanitize_preview_set_cookie,
    strip_preview_cookie_from_header,
)
from holyclauder_router.routing import (  # noqa: E402
    is_preview_path,
    is_router_owned_path,
    is_studio_path,
)
from holyclauder_router.security import expected_basic_credentials  # noqa: E402


def _load_router_module():
    os.environ.setdefault("TTYD_PASSWORD", "preview-test-pw")
    spec = importlib.util.spec_from_file_location(
        "terminal_router_preview_under_test", SCRIPTS_DIR / "terminal-router.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _make_container_app(port: int, *, ipv6_only: bool = False) -> DetectedApp:
    target_host = "::1" if ipv6_only else "127.0.0.1"
    return DetectedApp(
        port=port,
        source="container",
        label=f"demo ({port})",
        family="ipv6" if ipv6_only else "ipv4",
        target_host=target_host,
        preview_url=f"/preview/{port}/",
        studio_url=f"/studio?port={port}",
        direct_url=f"http://127.0.0.1:{port}",
        bind=target_host,
        ipv6_only=ipv6_only,
    )


def _make_sibling_app(
    *,
    public_port: int,
    private_port: int,
    container_id: str,
    networks: dict[str, str] | None = None,
    service: str = "web",
    agent_cwd: str | None = "/workspace/sibling",
) -> DetectedApp:
    return DetectedApp(
        port=public_port,
        source="docker",
        label=f"sibling ({service})",
        family="ipv4",
        target_host="127.0.0.1",
        preview_url=f"/preview/{public_port}/",
        studio_url=f"/studio?port={public_port}",
        direct_url=f"http://127.0.0.1:{public_port}",
        project="sibling",
        service=service,
        container_id=container_id,
        container_name=f"sibling-{service}-1",
        private_port=private_port,
        public_port=public_port,
        host_ip="127.0.0.1",
        networks=dict(networks or {}),
        agent_cwd=agent_cwd,
    )


def _has_ipv6_loopback() -> bool:
    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        sock.bind(("::1", 0))
        return True
    except OSError:
        return False
    finally:
        sock.close()


class TestPreviewUnitHelpers(unittest.TestCase):
    def test_html_and_css_rewriting_prefixes_root_absolute_urls(self) -> None:
        html = (
            '<html><head><link rel="icon" href="/logo.webp">'
            '<script src="/assets/app.js"></script></head>'
            '<body><a href="/api/me">x</a>'
            '<img srcset="/a.png 1x, /b.png 2x">'
            '<style>.x{background:url(/bg.png)}</style>'
            '<a href="https://example.com/x">e</a>'
            '<a href="//cdn.example.com/x">c</a>'
            '<a href="#frag">f</a>'
            '<a href="/preview/3005/already">a</a></body></html>'
        )
        out = rewrite_preview_html(html, 3005)
        self.assertIn('<base href="/preview/3005/">', out)
        self.assertIn(
            f'<script src="/preview/3005{PREVIEW_SHIM_PATH}"></script>', out
        )
        self.assertIn('href="/preview/3005/logo.webp"', out)
        self.assertIn('src="/preview/3005/assets/app.js"', out)
        self.assertIn('href="/preview/3005/api/me"', out)
        self.assertIn(
            'srcset="/preview/3005/a.png 1x, /preview/3005/b.png 2x"', out
        )
        self.assertIn("url(/preview/3005/bg.png)", out)
        self.assertIn('href="https://example.com/x"', out)
        self.assertIn('href="//cdn.example.com/x"', out)
        self.assertIn('href="#frag"', out)
        self.assertIn('href="/preview/3005/already"', out)
        css = rewrite_preview_css(
            '@import "/x.css"; .a{background:url("/y.png")}', 3005
        )
        self.assertIn('@import "/preview/3005/x.css"', css)
        self.assertIn('url("/preview/3005/y.png")', css)
        self.assertIn("window.fetch", PREVIEW_SHIM_JS)

    def test_package_exports_and_dockerfile_smoke_check(self) -> None:
        self.assertTrue(hasattr(holyclauder_router, "PreviewService"))
        self.assertTrue(hasattr(holyclauder_router, "handle_preview_request"))
        self.assertTrue(hasattr(holyclauder_router, "handle_preview_fallback_request"))
        self.assertTrue(hasattr(holyclauder_router, "is_router_owned_path"))

        dockerfile_text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("holyclauder_router.preview", dockerfile_text)

        compose_text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("holyclauder-preview", compose_text)

    def test_port_and_path_parsing_blocks_hostnames_and_invalid_ports(self) -> None:
        for valid in ("1", "80", "3000", "5173", "65535"):
            self.assertEqual(parse_preview_port(valid), int(valid))

        for invalid in (
            None,
            "",
            "0",
            "08000",
            "-1",
            "65536",
            "99999",
            "abc",
            "example.com",
            "127.0.0.1:8000",
            "3000@evil.com",
            "evil.com@3000",
            "3000 ",
            " 3000",
        ):
            self.assertIsNone(parse_preview_port(invalid), f"should reject {invalid!r}")

        self.assertEqual(
            parse_preview_path("/preview/3000"),
            ("redirect", 3000, "/preview/3000/"),
        )
        self.assertEqual(
            parse_preview_path("/preview/3000?a=1&b=2"),
            ("redirect", 3000, "/preview/3000/?a=1&b=2"),
        )
        self.assertEqual(
            parse_preview_path("/preview/3000/"),
            ("proxy", 3000, "/"),
        )
        self.assertEqual(
            parse_preview_path("/preview/3000/app/page?x=1%202"),
            ("proxy", 3000, "/app/page?x=1%202"),
        )
        for bad_path in (
            "/preview",
            "/preview/",
            "/preview/example.com/secret",
            "/preview/127.0.0.1:3000/",
            "/preview/0/",
            "/preview/65536/",
            "/preview/abc",
        ):
            self.assertEqual(parse_preview_path(bad_path), ("invalid", None, ""))

        for reserved in (22, 5432, 7681, 7682, 7683):
            self.assertTrue(is_reserved_preview_port(reserved))
        self.assertTrue(is_reserved_preview_port(9999, router_port=9999))
        self.assertFalse(is_reserved_preview_port(3000))
        self.assertFalse(is_reserved_preview_port(5173))

    def test_routing_predicates_protect_all_router_owned_paths(self) -> None:
        self.assertTrue(is_preview_path("/preview"))
        self.assertTrue(is_preview_path("/preview/3000/"))
        self.assertFalse(is_preview_path("/preview-app/"))

        self.assertTrue(is_studio_path("/studio"))
        self.assertTrue(is_studio_path("/studio/"))
        self.assertTrue(is_studio_path("/studio?port=3000"))

        owned = (
            "/",
            "/?foo=1",
            "/shell",
            "/shell/",
            "/shell/ws",
            "/claude",
            "/claude/upload",
            "/database",
            "/database/login",
            "/files",
            "/files/",
            "/studio",
            "/studio?port=5173",
            "/preview",
            "/preview/5173/",
            "/api",
            "/api/apps",
            "/api/status",
            "/api/files/list",
            "/api/projects",
            "/api/checkpoints/save",
            "/api/anything",
            "/healthz",
        )
        for path in owned:
            self.assertTrue(is_router_owned_path(path), f"{path} must be router-owned")

        fallback_allowed = (
            "/@vite/client",
            "/src/main.tsx",
            "/_next/static/chunks/main.js",
            "/_next/webpack-hmr",
            "/assets/app.css",
            "/favicon.ico",
            "/api-v2/items",
            "/studio-assets/logo.svg",
            "/files-static/img.png",
        )
        for path in fallback_allowed:
            self.assertFalse(is_router_owned_path(path), f"{path} should allow fallback")

    def test_request_header_sanitization_strips_hg_basic_auth_and_preserves_bearer(
        self,
    ) -> None:
        creds = expected_basic_credentials("secret-pw")

        # HolyClauder Basic Auth is stripped; spoofed X-Forwarded-* overwritten.
        req_basic = SimpleNamespace(
            scheme="http",
            remote="10.0.0.42",
            headers=CIMultiDict(
                [
                    ("Host", "127.0.0.1:7681"),
                    ("Authorization", _basic_header("secret-pw")),
                    ("Cookie", "session=abc=1; hg_preview_port=5173; theme=dark"),
                    ("X-Forwarded-Host", "evil.example.com"),
                    ("X-Forwarded-For", "1.2.3.4"),
                    ("X-Forwarded-Proto", "ftp"),
                    ("X-Forwarded-Port", "9999"),
                    ("X-Forwarded-Prefix", "/evil"),
                    ("Origin", "http://127.0.0.1:7681"),
                    ("Referer", "http://127.0.0.1:7681/preview/5173/dashboard?tab=1"),
                ]
            ),
        )
        out = build_preview_request_headers(
            req_basic,
            preview_port=5173,
            upstream_port=5173,
            expected_credentials=creds,
        )
        self.assertNotIn("Authorization", out)
        self.assertEqual(out["Host"], "127.0.0.1:5173")
        self.assertEqual(out["X-Forwarded-Host"], "127.0.0.1:7681")
        self.assertEqual(out["X-Forwarded-Proto"], "http")
        self.assertEqual(out["X-Forwarded-For"], "10.0.0.42")
        self.assertEqual(out["X-Forwarded-Port"], "7681")
        self.assertEqual(out["X-Forwarded-Prefix"], "/preview/5173")
        self.assertEqual(out["Cookie"], "session=abc=1; theme=dark")
        self.assertEqual(out["Origin"], "http://127.0.0.1:5173")
        self.assertEqual(out["Referer"], "http://127.0.0.1:5173/dashboard?tab=1")

        # App-level Bearer and custom Authorization headers are preserved verbatim.
        for app_auth in ("Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", "Token my-api-key"):
            req_app_auth = SimpleNamespace(
                scheme="http",
                remote="127.0.0.1",
                headers=CIMultiDict(
                    [
                        ("Host", "127.0.0.1:7681"),
                        ("Authorization", app_auth),
                        ("Origin", "https://external.example.com"),
                    ]
                ),
            )
            out_app = build_preview_request_headers(
                req_app_auth,
                preview_port=3000,
                upstream_port=3000,
                expected_credentials=creds,
            )
            self.assertEqual(out_app.get("Authorization"), app_auth)
            self.assertEqual(out_app.get("Origin"), "https://external.example.com")

        self.assertIsNone(strip_preview_cookie_from_header("hg_preview_port=3000"))

    def test_response_header_rewrites_location_framing_csp_referrer_and_cookies(
        self,
    ) -> None:
        self.assertEqual(
            rewrite_preview_location("/login?next=%2F", preview_port=3000, upstream_port=3000),
            "/preview/3000/login?next=%2F",
        )
        self.assertEqual(
            rewrite_preview_location("http://127.0.0.1:3000/home", preview_port=3000, upstream_port=3000),
            "/preview/3000/home",
        )
        self.assertEqual(
            rewrite_preview_location("http://localhost:3000", preview_port=3000, upstream_port=3000),
            "/preview/3000/",
        )
        self.assertEqual(
            rewrite_preview_location(
                "http://172.26.0.2:8080/admin",
                preview_port=9000,
                upstream_port=8080,
                upstream_host="172.26.0.2",
            ),
            "/preview/9000/admin",
        )
        # External & non-matching redirects stay untouched.
        self.assertEqual(
            rewrite_preview_location("https://example.com/oauth", preview_port=3000, upstream_port=3000),
            "https://example.com/oauth",
        )
        self.assertEqual(
            rewrite_preview_location("//cdn.example.com/a.js", preview_port=3000, upstream_port=3000),
            "//cdn.example.com/a.js",
        )
        self.assertEqual(
            rewrite_preview_location("http://127.0.0.1:9999/other", preview_port=3000, upstream_port=3000),
            "http://127.0.0.1:9999/other",
        )

        # CSP frame-ancestors relaxation preserves all other directives.
        self.assertEqual(
            relax_csp_frame_ancestors(
                "default-src 'self'; frame-ancestors 'none'; script-src 'self' 'unsafe-inline'"
            ),
            "default-src 'self'; frame-ancestors 'self'; script-src 'self' 'unsafe-inline'",
        )
        self.assertEqual(
            relax_csp_frame_ancestors("default-src 'self'; img-src data:"),
            "default-src 'self'; img-src data:",
        )

        # Referrer-Policy downgrade.
        self.assertEqual(downgrade_referrer_policy("no-referrer"), "same-origin")
        self.assertEqual(
            downgrade_referrer_policy("no-referrer, strict-origin-when-cross-origin"),
            "same-origin, strict-origin-when-cross-origin",
        )
        self.assertEqual(
            downgrade_referrer_policy("strict-origin-when-cross-origin"),
            "strict-origin-when-cross-origin",
        )

        # Set-Cookie sanitization on plain HTTP vs HTTPS.
        raw_cookie = "sid=abc123; Domain=localhost; Path=/; HttpOnly; Secure; SameSite=None"
        self.assertEqual(
            sanitize_preview_set_cookie(raw_cookie, client_host="127.0.0.1:7681", is_https=False),
            "sid=abc123; Path=/; HttpOnly; SameSite=Lax",
        )
        self.assertEqual(
            sanitize_preview_set_cookie(raw_cookie, client_host="127.0.0.1:7681", is_https=True),
            "sid=abc123; Path=/; HttpOnly; Secure; SameSite=None",
        )
        self.assertEqual(
            sanitize_preview_set_cookie(
                "sid=abc; Domain=.example.com; Secure; SameSite=None",
                client_host="dev.example.com",
                is_https=True,
            ),
            "sid=abc; Domain=.example.com; Secure; SameSite=None",
        )
        self.assertIsNone(
            sanitize_preview_set_cookie("hg_preview_port=9999; Path=/", is_https=False)
        )

        # Combined HTML response headers append hg_preview_port without overwriting upstream cookies.
        upstream_hdrs = CIMultiDict(
            [
                ("Content-Type", "text/html; charset=utf-8"),
                ("X-Frame-Options", "DENY"),
                ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"),
                ("Referrer-Policy", "no-referrer"),
                ("Set-Cookie", "app_sid=1; Path=/; Secure; SameSite=None"),
                ("Location", "/welcome"),
            ]
        )
        out_hdrs = build_preview_response_headers(
            upstream_hdrs,
            preview_port=5173,
            upstream_port=5173,
            client_host="127.0.0.1:7681",
            is_https=False,
        )
        self.assertEqual(out_hdrs.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(
            out_hdrs.get("Content-Security-Policy"),
            "default-src 'self'; frame-ancestors 'self'",
        )
        self.assertEqual(out_hdrs.get("Referrer-Policy"), "same-origin")
        self.assertEqual(out_hdrs.get("Location"), "/preview/5173/welcome")
        cookies = out_hdrs.getall("Set-Cookie")
        self.assertEqual(
            cookies,
            [
                "app_sid=1; Path=/; SameSite=Lax",
                f"{PREVIEW_COOKIE_NAME}=5173; Path=/; SameSite=Lax",
            ],
        )

    def test_referer_extraction_enforces_same_origin(self) -> None:
        self.assertEqual(
            extract_preview_port_from_referer(
                "http://127.0.0.1:7681/preview/5173/app",
                request_host="127.0.0.1:7681",
            ),
            (True, 5173),
        )
        # Cross-origin Referer is ignored.
        self.assertEqual(
            extract_preview_port_from_referer(
                "https://evil.example.com/preview/5173/app",
                request_host="127.0.0.1:7681",
            ),
            (False, None),
        )
        # Non-preview same-origin Referer allows cookie fallback.
        self.assertEqual(
            extract_preview_port_from_referer(
                "http://127.0.0.1:7681/assets/main.css",
                request_host="127.0.0.1:7681",
            ),
            (False, None),
        )


class TestPreviewRouterIntegration(unittest.IsolatedAsyncioTestCase):
    async def _start_server(
        self, app: web.Application, *, host: str = "127.0.0.1"
    ) -> tuple[web.AppRunner, int]:
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, host, 0)
        await site.start()
        sockets = site._server.sockets
        assert sockets
        port = sockets[0].getsockname()[1]
        return runner, port

    async def test_redirect_validation_reserved_and_undiscovered_ports(self) -> None:
        router_mod = _load_router_module()

        # Even if a buggy detector returned a reserved port, router must reject it.
        fake_apps = [
            _make_container_app(22),
            _make_container_app(5432),
            _make_container_app(7681),
            _make_container_app(7682),
            _make_container_app(7683),
        ]
        apps_service = AppsService(
            container_detector=lambda: list(fake_apps),
            sibling_detector=self._empty_siblings,
        )
        config = RouterConfig(password=b"pw-preview")
        router_app = router_mod.create_app(config=config, apps_service=apps_service)
        runner, router_port = await self._start_server(router_app)
        try:
            auth = {"Authorization": _basic_header("pw-preview")}
            async with ClientSession() as client:
                # Unauthenticated rejected with 401.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/3000/",
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 401)

                # Trailing-slash redirect preserves query string.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/3000?foo=bar",
                    headers=auth,
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 307)
                    self.assertEqual(resp.headers.get("Location"), "/preview/3000/?foo=bar")

                # Invalid ports & external hostname attempts -> 400.
                for bad in (
                    "/preview",
                    "/preview/",
                    "/preview/example.com",
                    "/preview/example.com/secret",
                    "/preview/127.0.0.1:8000/",
                    "/preview/0/",
                    "/preview/99999/",
                ):
                    async with client.get(
                        f"http://127.0.0.1:{router_port}{bad}",
                        headers=auth,
                        allow_redirects=False,
                    ) as resp:
                        self.assertEqual(resp.status, 400, f"expected 400 for {bad}")

                # Reserved ports rejected with 403 (both with and without slash).
                for reserved in (22, 5432, 7681, 7682, 7683):
                    for suffix in ("", "/"):
                        async with client.get(
                            f"http://127.0.0.1:{router_port}/preview/{reserved}{suffix}",
                            headers=auth,
                            allow_redirects=False,
                        ) as resp:
                            self.assertEqual(
                                resp.status,
                                403,
                                f"expected 403 for /preview/{reserved}{suffix}",
                            )

                # Undiscovered valid port -> 404.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/44444/",
                    headers=auth,
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 404)
        finally:
            await runner.cleanup()

    async def test_html_css_rewriting_and_shim_endpoint(self) -> None:
        router_mod = _load_router_module()
        upstream_app = web.Application()

        async def handle_index(_req: web.Request) -> web.Response:
            return web.Response(
                text=(
                    "<html><head>"
                    '<link rel="stylesheet" href="/assets/app.css">'
                    "</head><body>"
                    '<script src="/assets/app.js"></script>'
                    '<a href="/api/me">me</a>'
                    "</body></html>"
                ),
                content_type="text/html",
            )

        async def handle_css(_req: web.Request) -> web.Response:
            return web.Response(
                text=".a{background:url(/img/bg.png)}", content_type="text/css"
            )

        async def handle_api_me(req: web.Request) -> web.Response:
            return web.json_response({"ok": True, "path": req.path})

        upstream_app.router.add_get("/", handle_index)
        upstream_app.router.add_get("/assets/app.css", handle_css)
        upstream_app.router.add_get("/api/me", handle_api_me)

        up_runner, up_port = await self._start_server(upstream_app)
        apps_service = AppsService(
            container_detector=lambda: [_make_container_app(up_port)],
            sibling_detector=self._empty_siblings,
        )
        config = RouterConfig(password=b"rewrite-pw")
        router_app = router_mod.create_app(config=config, apps_service=apps_service)
        router_runner, router_port = await self._start_server(router_app)

        try:
            auth = {"Authorization": _basic_header("rewrite-pw")}
            base = f"http://127.0.0.1:{router_port}/preview/{up_port}"
            async with ClientSession() as client:
                async with client.get(base + "/", headers=auth) as resp:
                    self.assertEqual(resp.status, 200)
                    body = await resp.text()
                self.assertIn(f'<base href="/preview/{up_port}/">', body)
                self.assertIn(
                    f'src="/preview/{up_port}/assets/app.js"', body
                )
                self.assertIn(f'href="/preview/{up_port}/api/me"', body)
                self.assertIn(f'/preview/{up_port}{PREVIEW_SHIM_PATH}', body)

                async with client.get(
                    base + PREVIEW_SHIM_PATH, headers=auth
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn(
                        "application/javascript",
                        resp.headers.get("Content-Type", ""),
                    )
                    self.assertIn("window.fetch", await resp.text())

                async with client.get(base + "/assets/app.css", headers=auth) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(
                        await resp.text(),
                        f".a{{background:url(/preview/{up_port}/img/bg.png)}}",
                    )

                async with client.get(base + "/api/me", headers=auth) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertTrue((await resp.json())["ok"])
        finally:
            await router_runner.cleanup()
            await up_runner.cleanup()

    async def _empty_siblings(self) -> tuple[list[DetectedApp], str]:
        return [], "unmounted"

    async def test_hidden_sibling_is_not_listed_or_previewable(self) -> None:
        router_mod = _load_router_module()

        async def fake_siblings() -> tuple[list[DetectedApp], str]:
            return (
                [
                    _make_sibling_app(
                        public_port=9101,
                        private_port=3000,
                        container_id="a" * 12,
                        agent_cwd="/workspace/shop",
                    ),
                    _make_sibling_app(
                        public_port=9102,
                        private_port=3000,
                        container_id="b" * 12,
                        agent_cwd=None,
                    ),
                ],
                "ok",
            )

        apps_service = AppsService(
            container_detector=lambda: [_make_container_app(5173)],
            sibling_detector=fake_siblings,
        )
        config = RouterConfig(password=b"workspace-pw")
        router_app = router_mod.create_app(config=config, apps_service=apps_service)
        runner, router_port = await self._start_server(router_app)
        try:
            auth = {"Authorization": _basic_header("workspace-pw")}
            async with ClientSession() as client:
                async with client.get(
                    f"http://127.0.0.1:{router_port}/api/apps", headers=auth
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    payload = await resp.json()
                self.assertEqual(
                    [app["port"] for app in payload["apps"]], [5173, 9101]
                )
                for app in payload["apps"]:
                    self.assertNotIn("agent_cwd", app)

                # A sibling without a workspace-mapped agent_cwd is hidden, so
                # its port is not previewable.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/9102/",
                    headers=auth,
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 404)
        finally:
            await runner.cleanup()

    async def test_streaming_sse_headers_auth_strip_cookies_and_ipv6_loopback(
        self,
    ) -> None:
        router_mod = _load_router_module()
        sse_release = asyncio.Event()
        captured_requests: list[dict[str, Any]] = []

        upstream_app = web.Application()

        async def handle_index(req: web.Request) -> web.Response:
            captured_requests.append(
                {
                    "path": req.raw_path,
                    "headers": dict(req.headers),
                }
            )
            resp = web.Response(
                text="<html><body>Hello Preview</body></html>",
                content_type="text/html",
                headers={
                    "X-Frame-Options": "DENY",
                    "Content-Security-Policy": (
                        "default-src 'self'; frame-ancestors 'none'; img-src data:"
                    ),
                    "Referrer-Policy": "no-referrer",
                },
            )
            resp.headers.add(
                "Set-Cookie",
                "app_session=tok1; Domain=localhost; Path=/; HttpOnly; Secure; SameSite=None",
            )
            return resp

        async def handle_redirect_root(req: web.Request) -> web.Response:
            return web.Response(status=302, headers={"Location": "/login?next=%2F"})

        async def handle_redirect_local(req: web.Request) -> web.Response:
            return web.Response(
                status=302,
                headers={"Location": f"http://localhost:{up_port}/after-login"},
            )

        async def handle_redirect_external(req: web.Request) -> web.Response:
            return web.Response(
                status=302, headers={"Location": "https://example.com/oauth"}
            )

        async def handle_sse(req: web.Request) -> web.StreamResponse:
            resp = web.StreamResponse(
                status=200,
                headers={
                    "Content-Type": "text/event-stream",
                    "Cache-Control": "no-cache",
                },
            )
            await resp.prepare(req)
            await resp.write(b"data: chunk-1\n\n")
            await sse_release.wait()
            await resp.write(b"data: chunk-2\n\n")
            await resp.write_eof()
            return resp

        async def handle_echo_post(req: web.Request) -> web.Response:
            body = await req.read()
            return web.json_response(
                {
                    "len": len(body),
                    "body": body.decode("utf-8"),
                    "auth": req.headers.get("Authorization"),
                    "cookie": req.headers.get("Cookie"),
                    "host": req.headers.get("Host"),
                }
            )

        upstream_app.router.add_get("/", handle_index)
        upstream_app.router.add_get("/redir-root", handle_redirect_root)
        upstream_app.router.add_get("/redir-local", handle_redirect_local)
        upstream_app.router.add_get("/redir-ext", handle_redirect_external)
        upstream_app.router.add_get("/events", handle_sse)
        upstream_app.router.add_post("/echo", handle_echo_post)

        up_runner, up_port = await self._start_server(upstream_app, host="127.0.0.1")
        v6_runner = None
        v6_port = None
        if _has_ipv6_loopback():
            v6_app = web.Application()

            async def _v6_ok(_req: web.Request) -> web.Response:
                return web.Response(text="ipv6-loopback-ok")

            v6_app.router.add_get("/", _v6_ok)
            v6_runner, v6_port = await self._start_server(v6_app, host="::1")

        detected = [_make_container_app(up_port)]
        if v6_port is not None:
            detected.append(_make_container_app(v6_port, ipv6_only=True))

        apps_service = AppsService(
            container_detector=lambda: list(detected),
            sibling_detector=self._empty_siblings,
        )
        config = RouterConfig(password=b"stream-pw")
        router_app = router_mod.create_app(config=config, apps_service=apps_service)
        router_runner, router_port = await self._start_server(router_app)

        try:
            auth = {"Authorization": _basic_header("stream-pw")}
            async with ClientSession() as client:
                # 1. HTML index: Basic Auth stripped, X-Forwarded-* overwritten,
                #    framing & CSP & Referrer-Policy & Set-Cookie rewritten + hg_preview_port set.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{up_port}/",
                    headers={
                        **auth,
                        "Cookie": "app_pref=1; hg_preview_port=9999",
                        "X-Forwarded-Host": "spoofed.evil",
                        "X-Forwarded-Prefix": "/spoofed",
                    },
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    body = await resp.text()
                    self.assertIn("Hello Preview", body)
                    self.assertEqual(resp.headers.get("X-Frame-Options"), "SAMEORIGIN")
                    self.assertEqual(
                        resp.headers.get("Content-Security-Policy"),
                        "default-src 'self'; frame-ancestors 'self'; img-src data:",
                    )
                    self.assertEqual(resp.headers.get("Referrer-Policy"), "same-origin")
                    set_cookies = resp.headers.getall("Set-Cookie")
                    self.assertEqual(
                        set_cookies,
                        [
                            "app_session=tok1; Path=/; HttpOnly; SameSite=Lax",
                            f"{PREVIEW_COOKIE_NAME}={up_port}; Path=/; SameSite=Lax",
                        ],
                    )

                self.assertEqual(len(captured_requests), 1)
                seen_hdrs = captured_requests[0]["headers"]
                self.assertNotIn("Authorization", seen_hdrs)
                self.assertEqual(seen_hdrs["Host"], f"127.0.0.1:{up_port}")
                self.assertEqual(seen_hdrs["X-Forwarded-Host"], f"127.0.0.1:{router_port}")
                self.assertEqual(seen_hdrs["X-Forwarded-Proto"], "http")
                self.assertEqual(seen_hdrs["X-Forwarded-Port"], str(router_port))
                self.assertEqual(seen_hdrs["X-Forwarded-Prefix"], f"/preview/{up_port}")
                self.assertEqual(seen_hdrs["Cookie"], "app_pref=1")

                # 2. HTTPS via X-Forwarded-Proto: https keeps Secure & SameSite=None on Set-Cookie.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{up_port}/",
                    headers={**auth, "X-Forwarded-Proto": "https"},
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    set_cookies = resp.headers.getall("Set-Cookie")
                    self.assertIn(
                        "app_session=tok1; Path=/; HttpOnly; Secure; SameSite=None",
                        set_cookies,
                    )

                # 3. Location rewrites (root-relative, localhost, external untouched).
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{up_port}/redir-root",
                    headers=auth,
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 302)
                    self.assertEqual(
                        resp.headers.get("Location"),
                        f"/preview/{up_port}/login?next=%2F",
                    )

                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{up_port}/redir-local",
                    headers=auth,
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 302)
                    self.assertEqual(
                        resp.headers.get("Location"),
                        f"/preview/{up_port}/after-login",
                    )

                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{up_port}/redir-ext",
                    headers=auth,
                    allow_redirects=False,
                ) as resp:
                    self.assertEqual(resp.status, 302)
                    self.assertEqual(
                        resp.headers.get("Location"), "https://example.com/oauth"
                    )

                # 4. True streaming SSE: chunk-1 must arrive BEFORE sse_release is set!
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{up_port}/events",
                    headers=auth,
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "text/event-stream")
                    # Non-HTML response must NOT emit hg_preview_port cookie.
                    self.assertNotIn("Set-Cookie", resp.headers)
                    first_chunk = await asyncio.wait_for(
                        resp.content.readany(), timeout=2.0
                    )
                    self.assertEqual(first_chunk, b"data: chunk-1\n\n")
                    sse_release.set()
                    rest = await asyncio.wait_for(resp.content.read(), timeout=2.0)
                    self.assertEqual(rest, b"data: chunk-2\n\n")

                # 5. Streaming POST body arrives intact without Basic Auth.
                payload = "streamed-payload-" * 500
                async with client.post(
                    f"http://127.0.0.1:{router_port}/preview/{up_port}/echo",
                    headers=auth,
                    data=payload.encode("utf-8"),
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    data = await resp.json()
                    self.assertEqual(data["body"], payload)
                    self.assertIsNone(data["auth"])
                    self.assertEqual(data["host"], f"127.0.0.1:{up_port}")

                # 6. IPv6-only in-container listener ([::1]).
                if v6_port is not None:
                    async with client.get(
                        f"http://127.0.0.1:{router_port}/preview/{v6_port}/",
                        headers=auth,
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(await resp.text(), "ipv6-loopback-ok")
        finally:
            await router_runner.cleanup()
            await up_runner.cleanup()
            if v6_runner is not None:
                await v6_runner.cleanup()

    async def test_sibling_resolution_order_shared_bridge_host_gateway_and_lazy_attach(
        self,
    ) -> None:
        """Exercises real Docker Engine Unix socket API for Steps 2, 3 (incl. 500ms timeout), and 4."""
        router_mod = _load_router_module()

        # Start three mock sibling upstreams on 127.0.0.1.
        async def _make_upstream(tag: str) -> tuple[web.AppRunner, int]:
            app = web.Application()

            async def _handler(req: web.Request) -> web.Response:
                return web.json_response(
                    {"upstream": tag, "path": req.raw_path, "host": req.headers.get("Host")}
                )

            app.router.add_get("/{tail:.*}", _handler)
            return await self._start_server(app)

        shared_runner, shared_priv_port = await _make_upstream("shared-bridge")
        gw_runner, gw_pub_port = await _make_upstream("host-gateway")
        lazy_runner, lazy_priv_port = await _make_upstream("lazy-attach")

        # Mock Docker Engine API over a real Unix socket!
        docker_calls: list[tuple[str, str, Any]] = []
        attached_containers: set[str] = set()
        lazy_cid = "cccc33334444555566667777888899990000aaaa"
        already_cid = "dddd33334444555566667777888899990000bbbb"

        docker_app = web.Application()

        async def docker_inspect_container(req: web.Request) -> web.Response:
            cid = req.match_info["cid"]
            docker_calls.append(("GET", f"/containers/{cid}/json", None))
            if cid in ("holyclauder", "hc-self-cid"):
                return web.json_response(
                    {
                        "Id": "hc-self-cid",
                        "NetworkSettings": {
                            "Networks": {
                                "holyclauder_holyclauder": {
                                    "NetworkID": "net-core-1",
                                    "IPAddress": "172.20.0.2",
                                },
                                "holyclauder_holyclauder-preview": {
                                    "NetworkID": "net-preview-1",
                                    "IPAddress": "172.26.0.2",
                                },
                            }
                        },
                    }
                )
            if cid == lazy_cid:
                nets: dict[str, Any] = {
                    "myapp_default": {"NetworkID": "net-app-1", "IPAddress": "192.0.2.50"}
                }
                if cid in attached_containers:
                    nets["holyclauder_holyclauder-preview"] = {
                        "NetworkID": "net-preview-1",
                        "IPAddress": "127.0.0.1",
                    }
                return web.json_response(
                    {"Id": lazy_cid, "NetworkSettings": {"Networks": nets}}
                )
            if cid == already_cid:
                return web.json_response(
                    {
                        "Id": already_cid,
                        "NetworkSettings": {
                            "Networks": {
                                "holyclauder_holyclauder-preview": {
                                    "NetworkID": "net-preview-1",
                                    "IPAddress": "127.0.0.1",
                                }
                            }
                        },
                    }
                )
            return web.Response(status=404, text="not found")

        async def docker_connect_network(req: web.Request) -> web.Response:
            net_ref = req.match_info["net"]
            body = await req.json()
            docker_calls.append(("POST", f"/networks/{net_ref}/connect", body))
            target_cid = body.get("Container")
            # Must NEVER connect holyclauder to any network!
            self.assertNotEqual(target_cid, "hc-self-cid")
            self.assertNotEqual(target_cid, "holyclauder")
            self.assertIn(net_ref, ("net-preview-1", "holyclauder_holyclauder-preview"))
            if target_cid == already_cid:
                return web.Response(
                    status=409,
                    text="endpoint with name sibling already exists in network",
                )
            attached_containers.add(target_cid)
            # Small delay to exercise concurrent request locking.
            await asyncio.sleep(0.05)
            return web.Response(status=200, text="")

        docker_app.router.add_get("/containers/{cid}/json", docker_inspect_container)
        docker_app.router.add_post("/networks/{net}/connect", docker_connect_network)

        tmp_dir = tempfile.TemporaryDirectory(prefix="hc-preview-sock-")
        sock_path = os.path.join(tmp_dir.name, "docker.sock")
        docker_runner = web.AppRunner(docker_app)
        await docker_runner.setup()
        docker_site = web.UnixSite(docker_runner, sock_path)
        await docker_site.start()

        # Public ports for the four sibling scenarios.
        shared_pub_port = 19101
        lazy_pub_port = 19102
        already_pub_port = 19103

        sibling_apps = [
            # Step 2: already shares holyclauder_holyclauder-preview -> direct bridge IP!
            _make_sibling_app(
                public_port=shared_pub_port,
                private_port=shared_priv_port,
                container_id="aaaa1111",
                networks={"holyclauder_holyclauder-preview": "127.0.0.1"},
            ),
            # Step 3: NOT on shared network; reachable via host.docker.internal:<gw_pub_port>
            _make_sibling_app(
                public_port=gw_pub_port,
                private_port=9999,
                container_id="bbbb2222",
                networks={"other_default": "192.0.2.10"},
            ),
            # Step 4a: NOT on shared network; host.docker.internal times out -> lazy attach!
            _make_sibling_app(
                public_port=lazy_pub_port,
                private_port=lazy_priv_port,
                container_id=lazy_cid,
                networks={"myapp_default": "192.0.2.50"},
            ),
            # Step 4b: Docker returns 409 "already exists in network" -> gracefully inspects IP!
            _make_sibling_app(
                public_port=already_pub_port,
                private_port=lazy_priv_port,
                container_id=already_cid,
                networks={"myapp_default": "192.0.2.51"},
            ),
        ]

        probe_calls: list[tuple[str, int, float]] = []

        async def controlled_tcp_probe(host: str, port: int, timeout: float) -> bool:
            probe_calls.append((host, port, timeout))
            if port == gw_pub_port:
                # Real TCP connect check to gw_pub_port on 127.0.0.1.
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", port), timeout=timeout
                )
                writer.close()
                await writer.wait_closed()
                return True
            # Simulate native Linux 127.0.0.1-bound sibling failing/timing out.
            return False

        async def sibling_detector() -> tuple[list[DetectedApp], str]:
            return list(sibling_apps), "ok"

        apps_service = AppsService(
            container_detector=lambda: [],
            sibling_detector=sibling_detector,
        )
        preview_service = PreviewService(
            apps_service,
            env={"DOCKER_HOST": f"unix://{sock_path}", "HOLYCLAUDER_CONTAINER_NAME": "holyclauder"},
            self_container_id="hc-self-cid",
            host_gateway_host="127.0.0.1",
            host_gateway_timeout=HOST_GATEWAY_CONNECT_TIMEOUT,
            tcp_probe=controlled_tcp_probe,
        )
        config = RouterConfig(password=b"bridge-pw")
        router_app = router_mod.create_app(
            config=config,
            apps_service=apps_service,
            preview_service=preview_service,
        )
        router_runner, router_port = await self._start_server(router_app)

        try:
            auth = {"Authorization": _basic_header("bridge-pw")}
            async with ClientSession() as client:
                # Step 2: Shared bridge IP (no TCP probe, no /networks/connect).
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{shared_pub_port}/hello",
                    headers=auth,
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    data = await resp.json()
                    self.assertEqual(data["upstream"], "shared-bridge")
                    self.assertEqual(data["path"], "/hello")
                self.assertEqual(probe_calls, [])
                self.assertFalse(
                    any(method == "POST" for method, _, _ in docker_calls)
                )

                # Step 3: host.docker.internal:<PublicPort> with 500 ms connect timeout.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{gw_pub_port}/desktop",
                    headers=auth,
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    data = await resp.json()
                    self.assertEqual(data["upstream"], "host-gateway")
                    self.assertEqual(data["path"], "/desktop")
                self.assertEqual(
                    probe_calls, [("127.0.0.1", gw_pub_port, 0.5)]
                )
                self.assertFalse(
                    any(method == "POST" for method, _, _ in docker_calls)
                )

                # Step 4a: Native-Linux lazy attach (fire 2 concurrent requests -> single connect!).
                r1, r2 = await asyncio.gather(
                    client.get(
                        f"http://127.0.0.1:{router_port}/preview/{lazy_pub_port}/a",
                        headers=auth,
                    ),
                    client.get(
                        f"http://127.0.0.1:{router_port}/preview/{lazy_pub_port}/b",
                        headers=auth,
                    ),
                )
                async with r1, r2:
                    self.assertEqual(r1.status, 200)
                    self.assertEqual(r2.status, 200)
                    self.assertEqual((await r1.json())["upstream"], "lazy-attach")
                    self.assertEqual((await r2.json())["upstream"], "lazy-attach")

                connect_posts = [
                    (path, body)
                    for method, path, body in docker_calls
                    if method == "POST" and body.get("Container") == lazy_cid
                ]
                self.assertEqual(len(connect_posts), 1)
                self.assertEqual(
                    connect_posts[0],
                    ("/networks/net-preview-1/connect", {"Container": lazy_cid}),
                )

                # Step 4b: 409 already-connected handled gracefully.
                async with client.get(
                    f"http://127.0.0.1:{router_port}/preview/{already_pub_port}/ok",
                    headers=auth,
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual((await resp.json())["upstream"], "lazy-attach")

            # Verify 500 ms connect timeout actually bounds a hanging host_gateway probe
            # and unmounted Docker socket degrades cleanly to 503.
            slow_preview = PreviewService(
                apps_service,
                env={"DOCKER_HOST": f"unix://{tmp_dir.name}/missing.sock"},
                self_networks_override={},
                host_gateway_host="127.0.0.1",
                host_gateway_timeout=0.15,
                tcp_probe=self._hanging_probe,
            )
            t0 = time.monotonic()
            with self.assertRaises(PreviewTargetError) as ctx:
                await slow_preview.resolve_target(sibling_apps[2])
            elapsed = time.monotonic() - t0
            self.assertEqual(ctx.exception.status, 503)
            self.assertLess(elapsed, 1.0)
        finally:
            await router_runner.cleanup()
            await docker_runner.cleanup()
            await shared_runner.cleanup()
            await gw_runner.cleanup()
            await lazy_runner.cleanup()
            tmp_dir.cleanup()

    async def _hanging_probe(self, _host: str, _port: int, timeout: float) -> bool:
        try:
            await asyncio.wait_for(asyncio.sleep(5.0), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def test_websocket_exact_subprotocol_negotiation_and_spa_hmr_fallback(
        self,
    ) -> None:
        router_mod = _load_router_module()
        ws_headers_seen: list[dict[str, str]] = []

        # App A (Vite-style: serves HTML, /@vite/client, root WS with vite-hmr).
        app_a = web.Application()

        async def app_a_http(req: web.Request) -> web.StreamResponse:
            if req.headers.get("Upgrade", "").lower() == "websocket":
                ws_headers_seen.append(dict(req.headers))
                # Deliberately choose "vite-hmr" (the second protocol offered by client)
                # to prove exact upstream subprotocol negotiation!
                ws = web.WebSocketResponse(protocols=("vite-hmr",))
                await ws.prepare(req)
                async for msg in ws:
                    if msg.type == WSMsgType.TEXT:
                        await ws.send_str(f"app-a:{req.raw_path}:{msg.data}")
                    elif msg.type == WSMsgType.BINARY:
                        await ws.send_bytes(b"bin-a:" + msg.data)
                return ws
            if req.path == "/":
                return web.Response(
                    text="<html>App A</html>", content_type="text/html"
                )
            return web.Response(text=f"app-a-http:{req.raw_path}")

        app_a.router.add_route("*", "/{tail:.*}", app_a_http)

        # App B (Next.js-style: serves /_next/static/* and /_next/webpack-hmr WS with NO protocol).
        app_b = web.Application()

        async def app_b_http(req: web.Request) -> web.StreamResponse:
            if req.headers.get("Upgrade", "").lower() == "websocket":
                ws = web.WebSocketResponse()
                await ws.prepare(req)
                async for msg in ws:
                    if msg.type == WSMsgType.TEXT:
                        await ws.send_str(f"app-b:{req.raw_path}:{msg.data}")
                return ws
            return web.Response(text=f"app-b-http:{req.raw_path}")

        app_b.router.add_route("*", "/{tail:.*}", app_b_http)

        # Fake router-owned backends (/shell, /claude, /database) to prove zero hijacking.
        async def _make_backend(prefix: str) -> web.Application:
            backend_app = web.Application()

            async def _backend_handler(req: web.Request) -> web.Response:
                return web.Response(text=f"{prefix}:{req.raw_path}")

            backend_app.router.add_get("/{tail:.*}", _backend_handler)
            return backend_app

        shell_app = await _make_backend("shell-backend")
        claude_app = await _make_backend("claude-backend")
        db_app = await _make_backend("pgadmin-backend")

        a_runner, port_a = await self._start_server(app_a)
        b_runner, port_b = await self._start_server(app_b)
        shell_runner, shell_port = await self._start_server(shell_app)
        claude_runner, claude_port = await self._start_server(claude_app)
        db_runner, db_port = await self._start_server(db_app)

        apps_service = AppsService(
            container_detector=lambda: [
                _make_container_app(port_a),
                _make_container_app(port_b),
            ],
            sibling_detector=self._empty_siblings,
        )
        config = RouterConfig(
            password=b"ws-fallback-pw",
            shell_backend=f"http://127.0.0.1:{shell_port}",
            claude_backend=f"http://127.0.0.1:{claude_port}",
            pgadmin_backend=f"http://127.0.0.1:{db_port}",
        )
        router_app = router_mod.create_app(config=config, apps_service=apps_service)
        router_runner, router_port = await self._start_server(router_app)

        try:
            auth = {"Authorization": _basic_header("ws-fallback-pw")}
            base_http = f"http://127.0.0.1:{router_port}"
            base_ws = f"ws://127.0.0.1:{router_port}"

            async with ClientSession() as client:
                # 1. Explicit /preview/<portA>/ws negotiates exact subprotocol ("vite-hmr"),
                #    strips Basic Auth, and proxies bidirectional text + binary frames.
                async with client.ws_connect(
                    f"{base_ws}/preview/{port_a}/hmr?token=1",
                    headers=auth,
                    protocols=("other-proto", "vite-hmr"),
                ) as ws:
                    self.assertEqual(ws.protocol, "vite-hmr")
                    await ws.send_str("ping-text")
                    self.assertEqual(await ws.receive_str(), "app-a:/hmr?token=1:ping-text")
                    await ws.send_bytes(b"\x01\x02\x03")
                    self.assertEqual(await ws.receive_bytes(), b"bin-a:\x01\x02\x03")

                self.assertTrue(ws_headers_seen)
                self.assertNotIn("Authorization", ws_headers_seen[0])
                self.assertEqual(ws_headers_seen[0]["Host"], f"127.0.0.1:{port_a}")

                # 2. Explicit /preview/<portB>/ws when upstream picks NO protocol -> protocol is None.
                async with client.ws_connect(
                    f"{base_ws}/preview/{port_b}/live",
                    headers=auth,
                    protocols=("unused-proto",),
                ) as ws:
                    self.assertIsNone(ws.protocol)
                    await ws.send_str("hi")
                    self.assertEqual(await ws.receive_str(), "app-b:/live:hi")

                # 3. Referer takes precedence over hg_preview_port cookie.
                async with client.get(
                    f"{base_http}/@vite/client?v=1",
                    headers={
                        **auth,
                        "Referer": f"{base_http}/preview/{port_a}/index.html",
                        "Cookie": f"{PREVIEW_COOKIE_NAME}={port_b}",
                    },
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(await resp.text(), "app-a-http:/@vite/client?v=1")

                # 4. Cookie fallback works when Referer is absent (or non-preview).
                async with client.get(
                    f"{base_http}/_next/static/chunks/main.js",
                    headers={
                        **auth,
                        "Cookie": f"{PREVIEW_COOKIE_NAME}={port_b}",
                    },
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(
                        await resp.text(), "app-b-http:/_next/static/chunks/main.js"
                    )

                # 5. Root "/" WebSocket upgrade with vite-hmr routes via cookie fallback!
                async with client.ws_connect(
                    f"{base_ws}/?token=vite",
                    headers={
                        **auth,
                        "Cookie": f"{PREVIEW_COOKIE_NAME}={port_a}",
                    },
                    protocols=("vite-hmr",),
                ) as ws:
                    self.assertEqual(ws.protocol, "vite-hmr")
                    await ws.send_str("reload")
                    self.assertEqual(await ws.receive_str(), "app-a:/?token=vite:reload")

                # 6. Next.js /_next/webpack-hmr WebSocket upgrade routes via cookie fallback!
                async with client.ws_connect(
                    f"{base_ws}/_next/webpack-hmr",
                    headers={
                        **auth,
                        "Cookie": f"{PREVIEW_COOKIE_NAME}={port_b}",
                    },
                ) as ws:
                    await ws.send_str("hmr-sync")
                    self.assertEqual(
                        await ws.receive_str(), "app-b:/_next/webpack-hmr:hmr-sync"
                    )

                # 7. Router-owned routes MUST NEVER be hijacked even with hg_preview_port cookie!
                cookie_hdr = {**auth, "Cookie": f"{PREVIEW_COOKIE_NAME}={port_a}"}
                async with client.get(f"{base_http}/", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 200)
                    text = await resp.text()
                    self.assertNotIn("App A", text)
                    self.assertIn("HolyClauder", text)

                async with client.get(f"{base_http}/shell/", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(await resp.text(), "shell-backend:/shell/")

                async with client.get(f"{base_http}/claude/", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(await resp.text(), "claude-backend:/claude/")

                async with client.get(f"{base_http}/database/", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(await resp.text(), "pgadmin-backend:/database/")

                async with client.get(f"{base_http}/files", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertNotIn("app-a-http", await resp.text())

                async with client.get(f"{base_http}/studio", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertNotIn("app-a-http", await resp.text())

                async with client.get(f"{base_http}/api/apps", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 200)
                    data = await resp.json()
                    self.assertTrue(data["ok"])

                async with client.get(f"{base_http}/api/unknown", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 404)

                async with client.get(f"{base_http}/healthz", headers=cookie_hdr) as resp:
                    self.assertEqual(resp.status, 404)

                # 8. Forged cookies with reserved/undiscovered/invalid ports are rejected!
                async with client.get(
                    f"{base_http}/assets/app.js",
                    headers={**auth, "Cookie": f"{PREVIEW_COOKIE_NAME}=5432"},
                ) as resp:
                    self.assertEqual(resp.status, 403)

                async with client.get(
                    f"{base_http}/assets/app.js",
                    headers={**auth, "Cookie": f"{PREVIEW_COOKIE_NAME}=44444"},
                ) as resp:
                    self.assertEqual(resp.status, 404)

                async with client.get(
                    f"{base_http}/assets/app.js",
                    headers={**auth, "Cookie": f"{PREVIEW_COOKIE_NAME}=example.com"},
                ) as resp:
                    self.assertEqual(resp.status, 404)

                # 9. Unknown path with no Referer and no cookie still returns 404.
                async with client.get(f"{base_http}/missing", headers=auth) as resp:
                    self.assertEqual(resp.status, 404)
        finally:
            await router_runner.cleanup()
            await a_runner.cleanup()
            await b_runner.cleanup()
            await shell_runner.cleanup()
            await claude_runner.cleanup()
            await db_runner.cleanup()


if __name__ == "__main__":
    unittest.main()
