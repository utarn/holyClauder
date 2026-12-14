#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — Compose contract smoke check
#
# Verifies the single Compose surface without touching the normal `holyclauder`
# project:
#   - `docker compose -f docker-compose.yml config -q` validates
#   - services are exactly holyclauder, pgadmin, and postgres
#   - the browser mode passes through with an empty default and a local
#     override renders into the container environment
#   - terminal/web/SSH/Postgres/dev ports, bind mounts, named volumes, active
#     environment, restart policies, shm_size, bridge network, extra_hosts,
#     depends_on, and healthchecks match the contract
#   - pgAdmin is internal-only, pinned, and wired for the /database route
#   - every published port is loopback-only; no host networking, SYS_ADMIN,
#     SYS_PTRACE, seccomp=unconfined, cap_add, security_opt, or privileged on
#     any service
#   - no real secret is committed in the Compose file or .env.example
#   - real reachability: a separate Compose project starts from a temporary
#     copy, a dev server runs inside the container, the host fetches a sentinel
#     over http://127.0.0.1:<port>/, `psql` queries the companion `postgres`,
#     and the authenticated /database route reaches pgAdmin.
#
# Build the image first, then run with a 4-vCPU cap:
#   taskset -c 0-3 docker buildx build --platform linux/amd64 \
#     --resource cpu-quota=400000 --resource cpu-period=100000 \
#     --load -t holyclauder:local .
#   taskset -c 0-3 tests/compose_contract_smoke.sh
#
# Every container, network, port mapping, and temporary directory created here
# is removed on exit.
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/docker-compose.yml"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"
IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
SERVICE="holyclauder"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-smoke-$(date +%s)-$$-$$}"

# Host identity: match the container dev user to the invoking user so the
# temporary bind mounts stay host-owned and clean up without permission errors.
PUID="${PUID:-$(id -u)}"
PGID="${PGID:-$(id -g)}"

# Separate project name: the normal `holyclauder` project is never touched.
REACH_PROJECT="${HOLYCLAUDER_REACH_PROJECT:-holyclauder-reach-$$}"
REACH_PORT="${HOLYCLAUDER_REACH_TERMINAL_PORT:-17687}"
# Host side of the dev-app mapping. Defaults to the documented 8000; override
# only to avoid a conflict on the host (the container always serves on 8000).
REACH_DEV_PORT="${HOLYCLAUDER_REACHABILITY_PORT:-8000}"
CONTAINER_DEV_PORT=8000
REACH_CONTAINER_NAME="holyclauder-reach-$$"
REACH_BROWSER_PORT="${HOLYCLAUDER_REACH_BROWSER_PORT:-17688}"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-compose.XXXXXX")"
EMPTY_ENV="$TMP_ROOT/empty.env"
CONFIG_JSON="$TMP_ROOT/config.json"
REACH_DIR="$TMP_ROOT/reach"
REACH_FILE="$REACH_DIR/docker-compose.yml"
REACH_CONTAINER_ID=""
TOUCHED_REACH=0

: > "$EMPTY_ENV"
mkdir -p "$REACH_DIR/workspace" "$REACH_DIR/agent" "$REACH_DIR/terminal" \
    "$REACH_DIR/gh" "$REACH_DIR/glab" "$REACH_DIR/bdata" "$REACH_DIR/git" \
    "$REACH_DIR/browser"

run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

# The temp copy lives outside the repo, so the wrapper entrypoint mount is
# pointed at the repository explicitly. Volume overrides are absolute too.
reach_compose() {
    run_capped env \
        TTYD_PASSWORD="$PASSWORD" \
        PUID="$PUID" \
        PGID="$PGID" \
        HOLYCLAUDER_IMAGE="$IMAGE" \
        HOLYCLAUDER_CONTAINER_NAME="$REACH_CONTAINER_NAME" \
        HOLYCLAUDER_WORKSPACE_HOST_PATH="$REACH_DIR/workspace" \
        HOLYCLAUDER_TERMINAL_PORT="$REACH_PORT" \
        HOLYCLAUDER_BROWSER_PORT="$REACH_BROWSER_PORT" \
        HOLYCLAUDER_BROWSER_ENABLED=0 \
        HOLYCLAUDER_PUBLISHED_PORTS="${REACH_DEV_PORT}:${CONTAINER_DEV_PORT}" \
        HOLYCLAUDER_WORKSPACE="$REACH_DIR/workspace" \
        HOLYCLAUDER_CLAUDE_DIR="$REACH_DIR/agent" \
        HOLYCLAUDER_TERMINAL_STATE="$REACH_DIR/terminal" \
        HOLYCLAUDER_GH_CONFIG_DIR="$REACH_DIR/gh" \
        HOLYCLAUDER_GLAB_CONFIG_DIR="$REACH_DIR/glab" \
        HOLYCLAUDER_BDATA_CONFIG_DIR="$REACH_DIR/bdata" \
        HOLYCLAUDER_GIT_CONFIG_DIR="$REACH_DIR/git" \
        HOLYCLAUDER_BROWSER_PROFILE_DIR="$REACH_DIR/browser" \
        HOLYCLAUDER_PGADMIN_ENTRYPOINT="$REPO_ROOT/scripts/pgadmin-entrypoint.sh" \
        docker compose --project-directory "$REACH_DIR" \
        -p "$REACH_PROJECT" -f "$REACH_FILE" "$@"
}

fail() {
    printf '[compose-contract] FAIL: %s\n' "$*" >&2
    if [ "$TOUCHED_REACH" = "1" ] && [ -f "$REACH_FILE" ]; then
        printf '[compose-contract] --- reachability compose logs ---\n' >&2
        reach_compose logs --no-color --tail 100 >&2 || true
    fi
    exit 1
}

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [ -n "$REACH_CONTAINER_ID" ]; then
        docker rm -f "$REACH_CONTAINER_ID" >/dev/null 2>&1 || true
    fi
    if [ "$TOUCHED_REACH" = "1" ] && [ -f "$REACH_FILE" ]; then
        reach_compose down --volumes --remove-orphans >/dev/null 2>&1 || true
    fi
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

