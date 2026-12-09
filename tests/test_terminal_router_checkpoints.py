"""HTTP seam and containment tests for ``/api/projects`` and ``/api/checkpoints/*``."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import holygravity_router  # noqa: E402
from holygravity_router.checkpoints import UNDO_BACKUP_REF_PREFIX  # noqa: E402
from holygravity_router.config import RouterConfig  # noqa: E402
from holygravity_router.projects import (  # noqa: E402
    list_projects,
    resolve_project_dir,
)
from holygravity_router.routing import (  # noqa: E402
    is_checkpoints_api_path,
    is_projects_api_path,
)
from holygravity_router.security import WorkspacePathError  # noqa: E402

try:
    import aiohttp  # noqa: F401
    from aiohttp import ClientSession, web

    HAS_AIOHTTP = True
except ImportError:
    HAS_AIOHTTP = False


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _isolated_env(home_dir: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home_dir),
        "XDG_CONFIG_HOME": str(home_dir / ".config"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
    }


def _run_git(repo_dir: Path, args: list[str], *, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _load_router_module():
    previous_pw = os.environ.get("TTYD_PASSWORD")
    os.environ["TTYD_PASSWORD"] = "test-pass"
    try:
        spec = importlib.util.spec_from_file_location(
            "terminal_router_checkpoints_test", SCRIPTS_DIR / "terminal-router.py"
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if previous_pw is None:
            os.environ.pop("TTYD_PASSWORD", None)
        else:
            os.environ["TTYD_PASSWORD"] = previous_pw


class TestProjectsUnitHelpers(unittest.TestCase):
    def test_package_exports_and_routing_predicates(self) -> None:
        for symbol in (
            "is_projects_api_path",
            "is_checkpoints_api_path",
            "list_projects",
            "resolve_project_dir",
            "get_project_checkpoints",
            "handle_projects_api_request",
            "handle_checkpoints_api_request",
        ):
            self.assertTrue(
                hasattr(holygravity_router, symbol),
                f"holygravity_router missing export {symbol}",
            )

        self.assertTrue(is_projects_api_path("/api/projects"))
        self.assertTrue(is_projects_api_path("/api/projects?foo=1"))
        self.assertFalse(is_projects_api_path("/api/projects/extra"))

        self.assertTrue(is_checkpoints_api_path("/api/checkpoints"))
        self.assertTrue(is_checkpoints_api_path("/api/checkpoints?project=demo"))
        self.assertTrue(is_checkpoints_api_path("/api/checkpoints/save"))
        self.assertTrue(is_checkpoints_api_path("/api/checkpoints/undo"))
        self.assertTrue(is_checkpoints_api_path("/api/checkpoints/redo"))
        self.assertFalse(is_checkpoints_api_path("/api/checkpoint"))

    def test_project_containment_and_git_ceiling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "workspace"
            ws.mkdir()
            outside = root / "outside"
            outside.mkdir()
            home = root / "home"
            home.mkdir()
            env = _isolated_env(home)

            # Create a parent .git inside /workspace itself to confirm ceiling protection
            _run_git(ws, ["init", "-b", "main"], env=env)

            (ws / "demo").mkdir()
            (ws / "demo" / "sub").mkdir()
            (ws / ".uploads").mkdir()
            (ws / "README.md").write_text("hi\n", encoding="utf-8")
            (ws / "escape-link").symlink_to(outside)
            (ws / "hidden-link").symlink_to(ws / ".uploads")
            (ws / "nested-link").symlink_to(ws / "demo" / "sub")

            name, resolved = resolve_project_dir("demo", ws)
            self.assertEqual(name, "demo")
            self.assertEqual(resolved, (ws / "demo").resolve())

            for bad in (
                "",
                "   ",
                "demo ",
                ".uploads",
                ".git",
                "..",
                "../outside",
                "demo/sub",
                "demo\\sub",
                "escape-link",
                "hidden-link",
                "nested-link",
            ):
                with self.assertRaises(WorkspacePathError, msg=f"should reject {bad!r}"):
                    resolve_project_dir(bad, ws)

            listing = list_projects(ws, env=env)
            self.assertTrue(listing["ok"])
            self.assertEqual([p["name"] for p in listing["projects"]], ["demo"])
            # Must NOT inherit /workspace/.git as demo's own git repo!
            self.assertFalse(listing["projects"][0]["has_git"])


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed in this Python interpreter")
class TestProjectsAndCheckpointsHttpSeam(unittest.TestCase):
    def test_full_checkpoint_lifecycle_and_security_seam(self) -> None:
        async def scenario() -> None:
            router_mod = _load_router_module()
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                ws = base / "workspace"
                ws.mkdir()
                outside = base / "outside_secret"
                outside.mkdir()
                home = base / "home"
                home.mkdir()
                git_env = _isolated_env(home)

                # Populate workspace with diverse entries
                alpha = ws / "alpha-app"
                alpha.mkdir()
                (alpha / "app.py").write_text("print('v1')\n", encoding="utf-8")
                (alpha / ".env").write_text("API_KEY=super-secret-1\n", encoding="utf-8")
                (alpha / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
                (alpha / "private.key").write_text("PRIVATE-KEY-DATA\n", encoding="utf-8")

                beta = ws / "beta-site"
                beta.mkdir()
                (beta / "index.html").write_text("<h1>Hello</h1>\n", encoding="utf-8")
                (beta / ".env.example").write_text("PUBLIC_URL=\n", encoding="utf-8")

                (ws / ".uploads").mkdir()
                (ws / ".hidden-dir").mkdir()
                (ws / "notes.txt").write_text("top-level file\n", encoding="utf-8")
                (ws / "escape-link").symlink_to(outside)
                (ws / "hidden-link").symlink_to(ws / ".hidden-dir")
                (alpha / "sub").mkdir()
                (ws / "nested-link").symlink_to(alpha / "sub")

                cfg = RouterConfig(
                    password=b"test-pass",
                    workspace_root=str(ws),
                )
                app = router_mod.create_app(cfg)
                app["checkpoint_env"] = git_env

                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
                base_url = f"http://127.0.0.1:{port}"

                auth = {"Authorization": _basic_header("test-pass")}
                bad_auth = {"Authorization": _basic_header("wrong-pass")}
                csrf = {
                    **auth,
                    "X-Requested-With": "holygravity",
                    "Origin": base_url,
                    "Sec-Fetch-Site": "same-origin",
                }

                try:
                    async with ClientSession() as client:
                        # 1. Auth enforcement (401 without or with bad Basic Auth)
                        for method, url in (
                            ("GET", "/api/projects"),
                            ("GET", "/api/checkpoints?project=alpha-app"),
                            ("POST", "/api/checkpoints/save"),
                            ("POST", "/api/checkpoints/undo"),
                            ("POST", "/api/checkpoints/redo"),
                        ):
                            async with client.request(method, base_url + url) as resp:
                                self.assertEqual(resp.status, 401, f"{method} {url} unauth")
                            async with client.request(
                                method, base_url + url, headers=bad_auth
                            ) as resp:
                                self.assertEqual(resp.status, 401, f"{method} {url} bad auth")

                        # 2. Method 405 & unknown 404 checks
                        async with client.post(base_url + "/api/projects", headers=csrf) as resp:
                            self.assertEqual(resp.status, 405)
                            self.assertEqual(resp.headers.get("Allow"), "GET, HEAD")
                        async with client.head(base_url + "/api/projects", headers=auth) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(await resp.read(), b"")
                            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                        async with client.get(base_url + "/api/checkpoints/save", headers=auth) as resp:
                            self.assertEqual(resp.status, 405)
                            self.assertEqual(resp.headers.get("Allow"), "POST")
                        async with client.get(base_url + "/api/checkpoints/nope", headers=auth) as resp:
                            self.assertEqual(resp.status, 404)

                        # 3. GET /api/projects filters hidden/files/escaping symlinks & reports metadata
                        async with client.get(base_url + "/api/projects", headers=auth) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                            data = await resp.json()
                        self.assertTrue(data["ok"])
                        names = [p["name"] for p in data["projects"]]
                        self.assertEqual(names, ["alpha-app", "beta-site"])
                        alpha_meta, beta_meta = data["projects"]
                        self.assertFalse(alpha_meta["has_git"])
                        self.assertFalse(alpha_meta["dirty"])
                        self.assertEqual(alpha_meta["changed_count"], 0)
                        self.assertEqual(alpha_meta["checkpoint_count"], 0)
                        self.assertIsNone(alpha_meta["latest_checkpoint"])
                        self.assertFalse(alpha_meta["can_redo"])
                        self.assertTrue(alpha_meta["has_env"])
                        self.assertTrue(alpha_meta["has_env_example"])
                        self.assertFalse(beta_meta["has_env"])
                        self.assertTrue(beta_meta["has_env_example"])

                        # 4. CSRF rejections on mutating checkpoint endpoints
                        for ep in (
                            "/api/checkpoints/save",
                            "/api/checkpoints/undo",
                            "/api/checkpoints/redo",
                        ):
                            # Missing X-Requested-With
                            async with client.post(
                                base_url + ep,
                                headers=auth,
                                json={"project": "alpha-app"},
                            ) as resp:
                                self.assertEqual(resp.status, 403, f"{ep} missing CSRF")
                                body = await resp.json()
                                self.assertEqual(body["code"], "csrf_rejected")
                            # Cross-site Sec-Fetch-Site
                            async with client.post(
                                base_url + ep,
                                headers={**csrf, "Sec-Fetch-Site": "cross-site"},
                                json={"project": "alpha-app"},
                            ) as resp:
                                self.assertEqual(resp.status, 403, f"{ep} cross-site")
                            # Mismatched Origin
                            async with client.post(
                                base_url + ep,
                                headers={**csrf, "Origin": "https://evil.example"},
                                json={"project": "alpha-app"},
                            ) as resp:
                                self.assertEqual(resp.status, 403, f"{ep} bad origin")

                        # 5. Traversal / hidden / nested / symlink / missing rejections
                        for bad_proj in (
                            "",
                            "..",
                            "../outside_secret",
                            "alpha-app/sub",
                            ".uploads",
                            ".hidden-dir",
                            "escape-link",
                            "hidden-link",
                            "nested-link",
                        ):
                            async with client.get(
                                base_url + "/api/checkpoints",
                                params={"project": bad_proj},
                                headers=auth,
                            ) as resp:
                                self.assertEqual(resp.status, 400, f"GET {bad_proj!r}")
                            async with client.post(
                                base_url + "/api/checkpoints/save",
                                headers=csrf,
                                json={"project": bad_proj},
                            ) as resp:
                                self.assertEqual(resp.status, 400, f"SAVE {bad_proj!r}")

                        # File instead of directory -> 400; missing project -> 404
                        async with client.post(
                            base_url + "/api/checkpoints/save",
                            headers=csrf,
                            json={"project": "notes.txt"},
                        ) as resp:
                            self.assertEqual(resp.status, 400)
                        async with client.get(
                            base_url + "/api/checkpoints?project=does-not-exist",
                            headers=auth,
                        ) as resp:
                            self.assertEqual(resp.status, 404)
                        async with client.post(
                            base_url + "/api/checkpoints/save",
                            headers=csrf,
                            json={"project": "does-not-exist"},
                        ) as resp:
                            self.assertEqual(resp.status, 404)
                        # Invalid JSON body -> 400
                        async with client.post(
                            base_url + "/api/checkpoints/save",
                            headers={**csrf, "Content-Type": "application/json"},
                            data=b"{not-json",
                        ) as resp:
                            self.assertEqual(resp.status, 400)
                        # Invalid limit -> 400
                        async with client.get(
                            base_url + "/api/checkpoints?project=alpha-app&limit=0",
                            headers=auth,
                        ) as resp:
                            self.assertEqual(resp.status, 400)

                        # 6. First POST /api/checkpoints/save auto-inits Git + secret guardrail
                        async with client.post(
                            base_url + "/api/checkpoints/save",
                            headers=csrf,
                            json={"project": "alpha-app", "message": "Working v1"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                            save1 = await resp.json()
                        self.assertTrue(save1["ok"])
                        self.assertTrue(save1["created"])
                        self.assertTrue(save1["auto_initialized"])
                        self.assertEqual(save1["checkpoint"]["message"], "Working v1")
                        c1_sha = save1["checkpoint"]["sha"]
                        self.assertTrue(save1["project_status"]["has_git"])
                        self.assertFalse(save1["project_status"]["dirty"])
                        self.assertEqual(save1["project_status"]["checkpoint_count"], 1)

                        # Verify .env and private.key were NEVER committed while .env.example WAS
                        tracked = _run_git(alpha, ["ls-files"], env=git_env).stdout.splitlines()
                        self.assertIn("app.py", tracked)
                        self.assertIn(".env.example", tracked)
                        self.assertNotIn(".env", tracked)
                        self.assertNotIn("private.key", tracked)
                        self.assertTrue((alpha / ".env").exists())
                        self.assertTrue((alpha / "private.key").exists())

                        # Second save with no changes -> created=False
                        async with client.post(
                            base_url + "/api/checkpoints/save",
                            headers=csrf,
                            json={"project": "alpha-app", "message": "Noop"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            noop = await resp.json()
                        self.assertFalse(noop["created"])

                        # 7. Dirty undo + hidden backup ref + redo recovery
                        (alpha / "app.py").write_text("print('broken by ai')\n", encoding="utf-8")
                        (alpha / "draft.txt").write_text("untracked note\n", encoding="utf-8")

                        async with client.get(base_url + "/api/projects", headers=auth) as resp:
                            proj_data = await resp.json()
                        alpha_dirty = next(p for p in proj_data["projects"] if p["name"] == "alpha-app")
                        self.assertTrue(alpha_dirty["dirty"])
                        self.assertEqual(alpha_dirty["changed_count"], 2)
                        self.assertTrue(alpha_dirty["can_undo"])
                        self.assertFalse(alpha_dirty["can_redo"])

                        async with client.post(
                            base_url + "/api/checkpoints/undo",
                            headers=csrf,
                            json={"project": "alpha-app"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            dirty_undo = await resp.json()
                        self.assertEqual(dirty_undo["mode"], "dirty_restore_head")
                        self.assertTrue(dirty_undo["backup_ref"].startswith(UNDO_BACKUP_REF_PREFIX))
                        self.assertEqual((alpha / "app.py").read_text(encoding="utf-8"), "print('v1')\n")
                        self.assertFalse((alpha / "draft.txt").exists())
                        # Secret file must survive undo untouched!
                        self.assertEqual(
                            (alpha / ".env").read_text(encoding="utf-8"),
                            "API_KEY=super-secret-1\n",
                        )
                        self.assertTrue(dirty_undo["project_status"]["can_redo"])
                        self.assertFalse(dirty_undo["project_status"]["dirty"])

                        # Redo restores pre-undo dirty edits + untracked file
                        async with client.post(
                            base_url + "/api/checkpoints/redo",
                            headers=csrf,
                            json={"project": "alpha-app"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            redo1 = await resp.json()
                        self.assertTrue(redo1["ok"])
                        self.assertEqual(
                            (alpha / "app.py").read_text(encoding="utf-8"),
                            "print('broken by ai')\n",
                        )
                        self.assertEqual(
                            (alpha / "draft.txt").read_text(encoding="utf-8"),
                            "untracked note\n",
                        )
                        self.assertFalse(redo1["project_status"]["can_redo"])
                        self.assertEqual(
                            (alpha / ".env").read_text(encoding="utf-8"),
                            "API_KEY=super-secret-1\n",
                        )

                        # 8. Save v2 and v3, then test clean append-only undo & target checkpoint restore
                        (alpha / "app.py").write_text("print('v2')\n", encoding="utf-8")
                        async with client.post(
                            base_url + "/api/checkpoints/save",
                            headers=csrf,
                            json={"project": "alpha-app", "message": "Working v2"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            save2 = await resp.json()
                        c2_sha = save2["checkpoint"]["sha"]

                        (alpha / "app.py").write_text("print('v3')\n", encoding="utf-8")
                        async with client.post(
                            base_url + "/api/checkpoints/save",
                            headers=csrf,
                            json={"project": "alpha-app", "message": "Working v3"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            save3 = await resp.json()
                        c3_sha = save3["checkpoint"]["sha"]

                        # Check GET /api/checkpoints?project=alpha-app&limit=2
                        async with client.get(
                            base_url + "/api/checkpoints?project=alpha-app&limit=2",
                            headers=auth,
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            tl = await resp.json()
                        self.assertTrue(tl["ok"])
                        self.assertEqual(tl["project"], "alpha-app")
                        self.assertEqual(len(tl["checkpoints"]), 2)
                        self.assertEqual(tl["checkpoints"][0]["sha"], c3_sha)
                        self.assertEqual(tl["checkpoints"][1]["sha"], c2_sha)
                        self.assertGreaterEqual(tl["total"], 4)

                        # Clean undo -> append-only restore commit to v2 (c3 remains ancestor!)
                        async with client.post(
                            base_url + "/api/checkpoints/undo",
                            headers=csrf,
                            json={"project": "alpha-app"},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            clean_undo = await resp.json()
                        self.assertEqual(clean_undo["mode"], "append_only_restore")
                        self.assertEqual((alpha / "app.py").read_text(encoding="utf-8"), "print('v2')\n")
                        self.assertEqual(clean_undo["restored_to"]["sha"], c2_sha)
                        # Verify append-only: c3 is still an ancestor of HEAD!
                        anc = _run_git(
                            alpha, ["merge-base", "--is-ancestor", c3_sha, "HEAD"], env=git_env
                        )
                        self.assertEqual(anc.returncode, 0, "clean undo must be append-only")

                        # Target checkpoint restore: jump all the way back to c1_sha
                        async with client.post(
                            base_url + "/api/checkpoints/undo",
                            headers=csrf,
                            json={"project": "alpha-app", "to": c1_sha},
                        ) as resp:
                            self.assertEqual(resp.status, 200)
                            target_undo = await resp.json()
                        self.assertEqual(target_undo["mode"], "append_only_restore")
                        self.assertEqual(target_undo["restored_to"]["sha"], c1_sha)
                        self.assertEqual((alpha / "app.py").read_text(encoding="utf-8"), "print('v1')\n")
                        self.assertFalse((alpha / "draft.txt").exists())

                        # Invalid target ref is rejected cleanly (400 for empty/flag-like, 404 for unknown sha)
                        async with client.post(
                            base_url + "/api/checkpoints/undo",
                            headers=csrf,
                            json={"project": "alpha-app", "to": "   "},
                        ) as resp:
                            self.assertEqual(resp.status, 400)
                        async with client.post(
                            base_url + "/api/checkpoints/undo",
                            headers=csrf,
                            json={"project": "alpha-app", "to": "--exec=evil"},
                        ) as resp:
                            self.assertEqual(resp.status, 400)
                        async with client.post(
                            base_url + "/api/checkpoints/undo",
                            headers=csrf,
                            json={"project": "alpha-app", "to": "deadbeef12345678"},
                        ) as resp:
                            self.assertEqual(resp.status, 404)

                        # 9. Concurrent mutating saves on the same project serialize cleanly via lock
                        (beta / "a.txt").write_text("one\n", encoding="utf-8")

                        async def do_save(msg: str):
                            async with client.post(
                                base_url + "/api/checkpoints/save",
                                headers=csrf,
                                json={"project": "beta-site", "message": msg},
                            ) as r:
                                return r.status, await r.json()

                        res_a, res_b = await asyncio.gather(
                            do_save("Concurrent 1"), do_save("Concurrent 2")
                        )
                        self.assertEqual(res_a[0], 200)
                        self.assertEqual(res_b[0], 200)
                        self.assertTrue(res_a[1]["ok"])
                        self.assertTrue(res_b[1]["ok"])
                        # Exactly one created the initial commit, the other cleanly saw no diff
                        self.assertEqual(
                            sorted([res_a[1]["created"], res_b[1]["created"]]),
                            [False, True],
                        )
                finally:
                    await runner.cleanup()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
