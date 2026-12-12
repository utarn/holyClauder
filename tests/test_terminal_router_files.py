"""Unit and live HTTP integration tests for /files and /api/files/*."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import io
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holyclauder_router.config import RouterConfig  # noqa: E402
from holyclauder_router.files import (  # noqa: E402
    ENV_FILE_MODE,
    MAX_TEXT_FILE_BYTES,
    MAX_ZIP_BYTES,
    ZIP_EXCLUDED_NAMES,
    FilesBinaryError,
    FilesConflictError,
    FilesError,
    FilesNotFoundError,
    FilesTooLargeError,
    add_env_to_gitignore,
    build_content_disposition_attachment,
    build_project_zip,
    build_zip_download_name,
    check_env_gitignore,
    create_directory,
    delete_entry,
    is_env_example_file,
    is_env_file,
    is_secret_env_file,
    is_secret_key_file,
    list_directory,
    read_text_file,
    rename_entry,
    should_exclude_from_zip,
    write_text_file,
)
from holyclauder_router.files_ui import (  # noqa: E402
    FILES_PAGE_MARKER,
    render_files_html,
)
from holyclauder_router.i18n import UI_STRINGS  # noqa: E402
from holyclauder_router.routing import (  # noqa: E402
    is_files_api_path,
    is_files_page_path,
    resolve_proxy_route,
)
from holyclauder_router.security import WorkspacePathError  # noqa: E402
from holyclauder_router.uploads import (  # noqa: E402
    MAX_UPLOAD_FILE_BYTES,
    MAX_UPLOAD_REQUEST_BYTES,
)

try:
    import aiohttp  # noqa: F401
    from aiohttp import ClientSession, FormData, web

    HAS_AIOHTTP = True
except ImportError:
    HAS_AIOHTTP = False


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _load_router_module(module_name: str = "terminal_router_files_test"):
    previous_pw = os.environ.get("TTYD_PASSWORD")
    os.environ["TTYD_PASSWORD"] = "files-pass"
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


def _init_git_repo(repo_dir: Path) -> None:
    proc = subprocess.run(
        ["git", "init", "-q", str(repo_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


class TestFilesRoutingAndHtml(unittest.TestCase):
    def test_routing_matches_files_page_and_api_without_proxying(self) -> None:
        self.assertTrue(is_files_page_path("/files"))
        self.assertTrue(is_files_page_path("/files/"))
        self.assertTrue(is_files_page_path("/files?path=myapp&edit=myapp/.env"))
        self.assertFalse(is_files_page_path("/files/sub"))
        self.assertFalse(is_files_page_path("/"))

        for ep in (
            "/api/files/list",
            "/api/files/list?path=app&show_hidden=1",
            "/api/files/read?path=app/.env",
            "/api/files/write",
            "/api/files/upload",
            "/api/files/mkdir",
            "/api/files/rename",
            "/api/files/delete",
            "/api/files/download?path=a.txt",
            "/api/files/zip?path=myapp&include_env=0",
            "/api/files/env-gitignore?path=app/.env",
        ):
            self.assertTrue(is_files_api_path(ep), ep)
            self.assertIsNone(resolve_proxy_route(ep), ep)

        self.assertFalse(is_files_api_path("/api/status"))
        self.assertIsNone(resolve_proxy_route("/files"))

    def test_files_html_uses_mission_control_strip_and_complete_en_th_keys(self) -> None:
        html = render_files_html()
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn(f'class="{FILES_PAGE_MARKER} hc-files-main"', html)
        self.assertIn('data-hc-active="files"', html)
        self.assertIn(
            'class="hc-mc-tab active" href="/files" data-hc-nav="files" aria-current="page"',
            html,
        )
        # Extensibility slot for Issue #46 ZIP button + unchecked Include .env toggle
        self.assertIn('data-hc-slot="files-dir-actions"', html)
        self.assertIn('id="hc-files-zip-btn"', html)
        self.assertIn('id="hc-files-zip-include-env"', html)
        self.assertIn('/api/files/zip?path=', html)
        zip_input_match = re.search(r'<input[^>]*id="hc-files-zip-include-env"[^>]*>', html)
        self.assertIsNotNone(zip_input_match)
        assert zip_input_match is not None
        self.assertNotIn("checked", zip_input_match.group(0))
        # Quick .uploads shortcut and masked .env editor controls
        self.assertIn('id="hc-files-uploads-btn"', html)
        self.assertIn('id="hc-files-hidden-toggle"', html)
        self.assertIn('id="hc-env-gitignore-banner"', html)
        self.assertIn('id="hc-env-gitignore-fix"', html)
        self.assertIn('id="hc-env-tab-masked"', html)
        self.assertIn('id="hc-env-tab-raw"', html)
        self.assertIn('id="hc-env-reveal-all"', html)
        self.assertIn('id="hc-files-modal"', html)

        keys = set(
            re.findall(
                r'data-i18n(?:-(?:title|aria-label|page-title))?="([^"]+)"', html
            )
        )
        self.assertGreater(len(keys), 25)
        self.assertEqual(set(UI_STRINGS["en"].keys()), set(UI_STRINGS["th"].keys()))
        self.assertEqual(set(UI_STRINGS["en"].keys()), set(UI_STRINGS["zh"].keys()))
        for key in keys:
            self.assertIn(key, UI_STRINGS["en"], f"Missing EN key: {key}")
            self.assertIn(key, UI_STRINGS["th"], f"Missing TH key: {key}")
            self.assertIn(key, UI_STRINGS["zh"], f"Missing ZH key: {key}")
            self.assertTrue(UI_STRINGS["en"][key].strip())
            self.assertTrue(UI_STRINGS["th"][key].strip())
            self.assertTrue(UI_STRINGS["zh"][key].strip())
        for text in UI_STRINGS["th"].values():
            self.assertNotIn("ฃ", text)
            self.assertNotIn("ฅ", text)


class TestFilesCoreOperations(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.workspace = base / "workspace"
        self.workspace.mkdir()
        self.outside = base / "outside"
        self.outside.mkdir()
        self.outside_secret = self.outside / "secret.txt"
        self.outside_secret.write_text("TOP_SECRET_OUTSIDE", encoding="utf-8")

        # Populate workspace
        (self.workspace / ".uploads").mkdir()
        (self.workspace / ".hidden_dir").mkdir()
        (self.workspace / ".hidden_file").write_text("hidden", encoding="utf-8")
        (self.workspace / ".env").write_text("ROOT_KEY=1\n", encoding="utf-8")
        (self.workspace / ".env.local").write_text("LOCAL_KEY=2\n", encoding="utf-8")
        (self.workspace / ".env.example").write_text("ROOT_KEY=\n", encoding="utf-8")
        (self.workspace / "zeta.txt").write_text("z", encoding="utf-8")
        (self.workspace / "Alpha.md").write_text("# Alpha\n", encoding="utf-8")
        (self.workspace / "beta_dir").mkdir()
        (self.workspace / "AppDir").mkdir()

        # Internal & escaping symlinks
        os.symlink(self.workspace / "Alpha.md", self.workspace / "internal_link.md")
        os.symlink(self.outside_secret, self.workspace / "escape_file")
        os.symlink(self.outside, self.workspace / "escape_dir")
        os.symlink(self.outside / "dangling.txt", self.workspace / "escape_dangling")
        os.symlink(self.workspace / "loop", self.workspace / "loop")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_env_filename_classification(self) -> None:
        for name in (".env", ".env.local", ".env.production", ".env.example"):
            self.assertTrue(is_env_file(name), name)
        for name in ("env", "my.env", ".gitignore", ""):
            self.assertFalse(is_env_file(name), name)

        for name in (".env.example", ".env.sample", ".env.template", ".env.dist", ".env.local.example"):
            self.assertTrue(is_env_example_file(name), name)
        for name in (".env", ".env.local", ".env.production", "README.example"):
            self.assertFalse(is_env_example_file(name), name)

    def test_list_directory_sorting_env_visibility_hidden_toggle_and_symlink_filtering(
        self,
    ) -> None:
        res = list_directory("", self.workspace, show_hidden=False)
        names = [e["name"] for e in res["entries"]]
        types = [e["type"] for e in res["entries"]]

        # Folders first alphabetically (AppDir, beta_dir), then files (.env*, Alpha.md, internal_link.md, zeta.txt)
        self.assertEqual(
            names,
            [
                "AppDir",
                "beta_dir",
                ".env",
                ".env.example",
                ".env.local",
                "Alpha.md",
                "internal_link.md",
                "zeta.txt",
            ],
        )
        self.assertEqual(types[:2], ["dir", "dir"])
        self.assertEqual(types[2:], ["file"] * 6)
        self.assertTrue(res["has_uploads_dir"])
        self.assertEqual(res["uploads_path"], ".uploads")
        self.assertTrue(res["has_env"])
        self.assertTrue(res["has_env_example"])
        # Hidden non-.env entries (.uploads, .hidden_dir, .hidden_file) counted but hidden
        self.assertEqual(res["hidden_count"], 3)
        # Escaping symlinks & loops MUST NEVER appear in listing
        for bad in ("escape_file", "escape_dir", "escape_dangling", "loop"):
            self.assertNotIn(bad, names)

        # Show Hidden reveals .hidden_dir, .uploads, .hidden_file, still sorted dirs-first
        shown = list_directory("", self.workspace, show_hidden=True)
        shown_names = [e["name"] for e in shown["entries"]]
        shown_dirs = [e["name"] for e in shown["entries"] if e["type"] == "dir"]
        shown_files = [e["name"] for e in shown["entries"] if e["type"] == "file"]
        self.assertEqual(shown_dirs, [".hidden_dir", ".uploads", "AppDir", "beta_dir"])
        self.assertIn(".hidden_file", shown_files)
        self.assertIn(".env", shown_files)
        for bad in ("escape_file", "escape_dir", "escape_dangling", "loop"):
            self.assertNotIn(bad, shown_names)

    def test_downloads_dir_is_hidden_by_default_but_retrievable(self) -> None:
        (self.workspace / ".downloads").mkdir()
        (self.workspace / ".downloads" / "report.pdf").write_bytes(b"%PDF-1.4")
        hidden = list_directory("", self.workspace, show_hidden=False)
        self.assertTrue(hidden["has_downloads_dir"])
        self.assertEqual(hidden["downloads_path"], ".downloads")
        self.assertNotIn(
            ".downloads", [entry["name"] for entry in hidden["entries"]]
        )
        shown = list_directory("", self.workspace, show_hidden=True)
        self.assertIn(".downloads", [entry["name"] for entry in shown["entries"]])
        inside = list_directory(".downloads", self.workspace)
        self.assertEqual(
            [entry["name"] for entry in inside["entries"]], ["report.pdf"]
        )

    def test_read_write_atomic_env_0600_and_binary_or_oversized_rejection(self) -> None:
        # Write new plain-text UTF-8 file (Thai + emoji)
        written = asyncio.run(
            write_text_file(
                "AppDir/notes.md", "สวัสดี HolyClauder\nLine 2\n", self.workspace
            )
        )
        self.assertTrue(written["created"])
        self.assertEqual(written["lines"], 2)
        self.assertEqual(written["mode"], "0644")
        self.assertEqual(list((self.workspace / "AppDir").glob(".tmp-*")), [])

        read_back = asyncio.run(read_text_file("AppDir/notes.md", self.workspace))
        self.assertEqual(read_back["content"], "สวัสดี HolyClauder\nLine 2\n")
        self.assertEqual(read_back["lines"], 2)

        # Newly created .env* files MUST get mode 0600
        for env_name in (".env", ".env.local"):
            env_rel = f"AppDir/{env_name}"
            res = asyncio.run(
                write_text_file(env_rel, "API_KEY=secret123\n", self.workspace)
            )
            self.assertTrue(res["created"])
            self.assertEqual(res["mode"], "0600")
            actual_mode = stat.S_IMODE((self.workspace / env_rel).stat().st_mode)
            self.assertEqual(actual_mode, ENV_FILE_MODE)

        # create_only=True rejects clobbering existing file
        with self.assertRaises(FilesConflictError):
            asyncio.run(
                write_text_file(
                    "AppDir/.env", "OVERWRITE=1\n", self.workspace, create_only=True
                )
            )

        # Binary file with NUL bytes rejected with FilesBinaryError (415)
        (self.workspace / "bin.dat").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00")
        with self.assertRaises(FilesBinaryError) as ctx_bin:
            asyncio.run(read_text_file("bin.dat", self.workspace))
        self.assertEqual(ctx_bin.exception.status, 415)
        self.assertEqual(ctx_bin.exception.code, "binary_file")

        # Invalid UTF-8 bytes rejected with FilesBinaryError (415)
        (self.workspace / "badutf8.txt").write_bytes(b"\xff\xfe\xfd")
        with self.assertRaises(FilesBinaryError):
            asyncio.run(read_text_file("badutf8.txt", self.workspace))

        # Oversized file (> 1 MiB) rejected on read and write with FilesTooLargeError (413)
        (self.workspace / "big.txt").write_bytes(b"a" * (MAX_TEXT_FILE_BYTES + 1))
        with self.assertRaises(FilesTooLargeError) as ctx_big:
            asyncio.run(read_text_file("big.txt", self.workspace))
        self.assertEqual(ctx_big.exception.status, 413)
        self.assertEqual(ctx_big.exception.code, "file_too_large")

        with self.assertRaises(FilesTooLargeError):
            asyncio.run(
                write_text_file(
                    "too_big_write.txt", "b" * (MAX_TEXT_FILE_BYTES + 1), self.workspace
                )
            )

        # NUL in write content rejected
        with self.assertRaises(FilesError):
            asyncio.run(write_text_file("nul.txt", "abc\x00def", self.workspace))

    def test_mkdir_rename_delete_and_root_or_symlink_safety(self) -> None:
        # mkdir
        mk = create_directory("AppDir/sub", self.workspace)
        self.assertEqual(mk["path"], "AppDir/sub")
        self.assertTrue((self.workspace / "AppDir" / "sub").is_dir())
        with self.assertRaises(FilesConflictError):
            create_directory("AppDir/sub", self.workspace)

        # rename file & directory; prevent moving folder into itself
        (self.workspace / "AppDir" / "sub" / "a.txt").write_text("hi", encoding="utf-8")
        rn = rename_entry("AppDir/sub/a.txt", "AppDir/sub/b.txt", self.workspace)
        self.assertEqual(rn["path"], "AppDir/sub/b.txt")
        self.assertTrue((self.workspace / "AppDir" / "sub" / "b.txt").exists())
        self.assertFalse((self.workspace / "AppDir" / "sub" / "a.txt").exists())

        with self.assertRaises(FilesError):
            rename_entry("AppDir", "AppDir/inside", self.workspace)

        # Deleting internal symlink removes ONLY the symlink, keeping target intact
        delete_entry("internal_link.md", self.workspace)
        self.assertFalse((self.workspace / "internal_link.md").is_symlink())
        self.assertTrue((self.workspace / "Alpha.md").exists())

        # Deleting a folder that contains an escaping symlink MUST NOT touch outside target
        trap_dir = self.workspace / "trap_dir"
        trap_dir.mkdir()
        os.symlink(self.outside_secret, trap_dir / "bad_link")
        os.symlink(self.outside, trap_dir / "bad_dir_link")
        delete_entry("trap_dir", self.workspace)
        self.assertFalse(trap_dir.exists())
        self.assertTrue(self.outside_secret.exists())
        self.assertEqual(
            self.outside_secret.read_text(encoding="utf-8"), "TOP_SECRET_OUTSIDE"
        )

        # Strictly block deleting or renaming /workspace root
        for root_ref in ("", ".", "./", "/"):
            with self.subTest(root_ref=root_ref):
                with self.assertRaises(WorkspacePathError):
                    delete_entry(root_ref, self.workspace)
                with self.assertRaises(WorkspacePathError):
                    rename_entry(root_ref, "renamed_root", self.workspace)

        # Missing entry returns 404
        with self.assertRaises(FilesNotFoundError):
            delete_entry("does_not_exist.txt", self.workspace)

    def test_containment_blocks_traversal_absolute_and_escaping_symlinks_everywhere(
        self,
    ) -> None:
        bad_paths = [
            "../outside/secret.txt",
            "AppDir/../../outside/secret.txt",
            "/etc/passwd",
            str(self.outside_secret),
            "escape_file",
            "escape_dir",
            "escape_dir/secret.txt",
            "escape_dir/new.txt",
            "escape_dangling",
            "loop",
        ]
        for bad in bad_paths:
            with self.subTest(bad=bad):
                with self.assertRaises(WorkspacePathError):
                    list_directory(bad, self.workspace)
                with self.assertRaises(WorkspacePathError):
                    asyncio.run(read_text_file(bad, self.workspace))
                with self.assertRaises(WorkspacePathError):
                    asyncio.run(write_text_file(bad, "x", self.workspace))
                with self.assertRaises(WorkspacePathError):
                    create_directory(bad, self.workspace)
                with self.assertRaises(WorkspacePathError):
                    rename_entry(bad, "AppDir/target", self.workspace)
                with self.assertRaises(WorkspacePathError):
                    rename_entry("zeta.txt", bad, self.workspace)
                with self.assertRaises(WorkspacePathError):
                    delete_entry(bad, self.workspace)
                with self.assertRaises(WorkspacePathError):
                    asyncio.run(check_env_gitignore(bad, self.workspace))
        # Outside secret remains untouched
        self.assertEqual(
            self.outside_secret.read_text(encoding="utf-8"), "TOP_SECRET_OUTSIDE"
        )

    def test_env_gitignore_check_and_fix_in_git_project_and_non_git_folder(self) -> None:
        # 1. Non-Git project folder -> in_git_repo=False, needs_gitignore=False
        plain_dir = self.workspace / "plain_project"
        plain_dir.mkdir()
        (plain_dir / ".env").write_text("KEY=val\n", encoding="utf-8")
        non_git = asyncio.run(
            check_env_gitignore("plain_project/.env", self.workspace)
        )
        self.assertFalse(non_git["in_git_repo"])
        self.assertFalse(non_git["needs_gitignore"])

        # 2. Git project with unignored .env and .env.example
        proj = self.workspace / "git_app"
        proj.mkdir()
        _init_git_repo(proj)
        (proj / ".env").write_text("OPENAI_API_KEY=sk-test\n", encoding="utf-8")
        (proj / ".env.example").write_text("OPENAI_API_KEY=\n", encoding="utf-8")

        before = asyncio.run(check_env_gitignore("git_app/.env", self.workspace))
        self.assertTrue(before["in_git_repo"])
        self.assertFalse(before["ignored"])
        self.assertTrue(before["needs_gitignore"])
        self.assertEqual(before["gitignore_path"], "git_app/.gitignore")

        # .env.example does NOT trigger needs_gitignore
        ex_status = asyncio.run(
            check_env_gitignore("git_app/.env.example", self.workspace)
        )
        self.assertTrue(ex_status["is_env_example"])
        self.assertFalse(ex_status["needs_gitignore"])

        # Fix adds .env to git_app/.gitignore cleanly
        fixed = asyncio.run(add_env_to_gitignore("git_app/.env", self.workspace))
        self.assertTrue(fixed["added"])
        self.assertTrue(fixed["ignored"])
        self.assertFalse(fixed["needs_gitignore"])
        gi_text = (proj / ".gitignore").read_text(encoding="utf-8")
        self.assertEqual(gi_text, ".env\n")

        # Calling fix again is idempotent (no duplicate lines)
        fixed_again = asyncio.run(add_env_to_gitignore("git_app/.env", self.workspace))
        self.assertFalse(fixed_again["added"])
        self.assertTrue(fixed_again["ignored"])
        self.assertEqual((proj / ".gitignore").read_text(encoding="utf-8"), ".env\n")

        # Subdirectory .env.local in same repo
        sub = proj / "backend"
        sub.mkdir()
        (sub / ".env.local").write_text("DB_PASS=123\n", encoding="utf-8")
        sub_before = asyncio.run(
            check_env_gitignore("git_app/backend/.env.local", self.workspace)
        )
        self.assertTrue(sub_before["needs_gitignore"])
        sub_fixed = asyncio.run(
            add_env_to_gitignore("git_app/backend/.env.local", self.workspace)
        )
        self.assertTrue(sub_fixed["added"])
        self.assertTrue(sub_fixed["ignored"])
        self.assertEqual(
            (proj / ".gitignore").read_text(encoding="utf-8"), ".env\n.env.local\n"
        )

        # Escaping .gitignore symlink MUST be rejected
        bad_proj = self.workspace / "bad_git_app"
        bad_proj.mkdir()
        _init_git_repo(bad_proj)
        (bad_proj / ".env").write_text("SECRET=1\n", encoding="utf-8")
        os.symlink(self.outside / "evil_gitignore", bad_proj / ".gitignore")
        with self.assertRaises(WorkspacePathError):
            asyncio.run(add_env_to_gitignore("bad_git_app/.env", self.workspace))
        self.assertFalse((self.outside / "evil_gitignore").exists())

    def test_content_disposition_attachment_header_formatting(self) -> None:
        h1 = build_content_disposition_attachment("report.pdf")
        self.assertTrue(h1.startswith("attachment;"))
        self.assertIn('filename="report.pdf"', h1)
        self.assertIn("filename*=UTF-8''report.pdf", h1)

        h2 = build_content_disposition_attachment('ไฟล์ "test"\r\n.txt')
        self.assertTrue(h2.startswith("attachment;"))
        self.assertNotIn("\r", h2)
        self.assertNotIn("\n", h2)
        self.assertIn("filename*=UTF-8''", h2)

        h3 = build_content_disposition_attachment("โปรเจกต์.zip")
        self.assertIn('filename="download.zip"', h3)
        self.assertIn("filename*=UTF-8''", h3)
        self.assertEqual(build_zip_download_name("myapp"), "myapp.zip")
        self.assertEqual(build_zip_download_name("myapp/sub"), "sub.zip")
        self.assertEqual(build_zip_download_name(""), "workspace.zip")

    def test_smart_zip_exclusions_include_env_symlink_safety_fifo_and_size_cap(
        self,
    ) -> None:
        self.assertEqual(MAX_ZIP_BYTES, 250 * 1024 * 1024)
        self.assertTrue(is_secret_env_file(".env"))
        self.assertTrue(is_secret_env_file(".env.local"))
        self.assertTrue(is_secret_env_file(".env.production.local"))
        self.assertFalse(is_secret_env_file(".env.example"))
        self.assertFalse(is_secret_env_file(".env.sample"))
        self.assertTrue(is_secret_key_file("server.pem"))
        self.assertTrue(is_secret_key_file("signing.KEY"))
        self.assertFalse(is_secret_key_file("keygen.txt"))
        self.assertTrue(should_exclude_from_zip("foo.pyc", is_dir=False))
        self.assertTrue(should_exclude_from_zip("node_modules", is_dir=True))
        self.assertTrue(should_exclude_from_zip(".env", is_dir=False, include_env=False))
        self.assertFalse(should_exclude_from_zip(".env", is_dir=False, include_env=True))
        self.assertFalse(should_exclude_from_zip(".env.example", is_dir=False, include_env=False))
        self.assertTrue(
            should_exclude_from_zip("server.pem", is_dir=False, include_env=False)
        )
        self.assertTrue(
            should_exclude_from_zip("signing.key", is_dir=False, include_env=False)
        )
        self.assertFalse(
            should_exclude_from_zip("server.pem", is_dir=False, include_env=True)
        )
        self.assertFalse(
            should_exclude_from_zip("signing.key", is_dir=False, include_env=True)
        )

        proj = self.workspace / "smart_app"
        proj.mkdir()
        (proj / "src").mkdir()
        (proj / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
        os.utime(proj / "src" / "main.py", (0, 0))  # Epoch-0 mtime must clamp cleanly
        (proj / "README.md").write_text("# Smart App\n", encoding="utf-8")
        (proj / "คู่มือ.txt").write_text("สวัสดี\n", encoding="utf-8")
        (proj / ".env").write_text("SECRET_KEY=top-secret\n", encoding="utf-8")
        (proj / ".env.local").write_text("LOCAL_SECRET=1\n", encoding="utf-8")
        (proj / ".env.production.local").write_text("PROD_SECRET=2\n", encoding="utf-8")
        (proj / ".env.example").write_text("SECRET_KEY=\n", encoding="utf-8")
        (proj / ".env.sample").write_text("LOCAL_SECRET=\n", encoding="utf-8")
        (proj / "server.pem").write_text("PRIVATE KEY pem\n", encoding="utf-8")
        (proj / "certs").mkdir()
        (proj / "certs" / "signing.key").write_text(
            "PRIVATE KEY signing\n", encoding="utf-8"
        )

        # Create every required excluded directory/file
        for excl in ZIP_EXCLUDED_NAMES:
            p = proj / excl
            if excl == ".DS_Store":
                p.write_bytes(b"mac-finder")
            else:
                p.mkdir(exist_ok=True)
                (p / "junk.txt").write_text("bloat", encoding="utf-8")
        (proj / "top.pyc").write_bytes(b"\x00pyc")
        (proj / "src" / "nested.pyc").write_bytes(b"\x00pyc")

        # Symlinks: escaping file, escaping dir, dangling, loop, internal cycle, internal valid, sneaky .env link
        os.symlink(self.outside_secret, proj / "escape_file.txt")
        os.symlink(self.outside, proj / "escape_dir")
        os.symlink(self.outside / "missing.txt", proj / "dangling_out")
        os.symlink(proj / "self_loop", proj / "self_loop")
        os.symlink(proj, proj / "src" / "cycle_back")
        os.symlink(self.workspace / "Alpha.md", proj / "internal_alpha.md")
        os.symlink(proj / ".env", proj / "sneaky_env_alias.txt")

        # FIFO special file must be skipped without blocking
        if hasattr(os, "mkfifo"):
            os.mkfifo(proj / "named_pipe")

        with tempfile.TemporaryDirectory() as zip_tmp:
            # 1. Default export (include_env=False)
            tmp_path, size, fname = build_project_zip(
                "smart_app",
                self.workspace,
                include_env=False,
                temp_dir=zip_tmp,
            )
            try:
                self.assertEqual(fname, "smart_app.zip")
                self.assertEqual(size, tmp_path.stat().st_size)
                with zipfile.ZipFile(tmp_path, "r") as zf:
                    names = set(zf.namelist())
                    self.assertIn("smart_app/README.md", names)
                    self.assertIn("smart_app/src/main.py", names)
                    self.assertIn("smart_app/คู่มือ.txt", names)
                    self.assertIn("smart_app/.env.example", names)
                    self.assertIn("smart_app/.env.sample", names)
                    self.assertIn("smart_app/internal_alpha.md", names)
                    # Secret .env files and sneaky alias excluded
                    for secret in (
                        "smart_app/.env",
                        "smart_app/.env.local",
                        "smart_app/.env.production.local",
                        "smart_app/sneaky_env_alias.txt",
                        "smart_app/server.pem",
                        "smart_app/certs/signing.key",
                    ):
                        self.assertNotIn(secret, names, secret)
                    # Every default exclusion omitted
                    for excl in ZIP_EXCLUDED_NAMES:
                        for n in names:
                            self.assertNotIn(f"/{excl}/", f"/{n}/", f"{excl} leaked in {n}")
                            self.assertFalse(n.endswith(f"/{excl}"), f"{excl} leaked in {n}")
                    self.assertNotIn("smart_app/top.pyc", names)
                    self.assertNotIn("smart_app/src/nested.pyc", names)
                    # Escaping symlinks & FIFO never included
                    for bad in (
                        "smart_app/escape_file.txt",
                        "smart_app/escape_dir/secret.txt",
                        "smart_app/dangling_out",
                        "smart_app/self_loop",
                        "smart_app/named_pipe",
                    ):
                        self.assertNotIn(bad, names, bad)
            finally:
                if tmp_path.exists():
                    tmp_path.unlink()
            self.assertEqual(list(Path(zip_tmp).iterdir()), [])

            # 2. Opt-in export (include_env=True)
            tmp_env, _, _ = build_project_zip(
                "smart_app",
                self.workspace,
                include_env=True,
                temp_dir=zip_tmp,
            )
            try:
                with zipfile.ZipFile(tmp_env, "r") as zf:
                    names = set(zf.namelist())
                    self.assertIn("smart_app/.env", names)
                    self.assertIn("smart_app/.env.local", names)
                    self.assertIn("smart_app/.env.production.local", names)
                    self.assertIn("smart_app/.env.example", names)
                    self.assertIn("smart_app/server.pem", names)
                    self.assertIn("smart_app/certs/signing.key", names)
                    self.assertEqual(
                        zf.read("smart_app/.env").decode("utf-8"),
                        "SECRET_KEY=top-secret\n",
                    )
                    # Build artifacts, .git, .uploads, *.pyc, and escaping symlinks STILL excluded
                    self.assertNotIn("smart_app/node_modules/junk.txt", names)
                    self.assertNotIn("smart_app/.git/junk.txt", names)
                    self.assertNotIn("smart_app/.uploads/junk.txt", names)
                    self.assertNotIn("smart_app/top.pyc", names)
                    self.assertNotIn("smart_app/escape_file.txt", names)
            finally:
                if tmp_env.exists():
                    tmp_env.unlink()
            self.assertEqual(list(Path(zip_tmp).iterdir()), [])

            # 3. Empty directory yields valid ZIP with root folder entry
            empty_proj = self.workspace / "empty_proj"
            empty_proj.mkdir()
            tmp_empty, _, fname_empty = build_project_zip(
                "empty_proj", self.workspace, temp_dir=zip_tmp
            )
            try:
                self.assertEqual(fname_empty, "empty_proj.zip")
                with zipfile.ZipFile(tmp_empty, "r") as zf:
                    self.assertEqual(zf.namelist(), ["empty_proj/"])
            finally:
                if tmp_empty.exists():
                    tmp_empty.unlink()

            # 4. Size cap enforced deterministically (both compressible and incompressible) with zero temp leftovers
            capped_proj = self.workspace / "capped_proj"
            capped_proj.mkdir()
            (capped_proj / "zeros.txt").write_bytes(b"A" * 16384)
            with self.assertRaises(FilesTooLargeError) as ctx_cap:
                build_project_zip(
                    "capped_proj",
                    self.workspace,
                    max_bytes=4096,
                    temp_dir=zip_tmp,
                )
            self.assertEqual(ctx_cap.exception.status, 413)
            self.assertEqual(ctx_cap.exception.code, "zip_too_large")
            self.assertEqual(list(Path(zip_tmp).iterdir()), [])

            (capped_proj / "zeros.txt").unlink()
            (capped_proj / "rand.bin").write_bytes(os.urandom(16384))
            with self.assertRaises(FilesTooLargeError) as ctx_rand:
                build_project_zip(
                    "capped_proj",
                    self.workspace,
                    max_bytes=4096,
                    temp_dir=zip_tmp,
                )
            self.assertEqual(ctx_rand.exception.status, 413)
            self.assertEqual(list(Path(zip_tmp).iterdir()), [])

            # 5. Containment & non-directory rejections leave zero temp files
            for bad in ("../outside", "/etc", "escape_dir", "escape_file", "loop"):
                with self.assertRaises(WorkspacePathError):
                    build_project_zip(bad, self.workspace, temp_dir=zip_tmp)
            with self.assertRaises(FilesError):
                build_project_zip("Alpha.md", self.workspace, temp_dir=zip_tmp)
            with self.assertRaises(FilesNotFoundError):
                build_project_zip("does_not_exist", self.workspace, temp_dir=zip_tmp)
            self.assertEqual(list(Path(zip_tmp).iterdir()), [])


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed in this Python interpreter")
class TestFilesHttpIntegration(unittest.TestCase):
    def test_end_to_end_auth_csrf_crud_env_download_and_streaming_upload(self) -> None:
        async def scenario() -> None:
            router_mod = _load_router_module()
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                workspace = base / "workspace"
                workspace.mkdir()
                outside = base / "outside"
                outside.mkdir()
                (outside / "host_secret.txt").write_text("HOST_ONLY", encoding="utf-8")
                os.symlink(outside / "host_secret.txt", workspace / "escape.txt")
                os.symlink(outside, workspace / "escape_dir")

                proj = workspace / "demo"
                proj.mkdir()
                _init_git_repo(proj)
                (proj / ".env.example").write_text(
                    "# Example config\nAPI_KEY=replace-me\n", encoding="utf-8"
                )
                (workspace / ".uploads").mkdir()
                (workspace / ".uploads" / "clip.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00data")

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
                        password=b"files-pass",
                        shell_backend=backend_url,
                        claude_backend=backend_url,
                        pgadmin_backend=backend_url,
                        workspace_root=str(workspace),
                    )
                    router_app = router_mod.create_app(cfg)
                    zip_tmp_dir = base / "zip_tmp"
                    zip_tmp_dir.mkdir()
                    router_app["zip_temp_dir"] = str(zip_tmp_dir)
                    router_url = await start_server(router_app)

                    auth = {"Authorization": _basic_header("files-pass")}
                    csrf = {
                        **auth,
                        "X-Requested-With": "holyclauder",
                        "Origin": router_url,
                        "Sec-Fetch-Site": "same-origin",
                    }

                    async with ClientSession() as client:
                        # 1. Auth (401) enforced on /files and every /api/files/* endpoint
                        for method, ep in (
                            ("GET", "/files"),
                            ("GET", "/api/files/list"),
                            ("GET", "/api/files/read?path=demo/.env.example"),
                            ("POST", "/api/files/write"),
                            ("POST", "/api/files/upload"),
                            ("POST", "/api/files/mkdir"),
                            ("POST", "/api/files/rename"),
                            ("POST", "/api/files/delete"),
                            ("GET", "/api/files/download?path=demo/.env.example"),
                            ("GET", "/api/files/zip?path=demo"),
                            ("GET", "/api/files/env-gitignore?path=demo/.env"),
                            ("POST", "/api/files/env-gitignore"),
                        ):
                            async with client.request(method, router_url + ep) as resp:
                                self.assertEqual(resp.status, 401, f"{method} {ep}")
                                self.assertEqual(
                                    resp.headers.get("WWW-Authenticate"),
                                    'Basic realm="holyclauder"',
                                )

                        # 2. Authenticated GET/HEAD/POST /files
                        async with client.get(router_url + "/files", headers=auth) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                            body = await resp.text()
                            self.assertIn(FILES_PAGE_MARKER, body)
                            self.assertIn('data-hc-active="files"', body)
                        async with client.head(router_url + "/files", headers=auth) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(await resp.read(), b"")
                        async with client.post(router_url + "/files", headers=csrf) as resp:
                            self.assertEqual(resp.status, 405)
                            self.assertEqual(resp.headers.get("Allow"), "GET, HEAD")

                        # 3. CSRF (403) enforced on every mutating /api/files/* endpoint
                        for ep in (
                            "/api/files/write",
                            "/api/files/upload",
                            "/api/files/mkdir",
                            "/api/files/rename",
                            "/api/files/delete",
                            "/api/files/env-gitignore",
                        ):
                            for bad_h in (
                                auth,
                                {**auth, "X-Requested-With": "wrong"},
                                {**csrf, "Sec-Fetch-Site": "cross-site"},
                                {**csrf, "Origin": "http://evil.example:7681"},
                            ):
                                async with client.post(
                                    router_url + ep, headers=bad_h
                                ) as resp:
                                    self.assertEqual(resp.status, 403, f"{ep} {bad_h}")

                        # 4. List directory + Show Hidden + .env* always visible
                        async with client.get(
                            router_url + "/api/files/list?path=demo", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            data = await resp.json()
                            self.assertTrue(data["ok"])
                            self.assertTrue(data["has_env_example"])
                            self.assertFalse(data["has_env"])
                            self.assertEqual(
                                [e["name"] for e in data["entries"]], [".env.example"]
                            )
                            self.assertEqual(data["hidden_count"], 1)  # .git

                        # 5. Create .env from .env.example via write -> 0600 + gitignore warning
                        async with client.post(
                            router_url + "/api/files/write",
                            headers=csrf,
                            json={
                                "path": "demo/.env",
                                "content": "API_KEY=sk-live-secret\n",
                                "create_only": True,
                            },
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            wdata = await resp.json()
                            self.assertTrue(wdata["created"])
                            self.assertEqual(wdata["mode"], "0600")
                            self.assertTrue(wdata["gitignore"]["in_git_repo"])
                            self.assertFalse(wdata["gitignore"]["ignored"])
                            self.assertTrue(wdata["gitignore"]["needs_gitignore"])

                        # Fix .gitignore via POST /api/files/env-gitignore
                        async with client.post(
                            router_url + "/api/files/env-gitignore",
                            headers=csrf,
                            json={"path": "demo/.env"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            gdata = await resp.json()
                            self.assertTrue(gdata["added"])
                            self.assertTrue(gdata["ignored"])
                            self.assertFalse(gdata["needs_gitignore"])

                        # Reading demo/.env now reports ignored=True
                        async with client.get(
                            router_url + "/api/files/read?path=demo/.env", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            rdata = await resp.json()
                            self.assertEqual(rdata["content"], "API_KEY=sk-live-secret\n")
                            self.assertTrue(rdata["gitignore"]["ignored"])
                            self.assertFalse(rdata["gitignore"]["needs_gitignore"])

                        # 6. Binary file read rejected (415) -> Download fallback works with safe headers
                        async with client.get(
                            router_url + "/api/files/read?path=.uploads/clip.png",
                            headers=auth,
                        ) as resp:
                            self.assertEqual(resp.status, 415)
                            err = await resp.json()
                            self.assertEqual(err["code"], "binary_file")

                        async with client.get(
                            router_url + "/api/files/download?path=.uploads/clip.png",
                            headers=auth,
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertTrue(
                                resp.headers.get("Content-Disposition", "").startswith(
                                    "attachment;"
                                )
                            )
                            self.assertIn(
                                'filename="clip.png"',
                                resp.headers.get("Content-Disposition", ""),
                            )
                            self.assertEqual(
                                resp.headers.get("X-Content-Type-Options"), "nosniff"
                            )
                            self.assertEqual(
                                resp.headers.get("Cache-Control"), "no-store"
                            )
                            self.assertEqual(
                                await resp.read(), b"\x89PNG\r\n\x1a\n\x00data"
                            )

                        # 7. mkdir, rename, delete, and blocking root & escaping symlinks
                        async with client.post(
                            router_url + "/api/files/mkdir",
                            headers=csrf,
                            json={"dir": "demo", "name": "assets"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual((await resp.json())["path"], "demo/assets")

                        # Absolute dir in mkdir must be rejected (400)
                        async with client.post(
                            router_url + "/api/files/mkdir",
                            headers=csrf,
                            json={"dir": "/etc", "name": "nope"},
                        ) as resp:
                            self.assertEqual(resp.status, 400)

                        async with client.post(
                            router_url + "/api/files/rename",
                            headers=csrf,
                            json={"path": "demo/assets", "new_name": "public"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual((await resp.json())["path"], "demo/public")

                        # Deleting /workspace root is blocked (400)
                        async with client.post(
                            router_url + "/api/files/delete",
                            headers=csrf,
                            json={"path": ""},
                        ) as resp:
                            self.assertEqual(resp.status, 400)

                        # Escaping symlinks blocked on read, download, upload, delete
                        async with client.get(
                            router_url + "/api/files/download?path=escape.txt",
                            headers=auth,
                        ) as resp:
                            self.assertEqual(resp.status, 400)
                        async with client.post(
                            router_url + "/api/files/delete",
                            headers=csrf,
                            json={"path": "escape.txt"},
                        ) as resp:
                            self.assertEqual(resp.status, 400)
                        async with client.post(
                            router_url + "/api/files/upload?path=escape_dir",
                            headers=csrf,
                            data=FormData(),
                        ) as resp:
                            self.assertEqual(resp.status, 400)

                        # Delete real folder works
                        async with client.post(
                            router_url + "/api/files/delete",
                            headers=csrf,
                            json={"path": "demo/public"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertFalse((proj / "public").exists())

                        # 8. Streaming upload: normal file + >16 MiB + >25 MiB 413 + 50 MiB fast-reject
                        form = FormData()
                        form.add_field(
                            "file",
                            b"hello from files upload\n",
                            filename="readme.txt",
                            content_type="text/plain",
                        )
                        form.add_field(
                            "file",
                            b"SECRET=uploaded\n",
                            filename=".env.staging",
                            content_type="text/plain",
                        )
                        async with client.post(
                            router_url + "/api/files/upload?path=demo",
                            headers=csrf,
                            data=form,
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            udata = await resp.json()
                            self.assertEqual(len(udata["files"]), 2)
                        self.assertEqual(
                            (proj / "readme.txt").read_bytes(),
                            b"hello from files upload\n",
                        )
                        self.assertEqual(
                            stat.S_IMODE((proj / ".env.staging").stat().st_mode),
                            ENV_FILE_MODE,
                        )

                        # >25 MiB single file rejected with 413 and zero temp leftovers
                        before_demo = set(proj.iterdir())
                        big_form = FormData()
                        big_form.add_field(
                            "file",
                            b"z" * (MAX_UPLOAD_FILE_BYTES + 1),
                            filename="huge.bin",
                            content_type="application/octet-stream",
                        )
                        async with client.post(
                            router_url + "/api/files/upload?path=demo",
                            headers=csrf,
                            data=big_form,
                        ) as resp:
                            self.assertEqual(resp.status, 413)
                            err = await resp.json()
                            self.assertEqual(err["scope"], "file")
                        self.assertEqual(set(proj.iterdir()), before_demo)

                        # >50 MiB total Content-Length rejected with 413
                        async with client.post(
                            router_url + "/api/files/upload?path=demo",
                            headers={
                                **csrf,
                                "Content-Type": "multipart/form-data; boundary=----hg",
                                "Content-Length": str(MAX_UPLOAD_REQUEST_BYTES + 1024),
                            },
                            data=b"",
                        ) as resp:
                            self.assertEqual(resp.status, 413)
                            self.assertEqual((await resp.json())["scope"], "request")

                        # 9. Smart Project ZIP export: streaming, exclusions, include_env=0|1, 413 cap, and temp cleanup
                        (proj / "src").mkdir(exist_ok=True)
                        (proj / "src" / "app.js").write_text("console.log('ok');\n", encoding="utf-8")
                        (proj / ".env.local").write_text("LOCAL_TOKEN=abc\n", encoding="utf-8")
                        (proj / ".env.production.local").write_text("PROD_TOKEN=xyz\n", encoding="utf-8")
                        (proj / ".env.sample").write_text("LOCAL_TOKEN=\n", encoding="utf-8")
                        (proj / "server.pem").write_text("PRIVATE KEY pem\n", encoding="utf-8")
                        (proj / "tls.key").write_text("PRIVATE KEY tls\n", encoding="utf-8")
                        (proj / "node_modules").mkdir()
                        (proj / "node_modules" / "pkg.js").write_text("bloat", encoding="utf-8")
                        (proj / "dist").mkdir()
                        (proj / "dist" / "bundle.js").write_text("bloat", encoding="utf-8")
                        (proj / ".uploads").mkdir()
                        (proj / ".uploads" / "img.png").write_bytes(b"img")
                        (proj / ".DS_Store").write_bytes(b"ds")
                        (proj / "cache.pyc").write_bytes(b"pyc")
                        os.symlink(outside / "host_secret.txt", proj / "host_escape.txt")

                        # POST /api/files/zip -> 405 Method Not Allowed
                        async with client.post(
                            router_url + "/api/files/zip?path=demo", headers=csrf
                        ) as resp:
                            self.assertEqual(resp.status, 405)
                            self.assertEqual(resp.headers.get("Allow"), "GET, HEAD")

                        # HEAD /api/files/zip -> 200 with ZIP headers & empty body
                        async with client.head(
                            router_url + "/api/files/zip?path=demo", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(
                                resp.headers.get("Content-Type"), "application/zip"
                            )
                            self.assertIn(
                                'filename="demo.zip"',
                                resp.headers.get("Content-Disposition", ""),
                            )
                            self.assertEqual(
                                resp.headers.get("X-Content-Type-Options"), "nosniff"
                            )
                            self.assertEqual(
                                resp.headers.get("Cache-Control"), "no-store"
                            )
                            self.assertEqual(await resp.read(), b"")

                        # GET /api/files/zip?path=demo (default include_env=0)
                        async with client.get(
                            router_url + "/api/files/zip?path=demo", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(
                                resp.headers.get("Content-Type"), "application/zip"
                            )
                            self.assertIn(
                                'filename="demo.zip"',
                                resp.headers.get("Content-Disposition", ""),
                            )
                            self.assertEqual(
                                resp.headers.get("X-Content-Type-Options"), "nosniff"
                            )
                            self.assertEqual(
                                resp.headers.get("Cache-Control"), "no-store"
                            )
                            zip_bytes = await resp.read()
                        self.assertEqual(list(zip_tmp_dir.iterdir()), [])
                        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                            names = set(zf.namelist())
                            self.assertIn("demo/src/app.js", names)
                            self.assertIn("demo/.env.example", names)
                            self.assertIn("demo/.env.sample", names)
                            self.assertIn("demo/readme.txt", names)
                            # Secret .env files excluded by default
                            self.assertNotIn("demo/.env", names)
                            self.assertNotIn("demo/.env.local", names)
                            self.assertNotIn("demo/.env.production.local", names)
                            self.assertNotIn("demo/.env.staging", names)
                            # Private keys excluded by default too
                            self.assertNotIn("demo/server.pem", names)
                            self.assertNotIn("demo/tls.key", names)
                            # Bloated/excluded entries and escaping symlinks omitted
                            self.assertNotIn("demo/node_modules/pkg.js", names)
                            self.assertNotIn("demo/dist/bundle.js", names)
                            self.assertNotIn("demo/.uploads/img.png", names)
                            self.assertNotIn("demo/.DS_Store", names)
                            self.assertNotIn("demo/cache.pyc", names)
                            self.assertNotIn("demo/host_escape.txt", names)
                            self.assertFalse(
                                any(n.startswith("demo/.git/") for n in names)
                            )

                        # GET /api/files/zip?path=demo&include_env=1 includes .env files
                        async with client.get(
                            router_url + "/api/files/zip?path=demo&include_env=1",
                            headers=auth,
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            zip_env_bytes = await resp.read()
                        self.assertEqual(list(zip_tmp_dir.iterdir()), [])
                        with zipfile.ZipFile(io.BytesIO(zip_env_bytes), "r") as zf:
                            names = set(zf.namelist())
                            self.assertIn("demo/.env", names)
                            self.assertIn("demo/.env.local", names)
                            self.assertIn("demo/.env.production.local", names)
                            self.assertIn("demo/.env.staging", names)
                            self.assertIn("demo/server.pem", names)
                            self.assertIn("demo/tls.key", names)
                            self.assertEqual(
                                zf.read("demo/.env").decode("utf-8"),
                                "API_KEY=sk-live-secret\n",
                            )
                            # Build artifacts & escaping symlinks STILL excluded
                            self.assertNotIn("demo/node_modules/pkg.js", names)
                            self.assertNotIn("demo/host_escape.txt", names)
                            self.assertFalse(
                                any(n.startswith("demo/.git/") for n in names)
                            )

                        # Subfolder ZIP export works cleanly
                        async with client.get(
                            router_url + "/api/files/zip?path=demo/src", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertIn(
                                'filename="src.zip"',
                                resp.headers.get("Content-Disposition", ""),
                            )
                            sub_bytes = await resp.read()
                        with zipfile.ZipFile(io.BytesIO(sub_bytes), "r") as zf:
                            self.assertEqual(zf.namelist(), ["src/app.js"])

                        # Containment & validation errors on /api/files/zip
                        for bad_q, expected_status in (
                            ("../outside", 400),
                            ("escape_dir", 400),
                            ("demo/readme.txt", 400),
                            ("no_such_project", 404),
                        ):
                            async with client.get(
                                f"{router_url}/api/files/zip?path={bad_q}",
                                headers=auth,
                            ) as resp:
                                self.assertEqual(resp.status, expected_status, bad_q)
                        self.assertEqual(list(zip_tmp_dir.iterdir()), [])

                        # Dashboard GET / and Files GET /files expose bilingual ZIP actions
                        async with client.get(router_url + "/", headers=auth) as resp:
                            self.assertEqual(resp.status, 200)
                            dash_html = await resp.text()
                            self.assertIn('id="hc-projects-slot"', dash_html)
                            self.assertIn("/api/files/zip?path=", dash_html)
                            self.assertIn("projects.downloadZip", dash_html)
                            self.assertIn("projects.includeEnv", dash_html)
                            self.assertIn("ดาวน์โหลด ZIP", dash_html)
                            self.assertIn("รวม .env และคีย์", dash_html)
                        async with client.get(
                            router_url + "/files", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            files_html = await resp.text()
                            self.assertIn('id="hc-files-zip-btn"', files_html)
                            self.assertIn('id="hc-files-zip-include-env"', files_html)
                            self.assertIn("Download ZIP", files_html)
                            self.assertIn("ดาวน์โหลด ZIP", files_html)
                            self.assertIn("Include .env & keys", files_html)
                            self.assertIn("รวม .env และคีย์", files_html)

                        # Unknown /api/files/unknown returns 404 JSON
                        async with client.get(
                            router_url + "/api/files/unknown", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 404)
                            self.assertFalse((await resp.json())["ok"])

                        # Must never hit proxied backends
                        self.assertEqual(backend_hits, [])
                finally:
                    for runner in reversed(runners):
                        await runner.cleanup()

        asyncio.run(scenario())

    def test_zip_size_cap_413_and_midstream_disconnect_cleanup(self) -> None:
        async def scenario() -> None:
            router_mod = _load_router_module("terminal_router_zip_cap_test")
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                workspace = base / "workspace"
                workspace.mkdir()
                zip_tmp_dir = base / "zip_tmp"
                zip_tmp_dir.mkdir()

                small_proj = workspace / "stream_proj"
                small_proj.mkdir()
                # Multi-chunk incompressible payload (~256 KiB) to test mid-stream abort
                (small_proj / "payload.bin").write_bytes(os.urandom(256 * 1024))

                big_proj = workspace / "huge_proj"
                big_proj.mkdir()
                (big_proj / "too_big.bin").write_bytes(b"Z" * (600 * 1024))

                cfg = RouterConfig(
                    password=b"files-pass",
                    workspace_root=str(workspace),
                )
                router_app = router_mod.create_app(cfg)
                router_app["max_zip_bytes"] = 512 * 1024
                router_app["zip_temp_dir"] = str(zip_tmp_dir)

                runner = web.AppRunner(router_app)
                await runner.setup()
                try:
                    site = web.TCPSite(runner, "127.0.0.1", 0)
                    await site.start()
                    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
                    router_url = f"http://127.0.0.1:{port}"
                    auth = {"Authorization": _basic_header("files-pass")}

                    async with ClientSession() as client:
                        # 1. Archive exceeding cap returns 413 JSON and cleans up temp file
                        async with client.get(
                            router_url + "/api/files/zip?path=huge_proj", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 413)
                            err = await resp.json()
                            self.assertEqual(err["code"], "zip_too_large")
                            self.assertEqual(err["limit_bytes"], 512 * 1024)
                        self.assertEqual(list(zip_tmp_dir.iterdir()), [])

                        # 2. Aborting mid-stream still cleans up temp file on server
                        async with client.get(
                            router_url + "/api/files/zip?path=stream_proj", headers=auth
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            first_chunk = await resp.content.read(16)
                            self.assertTrue(first_chunk.startswith(b"PK"))
                            resp.close()

                        # Wait briefly for server handler finally block to unlink temp file
                        for _ in range(30):
                            if not list(zip_tmp_dir.iterdir()):
                                break
                            await asyncio.sleep(0.02)
                        self.assertEqual(list(zip_tmp_dir.iterdir()), [])
                finally:
                    await runner.cleanup()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