# ------------------------------------------------------------------------------
# Deterministic `config` resolution: unset every overridable value and ignore
# any local .env, so the assertions see the documented defaults.
# ------------------------------------------------------------------------------
compose_config() {
    local -a browser_mode_env=()
    if [ -n "${HOLYCLAUDER_COMPOSE_BROWSER_MODE:-}" ]; then
        browser_mode_env+=(
            "HOLYCLAUDER_BROWSER_MODE=${HOLYCLAUDER_COMPOSE_BROWSER_MODE}"
        )
    fi
    run_capped env \
        -u HOLYCLAUDER_WORKSPACE \
        -u HOLYCLAUDER_CLAUDE_DIR \
        -u HOLYCLAUDER_TERMINAL_STATE \
        -u HOLYCLAUDER_GH_CONFIG_DIR \
        -u HOLYCLAUDER_GLAB_CONFIG_DIR \
        -u HOLYCLAUDER_BDATA_CONFIG_DIR \
        -u HOLYCLAUDER_GIT_CONFIG_DIR \
        -u HOLYCLAUDER_DOCKER_SOCKET \
        -u HOLYCLAUDER_TERMINAL_PORT \
        -u HOLYCLAUDER_BROWSER_PORT \
        -u HOLYCLAUDER_BROWSER_MODE \
        -u HOLYCLAUDER_BROWSER_ENABLED \
        -u HOLYCLAUDER_BROWSER_CONTAINER_PORT \
        -u HOLYCLAUDER_BROWSER_PICKER_PORT \
        -u HOLYCLAUDER_BROWSER_NOVNC_PORT \
        -u HOLYCLAUDER_BROWSER_VNC_PORT \
        -u HOLYCLAUDER_BROWSER_CDP_PORT \
        -u HOLYCLAUDER_BROWSER_DISPLAY \
        -u HOLYCLAUDER_BROWSER_RESOLUTION \
        -u HOLYCLAUDER_BROWSER_PROFILE_DIR \
        -u HOLYCLAUDER_BROWSER_DOWNLOAD_DIR \
        -u HOLYCLAUDER_WEB_PORT \
        -u HOLYCLAUDER_SSH_PORT \
        -u HOLYCLAUDER_PUBLISHED_PORTS \
        -u HOLYCLAUDER_UPLOAD_TTL_DAYS \
        -u HOLYCLAUDER_IMAGE \
        -u HOLYCLAUDER_CONTAINER_NAME \
        -u HOLYCLAUDER_WORKSPACE_HOST_PATH \
        -u HOLYCLAUDER_POSTGRES_IMAGE \
        -u HOLYCLAUDER_POSTGRES_CONTAINER_NAME \
        -u HOLYCLAUDER_POSTGRES_PORT \
        -u HOLYCLAUDER_PGADMIN_IMAGE \
        -u HOLYCLAUDER_PGADMIN_CONTAINER_NAME \
        -u HOLYCLAUDER_PGADMIN_ENTRYPOINT \
        -u PGADMIN_DEFAULT_EMAIL \
        -u POSTGRES_USER -u POSTGRES_PASSWORD -u POSTGRES_DB \
        -u PUID -u PGID -u TZ -u NODE_OPTIONS \
        TTYD_PASSWORD=dummy \
        "${browser_mode_env[@]}" \
        docker compose --project-directory "$REPO_ROOT" --env-file "$EMPTY_ENV" \
        -f "$COMPOSE_FILE" "$@"
}

# ------------------------------------------------------------------------------
# 1. The file validates exactly as documented (run from the repo root).
# ------------------------------------------------------------------------------
validate_file() {
    printf '[compose-contract] config -q %s\n' "${COMPOSE_FILE#"$REPO_ROOT"/}"
    (
        cd "$REPO_ROOT"
        run_capped env TTYD_PASSWORD=dummy \
            docker compose -f "$COMPOSE_FILE" config -q
    ) || fail "docker compose -f ${COMPOSE_FILE#"$REPO_ROOT"/} config -q failed"
    printf '[compose-contract] Compose file validates\n'
}

