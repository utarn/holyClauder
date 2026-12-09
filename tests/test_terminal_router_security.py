"""Unit tests for the HolyClauder terminal router package and security contract."""
from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import holyclauder_router  # noqa: E402
from holyclauder_router.config import RouterConfig, load_password  # noqa: E402
from holyclauder_router.routing import is_dashboard_path, resolve_proxy_route  # noqa: E402
from holyclauder_router.security import (  # noqa: E402
    CsrfError,
    WorkspacePathError,
    expected_basic_credentials,
    infer_extension_from_mime,
    is_mutating_method,
    is_request_authenticated,
    resolve_workspace_path,
    sanitize_filename,
    validate_mutating_request,
    validate_request_csrf,
    verify_basic_auth,
)

SHELL_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class MultiHeaderMap:
    """Minimal multidict-like mapping supporting duplicate headers via getall."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._pairs = list(pairs)

    def getall(self, name: str, default: tuple[str, ...] = ()) -> list[str]:
        target = name.lower()
        found = [v for k, v in self._pairs if k.lower() == target]
        return found if found else list(default)

    def items(self) -> list[tuple[str, str]]:
        return list(self._pairs)


def _basic_header(user_pass: str) -> str:
    token = base64.b64encode(user_pass.encode("utf-8")).decode("ascii")
    return f"Basic {token}"


class TestPackageAndConfig(unittest.TestCase):
    def test_package_exports_core_security_and_routing_api(self) -> None:
        for symbol in (
            "RouterConfig",
            "CsrfError",
            "WorkspacePathError",
            "verify_basic_auth",
            "validate_mutating_request",
            "resolve_workspace_path",
            "sanitize_filename",
            "infer_extension_from_mime",
            "resolve_proxy_route",
        ):
            self.assertTrue(
                hasattr(holyclauder_router, symbol),
                f"holyclauder_router missing export {symbol}",
            )

    def test_load_password_rejects_empty_or_missing_env(self) -> None:
        with self.assertRaises(SystemExit):
            load_password({})
        with self.assertRaises(SystemExit):
            load_password({"TTYD_PASSWORD": ""})
        self.assertEqual(load_password({"TTYD_PASSWORD": "mdmt"}), b"mdmt")

    def test_router_config_from_env_defaults_and_overrides(self) -> None:
        cfg = RouterConfig.from_env({"TTYD_PASSWORD": "secret"})
        self.assertEqual(cfg.password, b"secret")
        self.assertEqual(cfg.shell_backend, "http://127.0.0.1:7682")
        self.assertEqual(cfg.claude_backend, "http://127.0.0.1:7683")
        self.assertEqual(cfg.pgadmin_backend, "http://pgadmin:80")
        self.assertEqual(cfg.listen_host, "0.0.0.0")
        self.assertEqual(cfg.listen_port, 7681)
        self.assertEqual(cfg.workspace_root, "/workspace")

        custom = RouterConfig.from_env(
            {
                "TTYD_PASSWORD": "pw",
                "HOLYCLAUDER_ROUTER_HOST": "127.0.0.1",
                "HOLYCLAUDER_ROUTER_PORT": "9999",
                "HOLYCLAUDER_PGADMIN_BACKEND": "http://127.0.0.1:5050",
                "HOLYCLAUDER_WORKSPACE_ROOT": "/tmp/ws",
            }
        )
        self.assertEqual(custom.listen_host, "127.0.0.1")
        self.assertEqual(custom.listen_port, 9999)
        self.assertEqual(custom.pgadmin_backend, "http://127.0.0.1:5050")
        self.assertEqual(custom.workspace_root, "/tmp/ws")

    def test_simulated_container_usr_local_bin_layout_is_importable(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_dir = Path(tmpdir) / "bin"
            bin_dir.mkdir()
            shutil.copy2(
                SCRIPTS_DIR / "terminal-router.py",
                bin_dir / "terminal-router.py",
            )
            shutil.copy2(
                SCRIPTS_DIR / "terminal_router_html.py",
                bin_dir / "terminal_router_html.py",
            )
            shutil.copytree(
                SCRIPTS_DIR / "holyclauder_router",
                bin_dir / "holyclauder_router",
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    (
                        f"import sys; sys.path.insert(0, {str(bin_dir)!r}); "
                        "import holyclauder_router, holyclauder_router.security, terminal_router_html; "
                        "assert holyclauder_router.sanitize_filename('my file.png') == 'my_file.png'"
                    ),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)


class TestBasicAuth(unittest.TestCase):
    def test_valid_and_invalid_basic_auth_credentials(self) -> None:
        expected = expected_basic_credentials("s3cr3t-ไทย")
        self.assertTrue(verify_basic_auth(_basic_header(":s3cr3t-ไทย"), expected))
        self.assertTrue(
            verify_basic_auth(
                _basic_header(":s3cr3t-ไทย").replace("Basic", "basic"),
                expected,
            )
        )
        self.assertFalse(verify_basic_auth(None, expected))
        self.assertFalse(verify_basic_auth("", expected))
        self.assertFalse(verify_basic_auth("Bearer token", expected))
        self.assertFalse(verify_basic_auth("Basic ", expected))
        self.assertFalse(verify_basic_auth("Basic !!!not-base64!!!", expected))
        self.assertFalse(verify_basic_auth(_basic_header("user:s3cr3t-ไทย"), expected))
        self.assertFalse(verify_basic_auth(_basic_header(":wrong"), expected))

    def test_is_request_authenticated_reads_request_headers(self) -> None:
        expected = expected_basic_credentials("pw123")
        req_ok = SimpleNamespace(headers={"Authorization": _basic_header(":pw123")})
        req_bad = SimpleNamespace(headers={"Authorization": _basic_header(":nope")})
        req_none = SimpleNamespace(headers={})
        req_dup = SimpleNamespace(
            headers=MultiHeaderMap(
                [
                    ("Authorization", _basic_header(":pw123")),
                    ("Authorization", _basic_header(":other")),
                ]
            )
        )
        self.assertTrue(is_request_authenticated(req_ok, expected))
        self.assertFalse(is_request_authenticated(req_bad, expected))
        self.assertFalse(is_request_authenticated(req_none, expected))
        self.assertFalse(is_request_authenticated(req_dup, expected))


class TestMutatingEndpointGuard(unittest.TestCase):
    def test_accepts_valid_same_origin_and_non_browser_requests(self) -> None:
        valid_cases = [
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681",
                "Sec-Fetch-Site": "same-origin",
                "X-Requested-With": "holyclauder",
            },
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681",
                "Sec-Fetch-Site": "none",
                "X-Requested-With": "holyclauder",
            },
            {
                # Non-browser API client without Origin / Sec-Fetch-Site
                "Host": "127.0.0.1:7681",
                "X-Requested-With": "holyclauder",
            },
            {
                # HTTPS behind reverse proxy with default port
                "Host": "code.example.com",
                "Origin": "https://code.example.com",
                "Sec-Fetch-Site": "same-origin",
                "X-Requested-With": "holyclauder",
            },
            {
                # Explicit default HTTPS port matches implicit Host port
                "Host": "code.example.com",
                "Origin": "https://code.example.com:443",
                "X-Requested-With": "holyclauder",
            },
            {
                # Explicit default HTTP port matches implicit Host port
                "Host": "code.example.com",
                "Origin": "http://code.example.com:80",
                "X-Requested-With": "holyclauder",
            },
            {
                # Case-insensitive hostname and header names
                "host": "localhost:7681",
                "origin": "http://LOCALHOST:7681",
                "sec-fetch-site": "Same-Origin",
                "x-requested-with": "holyclauder",
            },
            {
                # IPv6 host and origin
                "Host": "[::1]:7681",
                "Origin": "http://[::1]:7681",
                "Sec-Fetch-Site": "same-origin",
                "X-Requested-With": "holyclauder",
            },
        ]
        for headers in valid_cases:
            with self.subTest(headers=headers):
                validate_mutating_request(headers)
                validate_mutating_request(SimpleNamespace(headers=headers))

    def test_rejects_missing_or_wrong_custom_header(self) -> None:
        for headers in [
            {"Host": "127.0.0.1:7681", "Origin": "http://127.0.0.1:7681"},
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681",
                "X-Requested-With": "",
            },
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681",
                "X-Requested-With": "XMLHttpRequest",
            },
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681",
                "X-Requested-With": "HolyClauder",
            },
        ]:
            with self.subTest(headers=headers):
                with self.assertRaises(CsrfError) as ctx:
                    validate_mutating_request(headers)
                self.assertEqual(ctx.exception.status, 403)

    def test_rejects_mismatched_or_invalid_origin_vs_host(self) -> None:
        bad_cases = [
            # Different hostname
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://evil.example:7681",
                "X-Requested-With": "holyclauder",
            },
            # Different port on localhost (e.g., previewed dev server on 3000)
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:3000",
                "X-Requested-With": "holyclauder",
            },
            # localhost vs 127.0.0.1 are distinct origins
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://localhost:7681",
                "X-Requested-With": "holyclauder",
            },
            # http://host:443 does not match implicit port 80 on Host
            {
                "Host": "example.com",
                "Origin": "http://example.com:443",
                "X-Requested-With": "holyclauder",
            },
            # Opaque null origin (sandboxed iframe / file://)
            {
                "Host": "127.0.0.1:7681",
                "Origin": "null",
                "X-Requested-With": "holyclauder",
            },
            # Origin with path, query/fragment delimiter, userinfo, or non-HTTP scheme
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681/shell",
                "X-Requested-With": "holyclauder",
            },
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681?",
                "X-Requested-With": "holyclauder",
            },
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://127.0.0.1:7681#",
                "X-Requested-With": "holyclauder",
            },
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://user@127.0.0.1:7681",
                "X-Requested-With": "holyclauder",
            },
            {
                "Host": "127.0.0.1:7681",
                "Origin": "ftp://127.0.0.1:7681",
                "X-Requested-With": "holyclauder",
            },
            # Malformed IPv6 origin or host
            {
                "Host": "127.0.0.1:7681",
                "Origin": "http://[::1",
                "X-Requested-With": "holyclauder",
            },
            {
                "Host": "[::1",
                "Origin": "http://[::1]:7681",
                "X-Requested-With": "holyclauder",
            },
            # Origin present without Host header
            {
                "Origin": "http://127.0.0.1:7681",
                "X-Requested-With": "holyclauder",
            },
            # Empty Origin header
            {
                "Host": "127.0.0.1:7681",
                "Origin": "",
                "X-Requested-With": "holyclauder",
            },
        ]
        for headers in bad_cases:
            with self.subTest(headers=headers):
                with self.assertRaises(CsrfError):
                    validate_mutating_request(headers)

    def test_rejects_cross_site_and_same_site_sec_fetch_site(self) -> None:
        for site in ("cross-site", "same-site", "", "unknown"):
            with self.subTest(sec_fetch_site=site):
                with self.assertRaises(CsrfError):
                    validate_mutating_request(
                        {
                            "Host": "127.0.0.1:7681",
                            "Origin": "http://127.0.0.1:7681",
                            "Sec-Fetch-Site": site,
                            "X-Requested-With": "holyclauder",
                        }
                    )

    def test_rejects_duplicate_security_headers(self) -> None:
        dup_origin = MultiHeaderMap(
            [
                ("Host", "127.0.0.1:7681"),
                ("Origin", "http://127.0.0.1:7681"),
                ("Origin", "http://evil.example"),
                ("X-Requested-With", "holyclauder"),
            ]
        )
        with self.assertRaises(CsrfError):
            validate_mutating_request(dup_origin)

    def test_method_aware_csrf_validation(self) -> None:
        for safe in ("GET", "HEAD", "OPTIONS", "get"):
            self.assertFalse(is_mutating_method(safe))
            validate_request_csrf(safe, {})

        for mutating in ("POST", "PUT", "PATCH", "DELETE", "post"):
            self.assertTrue(is_mutating_method(mutating))
            with self.assertRaises(CsrfError):
                validate_request_csrf(mutating, {})
            validate_request_csrf(
                mutating,
                {
                    "Host": "127.0.0.1:7681",
                    "Origin": "http://127.0.0.1:7681",
                    "Sec-Fetch-Site": "same-origin",
                    "X-Requested-With": "holyclauder",
                },
            )


class TestWorkspacePathContainment(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.workspace = base / "workspace"
        self.workspace.mkdir()
        # Sibling directory sharing the same path prefix ("workspace2")
        self.sibling = base / "workspace2"
        self.sibling.mkdir()
        self.outside_file = self.sibling / "secret.txt"
        self.outside_file.write_text("top-secret", encoding="utf-8")

        self.project = self.workspace / "myapp"
        self.project.mkdir()
        self.inner_file = self.project / "index.html"
        self.inner_file.write_text("<h1>hi</h1>", encoding="utf-8")

        # Internal symlink staying inside workspace
        self.internal_link = self.workspace / "current.html"
        os.symlink(self.inner_file, self.internal_link)

        # Escaping symlinks (file, directory, dangling, relative, chained, loop)
        os.symlink(self.outside_file, self.workspace / "escape_file")
        os.symlink(self.sibling, self.workspace / "escape_dir")
        os.symlink(
            self.sibling / "does_not_exist.txt",
            self.workspace / "escape_dangling",
        )
        os.symlink(
            os.path.join("..", "workspace2", "secret.txt"),
            self.workspace / "escape_relative",
        )
        os.symlink(self.workspace / "escape_file", self.workspace / "escape_chain")
        os.symlink(self.workspace / "loop_link", self.workspace / "loop_link")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_resolves_valid_relative_and_internal_symlink_paths(self) -> None:
        canonical_ws = Path(os.path.realpath(self.workspace))

        self.assertEqual(
            resolve_workspace_path("myapp/index.html", self.workspace),
            canonical_ws / "myapp" / "index.html",
        )
        self.assertEqual(
            resolve_workspace_path("./myapp//index.html", self.workspace),
            canonical_ws / "myapp" / "index.html",
        )
        # Non-existent leaf inside workspace is allowed for creates/uploads
        self.assertEqual(
            resolve_workspace_path("myapp/new_dir/notes..md", self.workspace),
            canonical_ws / "myapp" / "new_dir" / "notes..md",
        )
        # Internal symlink canonicalizes to its target inside workspace
        self.assertEqual(
            resolve_workspace_path("current.html", self.workspace),
            canonical_ws / "myapp" / "index.html",
        )
        # Explicit allow_root permits listing workspace root itself
        self.assertEqual(
            resolve_workspace_path("", self.workspace, allow_root=True),
            canonical_ws,
        )
        self.assertEqual(
            resolve_workspace_path(".", self.workspace, allow_root=True),
            canonical_ws,
        )

    def test_rejects_root_when_allow_root_false(self) -> None:
        for root_ref in ("", ".", "./", "./."):
            with self.subTest(path=root_ref):
                with self.assertRaises(WorkspacePathError):
                    resolve_workspace_path(root_ref, self.workspace)

    def test_rejects_absolute_paths_traversal_and_nul_bytes(self) -> None:
        bad_paths = [
            "/etc/passwd",
            "/workspace/myapp/index.html",
            str(self.inner_file),
            "/",
            "..",
            "../workspace2/secret.txt",
            "myapp/../../workspace2/secret.txt",
            "myapp/../myapp/index.html",
            "myapp/file\x00.txt",
        ]
        for bad in bad_paths:
            with self.subTest(path=bad):
                with self.assertRaises(WorkspacePathError):
                    resolve_workspace_path(bad, self.workspace)

    def test_rejects_escaping_symlinks_dangling_targets_and_loops(self) -> None:
        bad_links = [
            "escape_file",
            "escape_dir",
            "escape_dir/secret.txt",
            "escape_dir/nonexistent_new_file.txt",
            "escape_dangling",
            "escape_relative",
            "escape_chain",
            "loop_link",
            "loop_link/child.txt",
        ]
        for bad in bad_links:
            with self.subTest(path=bad):
                with self.assertRaises(WorkspacePathError):
                    resolve_workspace_path(bad, self.workspace)


class TestFilenameSanitizerAndMimeInference(unittest.TestCase):
    def _assert_safe_filename(self, name: str) -> None:
        self.assertFalse(any(ch.isspace() for ch in name), f"contains space: {name!r}")
        self.assertNotIn("..", name, f"contains '..': {name!r}")
        self.assertNotIn("/", name)
        self.assertNotIn("\\", name)
        self.assertRegex(name, SHELL_SAFE_FILENAME_RE)

    def test_sanitizes_spaces_shell_metacharacters_and_paths(self) -> None:
        cases = [
            ("My Screenshot 2026-12-07 at 10.30.00.png", "My_Screenshot_2026-12-07_at_10.30.00.png"),
            ("report (final) [v2].pdf", "report_final_v2.pdf"),
            ("my-app_v2.json", "my-app_v2.json"),
            ("archive.tar.gz", "archive.tar.gz"),
            ("../../etc/passwd", "passwd"),
            (r"C:\Users\alice\My Report (1).docx", "My_Report_1.docx"),
            ("$(rm -rf).png", "rm_-rf.png"),
            ("a;b|c&d`e`$f.txt", "a_b_c_d_e_f.txt"),
            ("-rf.txt", "rf.txt"),
            ("--flag", "flag"),
            (".env", "env"),
            ("..hidden..file..txt", "hidden.file.txt"),
            ("café résumé.pdf", "cafe_resume.pdf"),
            ("photo.PNG", "photo.png"),
            ("   .png", "upload.png"),
            ("รูปภาพ.png", "upload.png"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                result = sanitize_filename(raw)
                self.assertEqual(result, expected)
                self._assert_safe_filename(result)

    def test_infers_extensions_from_common_media_and_document_mime_types(self) -> None:
        mime_cases = [
            ("image/png", ".png"),
            ("image/jpeg", ".jpg"),
            ("image/gif", ".gif"),
            ("image/webp", ".webp"),
            ("image/bmp", ".bmp"),
            ("image/tiff", ".tiff"),
            ("image/svg+xml", ".svg"),
            ("video/mp4", ".mp4"),
            ("video/quicktime", ".mov"),
            ("video/webm", ".webm"),
            ("application/pdf", ".pdf"),
            ("text/csv; charset=utf-8", ".csv"),
            ("text/plain; charset=utf-8", ".txt"),
            ("application/json; charset=utf-8", ".json"),
            (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ".docx",
            ),
            (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ".xlsx",
            ),
            (
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                ".pptx",
            ),
            ("application/zip", ".zip"),
            ("text/markdown; charset=utf-8", ".md"),
            ("IMAGE/PNG; name=clip", ".png"),
            ("application/octet-stream", ""),
            ("", ""),
            (None, ""),
        ]
        for mime, expected_ext in mime_cases:
            with self.subTest(mime=mime):
                self.assertEqual(infer_extension_from_mime(mime), expected_ext)
                unnamed = sanitize_filename(None, content_type=mime)
                self.assertEqual(unnamed, f"upload{expected_ext}")
                self._assert_safe_filename(unnamed)

                blob = sanitize_filename("blob", content_type=mime)
                self.assertEqual(blob, f"blob{expected_ext}")
                self._assert_safe_filename(blob)

    def test_preserves_existing_extension_and_enforces_max_length(self) -> None:
        self.assertEqual(
            sanitize_filename("photo.PNG", content_type="image/png"),
            "photo.png",
        )
        long_name = ("a" * 200) + ".png"
        truncated = sanitize_filename(long_name, max_length=32)
        self.assertLessEqual(len(truncated), 32)
        self.assertTrue(truncated.endswith(".png"))
        self._assert_safe_filename(truncated)

        max_ext_name = "my_file.abcdefghijklmnop"
        tight = sanitize_filename(max_ext_name, max_length=18)
        self.assertLessEqual(len(tight), 18)
        self.assertTrue(tight.endswith(".abcdefghijklmnop"))
        self._assert_safe_filename(tight)


class TestProxyRoutingPreservation(unittest.TestCase):
    def test_existing_routes_match_expected_backends(self) -> None:
        self.assertTrue(is_dashboard_path("/"))
        self.assertTrue(is_dashboard_path("/?lang=th"))
        self.assertFalse(is_dashboard_path("/shell"))
        self.assertIsNone(resolve_proxy_route("/"))
        self.assertEqual(
            resolve_proxy_route("/shell"), ("http://127.0.0.1:7682", "/shell/")
        )
        self.assertEqual(
            resolve_proxy_route("/shell/ws?arg=1"),
            ("http://127.0.0.1:7682", "/shell/ws?arg=1"),
        )
        self.assertEqual(
            resolve_proxy_route("/shell/token"),
            ("http://127.0.0.1:7682", "/shell/token"),
        )
        self.assertEqual(
            resolve_proxy_route("/claude"), ("http://127.0.0.1:7683", "/claude/")
        )
        self.assertEqual(
            resolve_proxy_route("/claude/ws"),
            ("http://127.0.0.1:7683", "/claude/ws"),
        )
        self.assertEqual(
            resolve_proxy_route("/database"),
            ("http://pgadmin:80", "/database/"),
        )
        self.assertEqual(
            resolve_proxy_route("/database/browser/"),
            ("http://pgadmin:80", "/database/browser/"),
        )
        self.assertIsNone(resolve_proxy_route("/unknown"))


if __name__ == "__main__":
    unittest.main()
