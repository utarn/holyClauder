"""Read-only, offline-safe local status probes for the First-Run Status Checklist.

Every probe runs concurrently with fault isolation, makes zero external network
calls, never spawns ``agy`` or ``gh``, never places credentials in subprocess
``argv``, and emits only structured non-secret metadata.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import stat
import time
from typing import Any
from urllib.parse import unquote, urlparse

try:
    import yaml
except ImportError:  # pragma: no cover - pyyaml is pinned in runtime image
    yaml = None  # type: ignore[assignment]

try:
    import aiohttp
except ImportError:  # pragma: no cover - aiohttp is pinned in runtime image
    aiohttp = None  # type: ignore[assignment]

STATUS_CACHE_TTL_SECONDS = 5.0
PG_SSL_REQUEST = b"\x00\x00\x00\x08\x04\xd2\x16\x2f"
DEFAULT_DOCKER_SOCKET = "/var/run/docker.sock"

GIT_PLACEHOLDER_NAMES = frozenset({"HolyGravity User"})
GIT_PLACEHOLDER_EMAILS = frozenset({"mdmt@scigrad.com"})

ProbeFunc = Callable[[], Awaitable[dict[str, Any]]]


def _resolve_env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def _resolve_home(env: Mapping[str, str], home: str | Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    env_home = (env.get("HOME") or "").strip()
    if env_home:
        return Path(env_home)
    return Path.home()


async def _terminate_subprocess(proc: asyncio.subprocess.Process) -> None:
    """Kill and reap a timed-out subprocess so no zombie remains."""
    try:
        proc.kill()
    except ProcessLookupError:
        pass
    try:
        await proc.wait()
    except ProcessLookupError:
        pass


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _read_json_object(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read a JSON file expecting a dict root.

    Returns ``(data, error_kind)`` where ``error_kind`` is ``None`` on success,
    ``"missing"`` if the file does not exist, or ``"invalid"`` on permission,
    I/O, decode, or structure errors.
    """
    try:
        if not path.exists():
            return None, "missing"
        if not path.is_file():
            return None, "invalid"
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, "missing"
    except (OSError, UnicodeDecodeError):
        return None, "invalid"

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None, "invalid"

    if not isinstance(parsed, dict):
        return None, "invalid"
    return parsed, None