# ------------------------------------------------------------------------------
# 2. Resolve the file to JSON and assert the contract plus the security stance.
# ------------------------------------------------------------------------------
check_contract_and_security() {
    compose_config config --format json > "$CONFIG_JSON" \
        || fail "could not resolve ${COMPOSE_FILE#"$REPO_ROOT"/} to JSON"

    python3 - "$CONFIG_JSON" "$REPO_ROOT" <<'PY' \
        || fail "Compose contract or security assertion failed"
import json
import os
import sys

config_path, repo_root = sys.argv[1:3]
with open(config_path, encoding="utf-8") as handle:
    doc = json.load(handle)

errors = []


def error(message):
    errors.append(message)


services = doc.get("services") or {}
expected_services = ["holyclauder", "pgadmin", "postgres"]
if sorted(services) != expected_services:
    error(f"expected services {expected_services}, got {sorted(services)}")

hg = services.get("holyclauder") or {}
pg = services.get("postgres") or {}
pga = services.get("pgadmin") or {}


def norm_ports(service):
    return sorted(
        (
            port.get("host_ip"),
            str(port.get("published")),
            port.get("target"),
            port.get("protocol"),
        )
        for port in service.get("ports") or []
    )


def norm_volumes(service):
    return sorted(
        (volume.get("type"), volume.get("source"), volume.get("target"))
        for volume in service.get("volumes") or []
    )


def norm_extra_hosts(service):
    entries = service.get("extra_hosts") or []
    if isinstance(entries, dict):
        return sorted(f"{key}={value}" for key, value in entries.items())
    return sorted(entries)


def norm_env(service):
    return dict(service.get("environment") or {})


def norm_networks(service):
    nets = service.get("networks") or {}
    if isinstance(nets, dict):
        return sorted(nets.keys())
    return sorted(nets)


# --- Published ports (holyclauder) -------------------------------------------
dev_ports = [3000, 5173, 5174, 5175, 4321, 4322, 4323, 4173, 4174, 4175, 8000, 8001, 8002]
expected_ports = sorted(
    [
        ("127.0.0.1", "7681", 7681, "tcp"),
        ("127.0.0.1", "27683", 7684, "tcp"),
        ("127.0.0.1", "8080", 8080, "tcp"),
        ("127.0.0.1", "2222", 22, "tcp"),
    ]
    + [("127.0.0.1", str(port), port, "tcp") for port in dev_ports]
)
if norm_ports(hg) != expected_ports:
    error(f"holyclauder: expected the loopback terminal, browser, web, SSH, and thirteen dev ports, got {hg.get('ports')}")
for port in hg.get("ports") or []:
    if port.get("host_ip") != "127.0.0.1":
        error(f"holyclauder: published port is not loopback-only: {port}")

# --- Bind mounts and named volumes (holyclauder) -----------------------------
expected_volumes = {
    "/workspace": os.path.abspath(os.path.join(repo_root, "workspace")),
    "/home/dev/.claude": os.path.abspath(os.path.join(repo_root, "data", "claude")),
    "/home/dev/.local/state": os.path.abspath(os.path.join(repo_root, "data", "terminal")),
    "/home/dev/.config/gh": os.path.abspath(os.path.join(repo_root, "data", "gh")),
    "/home/dev/.config/glab-cli": os.path.abspath(os.path.join(repo_root, "data", "glab")),
    "/home/dev/.config/brightdata-cli": os.path.abspath(os.path.join(repo_root, "data", "bdata")),
    "/home/dev/.config/git": os.path.abspath(os.path.join(repo_root, "data", "git")),
    "/home/dev/.config/holyclauder/browser": os.path.abspath(os.path.join(repo_root, "data", "browser")),
    "/var/run/docker.sock": "/var/run/docker.sock",
}
expected_named_volumes = {}
by_target = {volume.get("target"): volume for volume in hg.get("volumes") or []}
if len(by_target) != len(expected_volumes) + len(expected_named_volumes):
    error(f"holyclauder: expected {len(expected_volumes) + len(expected_named_volumes)} volumes, got {len(by_target)}")
for target, source in expected_volumes.items():
    volume = by_target.get(target)
    if volume is None:
        error(f"holyclauder: missing bind mount for {target}")
        continue
    if volume.get("type") != "bind":
        error(f"holyclauder: {target} is {volume.get('type')!r}, expected bind")
    if volume.get("source") != source:
        error(f"holyclauder: {target} source {volume.get('source')!r}, expected default {source!r}")
for target, source in expected_named_volumes.items():
    volume = by_target.get(target)
    if volume is None:
        error(f"holyclauder: missing named volume for {target}")
        continue
    if volume.get("type") != "volume":
        error(f"holyclauder: {target} is {volume.get('type')!r}, expected volume")
    if volume.get("source") != source:
        error(f"holyclauder: {target} source {volume.get('source')!r}, expected named volume {source!r}")

# --- Active environment (holyclauder) ----------------------------------------
required_env = {
    "TTYD_PASSWORD": "dummy",
    "TZ": "UTC",
    "PUID": "1000",
    "PGID": "1000",
    "HOLYCLAUDER_CONTAINER_NAME": "holyclauder",
    "HOLYCLAUDER_WORKSPACE_HOST_PATH": "",
    "NODE_OPTIONS": "",
    "DISABLE_AUTOUPDATER": "1",
    "CLAUDE_CONFIG_DIR": "/home/dev/.claude",
    "CLAUDE_CODE_PLUGIN_SEED_DIR": "/usr/local/share/holyclauder/plugins",
    "CLAUDE_CODE_PLUGIN_PREFER_HTTPS": "1",
    "HOLYCLAUDER_PUBLISHED_PORTS": "3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002",
    "HOLYCLAUDER_UPLOAD_TTL_DAYS": "7",
    "HOLYCLAUDER_BROWSER_MODE": "",
    "HOLYCLAUDER_BROWSER_ENABLED": "1",
    "HOLYCLAUDER_BROWSER_PORT": "27683",
    "HOLYCLAUDER_BROWSER_CONTAINER_PORT": "7684",
    "HOLYCLAUDER_BROWSER_PICKER_PORT": "7685",
    "HOLYCLAUDER_BROWSER_NOVNC_PORT": "6080",
    "HOLYCLAUDER_BROWSER_VNC_PORT": "5900",
    "HOLYCLAUDER_BROWSER_CDP_PORT": "9222",
    "HOLYCLAUDER_BROWSER_DISPLAY": ":99",
    "HOLYCLAUDER_BROWSER_RESOLUTION": "1440x900x24",
    "HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR": "/home/dev/.config/holyclauder/browser",
    "HOLYCLAUDER_BROWSER_DOWNLOAD_DIR": "/workspace/.downloads",
    "PGHOST": "postgres",
    "PGPORT": "5432",
    "PGUSER": "holyclauder",
    "PGPASSWORD": "holyclauder-dev",
    "PGDATABASE": "holyclauder",
    "DATABASE_URL": "postgresql://holyclauder:holyclauder-dev@postgres:5432/holyclauder",
}
env = norm_env(hg)
for key, value in required_env.items():
    if env.get(key) != value:
        error(f"holyclauder: environment {key}={env.get(key)!r}, expected {value!r}")

# --- Identity / lifecycle / networking (holyclauder) -------------------------
if hg.get("restart") != "unless-stopped":
    error(f"holyclauder: restart is {hg.get('restart')!r}, expected 'unless-stopped'")
if norm_networks(hg) != ["holyclauder", "holyclauder-preview"]:
    error(f"holyclauder: networks={norm_networks(hg)}, expected ['holyclauder', 'holyclauder-preview']")
dep_pg = (hg.get("depends_on") or {}).get("postgres") or {}
if dep_pg.get("condition") != "service_healthy":
    error(f"holyclauder: must depend on postgres with condition=service_healthy, got {dep_pg!r}")
def norm_shm(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value
if norm_shm(hg.get("shm_size")) != 2 * 1024 ** 3:
    error(f"holyclauder: shm_size is {hg.get('shm_size')!r}, expected 2g")
if hg.get("hostname") != "holyclauder":
    error("holyclauder: hostname must be holyclauder")
if "host.docker.internal=host-gateway" not in norm_extra_hosts(hg):
    error("holyclauder: host.docker.internal host-gateway mapping is missing")

# --- Companion PostgreSQL service -------------------------------------------
required_pg_env = {
    "TZ": "UTC",
    "POSTGRES_USER": "holyclauder",
    "POSTGRES_PASSWORD": "holyclauder-dev",
    "POSTGRES_DB": "holyclauder",
}
if pg.get("image") != "postgres:19.0-trixie":
    error(f"postgres: image is {pg.get('image')!r}, expected 'postgres:19.0-trixie'")
if pg.get("container_name") != "holyclauder-postgres":
    error(f"postgres: container_name is {pg.get('container_name')!r}")
if pg.get("hostname") != "postgres":
    error(f"postgres: hostname is {pg.get('hostname')!r}")
if pg.get("restart") != "unless-stopped":
    error(f"postgres: restart is {pg.get('restart')!r}")
if norm_shm(pg.get("shm_size")) != 256 * 1024 ** 2:
    error(f"postgres: shm_size is {pg.get('shm_size')!r}, expected 256m")
if norm_networks(pg) != ["holyclauder"]:
    error(f"postgres: networks={norm_networks(pg)}")
if norm_ports(pg) != [("127.0.0.1", "5432", 5432, "tcp")]:
    error(f"postgres: ports={norm_ports(pg)}")
if norm_volumes(pg) != [("volume", "postgres_data", "/var/lib/postgresql")]:
    error(f"postgres: must mount postgres_data:/var/lib/postgresql (PG 18+ layout), got {norm_volumes(pg)}")
pg_env = norm_env(pg)
for key, value in required_pg_env.items():
    if pg_env.get(key) != value:
        error(f"postgres: environment {key}={pg_env.get(key)!r}, expected {value!r}")
hc_test = " ".join((pg.get("healthcheck") or {}).get("test") or [])
if "pg_isready" not in hc_test:
    error(f"postgres: healthcheck must run pg_isready, got {hc_test!r}")

# --- pgAdmin service ---------------------------------------------------------
if pga.get("image") != "dpage/pgadmin4:9.19.0":
    error(f"pgadmin: image is {pga.get('image')!r}, expected 'dpage/pgadmin4:9.19.0'")
if pga.get("container_name") != "holyclauder-pgadmin":
    error(f"pgadmin: container_name is {pga.get('container_name')!r}")
if pga.get("hostname") != "pgadmin":
    error(f"pgadmin: hostname is {pga.get('hostname')!r}")
if pga.get("restart") != "unless-stopped":
    error(f"pgadmin: restart is {pga.get('restart')!r}")
if norm_networks(pga) != ["holyclauder"]:
    error(f"pgadmin: networks={norm_networks(pga)}")
if pga.get("ports"):
    error(f"pgadmin: must not publish a host port, got {pga.get('ports')}")
pga_dep = (pga.get("depends_on") or {}).get("postgres") or {}
if pga_dep.get("condition") != "service_healthy":
    error(f"pgadmin: must depend on postgres with condition=service_healthy, got {pga_dep!r}")
if pga.get("entrypoint") != ["/bin/sh", "/usr/local/bin/pgadmin-entrypoint.sh"]:
    error(f"pgadmin: unexpected entrypoint {pga.get('entrypoint')!r}")
pga_by_target = {volume.get("target"): volume for volume in pga.get("volumes") or []}
if len(pga_by_target) != 2:
    error(f"pgadmin: expected 2 volumes, got {len(pga_by_target)}")
volume = pga_by_target.get("/var/lib/pgadmin")
if not volume or volume.get("type") != "volume" or volume.get("source") != "pgadmin_data":
    error(f"pgadmin: /var/lib/pgadmin must be the pgadmin_data named volume, got {volume!r}")
volume = pga_by_target.get("/usr/local/bin/pgadmin-entrypoint.sh")
expected_entrypoint = os.path.join(repo_root, "scripts", "pgadmin-entrypoint.sh")
if not volume or volume.get("type") != "bind" or volume.get("source") != expected_entrypoint:
    error(f"pgadmin: wrapper entrypoint mount is {volume!r}, expected bind from {expected_entrypoint}")
pga_env = norm_env(pga)
required_pga_env = {
    "TZ": "UTC",
    "PGADMIN_DEFAULT_EMAIL": "mdmt@scigrad.com",
    "PGADMIN_DEFAULT_PASSWORD": "dummy",
    "PGADMIN_DISABLE_POSTFIX": "1",
    "PGADMIN_REPLACE_SERVERS_ON_STARTUP": "True",
    "PGADMIN_SERVER_JSON_FILE": "/var/lib/pgadmin/servers.json",
    "SCRIPT_NAME": "/database",
    "POSTGRES_USER": "holyclauder",
    "POSTGRES_PASSWORD": "holyclauder-dev",
    "POSTGRES_DB": "holyclauder",
}
for key, value in required_pga_env.items():
    if pga_env.get(key) != value:
        error(f"pgadmin: environment {key}={pga_env.get(key)!r}, expected {value!r}")
pga_hc = " ".join((pga.get("healthcheck") or {}).get("test") or [])
if "/database/misc/ping" not in pga_hc or "PING" not in pga_hc:
    error(f"pgadmin: healthcheck must probe /database/misc/ping, got {pga_hc!r}")

# --- Top-level bridge networks and named volumes -----------------------------
network = (doc.get("networks") or {}).get("holyclauder") or {}
if network.get("driver") != "bridge":
    error(f"top-level network holyclauder driver is {network.get('driver')!r}, expected 'bridge'")
preview_network = (doc.get("networks") or {}).get("holyclauder-preview") or {}
if preview_network.get("driver") != "bridge":
    error(f"top-level network holyclauder-preview driver is {preview_network.get('driver')!r}, expected 'bridge'")
if "holyclauder-preview" in norm_networks(pg):
    error("postgres: must never attach to holyclauder-preview (ADR-0002)")
if "holyclauder-preview" in norm_networks(pga):
    error("pgadmin: must never attach to holyclauder-preview (ADR-0002)")
for name in ("postgres_data", "pgadmin_data"):
    if name not in (doc.get("volumes") or {}):
        error(f"top-level named volume {name} is missing")

# --- Forbidden security posture (all services) -------------------------------
raw = json.dumps(doc)
for forbidden in ("SYS_ADMIN", "SYS_PTRACE", "seccomp=unconfined"):
    if forbidden in raw:
        error(f"forbidden security setting present in resolved config: {forbidden}")
# The Antigravity/Gemini era is gone. These variables (and the legacy agent
# directory) must not reappear anywhere in the resolved surface.
for forbidden_env in (
    "CLAUDE_ADC_AUTH",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "HOLYCLAUDER_AGENT_DIR",
):
    if forbidden_env in raw:
        error(f"legacy Antigravity/Gemini setting present in resolved config: {forbidden_env}")
for svc_name, service in services.items():
    for port in service.get("ports") or []:
        if port.get("host_ip") != "127.0.0.1":
            error(f"{svc_name}: published port is not loopback-only: {port}")
        if port.get("target") == 22 and (
            port.get("host_ip") != "127.0.0.1"
            or str(port.get("published")) != "2222"
        ):
            error(f"{svc_name}: SSH must only be published as 127.0.0.1:2222:22, got {port}")
    if service.get("cap_add"):
        error(f"{svc_name}: cap_add must be absent, got {service.get('cap_add')}")
    if service.get("cap_drop"):
        error(f"{svc_name}: unexpected cap_drop {service.get('cap_drop')}")
    if service.get("security_opt"):
        error(f"{svc_name}: security_opt must be absent, got {service.get('security_opt')}")
    if service.get("privileged"):
        error(f"{svc_name}: privileged must not be set")
    if service.get("network_mode") == "host":
        error(f"{svc_name}: host networking is forbidden")
    for volume in service.get("volumes") or []:
        if volume.get("target") == "/dev/shm":
            error(f"{svc_name}: do not bind-mount /dev/shm; use shm_size instead")

if errors:
    for message in errors:
        print(f"[compose-contract] config error: {message}", file=sys.stderr)
    sys.exit(1)

print(
    "[compose-contract] contract: services=holyclauder+pgadmin+postgres "
    "terminal=127.0.0.1:7681->7681 web=127.0.0.1:8080->8080 "
    "postgres=127.0.0.1:5432->5432 /database->pgadmin:80 "
    "mounts=8(holyclauder)+pgadmin_data(named) "
    "networks=holyclauder+holyclauder-preview "
    f"env={len(required_env)} keys postgres=19.0-trixie pgadmin=9.19.0"
)
print(
    "[compose-contract] security: loopback-only ports, pgAdmin internal-only, "
    "no cap_add/security_opt/privileged, no SYS_ADMIN/SYS_PTRACE/seccomp=unconfined, "
    "no host networking"
)
PY
}

# ------------------------------------------------------------------------------
# 2b. A non-empty HOLYCLAUDER_BROWSER_MODE reaches the container environment
#     while the legacy alias is still preserved.
# ------------------------------------------------------------------------------
check_browser_mode_override() {
    local local_json="$TMP_ROOT/config-local.json"
    HOLYCLAUDER_COMPOSE_BROWSER_MODE=local compose_config config --format json \
        > "$local_json" \
        || fail "could not render the Compose file with HOLYCLAUDER_BROWSER_MODE=local"
    python3 - "$local_json" <<'PY' \
        || fail "browser-mode Compose render assertion failed"
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    doc = json.load(handle)
env = (doc.get("services") or {}).get("holyclauder", {}).get("environment") or {}
if env.get("HOLYCLAUDER_BROWSER_MODE") != "local":
    print(
        "[compose-contract] config error: HOLYCLAUDER_BROWSER_MODE="
        f"{env.get('HOLYCLAUDER_BROWSER_MODE')!r}, expected 'local'",
        file=sys.stderr,
    )
    sys.exit(1)
if env.get("HOLYCLAUDER_BROWSER_ENABLED") != "1":
    print(
        "[compose-contract] config error: the legacy "
        "HOLYCLAUDER_BROWSER_ENABLED entry must stay present",
        file=sys.stderr,
    )
    sys.exit(1)
print(
    "[compose-contract] browser mode render: "
    "HOLYCLAUDER_BROWSER_MODE=local with legacy alias preserved"
)
PY
}

# ------------------------------------------------------------------------------
# 3. The thirteen dev-app ports, the web port, SSH, and the Postgres host port
#    are all published on loopback by default.
# ------------------------------------------------------------------------------
check_dev_ports() {
    local pattern
    local -a active=(
        '127\.0\.0\.1:3000:3000'
        '127\.0\.0\.1:5173:5173' '127\.0\.0\.1:5174:5174' '127\.0\.0\.1:5175:5175'
        '127\.0\.0\.1:4321:4321' '127\.0\.0\.1:4322:4322' '127\.0\.0\.1:4323:4323'
        '127\.0\.0\.1:4173:4173' '127\.0\.0\.1:4174:4174' '127\.0\.0\.1:4175:4175'
        '127\.0\.0\.1:8000:8000' '127\.0\.0\.1:8001:8001' '127\.0\.0\.1:8002:8002'
    )
    for pattern in "${active[@]}"; do
        grep -Eq "^[[:space:]]*-[[:space:]]*\"${pattern}\"" "$COMPOSE_FILE" \
            || fail "missing the active '${pattern}' mapping"
    done
    grep -Eq '^[[:space:]]*-[[:space:]]*"127\.0\.0\.1:\$\{HOLYCLAUDER_WEB_PORT:-8080\}:\$\{HOLYCLAUDER_WEB_PORT:-8080\}"' "$COMPOSE_FILE" \
        || fail "must publish the active HOLYCLAUDER_WEB_PORT mapping"
    grep -Eq '^[[:space:]]*-[[:space:]]*"127\.0\.0\.1:\$\{HOLYCLAUDER_POSTGRES_PORT:-5432\}:5432"' "$COMPOSE_FILE" \
        || fail "must publish the active HOLYCLAUDER_POSTGRES_PORT mapping"
    grep -Eq '^[[:space:]]*-[[:space:]]*"127\.0\.0\.1:\$\{HOLYCLAUDER_SSH_PORT:-2222\}:22"' "$COMPOSE_FILE" \
        || fail "must publish SSH on loopback with an overridable HOLYCLAUDER_SSH_PORT"
    grep -Eq '^[[:space:]]*-[[:space:]]*"127\.0\.0\.1:\$\{HOLYCLAUDER_BROWSER_PORT:-27683\}:\$\{HOLYCLAUDER_BROWSER_CONTAINER_PORT:-7684\}"' "$COMPOSE_FILE" \
        || fail "must publish the authenticated browser surface on loopback"
    printf '[compose-contract] publishes the dev ports plus web, SSH, Postgres, and browser mappings\n'
}

# ------------------------------------------------------------------------------
# 4. Required override variables and the pgAdmin route markers are present.
# ------------------------------------------------------------------------------
check_annotations() {
    local marker
    local -a markers=(
        'HOLYCLAUDER_TERMINAL_PORT'
        'HOLYCLAUDER_BROWSER_MODE'
        'HOLYCLAUDER_BROWSER_ENABLED'
        'HOLYCLAUDER_BROWSER_PORT'
        'HOLYCLAUDER_BROWSER_CONTAINER_PORT'
        'HOLYCLAUDER_BROWSER_PICKER_PORT'
        'HOLYCLAUDER_BROWSER_NOVNC_PORT'
        'HOLYCLAUDER_BROWSER_VNC_PORT'
        'HOLYCLAUDER_BROWSER_CDP_PORT'
        'HOLYCLAUDER_BROWSER_PROFILE_DIR'
        'HOLYCLAUDER_BROWSER_DOWNLOAD_DIR'
        'HOLYCLAUDER_BROWSER_RESOLUTION'
        'HOLYCLAUDER_WEB_PORT'
        'HOLYCLAUDER_CONTAINER_NAME'
        'HOLYCLAUDER_WORKSPACE_HOST_PATH'
        'HOLYCLAUDER_PUBLISHED_PORTS'
        'HOLYCLAUDER_UPLOAD_TTL_DAYS'
        'HOLYCLAUDER_WORKSPACE'
        'HOLYCLAUDER_CLAUDE_DIR'
        'HOLYCLAUDER_TERMINAL_STATE'
        'HOLYCLAUDER_GH_CONFIG_DIR'
        'HOLYCLAUDER_GLAB_CONFIG_DIR'
        'HOLYCLAUDER_BDATA_CONFIG_DIR'
        'HOLYCLAUDER_GIT_CONFIG_DIR'
        'HOLYCLAUDER_DOCKER_SOCKET'
        '/var/run/docker.sock'
        'HOLYCLAUDER_IMAGE'
        'HOLYCLAUDER_POSTGRES_IMAGE'
        'HOLYCLAUDER_POSTGRES_CONTAINER_NAME'
        'HOLYCLAUDER_POSTGRES_PORT'
        'HOLYCLAUDER_PGADMIN_IMAGE'
        'HOLYCLAUDER_PGADMIN_CONTAINER_NAME'
        'HOLYCLAUDER_PGADMIN_ENTRYPOINT'
        'PGADMIN_DEFAULT_EMAIL'
        'PGADMIN_SERVER_JSON_FILE'
        'SCRIPT_NAME'
        'X-Script-Name'
        '/database'
        'pgadmin_data'
        'pgadmin-entrypoint.sh'
        'POSTGRES_USER'
        'POSTGRES_PASSWORD'
        'POSTGRES_DB'
        'DATABASE_URL'
        '/var/lib/postgresql'
        'pg_isready'
        'TTYD_PASSWORD'
        'ANTHROPIC_AUTH_TOKEN'
        'CLAUDE_CONFIG_DIR'
        'CLAUDE_CODE_PLUGIN_SEED_DIR'
        'CLAUDE_CODE_PLUGIN_PREFER_HTTPS'
        'HOLYCLAUDER_CLAUDE_DIR'
        'host.docker.internal'
        'host-gateway'
        'holyclauder-preview'
        'shm_size'
        'network_mode'
        'SYS_ADMIN'
        'SYS_PTRACE'
        'seccomp=unconfined'
        '--no-sandbox'
        '--disable-dev-shm-usage'
        'request-review'
        'reverse proxy'
    )
    for marker in "${markers[@]}"; do
        grep -Fq -- "$marker" "$COMPOSE_FILE" \
            || fail "docker-compose.yml is missing the '${marker}' annotation"
    done
    printf '[compose-contract] Compose file carries %s annotation markers\n' "${#markers[@]}"
}

# ------------------------------------------------------------------------------
# 5. No real secret is committed in the Compose file or .env.example.
# ------------------------------------------------------------------------------
check_no_committed_secrets() {
    python3 - "$COMPOSE_FILE" "$REPO_ROOT/.env.example" <<'PY' \
        || fail "a committed file appears to contain a real secret"
import re
import sys

errors = []
patterns = {
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"AKIA[0-9A-Z]{16}"),
}

for path in sys.argv[1:]:
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    for name, pattern in patterns.items():
        if pattern.search(text):
            errors.append(f"{path}: looks like it contains a {name}")

env_example = sys.argv[2]
allowed_placeholders = {
    # `mdmt` is the documented public default, not a real secret.
    "TTYD_PASSWORD": {"", "replace-with-a-long-random-password", "mdmt"},
    "POSTGRES_PASSWORD": {"", "replace-with-a-postgres-password"},
    "ANTHROPIC_AUTH_TOKEN": {""},
}
forbidden_keys = {"CLAUDE_ADC_AUTH", "GOOGLE_APPLICATION_CREDENTIALS", "HOLYCLAUDER_AGENT_DIR"}
with open(env_example, encoding="utf-8") as handle:
    for number, line in enumerate(handle, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"([A-Z0-9_]+)=(.*)$", stripped)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if key in forbidden_keys:
            errors.append(f"{env_example}:{number}: legacy setting {key} must not be present")
            continue
        allowed = allowed_placeholders.get(key)
        if allowed is not None and value not in allowed:
            errors.append(f"{env_example}:{number}: {key} has a non-placeholder value")

if errors:
    for message in errors:
        print(f"[compose-contract] secret error: {message}", file=sys.stderr)
    sys.exit(1)
print("[compose-contract] no real secret found in the Compose file or .env.example")
PY
}

