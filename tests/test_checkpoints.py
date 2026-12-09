"""Tests for the Git-backed Time Machine checkpoint engine and ``hg-checkpoint`` CLI."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
CLI_PATH = SCRIPTS_DIR / "hg-checkpoint"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import holygravity_router  # noqa: E402
from holygravity_router.checkpoints import (  # noqa: E402
    DEFAULT_BRANCH,
    FALLBACK_COMMITTER_EMAIL,
    FALLBACK_COMMITTER_NAME,
    UNDO_BACKUP_REF_PREFIX,
    is_allowed_env_template,
    is_guarded_secret_path,
)


def _isolated_env(home_dir: Path, *, global_config: Path | None = None) -> dict[str, str]:
    """Build a subprocess env isolated from the host user's Git config."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home_dir),
        "XDG_CONFIG_HOME": str(home_dir / ".config"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": str(global_config) if global_config else "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
    }
    return env


def _run_cli(
    args: list[str],
    *,
    env: dict[str, str],
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI_PATH), *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_git(
    repo_dir: Path,
    args: list[str],
    *,
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestCheckpointHelpers(unittest.TestCase):
    def test_package_exports_checkpoint_api(self) -> None:
        for symbol in (
            "CheckpointError",
            "UNDO_BACKUP_REF_PREFIX",
            "checkpoint_init",
            "checkpoint_status",
            "checkpoint_save",
            "checkpoint_list",
            "checkpoint_undo",
            "checkpoint_redo",
            "enforce_secret_guardrail",
            "is_guarded_secret_path",
        ):
            self.assertTrue(
                hasattr(holygravity_router, symbol),
                f"holygravity_router missing export {symbol}",
            )

    def test_secret_path_classification(self) -> None:
        for secret in (
            ".env",
            ".env.local",
            ".env.development.local",
            ".env.production.local",
            "apps/web/.env",
            "apps/web/.env.local",
            "server.pem",
            "certs/ca.PEM",
            "private.key",
            "keys/tls.KEY",
        ):
            self.assertTrue(is_guarded_secret_path(secret), f"should guard {secret}")

        for allowed in (
            ".env.example",
            ".env.sample",
            ".env.template",
            "apps/web/.env.example",
            "apps/web/.env.sample",
            "apps/web/.env.template",
            "README.md",
            "app.py",
            "keychain.txt",
            "pem_notes.md",
        ):
            self.assertFalse(is_guarded_secret_path(allowed), f"should allow {allowed}")

        self.assertTrue(is_allowed_env_template(".env.example"))
        self.assertTrue(is_allowed_env_template(".env.sample"))
        self.assertTrue(is_allowed_env_template(".env.template"))
        self.assertFalse(is_allowed_env_template(".env"))


class TestCheckpointCLI(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="hg-checkpoint-test-")
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.project = self.root / "my-app"
        self.project.mkdir()
        self.env = _isolated_env(self.home)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_status_uninitialized_and_flag_positions(self) -> None:
        # Flags after subcommand
        res_after = _run_cli(
            ["status", "--dir", str(self.project), "--json"],
            env=self.env,
        )
        self.assertEqual(res_after.returncode, 0, res_after.stderr)
        data = json.loads(res_after.stdout)
        self.assertTrue(data["ok"])
        self.assertFalse(data["initialized"])
        self.assertFalse(data["can_undo"])
        self.assertFalse(data["can_redo"])
        self.assertEqual(data["checkpoint_count"], 0)

        # Flags before subcommand
        res_before = _run_cli(
            ["--dir", str(self.project), "--json", "status"],
            env=self.env,
        )
        self.assertEqual(res_before.returncode, 0, res_before.stderr)
        self.assertEqual(json.loads(res_before.stdout), data)

        # Human output mentions not initialized cleanly
        res_human = _run_cli(["status", "--dir", str(self.project)], env=self.env)
        self.assertEqual(res_human.returncode, 0, res_human.stderr)
        self.assertIn("not initialized", res_human.stdout.lower())

    def test_first_save_auto_initializes_on_main_with_fallback_identity_and_safe_gitignore(self) -> None:
        (self.project / "index.html").write_text("<h1>Hello</h1>\n", encoding="utf-8")
        (self.project / ".env").write_text("SECRET=do-not-commit\n", encoding="utf-8")
        (self.project / ".env.local").write_text("LOCAL_SECRET=1\n", encoding="utf-8")
        (self.project / ".env.production.local").write_text("PROD_SECRET=2\n", encoding="utf-8")
        (self.project / "cert.pem").write_text("PRIVATE CERT\n", encoding="utf-8")
        (self.project / "server.key").write_text("PRIVATE KEY\n", encoding="utf-8")
        (self.project / ".env.example").write_text("SECRET=changeme\n", encoding="utf-8")
        (self.project / ".env.sample").write_text("API_KEY=sample\n", encoding="utf-8")
        (self.project / ".env.template").write_text("DB_URL=template\n", encoding="utf-8")

        res = _run_cli(
            ["save", "First working version", "--dir", str(self.project), "--json"],
            env=self.env,
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["created"])
        self.assertTrue(data["auto_initialized"])
        self.assertTrue(data["fallback_identity_applied"])
        self.assertEqual(data["branch"], DEFAULT_BRANCH)
        self.assertEqual(data["checkpoint"]["message"], "First working version")

        # Local fallback committer applied since global identity was unset
        name_res = _run_git(self.project, ["config", "--local", "user.name"], env=self.env)
        email_res = _run_git(self.project, ["config", "--local", "user.email"], env=self.env)
        self.assertEqual(name_res.stdout.strip(), FALLBACK_COMMITTER_NAME)
        self.assertEqual(email_res.stdout.strip(), FALLBACK_COMMITTER_EMAIL)

        # Verify tracked files: app + allowed templates committed; zero secrets committed
        tracked = set(
            _run_git(self.project, ["ls-files"], env=self.env).stdout.splitlines()
        )
        self.assertIn("index.html", tracked)
        self.assertIn(".gitignore", tracked)
        self.assertIn(".env.example", tracked)
        self.assertIn(".env.sample", tracked)
        self.assertIn(".env.template", tracked)
        for secret in (".env", ".env.local", ".env.production.local", "cert.pem", "server.key"):
            self.assertNotIn(secret, tracked)
            self.assertTrue((self.project / secret).exists(), f"{secret} must stay on disk")

        # Clean second save is a graceful no-op
        res2 = _run_cli(["save", "No-op", "--dir", str(self.project), "--json"], env=self.env)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        data2 = json.loads(res2.stdout)
        self.assertTrue(data2["ok"])
        self.assertFalse(data2["created"])

    def test_global_git_identity_is_preserved_without_local_override(self) -> None:
        global_cfg = self.root / "gitconfig"
        global_cfg.write_text(
            "[user]\n\tname = Ada Lovelace\n\temail = ada@example.com\n",
            encoding="utf-8",
        )
        env = _isolated_env(self.home, global_config=global_cfg)

        init_res = _run_cli(["init", "--dir", str(self.project), "--json"], env=env)
        self.assertEqual(init_res.returncode, 0, init_res.stderr)
        init_data = json.loads(init_res.stdout)
        self.assertTrue(init_data["initialized"])
        self.assertFalse(init_data["fallback_identity_applied"])

        local_name = _run_git(self.project, ["config", "--local", "--get", "user.name"], env=env)
        local_email = _run_git(self.project, ["config", "--local", "--get", "user.email"], env=env)
        self.assertNotEqual(local_name.returncode, 0, "local user.name should not be set")
        self.assertNotEqual(local_email.returncode, 0, "local user.email should not be set")

        (self.project / "app.py").write_text("print('hi')\n", encoding="utf-8")
        save_res = _run_cli(["save", "-m", "Hello", "--dir", str(self.project), "--json"], env=env)
        self.assertEqual(save_res.returncode, 0, save_res.stderr)
        author = _run_git(self.project, ["show", "-s", "--format=%an <%ae>", "HEAD"], env=env)
        self.assertEqual(author.stdout.strip(), "Ada Lovelace <ada@example.com>")

    def test_secret_guardrail_protects_existing_repo_even_without_gitignore_or_with_negation(self) -> None:
        # Manually git-initialized repo with a negation rule trying to un-ignore .env
        self.assertEqual(_run_git(self.project, ["init", "-b", "main"], env=self.env).returncode, 0)
        (self.project / ".gitignore").write_text("*.log\n!.env\n", encoding="utf-8")
        (self.project / "main.py").write_text("x = 1\n", encoding="utf-8")
        (self.project / ".env").write_text("API_SECRET=topsecret\n", encoding="utf-8")
        (self.project / "nested").mkdir()
        (self.project / "nested" / "tls.key").write_text("KEYDATA\n", encoding="utf-8")
        (self.project / "nested" / "cert.pem").write_text("PEMDATA\n", encoding="utf-8")
        (self.project / "nested" / ".env.staging.local").write_text("STG=1\n", encoding="utf-8")
        (self.project / ".env.example").write_text("API_SECRET=\n", encoding="utf-8")

        # Even if user manually ran `git add -f .env` before `hg-checkpoint save`,
        # an uncommitted newly-staged secret must be unstaged and ignored.
        self.assertEqual(
            _run_git(self.project, ["add", "-f", ".env"], env=self.env).returncode,
            0,
        )

        res = _run_cli(
            ["save", "Guardrail check", "--dir", str(self.project), "--json"],
            env=self.env,
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        data = json.loads(res.stdout)
        self.assertTrue(data["created"])
        self.assertIn(".env", data["ignored_secrets"])
        self.assertIn("nested/tls.key", data["ignored_secrets"])
        self.assertIn("nested/cert.pem", data["ignored_secrets"])
        self.assertIn("nested/.env.staging.local", data["ignored_secrets"])

        tracked = set(_run_git(self.project, ["ls-files"], env=self.env).stdout.splitlines())
        self.assertIn("main.py", tracked)
        self.assertIn(".env.example", tracked)
        self.assertNotIn(".env", tracked)
        self.assertNotIn("nested/tls.key", tracked)
        self.assertNotIn("nested/cert.pem", tracked)
        self.assertNotIn("nested/.env.staging.local", tracked)
        # User's original .gitignore rule preserved
        self.assertIn("*.log", (self.project / ".gitignore").read_text(encoding="utf-8"))

    def test_dirty_undo_snapshots_to_hidden_ref_restores_head_and_redo_recovers_all(self) -> None:
        (self.project / "app.py").write_text("version = 1\n", encoding="utf-8")
        (self.project / "keep.txt").write_text("original\n", encoding="utf-8")
        (self.project / ".env").write_text("DB_PASS=supersecret\n", encoding="utf-8")

        s1 = json.loads(
            _run_cli(["save", "Baseline", "--dir", str(self.project), "--json"], env=self.env).stdout
        )
        c1_sha = s1["checkpoint"]["sha"]

        # Create dirty state: modified tracked file, deleted tracked file,
        # untracked non-ignored file, newly staged file, and unignored secret key.
        (self.project / "app.py").write_text("version = 'broken edit'\n", encoding="utf-8")
        (self.project / "keep.txt").unlink()
        (self.project / "scratch.txt").write_text("my wip note\n", encoding="utf-8")
        (self.project / "staged_new.txt").write_text("staged wip\n", encoding="utf-8")
        self.assertEqual(
            _run_git(self.project, ["add", "staged_new.txt"], env=self.env).returncode,
            0,
        )
        (self.project / "extra.key").write_text("DO_NOT_DELETE_OR_STAGE\n", encoding="utf-8")

        status_dirty = json.loads(
            _run_cli(["status", "--dir", str(self.project), "--json"], env=self.env).stdout
        )
        self.assertTrue(status_dirty["dirty"])
        self.assertTrue(status_dirty["can_undo"])
        self.assertFalse(status_dirty["can_redo"])

        # Dirty-tree undo restores HEAD and creates a hidden backup ref
        undo_res = _run_cli(["undo", "--dir", str(self.project), "--json"], env=self.env)
        self.assertEqual(undo_res.returncode, 0, undo_res.stderr + undo_res.stdout)
        undo_data = json.loads(undo_res.stdout)
        self.assertTrue(undo_data["ok"])
        self.assertEqual(undo_data["mode"], "dirty_restore_head")
        self.assertTrue(undo_data["backup_ref"].startswith(UNDO_BACKUP_REF_PREFIX))
        self.assertEqual(undo_data["checkpoint"]["sha"], c1_sha)

        # HEAD did not move and working tree matches baseline cleanly
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "version = 1\n")
        self.assertEqual((self.project / "keep.txt").read_text(encoding="utf-8"), "original\n")
        self.assertFalse((self.project / "scratch.txt").exists())
        self.assertFalse((self.project / "staged_new.txt").exists())
        # Ignored secrets survived untouched and never leaked into backup ref
        self.assertEqual((self.project / ".env").read_text(encoding="utf-8"), "DB_PASS=supersecret\n")
        self.assertEqual((self.project / "extra.key").read_text(encoding="utf-8"), "DO_NOT_DELETE_OR_STAGE\n")

        backup_tree_files = set(
            _run_git(
                self.project,
                ["ls-tree", "-r", "--name-only", undo_data["backup_ref"]],
                env=self.env,
            ).stdout.splitlines()
        )
        self.assertIn("app.py", backup_tree_files)
        self.assertIn("scratch.txt", backup_tree_files)
        self.assertIn("staged_new.txt", backup_tree_files)
        self.assertNotIn("keep.txt", backup_tree_files)
        self.assertNotIn(".env", backup_tree_files)
        self.assertNotIn("extra.key", backup_tree_files)

        # Redo restores the exact pre-undo state and removes the consumed backup ref
        redo_res = _run_cli(["redo", "--dir", str(self.project), "--json"], env=self.env)
        self.assertEqual(redo_res.returncode, 0, redo_res.stderr + redo_res.stdout)
        redo_data = json.loads(redo_res.stdout)
        self.assertTrue(redo_data["ok"])
        self.assertEqual(redo_data["consumed_ref"], undo_data["backup_ref"])
        self.assertEqual(redo_data["remaining_redo_count"], 0)

        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "version = 'broken edit'\n")
        self.assertFalse((self.project / "keep.txt").exists())
        self.assertEqual((self.project / "scratch.txt").read_text(encoding="utf-8"), "my wip note\n")
        self.assertEqual((self.project / "staged_new.txt").read_text(encoding="utf-8"), "staged wip\n")
        self.assertEqual((self.project / ".env").read_text(encoding="utf-8"), "DB_PASS=supersecret\n")
        self.assertEqual((self.project / "extra.key").read_text(encoding="utf-8"), "DO_NOT_DELETE_OR_STAGE\n")

        # Backup ref was removed
        ref_check = _run_git(
            self.project, ["show-ref", "--verify", undo_data["backup_ref"]], env=self.env
        )
        self.assertNotEqual(ref_check.returncode, 0)

        # Second redo fails cleanly because no backup remains
        redo_again = _run_cli(["redo", "--dir", str(self.project), "--json"], env=self.env)
        self.assertEqual(redo_again.returncode, 1)
        self.assertEqual(json.loads(redo_again.stdout)["code"], "nothing_to_redo")

    def test_clean_undo_and_undo_to_sha_are_append_only_and_recoverable(self) -> None:
        (self.project / ".env").write_text("TOKEN=keepme\n", encoding="utf-8")
        (self.project / "app.py").write_text("step = 1\n", encoding="utf-8")
        (self.project / "only_in_1.txt").write_text("one\n", encoding="utf-8")
        c1 = json.loads(
            _run_cli(["save", "Step 1", "--dir", str(self.project), "--json"], env=self.env).stdout
        )["checkpoint"]

        # Single-commit clean repo cannot undo further
        single_undo = _run_cli(["undo", "--dir", str(self.project), "--json"], env=self.env)
        self.assertEqual(single_undo.returncode, 1)
        self.assertEqual(json.loads(single_undo.stdout)["code"], "no_earlier_checkpoint")

        (self.project / "app.py").write_text("step = 2\n", encoding="utf-8")
        (self.project / "only_in_1.txt").unlink()
        (self.project / "only_in_2.txt").write_text("two\n", encoding="utf-8")
        c2 = json.loads(
            _run_cli(["save", "Step 2", "--dir", str(self.project), "--json"], env=self.env).stdout
        )["checkpoint"]

        (self.project / "app.py").write_text("step = 3\n", encoding="utf-8")
        (self.project / "only_in_3.txt").write_text("three\n", encoding="utf-8")
        c3 = json.loads(
            _run_cli(["save", "Step 3", "--dir", str(self.project), "--json"], env=self.env).stdout
        )["checkpoint"]

        # Verify list ordering and --limit
        listed = json.loads(
            _run_cli(["list", "--limit", "2", "--dir", str(self.project), "--json"], env=self.env).stdout
        )
        self.assertEqual(listed["total"], 3)
        self.assertEqual([cp["sha"] for cp in listed["checkpoints"]], [c3["sha"], c2["sha"]])

        # Clean undo restores Step 2 via append-only commit (commit 4)
        u1 = json.loads(
            _run_cli(["undo", "--dir", str(self.project), "--json"], env=self.env).stdout
        )
        self.assertTrue(u1["ok"])
        self.assertEqual(u1["mode"], "append_only_restore")
        self.assertEqual(u1["restored_to"]["sha"], c2["sha"])
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "step = 2\n")
        self.assertFalse((self.project / "only_in_3.txt").exists())
        self.assertTrue((self.project / "only_in_2.txt").exists())
        self.assertEqual((self.project / ".env").read_text(encoding="utf-8"), "TOKEN=keepme\n")

        # History was NOT rewritten: c3 is strictly an ancestor of new HEAD
        anc = _run_git(
            self.project, ["merge-base", "--is-ancestor", c3["sha"], "HEAD"], env=self.env
        )
        self.assertEqual(anc.returncode, 0, "append-only restore must keep c3 as ancestor")

        # Now make a dirty edit and run `undo --to <c1>` -> snapshots dirty edit, restores c1 append-only
        (self.project / "app.py").write_text("dirty experiment\n", encoding="utf-8")
        (self.project / "draft.txt").write_text("draft\n", encoding="utf-8")
        u2 = json.loads(
            _run_cli(
                ["undo", "--to", c1["short_sha"], "--dir", str(self.project), "--json"],
                env=self.env,
            ).stdout
        )
        self.assertTrue(u2["ok"])
        self.assertEqual(u2["mode"], "append_only_restore")
        self.assertEqual(u2["restored_to"]["sha"], c1["sha"])
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "step = 1\n")
        self.assertEqual((self.project / "only_in_1.txt").read_text(encoding="utf-8"), "one\n")
        self.assertFalse((self.project / "only_in_2.txt").exists())
        self.assertFalse((self.project / "draft.txt").exists())
        self.assertEqual((self.project / ".env").read_text(encoding="utf-8"), "TOKEN=keepme\n")

        # Two backup refs exist (LIFO stack): first redo brings back dirty experiment,
        # second redo brings back Step 3!
        r1 = json.loads(
            _run_cli(["redo", "--dir", str(self.project), "--json"], env=self.env).stdout
        )
        self.assertEqual(r1["consumed_ref"], u2["backup_ref"])
        self.assertEqual(r1["remaining_redo_count"], 1)
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "dirty experiment\n")
        self.assertEqual((self.project / "draft.txt").read_text(encoding="utf-8"), "draft\n")

        r2 = json.loads(
            _run_cli(["redo", "--dir", str(self.project), "--json"], env=self.env).stdout
        )
        self.assertEqual(r2["consumed_ref"], u1["backup_ref"])
        self.assertEqual(r2["remaining_redo_count"], 0)
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "step = 3\n")
        self.assertTrue((self.project / "only_in_3.txt").exists())
        self.assertFalse((self.project / "draft.txt").exists())
        self.assertEqual((self.project / ".env").read_text(encoding="utf-8"), "TOKEN=keepme\n")

    def test_invalid_to_reference_is_rejected_safely(self) -> None:
        (self.project / "a.txt").write_text("hello\n", encoding="utf-8")
        _run_cli(["save", "Init", "--dir", str(self.project)], env=self.env)

        for arg, expected_code in (
            ("--to=--all", "invalid_reference"),
            ("--to=bad ref", "invalid_reference"),
            ("--to=deadbeefdeadbeef", "checkpoint_not_found"),
        ):
            res = _run_cli(
                ["undo", arg, "--dir", str(self.project), "--json"],
                env=self.env,
            )
            self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
            payload = json.loads(res.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["code"], expected_code)


if __name__ == "__main__":
    unittest.main()
