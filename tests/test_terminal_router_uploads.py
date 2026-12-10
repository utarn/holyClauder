"""Tests for the /claude/upload and /shell/upload streaming upload pipeline."""
from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import importlib.util
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holyclauder_router.config import (  # noqa: E402
    DEFAULT_UPLOAD_TTL_DAYS,
    RouterConfig,
    parse_upload_ttl_days,
)
from holyclauder_router.i18n import UI_STRINGS  # noqa: E402
from holyclauder_router.routing import (  # noqa: E402
    is_upload_path,
    resolve_proxy_route,
    upload_target_for_path,
)
from holyclauder_router.security import WorkspacePathError  # noqa: E402
from holyclauder_router.uploads import (  # noqa: E402
    MAX_UPLOAD_FILE_BYTES,
    MAX_UPLOAD_REQUEST_BYTES,
    build_upload_filename,
    ensure_uploads_dir,
    is_claude_media,
    prune_expired_uploads,
)
import terminal_router_html  # noqa: E402

try:
    import aiohttp
    from aiohttp import ClientSession, FormData, web

    HAS_AIOHTTP = True
except ImportError:
    HAS_AIOHTTP = False

UPLOAD_NAME_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}-[A-Za-z0-9][A-Za-z0-9._-]*$")


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _load_router_module(module_name: str = "terminal_router_upload_test"):
    previous_pw = os.environ.get("TTYD_PASSWORD")
    os.environ["TTYD_PASSWORD"] = "test-pass"
    try:
        spec = importlib.util.spec_from_file_location(
            module_name, SCRIPTS_DIR / "terminal-router.py"
        )
        assert spec is not None and spec.loader is not None
        router_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(router_mod)
        return router_mod
    finally:
        if previous_pw is None:
            os.environ.pop("TTYD_PASSWORD", None)
        else:
            os.environ["TTYD_PASSWORD"] = previous_pw