async def probe_agy(
    *,
    env: Mapping[str, str] | None = None,
    home: str | Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Inspect ``agy`` authentication state in pure Python without spawning ``agy``."""
    source_env = _resolve_env(env)
    home_dir = _resolve_home(source_env, home)
    agy_dir = home_dir / ".gemini" / "antigravity-cli"
    settings_path = agy_dir / "settings.json"
    token_path = agy_dir / "antigravity-oauth-token"

    settings, _settings_err = _read_json_object(settings_path)
    model_provider: str | None = None
    if settings is not None and _is_nonempty_str(settings.get("modelProvider")):
        model_provider = str(settings["modelProvider"]).strip()

    has_gemini_api_key = _is_nonempty_str(source_env.get("GEMINI_API_KEY"))

    # Mode A: Gemini API key (requires both modelProvider == "gemini" AND GEMINI_API_KEY)
    if model_provider == "gemini":
        if has_gemini_api_key:
            return {
                "status": "ok",
                "mode": "gemini_api_key",
                "detail_code": "gemini_api_key_configured",
            }
        return {
            "status": "misconfigured",
            "mode": "gemini_api_key",
            "detail_code": "missing_gemini_api_key",
        }

    key_mismatch_warning = (
        "gemini_api_key_ignored_without_provider" if has_gemini_api_key else None
    )

    # Mode B: Application Default Credentials (AGY_ADC_AUTH=true)
    adc_enabled = (source_env.get("AGY_ADC_AUTH") or "").strip().lower() == "true"
    if adc_enabled:
        gac = (source_env.get("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
        if gac:
            adc_path = Path(gac)
        else:
            cloudsdk_config = (source_env.get("CLOUDSDK_CONFIG") or "").strip()
            if cloudsdk_config:
                adc_path = Path(cloudsdk_config) / "application_default_credentials.json"
            else:
                adc_path = (
                    home_dir
                    / ".config"
                    / "gcloud"
                    / "application_default_credentials.json"
                )

        adc_data, adc_err = _read_json_object(adc_path)
        if adc_err is None and adc_data is not None and _is_nonempty_str(adc_data.get("type")):
            result: dict[str, Any] = {
                "status": "ok",
                "mode": "adc",
                "detail_code": "adc_configured",
                "credential_type": str(adc_data["type"]).strip(),
            }
            if key_mismatch_warning:
                result["warning_code"] = key_mismatch_warning
            return result

        result = {
            "status": "misconfigured",
            "mode": "adc",
            "detail_code": "adc_credentials_missing_or_invalid",
        }
        if key_mismatch_warning:
            result["warning_code"] = key_mismatch_warning
        return result

    # Mode C: Interactive Google OAuth token file (default)
    try:
        st = token_path.stat()
    except FileNotFoundError:
        if has_gemini_api_key:
            return {
                "status": "misconfigured",
                "mode": "gemini_api_key",
                "detail_code": "gemini_api_key_ignored_without_provider",
            }
        return {
            "status": "unconfigured",
            "mode": "oauth",
            "detail_code": "token_missing",
        }
    except OSError:
        result = {
            "status": "corrupted",
            "mode": "oauth",
            "detail_code": "token_unreadable_or_invalid",
        }
        if key_mismatch_warning:
            result["warning_code"] = key_mismatch_warning
        return result

    if not stat.S_ISREG(st.st_mode):
        result = {
            "status": "corrupted",
            "mode": "oauth",
            "detail_code": "token_unreadable_or_invalid",
        }
        if key_mismatch_warning:
            result["warning_code"] = key_mismatch_warning
        return result

    permissions_ok = (stat.S_IMODE(st.st_mode) & 0o077) == 0

    token_data, token_err = _read_json_object(token_path)
    if token_err is not None or token_data is None:
        result = {
            "status": "corrupted",
            "mode": "oauth",
            "detail_code": "token_unreadable_or_invalid",
        }
        if key_mismatch_warning:
            result["warning_code"] = key_mismatch_warning
        return result

    token_obj = token_data.get("token")
    if token_obj is None or not isinstance(token_obj, dict):
        result = {
            "status": "corrupted",
            "mode": "oauth",
            "detail_code": "token_null_race",
        }
        if key_mismatch_warning:
            result["warning_code"] = key_mismatch_warning
        return result

    has_refresh = _is_nonempty_str(token_obj.get("refresh_token"))
    has_access = _is_nonempty_str(token_obj.get("access_token"))
    auth_method = (
        str(token_data["auth_method"]).strip()
        if _is_nonempty_str(token_data.get("auth_method"))
        else None
    )

    if has_refresh:
        # Short-lived access tokens expire ~1h after login; a non-empty
        # refresh_token lets agy refresh silently, so the token is healthy.
        status = "ok"
        detail_code = "oauth_configured"
    elif has_access:
        expiry_raw = token_obj.get("expiry")
        status = "ok"
        detail_code = "oauth_configured"
        if _is_nonempty_str(expiry_raw):
            try:
                expiry_dt = datetime.fromisoformat(str(expiry_raw).strip())
                if expiry_dt.tzinfo is None:
                    expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
                now_utc = now if now is not None else datetime.now(timezone.utc)
                if now_utc.tzinfo is None:
                    now_utc = now_utc.replace(tzinfo=timezone.utc)
                if expiry_dt <= now_utc:
                    status = "expired"
                    detail_code = "access_token_expired_no_refresh"
            except ValueError:
                pass
    else:
        status = "corrupted"
        detail_code = "token_empty"

    result = {
        "status": status,
        "mode": "oauth",
        "detail_code": detail_code,
        "permissions_ok": permissions_ok,
    }
    if not permissions_ok:
        result["permissions_warning"] = "permissions_too_open"
    if auth_method is not None:
        result["auth_method"] = auth_method
    if key_mismatch_warning:
        result["warning_code"] = key_mismatch_warning
    return result


def _is_enterprise_gh_host(host: str) -> bool:
    lowered = host.strip().lower()
    if not lowered:
        return False
    if lowered in ("github.com", "github.localhost"):
        return False
    if lowered.endswith(".ghe.com"):
        return False
    return True


def _has_gh_token(mapping: Any) -> bool:
    if not isinstance(mapping, dict):
        return False
    for key in ("oauth_token", "refreshable_oauth_token"):
        val = mapping.get(key)
        if isinstance(val, str) and val.strip():
            return True
        if isinstance(val, dict) and bool(val):
            return True
    return False


async def probe_gh(
    *,
    env: Mapping[str, str] | None = None,
    home: str | Path | None = None,
) -> dict[str, Any]:
    """Inspect GitHub CLI (``gh``) auth state offline without running ``gh auth status``."""
    source_env = _resolve_env(env)
    home_dir = _resolve_home(source_env, home)
    gh_host = (source_env.get("GH_HOST") or "").strip()
    enterprise = _is_enterprise_gh_host(gh_host)

    # Step 1: Environment tokens take precedence over hosts.yml.
    env_candidates = (
        ("GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
        if enterprise
        else ("GH_TOKEN", "GITHUB_TOKEN")
    )
    for var_name in env_candidates:
        if _is_nonempty_str(source_env.get(var_name)):
            return {
                "status": "ok",
                "source": "env",
                "env_var": var_name,
                "hosts": [gh_host or "github.com"],
                "user": None,
                "detail_code": "gh_env_token",
            }

    # Step 2: Resolve gh config dir and read hosts.yml.
    gh_config_dir = (source_env.get("GH_CONFIG_DIR") or "").strip()
    if gh_config_dir:
        config_dir = Path(gh_config_dir)
    else:
        xdg_config = (source_env.get("XDG_CONFIG_HOME") or "").strip()
        config_dir = (Path(xdg_config) / "gh") if xdg_config else (home_dir / ".config" / "gh")
    hosts_path = config_dir / "hosts.yml"

    try:
        if not hosts_path.exists():
            return {
                "status": "unconfigured",
                "source": "hosts.yml",
                "hosts": [],
                "user": None,
                "detail_code": "hosts_yml_missing",
            }
        if not hosts_path.is_file():
            return {
                "status": "corrupted",
                "source": "hosts.yml",
                "hosts": [],
                "user": None,
                "detail_code": "hosts_yml_invalid",
            }
        raw_text = hosts_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {
            "status": "unconfigured",
            "source": "hosts.yml",
            "hosts": [],
            "user": None,
            "detail_code": "hosts_yml_missing",
        }
    except (OSError, UnicodeDecodeError):
        return {
            "status": "corrupted",
            "source": "hosts.yml",
            "hosts": [],
            "user": None,
            "detail_code": "hosts_yml_invalid",
        }

    if not raw_text.strip():
        return {
            "status": "unconfigured",
            "source": "hosts.yml",
            "hosts": [],
            "user": None,
            "detail_code": "hosts_yml_empty",
        }

    if yaml is None:
        return {
            "status": "corrupted",
            "source": "hosts.yml",
            "hosts": [],
            "user": None,
            "detail_code": "yaml_unavailable",
        }

    try:
        parsed = yaml.safe_load(raw_text)
    except yaml.YAMLError:
        return {
            "status": "corrupted",
            "source": "hosts.yml",
            "hosts": [],
            "user": None,
            "detail_code": "hosts_yml_invalid",
        }

    if parsed is None:
        return {
            "status": "unconfigured",
            "source": "hosts.yml",
            "hosts": [],
            "user": None,
            "detail_code": "hosts_yml_empty",
        }
    if not isinstance(parsed, dict):
        return {
            "status": "corrupted",
            "source": "hosts.yml",
            "hosts": [],
            "user": None,
            "detail_code": "hosts_yml_invalid",
        }

    # Step 3: Order host entries (respecting GH_HOST when explicitly set).
    if gh_host:
        if gh_host not in parsed:
            return {
                "status": "unconfigured",
                "source": "hosts.yml",
                "hosts": [],
                "user": None,
                "detail_code": "gh_host_not_configured",
            }
        ordered_hosts = [gh_host]
    else:
        ordered_hosts = []
        if "github.com" in parsed:
            ordered_hosts.append("github.com")
        for host_key in parsed:
            if isinstance(host_key, str) and host_key not in ordered_hosts:
                ordered_hosts.append(host_key)

    ok_hosts: list[str] = []
    primary_user: str | None = None
    keyring_hosts: list[str] = []
    keyring_user: str | None = None

    for host_name in ordered_hosts:
        entry = parsed.get(host_name)
        if not isinstance(entry, dict):
            continue
        active_user = (
            str(entry["user"]).strip() if _is_nonempty_str(entry.get("user")) else None
        )
        users_map = entry.get("users") if isinstance(entry.get("users"), dict) else None

        token_found = False
        token_user = active_user

        if _has_gh_token(entry):
            token_found = True
        elif active_user and users_map and _has_gh_token(users_map.get(active_user)):
            token_found = True
        elif users_map:
            for uname, udata in users_map.items():
                if _has_gh_token(udata):
                    token_found = True
                    if token_user is None and _is_nonempty_str(uname):
                        token_user = str(uname).strip()
                    break

        if token_found:
            ok_hosts.append(host_name)
            if primary_user is None and token_user is not None:
                primary_user = token_user
        else:
            has_any_user = bool(active_user) or (
                users_map is not None and len(users_map) > 0
            )
            if has_any_user:
                keyring_hosts.append(host_name)
                if keyring_user is None:
                    if active_user is not None:
                        keyring_user = active_user
                    elif users_map:
                        for uname in users_map:
                            if _is_nonempty_str(uname):
                                keyring_user = str(uname).strip()
                                break

    if ok_hosts:
        return {
            "status": "ok",
            "source": "hosts.yml",
            "hosts": ok_hosts,
            "user": primary_user,
            "detail_code": "hosts_yml_configured",
        }
    if keyring_hosts:
        return {
            "status": "warning",
            "source": "hosts.yml",
            "hosts": keyring_hosts,
            "user": keyring_user,
            "detail_code": "keyring_token_unavailable",
        }
    return {
        "status": "unconfigured",
        "source": "hosts.yml",
        "hosts": [],
        "user": None,
        "detail_code": "hosts_yml_empty",
    }


async def _probe_postgres_sslrequest(
    host: str, port: int, database: str | None, timeout: float
) -> dict[str, Any]:
    """Zero-subprocess async TCP + 8-byte PostgreSQL SSLRequest probe."""
    tcp_timeout = min(timeout, 1.0)
    writer: asyncio.StreamWriter | None = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=tcp_timeout,
        )
        writer.write(PG_SSL_REQUEST)
        await asyncio.wait_for(writer.drain(), timeout=tcp_timeout)
        response = await asyncio.wait_for(reader.readexactly(1), timeout=tcp_timeout)
        if response in (b"S", b"N"):
            return {
                "status": "ok",
                "host": host,
                "port": port,
                "database": database,
                "detail_code": "pg_sslrequest_ok",
            }
        return {
            "status": "unreachable",
            "host": host,
            "port": port,
            "database": database,
            "detail_code": "pg_unexpected_response",
        }
    except (asyncio.TimeoutError, TimeoutError):
        return {
            "status": "timeout",
            "host": host,
            "port": port,
            "database": database,
            "detail_code": "pg_tcp_timeout",
        }
    except (OSError, asyncio.IncompleteReadError):
        return {
            "status": "unreachable",
            "host": host,
            "port": port,
            "database": database,
            "detail_code": "pg_unreachable",
        }
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass


async def probe_postgres(
    *,
    env: Mapping[str, str] | None = None,
    pg_isready_bin: str | None = None,
    timeout: float = 2.0,
) -> dict[str, Any]:
    """Probe companion PostgreSQL via ``pg_isready`` (env-only) or TCP ``SSLRequest``."""
    source_env = _resolve_env(env)
    pghost = (source_env.get("PGHOST") or "").strip()
    database_url = (source_env.get("DATABASE_URL") or "").strip()

    if not pghost and not database_url:
        return {
            "status": "unconfigured",
            "host": None,
            "port": None,
            "database": None,
            "detail_code": "postgres_unconfigured",
        }

    sub_env = dict(source_env)
    if pghost:
        host = pghost
        port_raw = (source_env.get("PGPORT") or "").strip() or "5432"
        try:
            port = int(port_raw)
            if not (1 <= port <= 65535):
                raise ValueError("port out of range")
        except ValueError:
            return {
                "status": "misconfigured",
                "host": host,
                "port": None,
                "database": (source_env.get("PGDATABASE") or "").strip() or None,
                "detail_code": "invalid_port",
            }
        database = (source_env.get("PGDATABASE") or "").strip() or None
    else:
        try:
            parsed = urlparse(database_url)
            scheme = (parsed.scheme or "").lower()
            if scheme not in ("postgres", "postgresql"):
                raise ValueError("unsupported scheme")
            if not parsed.hostname:
                raise ValueError("missing host")
            host = parsed.hostname
            port = parsed.port if parsed.port is not None else 5432
            if not (1 <= port <= 65535):
                raise ValueError("port out of range")
        except ValueError:
            return {
                "status": "misconfigured",
                "host": None,
                "port": None,
                "database": None,
                "detail_code": "invalid_database_url",
            }
        database = unquote(parsed.path.lstrip("/")) or None
        sub_env["PGHOST"] = host
        sub_env["PGPORT"] = str(port)
        if parsed.username is not None:
            sub_env["PGUSER"] = unquote(parsed.username)
        if parsed.password is not None:
            sub_env["PGPASSWORD"] = unquote(parsed.password)
        if database:
            sub_env["PGDATABASE"] = database

    binary = (
        pg_isready_bin
        if pg_isready_bin is not None
        else shutil.which("pg_isready")
    )
    if binary:
        try:
            proc = await asyncio.create_subprocess_exec(
                binary,
                "-q",
                "-t",
                "1",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env=sub_env,
            )
        except FileNotFoundError:
            return await _probe_postgres_sslrequest(host, port, database, timeout)
        except OSError:
            return {
                "status": "unreachable",
                "host": host,
                "port": port,
                "database": database,
                "detail_code": "pg_isready_exec_error",
            }

        try:
            rc = await asyncio.wait_for(proc.wait(), timeout=timeout)
        except (asyncio.TimeoutError, TimeoutError):
            await _terminate_subprocess(proc)
            return {
                "status": "timeout",
                "host": host,
                "port": port,
                "database": database,
                "detail_code": "pg_isready_timeout",
            }

        if rc == 0:
            return {
                "status": "ok",
                "host": host,
                "port": port,
                "database": database,
                "detail_code": "pg_accepting",
            }
        if rc == 1:
            return {
                "status": "starting",
                "host": host,
                "port": port,
                "database": database,
                "detail_code": "pg_rejecting",
            }
        if rc == 2:
            return {
                "status": "unreachable",
                "host": host,
                "port": port,
                "database": database,
                "detail_code": "pg_unreachable",
            }
        if rc == 3:
            return {
                "status": "misconfigured",
                "host": host,
                "port": port,
                "database": database,
                "detail_code": "pg_misconfigured",
            }
        return {
            "status": "unreachable",
            "host": host,
            "port": port,
            "database": database,
            "detail_code": "pg_error",
        }

    return await _probe_postgres_sslrequest(host, port, database, timeout)


def _is_origin_persisted(origin: str | None, persisted_git_dir: Path) -> bool:
    if not origin or not origin.startswith("file:"):
        return False
    file_path_str = origin[len("file:") :]
    if not file_path_str:
        return False
    try:
        resolved_origin = os.path.realpath(file_path_str)
        resolved_persisted = os.path.realpath(str(persisted_git_dir))
        return (
            os.path.commonpath([resolved_origin, resolved_persisted])
            == resolved_persisted
        )
    except ValueError:
        return False


def _parse_git_config_null_output(
    raw: bytes,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Parse ``git config --show-scope --show-origin --null --get-regexp`` output.

    Each record consists of three NUL-terminated fields:
    ``<scope>\0<origin>\0<key>\n<value>\0`` in precedence order (last wins).
    """
    if not raw:
        return None, None, None, None
    parts = raw.split(b"\x00")
    # Drop trailing empty segment after the final NUL delimiter.
    if parts and parts[-1] == b"":
        parts.pop()

    name: str | None = None
    name_origin: str | None = None
    email: str | None = None
    email_origin: str | None = None

    idx = 0
    while idx + 2 < len(parts):
        _scope = parts[idx].decode("utf-8", errors="replace")
        origin = parts[idx + 1].decode("utf-8", errors="replace")
        kv = parts[idx + 2].decode("utf-8", errors="replace")
        idx += 3

        key, sep, value = kv.partition("\n")
        if not sep:
            continue
        key_lower = key.strip().lower()
        val_clean = value.strip()
        if key_lower == "user.name" and val_clean:
            name = val_clean
            name_origin = origin
        elif key_lower == "user.email" and val_clean:
            email = val_clean
            email_origin = origin

    return name, name_origin, email, email_origin


async def probe_git(
    *,
    env: Mapping[str, str] | None = None,
    home: str | Path | None = None,
    git_bin: str = "git",
    timeout: float = 1.0,
) -> dict[str, Any]:
    """Inspect effective global Git identity from ``cwd='/'`` plus env overrides."""
    source_env = _resolve_env(env)
    home_dir = _resolve_home(source_env, home)
    xdg_config = (source_env.get("XDG_CONFIG_HOME") or "").strip()
    persisted_git_dir = (
        (Path(xdg_config) / "git") if xdg_config else (home_dir / ".config" / "git")
    )

    sub_env = dict(source_env)
    sub_env["HOME"] = str(home_dir)

    try:
        proc = await asyncio.create_subprocess_exec(
            git_bin,
            "config",
            "--show-scope",
            "--show-origin",
            "--null",
            "--get-regexp",
            r"^user\.(name|email)$",
            cwd="/",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=sub_env,
        )
    except FileNotFoundError:
        return {
            "status": "error",
            "name": None,
            "email": None,
            "persisted": False,
            "detail_code": "git_not_found",
        }
    except OSError:
        return {
            "status": "error",
            "name": None,
            "email": None,
            "persisted": False,
            "detail_code": "git_exec_error",
        }

    try:
        stdout, _stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (asyncio.TimeoutError, TimeoutError):
        await _terminate_subprocess(proc)
        return {
            "status": "error",
            "name": None,
            "email": None,
            "persisted": False,
            "detail_code": "git_timeout",
        }

    if proc.returncode not in (0, 1):
        return {
            "status": "error",
            "name": None,
            "email": None,
            "persisted": False,
            "detail_code": "git_config_error",
        }

    name, name_origin, email, email_origin = _parse_git_config_null_output(
        stdout if proc.returncode == 0 else b""
    )

    # Apply git-commit(1) author/committer environment overrides.
    env_name = (
        (source_env.get("GIT_AUTHOR_NAME") or "").strip()
        or (source_env.get("GIT_COMMITTER_NAME") or "").strip()
    )
    env_email = (
        (source_env.get("GIT_AUTHOR_EMAIL") or "").strip()
        or (source_env.get("GIT_COMMITTER_EMAIL") or "").strip()
        or (source_env.get("EMAIL") or "").strip()
    )
    if env_name:
        name = env_name
        name_origin = "env"
    if env_email:
        email = env_email
        email_origin = "env"

    if not name or not email:
        return {
            "status": "unconfigured",
            "name": name,
            "email": email,
            "persisted": False,
            "detail_code": "git_identity_missing",
        }

    persisted = _is_origin_persisted(
        name_origin, persisted_git_dir
    ) and _is_origin_persisted(email_origin, persisted_git_dir)

    if name in GIT_PLACEHOLDER_NAMES or email in GIT_PLACEHOLDER_EMAILS:
        return {
            "status": "placeholder",
            "name": name,
            "email": email,
            "persisted": persisted,
            "detail_code": "git_identity_placeholder",
        }

    return {
        "status": "ok",
        "name": name,
        "email": email,
        "persisted": persisted,
        "detail_code": "git_identity_ok" if persisted else "git_identity_ephemeral",
    }


async def probe_docker(
    *,
    env: Mapping[str, str] | None = None,
    default_socket: str = DEFAULT_DOCKER_SOCKET,
    timeout: float = 1.5,
) -> dict[str, Any]:
    """Check Docker socket pre-flight state and ping ``GET /_ping`` over Unix socket."""
    source_env = _resolve_env(env)
    docker_host = (source_env.get("DOCKER_HOST") or "").strip()

    if not docker_host:
        socket_path = default_socket
    elif docker_host.startswith("unix://"):
        socket_path = docker_host[len("unix://") :]
        if not socket_path:
            return {
                "status": "error",
                "api_version": None,
                "detail_code": "invalid_docker_host",
            }
    else:
        return {
            "status": "external_host",
            "api_version": None,
            "detail_code": "external_docker_host",
        }

    try:
        st = os.stat(socket_path)
    except FileNotFoundError:
        return {
            "status": "unmounted",
            "api_version": None,
            "detail_code": "socket_not_mounted",
        }
    except PermissionError:
        return {
            "status": "permission_denied",
            "api_version": None,
            "detail_code": "socket_permission_denied",
        }
    except OSError:
        return {
            "status": "unreachable",
            "api_version": None,
            "detail_code": "socket_stat_error",
        }

    if not stat.S_ISSOCK(st.st_mode):
        return {
            "status": "error",
            "api_version": None,
            "detail_code": "not_a_socket",
        }

    if not os.access(socket_path, os.R_OK | os.W_OK):
        return {
            "status": "permission_denied",
            "api_version": None,
            "detail_code": "socket_permission_denied",
        }

    if aiohttp is None:
        return {
            "status": "unreachable",
            "api_version": None,
            "detail_code": "aiohttp_unavailable",
        }

    connector = aiohttp.UnixConnector(path=socket_path, force_close=True)
    client_timeout = aiohttp.ClientTimeout(
        total=timeout,
        sock_connect=min(0.5, timeout),
        sock_read=min(1.0, timeout),
    )
    try:
        async with aiohttp.ClientSession(
            connector=connector, timeout=client_timeout
        ) as session:
            async with session.get("http://localhost/_ping") as resp:
                body = (await resp.text()).strip()
                if resp.status == 200 and body == "OK":
                    result: dict[str, Any] = {
                        "status": "ok",
                        "api_version": resp.headers.get("Api-Version"),
                        "detail_code": "docker_ok",
                    }
                    os_type = resp.headers.get("Ostype")
                    if os_type:
                        result["os_type"] = os_type
                    return result
                return {
                    "status": "unreachable",
                    "api_version": None,
                    "detail_code": "daemon_bad_response",
                }
    except PermissionError:
        return {
            "status": "permission_denied",
            "api_version": None,
            "detail_code": "socket_permission_denied",
        }
    except FileNotFoundError:
        return {
            "status": "unmounted",
            "api_version": None,
            "detail_code": "socket_not_mounted",
        }
    except aiohttp.ClientConnectorError as exc:
        if isinstance(exc.os_error, PermissionError):
            return {
                "status": "permission_denied",
                "api_version": None,
                "detail_code": "socket_permission_denied",
            }
        if isinstance(exc.os_error, FileNotFoundError):
            return {
                "status": "unmounted",
                "api_version": None,
                "detail_code": "socket_not_mounted",
            }
        return {
            "status": "unreachable",
            "api_version": None,
            "detail_code": "daemon_not_responding",
        }
    except (asyncio.TimeoutError, TimeoutError):
        return {
            "status": "timeout",
            "api_version": None,
            "detail_code": "daemon_ping_timeout",
        }
    except (aiohttp.ClientError, OSError):
        return {
            "status": "unreachable",
            "api_version": None,
            "detail_code": "daemon_not_responding",
        }


def default_probes() -> dict[str, ProbeFunc]:
    """Return the five default read-only probe callables."""
    return {
        "agy": probe_agy,
        "postgres": probe_postgres,
        "gh": probe_gh,
        "git": probe_git,
        "docker": probe_docker,
    }


class StatusService:
    """Concurrent status probe runner with TTL caching and single-flight locking."""

    def __init__(
        self,
        *,
        probes: Mapping[str, ProbeFunc] | None = None,
        ttl_seconds: float = STATUS_CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        now_utc: Callable[[], datetime] | None = None,
    ) -> None:
        self._probes: dict[str, ProbeFunc] = dict(
            default_probes() if probes is None else probes
        )
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._now_utc = now_utc or (lambda: datetime.now(timezone.utc))
        self._lock: asyncio.Lock | None = None
        self._cached_payload: dict[str, Any] | None = None
        self._cached_monotonic: float = 0.0

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def get_status(self, *, refresh: bool = False) -> dict[str, Any]:
        """Return aggregated status checks, using the TTL cache unless *refresh* is True."""
        async with self._get_lock():
            now_mono = self._clock()
            if (
                not refresh
                and self._cached_payload is not None
                and (now_mono - self._cached_monotonic) < self._ttl_seconds
            ):
                return self._cached_payload

            names = list(self._probes.keys())
            coros = [self._probes[name]() for name in names]
            results = await asyncio.gather(*coros, return_exceptions=True)

            checks: dict[str, dict[str, Any]] = {}
            for name, outcome in zip(names, results):
                if isinstance(outcome, BaseException):
                    if isinstance(outcome, asyncio.CancelledError):
                        raise outcome
                    checks[name] = {
                        "status": "error",
                        "detail_code": "probe_exception",
                    }
                elif isinstance(outcome, dict):
                    checks[name] = outcome
                else:
                    checks[name] = {
                        "status": "error",
                        "detail_code": "probe_invalid_result",
                    }

            required_ready = (
                checks.get("agy", {}).get("status") == "ok"
                and checks.get("postgres", {}).get("status") == "ok"
            )
            payload: dict[str, Any] = {
                "checked_at": self._now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "required_ready": required_ready,
                "checks": checks,
            }
            self._cached_payload = payload
            self._cached_monotonic = self._clock()
            return payload
