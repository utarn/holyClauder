"""Tests for read-only First-Run Status Checklist probes and GET /api/status."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import socket
import stat
import sys
import tempfile
import textwrap
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holygravity_router.config import RouterConfig  # noqa: E402
from holygravity_router.routing import is_status_api_path  # noqa: E402
from holygravity_router.status import (  # noqa: E402
    PG_SSL_REQUEST,
    STATUS_CACHE_TTL_SECONDS,
    StatusService,
    probe_agy,
    probe_docker,
    probe_gh,
    probe_git,
    probe_postgres,
)

try:
    import aiohttp
    from aiohttp import ClientSession, web

    HAS_AIOHTTP = True
except ImportError:
    HAS_AIOHTTP = False


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _write_file(path: Path, content: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if mode is not None:
        os.chmod(path, mode)


class TestProbeAgy(unittest.TestCase):
    def test_never_spawns_subprocess_and_handles_missing_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("asyncio.create_subprocess_exec") as spawn_mock:
                result = asyncio.run(probe_agy(env={"HOME": tmp}, home=tmp))
            spawn_mock.assert_not_called()
            self.assertEqual(result["status"], "unconfigured")
            self.assertEqual(result["mode"], "oauth")
            self.assertEqual(result["detail_code"], "token_missing")

    def test_gemini_api_key_paired_and_mismatches(self) -> None:
        secret_key = "AIza-SUPER-SECRET-GEMINI-KEY-12345"
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / ".gemini" / "antigravity-cli" / "settings.json"
            _write_file(settings_path, json.dumps({"modelProvider": "gemini"}))

            # Paired: modelProvider == "gemini" + GEMINI_API_KEY
            ok_res = asyncio.run(
                probe_agy(env={"HOME": tmp, "GEMINI_API_KEY": secret_key}, home=tmp)
            )
            self.assertEqual(ok_res["status"], "ok")
            self.assertEqual(ok_res["mode"], "gemini_api_key")
            self.assertNotIn(secret_key, json.dumps(ok_res))

            # Mismatch 1: modelProvider == "gemini" WITHOUT GEMINI_API_KEY
            missing_key = asyncio.run(probe_agy(env={"HOME": tmp}, home=tmp))
            self.assertEqual(missing_key["status"], "misconfigured")
            self.assertEqual(missing_key["mode"], "gemini_api_key")
            self.assertEqual(missing_key["detail_code"], "missing_gemini_api_key")

            # Mismatch 2: GEMINI_API_KEY set WITHOUT modelProvider == "gemini" (and no OAuth)
            settings_path.unlink()
            ignored = asyncio.run(
                probe_agy(env={"HOME": tmp, "GEMINI_API_KEY": secret_key}, home=tmp)
            )
            self.assertEqual(ignored["status"], "misconfigured")
            self.assertEqual(
                ignored["detail_code"], "gemini_api_key_ignored_without_provider"
            )
            self.assertNotIn(secret_key, json.dumps(ignored))

            # Mismatch 3: GEMINI_API_KEY set WITHOUT provider, WITH valid OAuth token
            token_path = (
                Path(tmp) / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
            )
            _write_file(
                token_path,
                json.dumps({"token": {"refresh_token": "rt_secret_val"}}),
                mode=0o600,
            )
            oauth_with_warn = asyncio.run(
                probe_agy(env={"HOME": tmp, "GEMINI_API_KEY": secret_key}, home=tmp)
            )
            self.assertEqual(oauth_with_warn["status"], "ok")
            self.assertEqual(oauth_with_warn["mode"], "oauth")
            self.assertEqual(
                oauth_with_warn["warning_code"],
                "gemini_api_key_ignored_without_provider",
            )
            serialized = json.dumps(oauth_with_warn)
            self.assertNotIn(secret_key, serialized)
            self.assertNotIn("rt_secret_val", serialized)

    def test_adc_mode_valid_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adc_file = Path(tmp) / "sa.json"
            _write_file(
                adc_file,
                json.dumps(
                    {
                        "type": "service_account",
                        "private_key": "-----BEGIN PRIVATE KEY-----SECRET",
                    }
                ),
            )
            ok_res = asyncio.run(
                probe_agy(
                    env={
                        "HOME": tmp,
                        "AGY_ADC_AUTH": "true",
                        "GOOGLE_APPLICATION_CREDENTIALS": str(adc_file),
                    },
                    home=tmp,
                )
            )
            self.assertEqual(ok_res["status"], "ok")
            self.assertEqual(ok_res["mode"], "adc")
            self.assertEqual(ok_res["credential_type"], "service_account")
            self.assertNotIn("PRIVATE KEY", json.dumps(ok_res))

            # Missing ADC file when AGY_ADC_AUTH=true
            bad_res = asyncio.run(
                probe_agy(
                    env={
                        "HOME": tmp,
                        "AGY_ADC_AUTH": "true",
                        "GOOGLE_APPLICATION_CREDENTIALS": str(Path(tmp) / "nope.json"),
                    },
                    home=tmp,
                )
            )
            self.assertEqual(bad_res["status"], "misconfigured")
            self.assertEqual(bad_res["mode"], "adc")
            self.assertEqual(bad_res["detail_code"], "adc_credentials_missing_or_invalid")

            # Default user ADC location under ~/.config/gcloud/
            gcloud_adc = (
                Path(tmp) / ".config" / "gcloud" / "application_default_credentials.json"
            )
            _write_file(
                gcloud_adc,
                json.dumps({"type": "authorized_user", "refresh_token": "adc-secret"}),
            )
            default_adc = asyncio.run(
                probe_agy(env={"HOME": tmp, "AGY_ADC_AUTH": "TRUE"}, home=tmp)
            )
            self.assertEqual(default_adc["status"], "ok")
            self.assertEqual(default_adc["mode"], "adc")
            self.assertNotIn("adc-secret", json.dumps(default_adc))

    def test_oauth_token_race_corruption_refresh_expiry_and_permissions(self) -> None:
        fixed_now = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            token_path = (
                Path(tmp) / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
            )

            # 1. Upstream concurrent-token race: {"token": null}
            _write_file(token_path, '{"token": null}', mode=0o600)
            race_res = asyncio.run(probe_agy(env={"HOME": tmp}, home=tmp, now=fixed_now))
            self.assertEqual(race_res["status"], "corrupted")
            self.assertEqual(race_res["detail_code"], "token_null_race")

            # 2. Expired access token WITH non-empty refresh_token -> still OK!
            _write_file(
                token_path,
                json.dumps(
                    {
                        "token": {
                            "access_token": "ya29.EXPIRED_ACCESS_SECRET",
                            "refresh_token": "1//VALID_REFRESH_SECRET",
                            "expiry": "2025-01-01T00:00:00.123456789Z",
                        },
                        "auth_method": "google_oauth",
                        "id_token_email": "private-user@example.com",
                    }
                ),
                mode=0o600,
            )
            refresh_res = asyncio.run(
                probe_agy(env={"HOME": tmp}, home=tmp, now=fixed_now)
            )
            self.assertEqual(refresh_res["status"], "ok")
            self.assertEqual(refresh_res["mode"], "oauth")
            self.assertTrue(refresh_res["permissions_ok"])
            self.assertEqual(refresh_res["auth_method"], "google_oauth")
            serialized = json.dumps(refresh_res)
            self.assertNotIn("EXPIRED_ACCESS_SECRET", serialized)
            self.assertNotIn("VALID_REFRESH_SECRET", serialized)
            self.assertNotIn("private-user@example.com", serialized)

            # 3. Permissions too open (0644) -> advisory warning without breaking ok
            os.chmod(token_path, 0o644)
            perm_res = asyncio.run(probe_agy(env={"HOME": tmp}, home=tmp, now=fixed_now))
            self.assertEqual(perm_res["status"], "ok")
            self.assertFalse(perm_res["permissions_ok"])
            self.assertEqual(perm_res["permissions_warning"], "permissions_too_open")

            # 4. Expired access token WITHOUT refresh_token -> expired
            _write_file(
                token_path,
                json.dumps(
                    {
                        "token": {
                            "access_token": "ya29.ONLY_ACCESS_SECRET",
                            "expiry": "2026-12-07T11:00:00Z",
                        }
                    }
                ),
                mode=0o600,
            )
            exp_res = asyncio.run(probe_agy(env={"HOME": tmp}, home=tmp, now=fixed_now))
            self.assertEqual(exp_res["status"], "expired")
            self.assertEqual(exp_res["detail_code"], "access_token_expired_no_refresh")
            self.assertNotIn("ONLY_ACCESS_SECRET", json.dumps(exp_res))

            # 5. Future access token WITHOUT refresh_token -> ok
            _write_file(
                token_path,
                json.dumps(
                    {
                        "token": {
                            "access_token": "ya29.FRESH_ACCESS_SECRET",
                            "expiry": "2026-12-07T13:00:00Z",
                        }
                    }
                ),
                mode=0o600,
            )
            fresh_res = asyncio.run(
                probe_agy(env={"HOME": tmp}, home=tmp, now=fixed_now)
            )
            self.assertEqual(fresh_res["status"], "ok")
            self.assertNotIn("FRESH_ACCESS_SECRET", json.dumps(fresh_res))

            # 6. Invalid JSON -> corrupted
            _write_file(token_path, "{broken json", mode=0o600)
            bad_json = asyncio.run(probe_agy(env={"HOME": tmp}, home=tmp, now=fixed_now))
            self.assertEqual(bad_json["status"], "corrupted")
            self.assertEqual(bad_json["detail_code"], "token_unreadable_or_invalid")


class TestProbeGh(unittest.TestCase):
    def test_env_tokens_standard_and_enterprise_never_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("asyncio.create_subprocess_exec") as spawn_mock:
                res = asyncio.run(
                    probe_gh(
                        env={"HOME": tmp, "GH_TOKEN": "ghp_SUPER_SECRET_TOKEN"},
                        home=tmp,
                    )
                )
            spawn_mock.assert_not_called()
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["source"], "env")
            self.assertEqual(res["env_var"], "GH_TOKEN")
            self.assertEqual(res["hosts"], ["github.com"])
            self.assertNotIn("ghp_SUPER_SECRET_TOKEN", json.dumps(res))

            ent = asyncio.run(
                probe_gh(
                    env={
                        "HOME": tmp,
                        "GH_HOST": "ghe.corp.internal",
                        "GH_ENTERPRISE_TOKEN": "ghp_ENTERPRISE_SECRET",
                    },
                    home=tmp,
                )
            )
            self.assertEqual(ent["status"], "ok")
            self.assertEqual(ent["source"], "env")
            self.assertEqual(ent["hosts"], ["ghe.corp.internal"])
            self.assertNotIn("ghp_ENTERPRISE_SECRET", json.dumps(ent))

    def test_hosts_yml_legacy_multi_account_refreshable_and_keyring_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hosts_path = Path(tmp) / ".config" / "gh" / "hosts.yml"

            # Missing hosts.yml
            missing = asyncio.run(probe_gh(env={"HOME": tmp}, home=tmp))
            self.assertEqual(missing["status"], "unconfigured")
            self.assertEqual(missing["detail_code"], "hosts_yml_missing")

            # Legacy single-account layout
            _write_file(
                hosts_path,
                textwrap.dedent(
                    """\
                    github.com:
                      user: legacy-dev
                      oauth_token: gho_LEGACY_SECRET_123
                      git_protocol: https
                    """
                ),
            )
            legacy = asyncio.run(probe_gh(env={"HOME": tmp}, home=tmp))
            self.assertEqual(legacy["status"], "ok")
            self.assertEqual(legacy["source"], "hosts.yml")
            self.assertEqual(legacy["user"], "legacy-dev")
            self.assertEqual(legacy["hosts"], ["github.com"])
            self.assertNotIn("gho_LEGACY_SECRET_123", json.dumps(legacy))

            # Multi-account users: layout with refreshable_oauth_token
            _write_file(
                hosts_path,
                textwrap.dedent(
                    """\
                    github.com:
                      user: multi-dev
                      users:
                        multi-dev:
                          refreshable_oauth_token: ghu_REFRESHABLE_SECRET_456
                    """
                ),
            )
            multi = asyncio.run(probe_gh(env={"HOME": tmp}, home=tmp))
            self.assertEqual(multi["status"], "ok")
            self.assertEqual(multi["user"], "multi-dev")
            self.assertNotIn("ghu_REFRESHABLE_SECRET_456", json.dumps(multi))

            # Desktop keyring-only hosts.yml (no plaintext token) -> warning
            _write_file(
                hosts_path,
                textwrap.dedent(
                    """\
                    github.com:
                      user: desktop-dev
                      git_protocol: https
                      users:
                        desktop-dev: {}
                    """
                ),
            )
            keyring = asyncio.run(probe_gh(env={"HOME": tmp}, home=tmp))
            self.assertEqual(keyring["status"], "warning")
            self.assertEqual(keyring["detail_code"], "keyring_token_unavailable")
            self.assertEqual(keyring["user"], "desktop-dev")

            # Corrupted YAML
            _write_file(hosts_path, "github.com: [unclosed")
            corrupted = asyncio.run(probe_gh(env={"HOME": tmp}, home=tmp))
            self.assertEqual(corrupted["status"], "corrupted")
            self.assertEqual(corrupted["detail_code"], "hosts_yml_invalid")


class TestProbePostgres(unittest.TestCase):
    def test_unconfigured_when_pghost_and_database_url_unset(self) -> None:
        res = asyncio.run(probe_postgres(env={}))
        self.assertEqual(res["status"], "unconfigured")
        self.assertEqual(res["detail_code"], "postgres_unconfigured")

    def test_pg_isready_uses_env_only_never_password_in_argv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture_file = Path(tmp) / "captured.json"
            fake_bin = Path(tmp) / "pg_isready"
            _write_file(
                fake_bin,
                textwrap.dedent(
                    f"""\
                    #!/usr/bin/env python3
                    import json, os, sys
                    with open({str(capture_file)!r}, "w", encoding="utf-8") as fh:
                        json.dump({{
                            "argv": sys.argv[1:],
                            "PGHOST": os.environ.get("PGHOST"),
                            "PGPORT": os.environ.get("PGPORT"),
                            "PGUSER": os.environ.get("PGUSER"),
                            "PGPASSWORD": os.environ.get("PGPASSWORD"),
                            "PGDATABASE": os.environ.get("PGDATABASE"),
                        }}, fh)
                    sys.exit(int(os.environ.get("FAKE_PG_RC", "0")))
                    """
                ),
                mode=0o755,
            )

            secret_pw = "SuperSecretPgPass987!"
            db_url = f"postgresql://hguser:{secret_pw}@pg.internal:5433/appdb"
            res = asyncio.run(
                probe_postgres(
                    env={"DATABASE_URL": db_url, "FAKE_PG_RC": "0"},
                    pg_isready_bin=str(fake_bin),
                )
            )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["host"], "pg.internal")
            self.assertEqual(res["port"], 5433)
            self.assertEqual(res["database"], "appdb")
            self.assertNotIn(secret_pw, json.dumps(res))
            self.assertNotIn(db_url, json.dumps(res))

            captured = json.loads(capture_file.read_text(encoding="utf-8"))
            self.assertEqual(captured["argv"], ["-q", "-t", "1"])
            self.assertEqual(captured["PGHOST"], "pg.internal")
            self.assertEqual(captured["PGPORT"], "5433")
            self.assertEqual(captured["PGUSER"], "hguser")
            self.assertEqual(captured["PGPASSWORD"], secret_pw)
            self.assertEqual(captured["PGDATABASE"], "appdb")

            # Exit code mapping: 1=starting, 2=unreachable, 3=misconfigured
            for rc, expected_status in (
                ("1", "starting"),
                ("2", "unreachable"),
                ("3", "misconfigured"),
            ):
                mapped = asyncio.run(
                    probe_postgres(
                        env={"PGHOST": "postgres", "FAKE_PG_RC": rc},
                        pg_isready_bin=str(fake_bin),
                    )
                )
                self.assertEqual(mapped["status"], expected_status)

            # Timeout kills & reaps subprocess cleanly
            slow_bin = Path(tmp) / "pg_isready_slow"
            _write_file(
                slow_bin,
                "#!/usr/bin/env python3\nimport time\ntime.sleep(5)\n",
                mode=0o755,
            )
            timed_out = asyncio.run(
                probe_postgres(
                    env={"PGHOST": "postgres"},
                    pg_isready_bin=str(slow_bin),
                    timeout=0.1,
                )
            )
            self.assertEqual(timed_out["status"], "timeout")
            self.assertEqual(timed_out["detail_code"], "pg_isready_timeout")

    def test_sslrequest_tcp_fallback_when_pg_isready_absent(self) -> None:
        async def scenario() -> None:
            received: list[bytes] = []

            async def handle_client(
                reader: asyncio.StreamReader, writer: asyncio.StreamWriter
            ) -> None:
                data = await reader.readexactly(8)
                received.append(data)
                writer.write(b"N")
                await writer.drain()
                writer.close()
                await writer.wait_closed()

            server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                ok = await probe_postgres(
                    env={
                        "PGHOST": "127.0.0.1",
                        "PGPORT": str(port),
                        "PGDATABASE": "holygravity",
                    },
                    pg_isready_bin="",
                )
                self.assertEqual(ok["status"], "ok")
                self.assertEqual(ok["detail_code"], "pg_sslrequest_ok")
                self.assertEqual(received, [PG_SSL_REQUEST])
            finally:
                server.close()
                await server.wait_closed()

            # Closed port -> unreachable
            down = await probe_postgres(
                env={"PGHOST": "127.0.0.1", "PGPORT": str(port)},
                pg_isready_bin="",
            )
            self.assertEqual(down["status"], "unreachable")

        asyncio.run(scenario())


class TestProbeGit(unittest.TestCase):
    def test_persisted_ephemeral_placeholder_unconfigured_and_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_env = {"HOME": tmp, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
            # Prevent host /etc/gitconfig from interfering if it sets user.*
            base_env["GIT_CONFIG_NOSYSTEM"] = "1"

            # 1. Unconfigured
            unconf = asyncio.run(probe_git(env=base_env, home=tmp))
            self.assertEqual(unconf["status"], "unconfigured")
            self.assertEqual(unconf["detail_code"], "git_identity_missing")

            # 2. Placeholder in persisted XDG config
            xdg_cfg = Path(tmp) / ".config" / "git" / "config"
            _write_file(
                xdg_cfg,
                "[user]\n\tname = HolyGravity User\n\temail = mdmt@scigrad.com\n",
            )
            placeholder = asyncio.run(probe_git(env=base_env, home=tmp))
            self.assertEqual(placeholder["status"], "placeholder")
            self.assertEqual(placeholder["detail_code"], "git_identity_placeholder")
            self.assertTrue(placeholder["persisted"])

            # 3. Real identity in persisted XDG config
            _write_file(
                xdg_cfg,
                "[user]\n\tname = Ada Lovelace\n\temail = ada@example.com\n",
            )
            ok_persisted = asyncio.run(probe_git(env=base_env, home=tmp))
            self.assertEqual(ok_persisted["status"], "ok")
            self.assertEqual(ok_persisted["name"], "Ada Lovelace")
            self.assertEqual(ok_persisted["email"], "ada@example.com")
            self.assertTrue(ok_persisted["persisted"])
            self.assertEqual(ok_persisted["detail_code"], "git_identity_ok")

            # 4. Ephemeral ~/.gitconfig overriding user.name (while email remains in XDG)
            dot_gitconfig = Path(tmp) / ".gitconfig"
            _write_file(dot_gitconfig, "[user]\n\tname = Ephemeral Dev\n")
            ephemeral = asyncio.run(probe_git(env=base_env, home=tmp))
            self.assertEqual(ephemeral["status"], "ok")
            self.assertEqual(ephemeral["name"], "Ephemeral Dev")
            self.assertEqual(ephemeral["email"], "ada@example.com")
            self.assertFalse(ephemeral["persisted"])
            self.assertEqual(ephemeral["detail_code"], "git_identity_ephemeral")

            # 5. Environment override
            env_override = asyncio.run(
                probe_git(
                    env={
                        **base_env,
                        "GIT_AUTHOR_NAME": "Env Author",
                        "GIT_AUTHOR_EMAIL": "env@example.com",
                    },
                    home=tmp,
                )
            )
            self.assertEqual(env_override["status"], "ok")
            self.assertEqual(env_override["name"], "Env Author")
            self.assertEqual(env_override["email"], "env@example.com")

            # 6. Running inside a local Git repo must NOT shadow global identity (cwd="/")
            repo_dir = Path(tmp) / "some-repo"
            (repo_dir / ".git").mkdir(parents=True)
            _write_file(
                repo_dir / ".git" / "config",
                "[core]\n\trepositoryformatversion = 0\n[user]\n\tname = Repo Shadow\n\temail = shadow@repo.local\n",
            )
            dot_gitconfig.unlink()
            prev_cwd = os.getcwd()
            try:
                os.chdir(repo_dir)
                from_repo = asyncio.run(probe_git(env=base_env, home=tmp))
            finally:
                os.chdir(prev_cwd)
            self.assertEqual(from_repo["status"], "ok")
            self.assertEqual(from_repo["name"], "Ada Lovelace")
            self.assertEqual(from_repo["email"], "ada@example.com")
            self.assertTrue(from_repo["persisted"])


class TestProbeDocker(unittest.TestCase):
    def test_unmounted_non_socket_and_external_host(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = asyncio.run(
                probe_docker(
                    env={"DOCKER_HOST": f"unix://{tmp}/missing.sock"},
                )
            )
            self.assertEqual(missing["status"], "unmounted")
            self.assertEqual(missing["detail_code"], "socket_not_mounted")

            regular = Path(tmp) / "not-a-sock"
            regular.write_text("hi", encoding="utf-8")
            not_sock = asyncio.run(
                probe_docker(env={"DOCKER_HOST": f"unix://{regular}"})
            )
            self.assertEqual(not_sock["status"], "error")
            self.assertEqual(not_sock["detail_code"], "not_a_socket")

            external = asyncio.run(
                probe_docker(env={"DOCKER_HOST": "tcp://10.0.0.9:2375"})
            )
            self.assertEqual(external["status"], "external_host")
            self.assertEqual(external["detail_code"], "external_docker_host")

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_unix_socket_ping_ok_and_refused(self) -> None:
        async def scenario() -> None:
            # Keep Unix socket path short (< 104 bytes on Linux)
            with tempfile.TemporaryDirectory(prefix="hg-dkr-") as tmp:
                sock_path = os.path.join(tmp, "docker.sock")
                ping_hits: list[str] = []

                async def ping_handler(request: web.Request) -> web.Response:
                    ping_hits.append(request.path)
                    return web.Response(
                        text="OK",
                        headers={"Api-Version": "1.56", "Ostype": "linux"},
                    )

                app = web.Application()
                app.router.add_get("/_ping", ping_handler)
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.UnixSite(runner, sock_path)
                await site.start()
                try:
                    ok = await probe_docker(
                        env={"DOCKER_HOST": f"unix://{sock_path}"}
                    )
                    self.assertEqual(ok["status"], "ok")
                    self.assertEqual(ok["api_version"], "1.56")
                    self.assertEqual(ok["os_type"], "linux")
                    self.assertEqual(ping_hits, ["/_ping"])
                finally:
                    await runner.cleanup()

                # Create a bound but unlistening/stale socket -> unreachable
                stale_path = os.path.join(tmp, "stale.sock")
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.bind(stale_path)
                s.close()
                stale_res = await probe_docker(
                    env={"DOCKER_HOST": f"unix://{stale_path}"}
                )
                self.assertEqual(stale_res["status"], "unreachable")

        asyncio.run(scenario())


class TestStatusServiceAndHttpApi(unittest.TestCase):
    def test_concurrent_fault_isolation_ttl_cache_single_flight_and_refresh(self) -> None:
        async def scenario() -> None:
            now_mono = [100.0]
            call_counts = {"agy": 0, "postgres": 0, "gh": 0, "git": 0, "docker": 0}

            async def slow_ok(name: str, extra: dict[str, object]) -> dict[str, object]:
                call_counts[name] += 1
                await asyncio.sleep(0.05)
                return {"status": "ok", **extra}

            async def failing_probe() -> dict[str, object]:
                call_counts["docker"] += 1
                await asyncio.sleep(0.05)
                raise RuntimeError("boom_should_never_leak_secret_token")

            service = StatusService(
                probes={
                    "agy": lambda: slow_ok("agy", {"mode": "oauth"}),
                    "postgres": lambda: slow_ok("postgres", {"host": "postgres"}),
                    "gh": lambda: slow_ok("gh", {"source": "hosts.yml"}),
                    "git": lambda: slow_ok("git", {"persisted": True}),
                    "docker": failing_probe,
                },
                ttl_seconds=STATUS_CACHE_TTL_SECONDS,
                clock=lambda: now_mono[0],
            )

            # Single-flight + concurrency: two simultaneous callers run probes only once
            t0 = time.monotonic()
            r1, r2 = await asyncio.gather(service.get_status(), service.get_status())
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 0.22, "probes should run concurrently, not serially")
            self.assertEqual(r1, r2)
            self.assertEqual(call_counts, {k: 1 for k in call_counts})
            self.assertTrue(r1["required_ready"])
            # Fault isolation: docker failed cleanly without leaking exception message
            self.assertEqual(r1["checks"]["docker"]["status"], "error")
            self.assertEqual(r1["checks"]["docker"]["detail_code"], "probe_exception")
            self.assertNotIn("boom_should_never_leak", json.dumps(r1))

            # Within 5s TTL -> cached
            now_mono[0] = 104.9
            await service.get_status()
            self.assertEqual(call_counts["agy"], 1)

            # ?refresh=1 bypasses TTL cache immediately
            await service.get_status(refresh=True)
            self.assertEqual(call_counts["agy"], 2)

            # After 5s TTL expires -> re-probes
            now_mono[0] = 110.0
            await service.get_status()
            self.assertEqual(call_counts["agy"], 3)

        asyncio.run(scenario())

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_http_api_status_auth_caching_refresh_and_methods(self) -> None:
        self.assertTrue(is_status_api_path("/api/status"))
        self.assertTrue(is_status_api_path("/api/status?refresh=1"))
        self.assertFalse(is_status_api_path("/api/status/extra"))

        async def scenario() -> None:
            previous_pw = os.environ.get("TTYD_PASSWORD")
            os.environ["TTYD_PASSWORD"] = "status-pass"
            try:
                spec = importlib.util.spec_from_file_location(
                    "terminal_router_status_http_test",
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

            hits = 0

            async def ok_probe(payload: dict[str, object]) -> dict[str, object]:
                nonlocal hits
                hits += 1
                return dict(payload)

            service = StatusService(
                probes={
                    "agy": lambda: ok_probe(
                        {"status": "ok", "mode": "oauth", "detail_code": "oauth_configured"}
                    ),
                    "postgres": lambda: ok_probe(
                        {
                            "status": "ok",
                            "host": "postgres",
                            "port": 5432,
                            "database": "holygravity",
                            "detail_code": "pg_accepting",
                        }
                    ),
                    "gh": lambda: ok_probe(
                        {
                            "status": "unconfigured",
                            "source": "hosts.yml",
                            "hosts": [],
                            "user": None,
                            "detail_code": "hosts_yml_missing",
                        }
                    ),
                    "git": lambda: ok_probe(
                        {
                            "status": "placeholder",
                            "name": "HolyGravity User",
                            "email": "mdmt@scigrad.com",
                            "persisted": True,
                            "detail_code": "git_identity_placeholder",
                        }
                    ),
                    "docker": lambda: ok_probe(
                        {
                            "status": "unmounted",
                            "api_version": None,
                            "detail_code": "socket_not_mounted",
                        }
                    ),
                },
                ttl_seconds=5.0,
            )

            cfg = RouterConfig(password=b"status-pass")
            app = router_mod.create_app(cfg, status_service=service)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
            base_url = f"http://127.0.0.1:{port}"
            auth = {"Authorization": _basic_header("status-pass")}

            try:
                async with ClientSession() as client:
                    # Unauthenticated -> 401
                    async with client.get(base_url + "/api/status") as resp:
                        self.assertEqual(resp.status, 401)
                        self.assertEqual(
                            resp.headers.get("WWW-Authenticate"),
                            'Basic realm="holygravity"',
                        )

                    # Authenticated GET -> 200 JSON, cached
                    async with client.get(base_url + "/api/status", headers=auth) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                        data = await resp.json()
                        self.assertTrue(data["required_ready"])
                        self.assertEqual(
                            set(data["checks"].keys()),
                            {"agy", "postgres", "gh", "git", "docker"},
                        )
                    self.assertEqual(hits, 5)

                    # Second call hits TTL cache
                    async with client.get(base_url + "/api/status", headers=auth) as resp:
                        self.assertEqual(resp.status, 200)
                    self.assertEqual(hits, 5)

                    # ?refresh=1 bypasses cache
                    async with client.get(
                        base_url + "/api/status?refresh=1", headers=auth
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                    self.assertEqual(hits, 10)

                    # HEAD -> 200 empty; POST -> 405
                    async with client.head(base_url + "/api/status", headers=auth) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(await resp.read(), b"")
                    async with client.post(base_url + "/api/status", headers=auth) as resp:
                        self.assertEqual(resp.status, 405)
                        self.assertEqual(resp.headers.get("Allow"), "GET, HEAD")
            finally:
                await runner.cleanup()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