class TestUploadUnitHelpers(unittest.TestCase):
    def test_upload_ttl_parsing_defaults_disables_and_handles_invalid(self) -> None:
        self.assertEqual(DEFAULT_UPLOAD_TTL_DAYS, 7)
        self.assertEqual(parse_upload_ttl_days(None), 7)
        self.assertEqual(parse_upload_ttl_days(""), 7)
        self.assertEqual(parse_upload_ttl_days("   "), 7)
        self.assertEqual(parse_upload_ttl_days("0"), 0)
        self.assertEqual(parse_upload_ttl_days("14"), 14)
        self.assertEqual(parse_upload_ttl_days("-5"), 7)
        self.assertEqual(parse_upload_ttl_days("not-a-number"), 7)

        cfg_default = RouterConfig.from_env({"TTYD_PASSWORD": "pw"})
        self.assertEqual(cfg_default.upload_ttl_days, 7)

        cfg_disabled = RouterConfig.from_env(
            {"TTYD_PASSWORD": "pw", "HOLYCLAUDER_UPLOAD_TTL_DAYS": "0"}
        )
        self.assertEqual(cfg_disabled.upload_ttl_days, 0)

        cfg_invalid = RouterConfig.from_env(
            {"TTYD_PASSWORD": "pw", "HOLYCLAUDER_UPLOAD_TTL_DAYS": "abc"}
        )
        self.assertEqual(cfg_invalid.upload_ttl_days, 7)

    def test_upload_routing_never_proxies_to_ttyd(self) -> None:
        self.assertTrue(is_upload_path("/claude/upload"))
        self.assertTrue(is_upload_path("/claude/upload?x=1"))
        self.assertTrue(is_upload_path("/shell/upload"))
        self.assertFalse(is_upload_path("/claude/"))
        self.assertFalse(is_upload_path("/shell/ws"))
        self.assertEqual(upload_target_for_path("/claude/upload"), "claude")
        self.assertEqual(upload_target_for_path("/shell/upload?foo=bar"), "shell")
        self.assertIsNone(upload_target_for_path("/database/upload"))
        self.assertIsNone(resolve_proxy_route("/claude/upload"))
        self.assertIsNone(resolve_proxy_route("/shell/upload"))

    def test_build_upload_filename_sanitizes_and_infers_mime_extensions(self) -> None:
        fixed_now = datetime(2026, 12, 7, 6, 30, 12, tzinfo=timezone.utc)
        cases = [
            (
                "My Screenshot 2026 (1).PNG",
                "image/png",
                "20261207-063012-abcd-My_Screenshot_2026_1.png",
            ),
            (
                None,
                "image/png",
                "20261207-063012-abcd-upload.png",
            ),
            (
                "blob",
                "image/jpeg",
                "20261207-063012-abcd-blob.jpg",
            ),
            (
                "",
                "video/mp4",
                "20261207-063012-abcd-upload.mp4",
            ),
            (
                "../../etc/my report;rm -rf.pdf",
                "application/pdf",
                "20261207-063012-abcd-my_report_rm_-rf.pdf",
            ),
            (
                "รูปหน้าจอ.png",
                "image/png",
                "20261207-063012-abcd-upload.png",
            ),
        ]
        for raw_name, mime, expected in cases:
            with self.subTest(raw_name=raw_name, mime=mime):
                built = build_upload_filename(
                    raw_name,
                    content_type=mime,
                    now=fixed_now,
                    unique_hex="ABCD",
                )
                self.assertEqual(built, expected)
                self.assertRegex(built, UPLOAD_NAME_RE)
                self.assertFalse(any(ch.isspace() for ch in built))

    def test_is_claude_media_classification(self) -> None:
        for media_name in (
            "shot.png",
            "photo.JPG",
            "photo.jpeg",
            "anim.gif",
            "pic.webp",
            "clip.mp4",
            "screen.mov",
            "rec.webm",
            "vid.avi",
        ):
            self.assertTrue(is_claude_media(media_name), media_name)

        for non_media_name in (
            "spec.pdf",
            "data.csv",
            "sheet.xlsx",
            "doc.docx",
            "notes.md",
            "data.json",
            "audio.mp3",
            "clip.wav",
            "archive.zip",
        ):
            self.assertFalse(is_claude_media(non_media_name), non_media_name)

        self.assertTrue(is_claude_media("blob", "image/png; charset=binary"))
        self.assertFalse(is_claude_media("blob", "application/pdf"))

    def test_ensure_uploads_dir_rejects_escaping_symlink_and_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "workspace"
            ws.mkdir()
            outside = base / "outside"
            outside.mkdir()

            os.symlink(outside, ws / ".uploads")
            with self.assertRaises(WorkspacePathError):
                ensure_uploads_dir(ws)

            (ws / ".uploads").unlink()
            (ws / ".uploads").write_text("not a dir", encoding="utf-8")
            with self.assertRaises(WorkspacePathError):
                ensure_uploads_dir(ws)

            (ws / ".uploads").unlink()
            created = ensure_uploads_dir(ws)
            self.assertTrue(created.is_dir())
            self.assertEqual(created, Path(os.path.realpath(ws)) / ".uploads")

    def test_prune_expired_uploads_respects_ttl_and_zero_disable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            uploads = base / ".uploads"
            uploads.mkdir()
            outside = base / "outside.txt"
            outside.write_text("keep", encoding="utf-8")

            now = time.time()
            old_file = uploads / "old.png"
            fresh_file = uploads / "fresh.png"
            subdir = uploads / "nested"
            subdir.mkdir()
            nested_old = subdir / "keep.txt"
            symlink_old = uploads / "link.txt"

            old_file.write_bytes(b"old")
            fresh_file.write_bytes(b"fresh")
            nested_old.write_bytes(b"nested")
            os.symlink(outside, symlink_old)

            ten_days_ago = now - (10 * 86400)
            two_days_ago = now - (2 * 86400)
            os.utime(old_file, (ten_days_ago, ten_days_ago))
            os.utime(nested_old, (ten_days_ago, ten_days_ago))
            os.utime(fresh_file, (two_days_ago, two_days_ago))

            # ttl_days=0 disables pruning completely
            self.assertEqual(prune_expired_uploads(uploads, ttl_days=0, now_ts=now), 0)
            self.assertTrue(old_file.exists())

            # Default 7-day TTL removes only regular files older than 7 days
            removed = prune_expired_uploads(uploads, ttl_days=7, now_ts=now)
            self.assertEqual(removed, 1)
            self.assertFalse(old_file.exists())
            self.assertTrue(fresh_file.exists())
            self.assertTrue(nested_old.exists())
            self.assertTrue(symlink_old.is_symlink())
            self.assertTrue(outside.exists())

    def test_injected_terminal_html_includes_upload_controls_and_i18n_keys(self) -> None:
        sample = b"<html><head><title>ttyd</title></head><body><div id='terminal-container'></div></body></html>"
        for target, expected_hint in (
            ("/claude/", "upload.dropHintClaude"),
            ("/shell/", "upload.dropHintShell"),
        ):
            body, _ = terminal_router_html.rewrite_response(
                "GET", target, sample, "text/html; charset=utf-8", ""
            )
            html = body.decode("utf-8")
            self.assertIn('class="hc-mc-tool hc-upload-trigger"', html)
            self.assertIn('for="hc-upload-input"', html)
            self.assertIn('id="hc-upload-input"', html)
            self.assertIn('type="file" multiple', html)
            self.assertIn('id="hc-drop-overlay"', html)
            self.assertIn("pointer-events:none", html)
            self.assertIn('id="hc-toast-region"', html)
            self.assertIn(expected_hint, html)
            keys = set(
                re.findall(
                    r'data-i18n(?:-(?:title|aria-label|page-title))?="([^"]+)"', html
                )
            )
            for key in keys:
                self.assertIn(key, UI_STRINGS["en"])
                self.assertIn(key, UI_STRINGS["th"])
                self.assertIn(key, UI_STRINGS["zh"])


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed in this Python interpreter")
class TestUploadHttpIntegration(unittest.TestCase):
    def test_upload_limits_constants_match_spec(self) -> None:
        self.assertEqual(MAX_UPLOAD_FILE_BYTES, 25 * 1024 * 1024)
        self.assertEqual(MAX_UPLOAD_REQUEST_BYTES, 50 * 1024 * 1024)

    def test_end_to_end_auth_csrf_streaming_sanitization_limits_and_ttl(self) -> None:
        async def scenario() -> None:
            router_mod = _load_router_module()

            with tempfile.TemporaryDirectory() as tmp:
                workspace = Path(tmp) / "workspace"
                workspace.mkdir()
                uploads_dir = workspace / ".uploads"
                uploads_dir.mkdir()

                # Pre-seed an expired file (9 days old) and a fresh file (1 day old)
                expired = uploads_dir / "20261120-000000-0001-old.png"
                recent = uploads_dir / "20261206-000000-0002-recent.png"
                expired.write_bytes(b"expired")
                recent.write_bytes(b"recent")
                now = time.time()
                os.utime(expired, (now - 9 * 86400, now - 9 * 86400))
                os.utime(recent, (now - 1 * 86400, now - 1 * 86400))

                backend_hits: list[str] = []

                async def dummy_backend(request: web.Request) -> web.Response:
                    backend_hits.append(request.raw_path)
                    return web.Response(text="proxied")

                runners: list[web.AppRunner] = []

                async def start_server(app: web.Application) -> str:
                    runner = web.AppRunner(app)
                    await runner.setup()
                    site = web.TCPSite(runner, "127.0.0.1", 0)
                    await site.start()
                    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
                    runners.append(runner)
                    return f"http://127.0.0.1:{port}"

                try:
                    backend_app = web.Application()
                    backend_app.router.add_route("*", "/{tail:.*}", dummy_backend)
                    backend_url = await start_server(backend_app)

                    cfg = RouterConfig(
                        password=b"test-pass",
                        shell_backend=backend_url,
                        claude_backend=backend_url,
                        pgadmin_backend=backend_url,
                        workspace_root=str(workspace),
                        upload_ttl_days=7,
                    )
                    router_app = router_mod.create_app(cfg)
                    router_url = await start_server(router_app)

                    auth_headers = {"Authorization": _basic_header("test-pass")}
                    csrf_headers = {
                        **auth_headers,
                        "X-Requested-With": "holyclauder",
                        "Origin": router_url,
                        "Sec-Fetch-Site": "same-origin",
                    }

                    async with ClientSession() as client:
                        # 1. Auth enforcement on both endpoints
                        for ep in ("/claude/upload", "/shell/upload"):
                            async with client.post(router_url + ep) as resp:
                                self.assertEqual(resp.status, 401)
                                self.assertEqual(
                                    resp.headers.get("WWW-Authenticate"),
                                    'Basic realm="holyclauder"',
                                )

                        # 2. Method enforcement (GET/PUT -> 405 Allow: POST)
                        async with client.get(
                            router_url + "/claude/upload", headers=auth_headers
                        ) as resp:
                            self.assertEqual(resp.status, 405)
                            self.assertEqual(resp.headers.get("Allow"), "POST")

                        # 3. Uniform CSRF enforcement (missing header, cross-site, bad Origin)
                        for bad_headers in (
                            auth_headers,
                            {**auth_headers, "X-Requested-With": "wrong"},
                            {
                                **csrf_headers,
                                "Sec-Fetch-Site": "cross-site",
                            },
                            {
                                **csrf_headers,
                                "Origin": "http://evil.example:7681",
                            },
                        ):
                            async with client.post(
                                router_url + "/claude/upload", headers=bad_headers
                            ) as resp:
                                self.assertEqual(resp.status, 403)

                        # 4. Non-multipart request rejected with 400
                        async with client.post(
                            router_url + "/claude/upload",
                            headers={**csrf_headers, "Content-Type": "application/json"},
                            data=b"{}",
                        ) as resp:
                            self.assertEqual(resp.status, 400)

                        # 5. Multi-file upload on /claude/upload: PNG + PDF + unnamed clipboard PNG
                        form = FormData(quote_fields=False)
                        form.add_field(
                            "file",
                            b"\x89PNG\r\n\x1a\nfake-png-bytes",
                            filename="My Screenshot 2026 (1).PNG",
                            content_type="image/png",
                        )
                        form.add_field(
                            "file",
                            b"%PDF-1.4\nhello pdf",
                            filename="Q4 Report [final].pdf",
                            content_type="application/pdf",
                        )
                        form.add_field(
                            "file",
                            b"\x89PNG\r\n\x1a\nclipboard",
                            filename="blob",
                            content_type="image/png",
                        )

                        async with client.post(
                            router_url + "/claude/upload",
                            headers=csrf_headers,
                            data=form,
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                            payload = await resp.json()

                        self.assertTrue(payload["ok"])
                        self.assertEqual(payload["target"], "claude")
                        self.assertEqual(len(payload["files"]), 3)

                        png_meta, pdf_meta, clip_meta = payload["files"]
                        self.assertTrue(png_meta["is_media"])
                        self.assertTrue(png_meta["name"].endswith("-My_Screenshot_2026_1.png"))
                        self.assertRegex(png_meta["name"], UPLOAD_NAME_RE)
                        self.assertEqual(
                            Path(png_meta["path"]).read_bytes(),
                            b"\x89PNG\r\n\x1a\nfake-png-bytes",
                        )

                        self.assertFalse(pdf_meta["is_media"])
                        self.assertTrue(pdf_meta["name"].endswith("-Q4_Report_final.pdf"))
                        self.assertEqual(
                            Path(pdf_meta["path"]).read_bytes(),
                            b"%PDF-1.4\nhello pdf",
                        )

                        self.assertTrue(clip_meta["is_media"])
                        self.assertTrue(clip_meta["name"].endswith("-blob.png"))
                        self.assertEqual(
                            Path(clip_meta["path"]).read_bytes(),
                            b"\x89PNG\r\n\x1a\nclipboard",
                        )

                        # Lazy TTL pruning removed 9-day-old file, kept 1-day-old file
                        self.assertFalse(expired.exists())
                        self.assertTrue(recent.exists())

                        # Zero .tmp-* leftovers
                        leftovers = list(uploads_dir.glob(".tmp-*"))
                        self.assertEqual(leftovers, [])

                        # 6. /shell/upload saves cleanly with target="shell"
                        shell_form = FormData(quote_fields=False)
                        shell_form.add_field(
                            "file",
                            b"a,b\n1,2\n",
                            filename="sales data.csv",
                            content_type="text/csv",
                        )
                        async with client.post(
                            router_url + "/shell/upload",
                            headers=csrf_headers,
                            data=shell_form,
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            shell_payload = await resp.json()
                        self.assertEqual(shell_payload["target"], "shell")
                        self.assertEqual(len(shell_payload["files"]), 1)
                        self.assertFalse(shell_payload["files"][0]["is_media"])
                        self.assertTrue(
                            shell_payload["files"][0]["name"].endswith("-sales_data.csv")
                        )
                        self.assertEqual(
                            Path(shell_payload["files"][0]["path"]).read_bytes(),
                            b"a,b\n1,2\n",
                        )

                        # 7. Streaming supports >16 MiB (bypassing buffered proxy client_max_size)
                        large_ok = b"x" * (17 * 1024 * 1024)
                        large_form = FormData()
                        large_form.add_field(
                            "file",
                            large_ok,
                            filename="recording.mp4",
                            content_type="video/mp4",
                        )
                        async with client.post(
                            router_url + "/claude/upload",
                            headers=csrf_headers,
                            data=large_form,
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            large_payload = await resp.json()
                        self.assertEqual(
                            large_payload["files"][0]["size"], 17 * 1024 * 1024
                        )
                        self.assertTrue(large_payload["files"][0]["is_media"])
                        Path(large_payload["files"][0]["path"]).unlink()

                        # 8. Real >25 MiB single-file upload is rejected with 413 and cleans up temp file
                        before_files = set(uploads_dir.iterdir())
                        over_file_form = FormData()
                        over_file_form.add_field(
                            "file",
                            b"y" * (MAX_UPLOAD_FILE_BYTES + 1),
                            filename="huge.mp4",
                            content_type="video/mp4",
                        )
                        async with client.post(
                            router_url + "/claude/upload",
                            headers=csrf_headers,
                            data=over_file_form,
                        ) as resp:
                            self.assertEqual(resp.status, 413)
                            err_body = await resp.json()
                            self.assertFalse(err_body["ok"])
                            self.assertEqual(err_body["scope"], "file")
                        self.assertEqual(set(uploads_dir.iterdir()), before_files)
                        self.assertEqual(list(uploads_dir.glob(".tmp-*")), [])

                        # 9. Request over 50 MiB limit (Content-Length fast-reject) returns 413
                        async with client.post(
                            router_url + "/claude/upload",
                            headers={
                                **csrf_headers,
                                "Content-Type": "multipart/form-data; boundary=----hg",
                                "Content-Length": str(MAX_UPLOAD_REQUEST_BYTES + 1024),
                            },
                            data=b"",
                        ) as resp:
                            self.assertEqual(resp.status, 413)
                            err_req = await resp.json()
                            self.assertEqual(err_req["scope"], "request")

                        # 10. Streaming multi-file request exceeding total limit (chunked, no Content-Length)
                        # Spin up a dedicated small-limit router instance to verify chunked rollback fast.
                        small_app = router_mod.create_app(cfg)
                        small_app["max_upload_file_bytes"] = 1024
                        small_app["max_upload_request_bytes"] = 1500
                        small_url = await start_server(small_app)
                        small_csrf_headers = {
                            **auth_headers,
                            "X-Requested-With": "holyclauder",
                            "Origin": small_url,
                            "Sec-Fetch-Site": "same-origin",
                        }
                        before_chunked = set(uploads_dir.iterdir())

                        async def chunked_multipart_body():
                            boundary = b"----hgchunked"
                            part1 = (
                                b"--" + boundary + b"\r\n"
                                b'Content-Disposition: form-data; name="file"; filename="one.png"\r\n'
                                b"Content-Type: image/png\r\n\r\n"
                                + (b"a" * 900)
                                + b"\r\n"
                            )
                            part2 = (
                                b"--" + boundary + b"\r\n"
                                b'Content-Disposition: form-data; name="file"; filename="two.png"\r\n'
                                b"Content-Type: image/png\r\n\r\n"
                                + (b"b" * 900)
                                + b"\r\n--"
                                + boundary
                                + b"--\r\n"
                            )
                            yield part1
                            yield part2

                        async with client.post(
                            small_url + "/claude/upload",
                            headers={
                                **small_csrf_headers,
                                "Content-Type": "multipart/form-data; boundary=----hgchunked",
                            },
                            data=chunked_multipart_body(),
                        ) as resp:
                            self.assertEqual(resp.status, 413)
                            err_chunked = await resp.json()
                            self.assertEqual(err_chunked["scope"], "request")
                        # Neither file 1 nor file 2 nor any .tmp-* file survives rollback
                        self.assertEqual(set(uploads_dir.iterdir()), before_chunked)

                        # Upload endpoints must NEVER have hit upstream backends
                        self.assertEqual(backend_hits, [])
                finally:
                    for runner in reversed(runners):
                        await runner.cleanup()

        asyncio.run(scenario())

    def test_upload_ttl_zero_disables_pruning_on_live_upload(self) -> None:
        async def scenario() -> None:
            router_mod = _load_router_module("terminal_router_upload_ttl0_test")
            with tempfile.TemporaryDirectory() as tmp:
                workspace = Path(tmp) / "workspace"
                workspace.mkdir()
                uploads_dir = workspace / ".uploads"
                uploads_dir.mkdir()

                ancient = uploads_dir / "20200101-000000-0001-ancient.png"
                ancient.write_bytes(b"ancient")
                old_ts = time.time() - (90 * 86400)
                os.utime(ancient, (old_ts, old_ts))

                cfg = RouterConfig(
                    password=b"test-pass",
                    workspace_root=str(workspace),
                    upload_ttl_days=0,
                )
                router_app = router_mod.create_app(cfg)
                runner = web.AppRunner(router_app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
                router_url = f"http://127.0.0.1:{port}"
                try:
                    headers = {
                        "Authorization": _basic_header("test-pass"),
                        "X-Requested-With": "holyclauder",
                        "Origin": router_url,
                        "Sec-Fetch-Site": "same-origin",
                    }
                    form = FormData()
                    form.add_field(
                        "file",
                        b"hello",
                        filename="note.txt",
                        content_type="text/plain",
                    )
                    async with ClientSession() as client:
                        async with client.post(
                            router_url + "/claude/upload", headers=headers, data=form
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                    # Pruning is disabled when HOLYCLAUDER_UPLOAD_TTL_DAYS=0
                    self.assertTrue(ancient.exists())
                finally:
                    await runner.cleanup()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