# ------------------------------------------------------------------------------
# 6. Real reachability: use the already-active 8000 mapping in a temp copy,
#    serve from the container, fetch a sentinel over the host's loopback, query
#    Postgres, and reach pgAdmin through the authenticated /database route.
# ------------------------------------------------------------------------------
port_in_use() {
    python3 - "$1" <<'PY'
import socket
import sys

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    sock.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(0)  # occupied
finally:
    sock.close()
sys.exit(1)  # free
PY
}

check_reachability() {
    local sentinel sentinel_body deadline running body pg_probe ports_rule docker_probe port
    local unauth db_code
    sentinel="reachability-sentinel-$$.txt"
    sentinel_body="holyclauder-reachability-ok-$$"

    if port_in_use "$REACH_DEV_PORT"; then
        fail "host port ${REACH_DEV_PORT} is already in use; free it or set HOLYCLAUDER_REACHABILITY_PORT"
    fi
    if port_in_use "$REACH_PORT"; then
        fail "host port ${REACH_PORT} is already in use; set HOLYCLAUDER_REACH_TERMINAL_PORT"
    fi
    if port_in_use "$REACH_BROWSER_PORT"; then
        fail "host port ${REACH_BROWSER_PORT} is already in use; set HOLYCLAUDER_REACH_BROWSER_PORT"
    fi

    cp "$COMPOSE_FILE" "$REACH_FILE"
    grep -Eq '^[[:space:]]*- "127\.0\.0\.1:8000:8000"' "$REACH_FILE" \
        || fail "the 8000 mapping must be active in docker-compose.yml"
    for port in 3000 5173 5174 5175 4321 4322 4323 4173 4174 4175 8001 8002; do
        sed -E -i \
            "s|^([[:space:]]*)- \"127\\.0\\.0\\.1:${port}:${port}\"|\\1# - \"127.0.0.1:${port}:${port}\"|" \
            "$REACH_FILE"
    done
    sed -E -i \
        's|^([[:space:]]*)- "127\.0\.0\.1:\$\{HOLYCLAUDER_SSH_PORT:-2222\}:22"|\1# - "127.0.0.1:${HOLYCLAUDER_SSH_PORT:-2222}:22"|' \
        "$REACH_FILE"
    # shellcheck disable=SC2016  # ${...} stays literal for Compose substitution
    sed -E -i \
        's|^([[:space:]]*)- "127\.0\.0\.1:\$\{HOLYCLAUDER_WEB_PORT:-8080\}:\$\{HOLYCLAUDER_WEB_PORT:-8080\}"|\1# - "127.0.0.1:${HOLYCLAUDER_WEB_PORT:-8080}:${HOLYCLAUDER_WEB_PORT:-8080}"|' \
        "$REACH_FILE"
    # shellcheck disable=SC2016  # ${...} stays literal for Compose substitution
    sed -E -i \
        '/^  postgres:/,/^  pgadmin:/ { s|^([[:space:]]*)ports:|\1# ports:|; s|^([[:space:]]*)- "127\.0\.0\.1:\$\{HOLYCLAUDER_POSTGRES_PORT:-5432\}:5432"|\1# - "127.0.0.1:${HOLYCLAUDER_POSTGRES_PORT:-5432}:5432"| }' \
        "$REACH_FILE"
    if [ "$REACH_DEV_PORT" != "8000" ]; then
        sed -E -i \
            "s|127\\.0\\.0\\.1:8000:8000|127.0.0.1:${REACH_DEV_PORT}:8000|" \
            "$REACH_FILE"
    fi

    printf 'holyclauder-reachability-ok-%s\n' "$$" \
        > "$REACH_DIR/workspace/$sentinel" \
        || fail "could not write the host workspace sentinel"

    TOUCHED_REACH=1
    printf '[compose-contract] reachability: project=%s terminal=%s browser=%s dev=%s:%s\n' \
        "$REACH_PROJECT" "$REACH_PORT" "$REACH_BROWSER_PORT" "$REACH_DEV_PORT" "$CONTAINER_DEV_PORT"
    reach_compose up -d --no-build || fail "reachability compose up failed"

    REACH_CONTAINER_ID="$(reach_compose ps -q "$SERVICE")"
    [ -n "$REACH_CONTAINER_ID" ] || fail "reachability compose did not start a container"

    deadline=$((SECONDS + TIMEOUT))
    while :; do
        running="$(docker inspect -f '{{.State.Running}}' "$REACH_CONTAINER_ID" 2>/dev/null || echo false)"
        [ "$running" = "true" ] || fail "reachability container exited before it was ready"
        if [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:${REACH_PORT}/" || true)" = "401" ]; then
            break
        fi
        [ "$SECONDS" -lt "$deadline" ] || fail "reachability container did not become ready within ${TIMEOUT}s"
        sleep 1
    done

    docker exec -d -u dev -w /workspace -e HOME=/home/dev "$REACH_CONTAINER_ID" \
        python3 -m http.server "$CONTAINER_DEV_PORT" --bind 0.0.0.0 \
        || fail "could not start the in-container dev server"

    deadline=$((SECONDS + TIMEOUT))
    body=""
    while :; do
        body="$(curl -fsS --max-time 3 \
            "http://127.0.0.1:${REACH_DEV_PORT}/${sentinel}" 2>/dev/null || true)"
        if [ -n "$body" ]; then
            break
        fi
        running="$(docker inspect -f '{{.State.Running}}' "$REACH_CONTAINER_ID" 2>/dev/null || echo false)"
        [ "$running" = "true" ] || fail "reachability container exited while waiting for the dev server"
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "host could not reach the in-container dev server on 127.0.0.1:${REACH_DEV_PORT} within ${TIMEOUT}s"
        sleep 1
    done
    case "$body" in
        *"$sentinel_body"*) ;;
        *) fail "sentinel response over 127.0.0.1:${REACH_DEV_PORT} had unexpected content: ${body}" ;;
    esac
    printf '[compose-contract] host curl http://127.0.0.1:%s/%s -> %s\n' \
        "$REACH_DEV_PORT" "$sentinel" "$sentinel_body"

    pg_probe="$(docker exec -u dev -e HOME=/home/dev "$REACH_CONTAINER_ID" \
        psql -Atqc "SELECT current_database() || ':' || current_user || ':ok'" 2>&1 || true)"
    [ "$pg_probe" = "holyclauder:holyclauder:ok" ] \
        || fail "psql connectivity from holyclauder to postgres failed: ${pg_probe}"
    printf '[compose-contract] postgres connectivity: %s\n' "$pg_probe"

    # The current Claude contract ships the published-port policy as the
    # system-wide managed rule, and Compose passes the mapping list through
    # HOLYCLAUDER_PUBLISHED_PORTS. (The old per-user
    # ~/.claude/config/rules/holyclauder-ports.md file is gone.)
    ports_rule="$(docker exec -u dev -e HOME=/home/dev "$REACH_CONTAINER_ID" \
        cat /etc/claude-code/CLAUDE.md 2>&1 || true)"
    printf '%s\n' "$ports_rule" | grep -Fq '## Published dev-server ports' \
        || fail "managed CLAUDE.md is missing the Published dev-server ports section: ${ports_rule}"
    ports_env="$(docker exec -u dev -e HOME=/home/dev "$REACH_CONTAINER_ID" \
        printenv HOLYCLAUDER_PUBLISHED_PORTS 2>&1 | tr -d '\r' || true)"
    [ "$ports_env" = "${REACH_DEV_PORT}:${CONTAINER_DEV_PORT}" ] \
        || fail "HOLYCLAUDER_PUBLISHED_PORTS is '${ports_env}', expected '${REACH_DEV_PORT}:${CONTAINER_DEV_PORT}'"
    printf '[compose-contract] managed ports rule verified: %s->%s\n' \
        "$REACH_DEV_PORT" "$CONTAINER_DEV_PORT"

    docker_probe="$(docker exec -u dev -e HOME=/home/dev "$REACH_CONTAINER_ID" \
        docker version --format '{{.Client.Version}}/{{.Server.Version}}' 2>&1 || true)"
    printf '%s\n' "$docker_probe" | grep -Eq '^[0-9]+\.[0-9]+.*/[0-9]+\.[0-9]+' \
        || fail "in-container docker socket access as dev failed: ${docker_probe}"
    printf '[compose-contract] in-container docker access: %s\n' "$docker_probe"

    # The router must reject unauthenticated /database and proxy authenticated
    # requests to pgAdmin. pgAdmin can take a while on first boot.
    deadline=$((SECONDS + TIMEOUT))
    while :; do
        unauth="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
            "http://127.0.0.1:${REACH_PORT}/database/" || true)"
        [ "$unauth" = "401" ] \
            || fail "unauthenticated /database returned ${unauth:-none}, expected 401"
        db_code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
            -u ":${PASSWORD}" "http://127.0.0.1:${REACH_PORT}/database/" || true)"
        case "$db_code" in
            200 | 302 | 303) break ;;
        esac
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "/database did not respond within ${TIMEOUT}s (last HTTP ${db_code:-none})"
        sleep 2
    done
    printf '[compose-contract] /database: unauthenticated=401 authenticated=%s\n' "$db_code"

    reach_compose down --volumes --remove-orphans >/dev/null 2>&1 || true
    REACH_CONTAINER_ID=""
    TOUCHED_REACH=0
    printf '[compose-contract] reachability PASS: dev server, postgres, and /database are reachable\n'
}

# ------------------------------------------------------------------------------
# Run.
# ------------------------------------------------------------------------------
docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || fail "image '$IMAGE' not found; build it first (see tests/compose_contract_smoke.sh header)"

printf '[compose-contract] image=%s PUID=%s PGID=%s\n' "$IMAGE" "$PUID" "$PGID"

validate_file
check_contract_and_security
check_browser_mode_override
check_dev_ports
check_annotations
check_no_committed_secrets
check_reachability

printf '[compose-contract] PASS: config=one-file services=holyclauder+pgadmin+postgres ports=terminal+thirteen-dev+web+ssh+postgres database=/database->pgadmin security=loopback+internal-pgadmin+nocaps reachability=host-127.0.0.1:%s\n' \
    "$REACH_DEV_PORT"
