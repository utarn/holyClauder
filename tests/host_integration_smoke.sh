#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — host integration, ownership, and cross-platform smoke check
#
# Starts the already-built image via Compose and verifies:
#   - PUID/PGID remapping: files written to /workspace, ~/.claude and
#     ~/.local/state by the dev user are owned by the host PUID:PGID
#   - workspace/agent/terminal host paths are overridable and inspectable
#   - every user-facing process (both ttyd instances, router, tmux, claude, login
#     shell) runs as dev, never root
#   - every published port binds 127.0.0.1; no host networking, SYS_ADMIN,
#     SYS_PTRACE, or seccomp=unconfined in the resolved Compose config
#   - the authenticated /database route reaches pgAdmin and rejects anonymous
#     requests with 401
#   - eol=lf is enforced for Dockerfile/scripts/compose/s6 files and no tracked
#     file contains CRLF
#   - a simulated Windows checkout (core.autocrlf=true) keeps those files LF
#     and every shell script still parses with `bash -n`
#   - PUID=0/PGID=0 are rejected with a warning and the container still starts
#     as dev with a non-zero UID
#
# Build the image first, then run with a 4-vCPU cap:
#   taskset -c 0-3 docker buildx build --platform linux/amd64 \
#     --resource cpu-quota=400000 --resource cpu-period=100000 \
#     --load -t holyclauder:local .
#   taskset -c 0-3 tests/host_integration_smoke.sh
#
# Every container, network, and temporary directory created here is removed.
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${HOLYCLAUDER_COMPOSE_FILE:-$REPO_ROOT/docker-compose.yml}"
PROJECT="${HOLYCLAUDER_SMOKE_PROJECT:-holyclauder-host-$$}"
INVALID_PROJECT="${HOLYCLAUDER_INVALID_PROJECT:-holyclauder-host-invalid-$$}"
PORT="${HOLYCLAUDER_SMOKE_PORT:-17685}"
BROWSER_PORT="${HOLYCLAUDER_SMOKE_BROWSER_PORT:-17694}"
INVALID_PORT="${HOLYCLAUDER_INVALID_PORT:-17686}"
INVALID_BROWSER_PORT="${HOLYCLAUDER_INVALID_BROWSER_PORT:-17695}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-smoke-$(date +%s)-$$}"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"
IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
SERVICE="holyclauder"

HOST_UID="$(id -u)"
HOST_GID="$(id -g)"
PUID="${PUID:-$HOST_UID}"
PGID="${PGID:-$HOST_GID}"
MARKER="host-integration-$$"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-host.XXXXXX")"
WORKSPACE_DIR="$TMP_ROOT/workspace"
AGENT_DIR="$TMP_ROOT/agent"
TERMINAL_DIR="$TMP_ROOT/terminal"
GH_DIR="$TMP_ROOT/gh"
GLAB_DIR="$TMP_ROOT/glab"
BDATA_DIR="$TMP_ROOT/bdata"
BROWSER_DIR="$TMP_ROOT/browser"
INVALID_ROOT="$TMP_ROOT/invalid"
INVALID_WORKSPACE="$INVALID_ROOT/workspace"
INVALID_AGENT="$INVALID_ROOT/agent"
INVALID_TERMINAL="$INVALID_ROOT/terminal"
INVALID_GH="$INVALID_ROOT/gh"
INVALID_GLAB="$INVALID_ROOT/glab"
INVALID_BDATA="$INVALID_ROOT/bdata"
INVALID_BROWSER="$INVALID_ROOT/browser"
CONTAINER_ID=""
INVALID_CONTAINER_ID=""
mkdir -p "$WORKSPACE_DIR" "$AGENT_DIR" "$TERMINAL_DIR" \
    "$GH_DIR" "$GLAB_DIR" "$BDATA_DIR" "$BROWSER_DIR" \
    "$INVALID_WORKSPACE" "$INVALID_AGENT" "$INVALID_TERMINAL" \
    "$INVALID_GH" "$INVALID_GLAB" "$INVALID_BDATA" "$INVALID_BROWSER"

run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

# Each stack gets an explicit environment so switching between the normal and
# invalid-PUID stacks never leaks values into the other one.
main_compose() {
    run_capped env \
        TTYD_PASSWORD="$PASSWORD" \
        PUID="$PUID" \
        PGID="$PGID" \
        HOLYCLAUDER_TERMINAL_PORT="$PORT" \
        HOLYCLAUDER_WORKSPACE="$WORKSPACE_DIR" \
        HOLYCLAUDER_CLAUDE_DIR="$AGENT_DIR" \
        HOLYCLAUDER_TERMINAL_STATE="$TERMINAL_DIR" \
        HOLYCLAUDER_GH_CONFIG_DIR="$GH_DIR" \
        HOLYCLAUDER_GLAB_CONFIG_DIR="$GLAB_DIR" \
        HOLYCLAUDER_BDATA_CONFIG_DIR="$BDATA_DIR" \
        HOLYCLAUDER_BROWSER_PROFILE_DIR="$BROWSER_DIR" \
        HOLYCLAUDER_BROWSER_ENABLED=0 \
        HOLYCLAUDER_BROWSER_PORT="$BROWSER_PORT" \
        HOLYCLAUDER_CONTAINER_NAME="holyclauder-host-main-$$" \
        HOLYCLAUDER_IMAGE="$IMAGE" \
        docker compose -p "$PROJECT" -f "$COMPOSE_FILE" "$@"
}

invalid_compose() {
    run_capped env \
        TTYD_PASSWORD="$PASSWORD" \
        PUID=0 \
        PGID=0 \
        HOLYCLAUDER_TERMINAL_PORT="$INVALID_PORT" \
        HOLYCLAUDER_WORKSPACE="$INVALID_WORKSPACE" \
        HOLYCLAUDER_CLAUDE_DIR="$INVALID_AGENT" \
        HOLYCLAUDER_TERMINAL_STATE="$INVALID_TERMINAL" \
        HOLYCLAUDER_GH_CONFIG_DIR="$INVALID_GH" \
        HOLYCLAUDER_GLAB_CONFIG_DIR="$INVALID_GLAB" \
        HOLYCLAUDER_BDATA_CONFIG_DIR="$INVALID_BDATA" \
        HOLYCLAUDER_BROWSER_PROFILE_DIR="$INVALID_BROWSER" \
        HOLYCLAUDER_BROWSER_ENABLED=0 \
        HOLYCLAUDER_BROWSER_PORT="$INVALID_BROWSER_PORT" \
        HOLYCLAUDER_CONTAINER_NAME="holyclauder-host-invalid-$$" \
        HOLYCLAUDER_IMAGE="$IMAGE" \
        docker compose -p "$INVALID_PROJECT" -f "$COMPOSE_FILE" "$@"
}

dev_exec() {
    main_compose exec -T -u dev -e HOME=/home/dev "$SERVICE" "$@"
}

fail() {
    printf '[host-integration] FAIL: %s\n' "$*" >&2
    printf '[host-integration] --- main compose logs ---\n' >&2
    main_compose logs --no-color --tail 100 >&2 || true
    if [ -n "$INVALID_CONTAINER_ID" ]; then
        printf '[host-integration] --- invalid-PUID compose logs ---\n' >&2
        docker logs "$INVALID_CONTAINER_ID" >&2 || true
    fi
    exit 1
}

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [ -n "$CONTAINER_ID" ]; then
        docker exec -u dev "$CONTAINER_ID" pkill -f hc-ws-client.py >/dev/null 2>&1
        docker rm -f "$CONTAINER_ID" >/dev/null 2>&1
    fi
    if [ -n "$INVALID_CONTAINER_ID" ]; then
        # PUID=0 falls back to 1000; return the mount roots to the host user so
        # cleanup does not leave non-host-owned directories behind.
        docker exec -u 0 "$INVALID_CONTAINER_ID" chown -R "$HOST_UID:$HOST_GID" \
            /workspace /home/dev/.claude /home/dev/.local/state \
            /home/dev/.config/gh /home/dev/.config/glab-cli \
            /home/dev/.config/brightdata-cli >/dev/null 2>&1
        docker rm -f "$INVALID_CONTAINER_ID" >/dev/null 2>&1
    fi
    main_compose down --volumes --remove-orphans >/dev/null 2>&1
    invalid_compose down --volumes --remove-orphans >/dev/null 2>&1
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

wait_for_router() {
    local port="$1" name="$2" deadline code running
    deadline=$((SECONDS + TIMEOUT))
    while :; do
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
            "http://127.0.0.1:${port}/" || true)"
        if [ "$code" = "401" ] || [ "$code" = "403" ]; then
            return 0
        fi
        running="$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null || echo false)"
        [ "$running" = "true" ] || fail "container exited before the router responded"
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "router did not respond within ${TIMEOUT}s (last HTTP ${code:-none})"
        sleep 2
    done
}

check_database_route() {
    local deadline code unauth
    unauth="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
        "http://127.0.0.1:${PORT}/database/" || true)"
    [ "$unauth" = "401" ] \
        || fail "unauthenticated /database returned ${unauth:-none}, expected 401"
    deadline=$((SECONDS + TIMEOUT))
    while :; do
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
            -u ":${PASSWORD}" "http://127.0.0.1:${PORT}/database/" || true)"
        case "$code" in
            200 | 302 | 303) break ;;
        esac
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "/database did not respond within ${TIMEOUT}s (last HTTP ${code:-none})"
        sleep 2
    done
    printf '[host-integration] /database: unauthenticated=401 authenticated=%s\n' "$code"
}

# ------------------------------------------------------------------------------
# Resolved Compose config: loopback ports and security posture.
# ------------------------------------------------------------------------------
check_compose_config() {
    local config_json
    config_json="$(main_compose config --format json)"
    printf '%s' "$config_json" | python3 -c '
import json
import sys

cfg = json.load(sys.stdin)
svc = cfg["services"]["holyclauder"]
errors = []

ports = svc.get("ports") or []
if not ports:
    errors.append("no published ports in resolved config")
for port in ports:
    if port.get("host_ip") != "127.0.0.1":
        errors.append(f"published port is not loopback-only: {port}")

network_mode = svc.get("network_mode")
if network_mode == "host":
    errors.append("host networking is forbidden")
net_def = (cfg.get("networks") or {}).get("holyclauder") or {}
svc_nets = svc.get("networks") or {}
if "holyclauder" not in svc_nets or net_def.get("driver") != "bridge":
    errors.append(f"expected holyclauder bridge network, got svc_nets={svc_nets!r} net_def={net_def!r}")
for svc_name, service in (cfg.get("services") or {}).items():
    if service.get("network_mode") == "host":
        errors.append(f"{svc_name}: host networking is forbidden")
    if service.get("cap_add"):
        errors.append(f"{svc_name}: cap_add is forbidden: {service.get('cap_add')}")
    for port in service.get("ports") or []:
        if port.get("host_ip") != "127.0.0.1":
            errors.append(f"{svc_name}: published port is not loopback-only: {port}")

raw = json.dumps(cfg)
for forbidden in ("SYS_ADMIN", "SYS_PTRACE", "seccomp=unconfined"):
    if forbidden in raw:
        errors.append(f"forbidden security setting present: {forbidden}")

extra = svc.get("extra_hosts") or []
entries = [f"{key}={value}" for key, value in extra.items()] if isinstance(extra, dict) else list(extra)
if not any("host.docker.internal" in entry and "host-gateway" in entry for entry in entries):
    errors.append(f"host.docker.internal host-gateway mapping missing: {entries}")

if errors:
    for error in errors:
        print(f"[host-integration] config error: {error}", file=sys.stderr)
    sys.exit(1)
print(f"[host-integration] compose config: {len(ports)} loopback port(s), bridge network, host-gateway present")
' || fail "resolved Compose config violates loopback/security rules"
}

# ------------------------------------------------------------------------------
# Bind-mount paths: the three override directories are used verbatim.
# ------------------------------------------------------------------------------
check_mount_overrides() {
    local mounts_json
    mounts_json="$(docker inspect -f '{{json .Mounts}}' "$CONTAINER_ID")"
    python3 - "$mounts_json" "$WORKSPACE_DIR" "$AGENT_DIR" "$TERMINAL_DIR" \
        "$GH_DIR" "$GLAB_DIR" "$BDATA_DIR" <<'PY' \
        || fail "bind-mount sources do not match the HOLYCLAUDER_* overrides"
import json
import sys

mounts = json.loads(sys.argv[1])
expected = {
    "/workspace": sys.argv[2],
    "/home/dev/.claude": sys.argv[3],
    "/home/dev/.local/state": sys.argv[4],
    "/home/dev/.config/gh": sys.argv[5],
    "/home/dev/.config/glab-cli": sys.argv[6],
    "/home/dev/.config/brightdata-cli": sys.argv[7],
}
by_destination = {mount.get("Destination"): mount for mount in mounts}
for destination, source in expected.items():
    mount = by_destination.get(destination)
    if mount is None:
        sys.exit(f"missing bind mount for {destination}")
    if mount.get("Type") != "bind":
        sys.exit(f"{destination} is {mount.get('Type')}, expected bind")
    if mount.get("Source") != source:
        sys.exit(f"{destination} source is {mount.get('Source')}, expected {source}")
    print(f"[host-integration] mount {destination} <- {source}")
PY
}

# ------------------------------------------------------------------------------
# Ownership: write as dev inside each bind mount and check the host owner.
# ------------------------------------------------------------------------------
check_ownership() {
    local workspace_file="$WORKSPACE_DIR/$MARKER-workspace.txt"
    local agent_file="$AGENT_DIR/$MARKER-agent.txt"
    local terminal_file="$TERMINAL_DIR/$MARKER-terminal.txt"
    local gh_file="$GH_DIR/$MARKER-gh.txt"
    local glab_file="$GLAB_DIR/$MARKER-glab.txt"
    local bdata_file="$BDATA_DIR/$MARKER-bdata.txt"

    dev_exec sh -c "umask 0022; \
        printf '%s\n' '$MARKER' > /workspace/$MARKER-workspace.txt; \
        printf '%s\n' '$MARKER' > /home/dev/.claude/$MARKER-agent.txt; \
        printf '%s\n' '$MARKER' > /home/dev/.local/state/$MARKER-terminal.txt; \
        printf '%s\n' '$MARKER' > /home/dev/.config/gh/$MARKER-gh.txt; \
        printf '%s\n' '$MARKER' > /home/dev/.config/glab-cli/$MARKER-glab.txt; \
        printf '%s\n' '$MARKER' > /home/dev/.config/brightdata-cli/$MARKER-bdata.txt" \
        || fail "dev could not write into the bind mounts"

    verify_host_file "$workspace_file"
    verify_host_file "$agent_file"
    verify_host_file "$terminal_file"
    verify_host_file "$gh_file"
    verify_host_file "$glab_file"
    verify_host_file "$bdata_file"
}

verify_host_file() {
    local file="$1" owner mode
    [ -f "$file" ] || fail "expected host file is missing: $file"
    owner="$(stat -c '%u:%g' "$file")"
    mode="$(stat -c '%a' "$file")"
    [ "$owner" = "$PUID:$PGID" ] \
        || fail "host owner of ${file#"$TMP_ROOT"/} is $owner, expected $PUID:$PGID"
    [ "$mode" = "644" ] \
        || fail "host mode of ${file#"$TMP_ROOT"/} is $mode, expected 644 (umask 0022)"
    grep -qx "$MARKER" "$file" \
        || fail "unexpected content in ${file#"$TMP_ROOT"/}"
    printf '[host-integration] owner %-45s %s mode %s\n' \
        "${file#"$TMP_ROOT"/}" "$owner" "$mode"
}

# ------------------------------------------------------------------------------
# Identity and process ownership.
# ------------------------------------------------------------------------------
check_identity() {
    local who uid gid
    who="$(dev_exec whoami | tr -d '\r')"
    uid="$(dev_exec id -u | tr -d '\r')"
    gid="$(dev_exec id -g | tr -d '\r')"
    [ "$who" = "dev" ] || fail "whoami is '$who', expected dev"
    [ "$uid" = "$PUID" ] || fail "dev uid is $uid, expected PUID=$PUID"
    [ "$gid" = "$PGID" ] || fail "dev gid is $gid, expected PGID=$PGID"
    printf '[host-integration] identity whoami=%s uid=%s gid=%s\n' "$who" "$uid" "$gid"
}

start_websocket_clients() {
    main_compose exec -T -u dev -e HOME=/home/dev "$SERVICE" \
        tee /tmp/hc-ws-client.py >/dev/null <<'PY' || fail "could not install the WebSocket client"
import asyncio
import base64
import json
import os

import aiohttp

PASSWORD = os.environ["HG_PASSWORD"]
# ttyd's first JSON message carries the base64 credential it was started with
# (-c :PASSWORD), otherwise it closes the socket as unauthenticated.
TOKEN = base64.b64encode((":" + PASSWORD).encode()).decode()
ORIGIN = "http://127.0.0.1:7681"


async def hold(session: aiohttp.ClientSession, path: str) -> None:
    async with session.ws_connect(
        "ws://127.0.0.1:7681" + path,
        protocols=["tty"],
        headers={"Origin": ORIGIN},
    ) as socket:
        await socket.send_str(json.dumps({"columns": 80, "rows": 24, "AuthToken": TOKEN}))
        async for _message in socket:
            pass


async def main() -> None:
    authorization = aiohttp.encode_basic_auth("", PASSWORD)
    async with aiohttp.ClientSession(headers={"Authorization": authorization}) as session:
        await asyncio.gather(hold(session, "/shell"), hold(session, "/claude"))


asyncio.run(main())
PY

    # -d keeps the clients connected while the host polls process ownership.
    docker exec -d -u dev -e HOME=/home/dev -e HG_PASSWORD="$PASSWORD" \
        "$CONTAINER_ID" python3 /tmp/hc-ws-client.py \
        || fail "could not start the WebSocket client"
}

collect_process_owners() {
    local ps_comm ps_args
    ps_comm="$(dev_exec ps -eo uid=,comm= --no-headers | tr -d '\r')"
    ps_args="$(dev_exec ps -eo uid=,args= --no-headers | tr -d '\r')"
    TTYD_UIDS="$(printf '%s\n' "$ps_comm" | awk '$2 == "ttyd" { print $1 }')"
    CLAUDE_UIDS="$(printf '%s\n' "$ps_comm" | awk '$2 == "claude" { print $1 }')"
    TMUX_UIDS="$(printf '%s\n' "$ps_comm" | awk '$2 ~ /^tmux/ { print $1 }')"
    ROUTER_UIDS="$(printf '%s\n' "$ps_args" | grep '[t]erminal-router\.py' | awk '{ print $1 }' || true)"
    LOGIN_UIDS="$(printf '%s\n' "$ps_args" | grep -E '[b]ash -l$' | awk '{ print $1 }' || true)"
}

assert_dev_owned() {
    local label="$1" uids="$2"
    [ -n "$uids" ] || fail "$label process not found"
    if printf '%s\n' "$uids" | grep -qx 0; then
        fail "$label runs as root"
    fi
    if printf '%s\n' "$uids" | grep -vqx "$PUID"; then
        fail "$label has unexpected owners: $(printf '%s ' "$uids")"
    fi
}

check_process_ownership() {
    local deadline ttyd_count
    start_websocket_clients
    deadline=$((SECONDS + 60))
    while :; do
        collect_process_owners
        ttyd_count="$(printf '%s\n' "$TTYD_UIDS" | awk 'NF' | wc -l)"
        if [ "$ttyd_count" -eq 2 ] \
            && [ -n "$ROUTER_UIDS" ] \
            && [ -n "$TMUX_UIDS" ] \
            && [ -n "$CLAUDE_UIDS" ] \
            && [ -n "$LOGIN_UIDS" ]; then
            break
        fi
        [ "$SECONDS" -lt "$deadline" ] || {
            dev_exec ps -eo uid=,user=,comm=,args= --no-headers >&2 || true
            fail "expected dev processes did not appear (ttyd=$ttyd_count router='$ROUTER_UIDS' tmux='$TMUX_UIDS' claude='$CLAUDE_UIDS' login='$LOGIN_UIDS')"
        }
        sleep 1
    done

    assert_dev_owned "ttyd" "$TTYD_UIDS"
    assert_dev_owned "terminal-router" "$ROUTER_UIDS"
    assert_dev_owned "tmux" "$TMUX_UIDS"
    assert_dev_owned "claude" "$CLAUDE_UIDS"
    assert_dev_owned "login shell" "$LOGIN_UIDS"
    [ "$ttyd_count" -eq 2 ] || fail "expected exactly two ttyd processes, found $ttyd_count"
    printf '[host-integration] process owners: ttyd=%s(x%s) router=%s tmux=%s claude=%s login=%s all PUID=%s\n' \
        "$(printf '%s' "$TTYD_UIDS" | tr '\n' ',')" "$ttyd_count" \
        "$(printf '%s' "$ROUTER_UIDS" | tr '\n' ',')" \
        "$(printf '%s' "$TMUX_UIDS" | tr '\n' ',')" \
        "$(printf '%s' "$CLAUDE_UIDS" | tr '\n' ',')" \
        "$(printf '%s' "$LOGIN_UIDS" | tr '\n' ',')" "$PUID"

    # The s6 service scripts set umask 0022 before exec'ing ttyd.
    ttyd_pid="$(dev_exec pgrep -x ttyd | head -n 1 | tr -d '\r' || true)"
    [ -n "$ttyd_pid" ] || fail "could not find a ttyd pid"
    ttyd_umask="$(dev_exec sed -n 's/^Umask:[[:space:]]*//p' "/proc/${ttyd_pid}/status" | tr -d '\r')"
    [ "$ttyd_umask" = "0022" ] || fail "ttyd umask is '${ttyd_umask}', expected 0022"
    printf '[host-integration] ttyd pid=%s umask=%s\n' "$ttyd_pid" "$ttyd_umask"

    dev_exec pkill -f hc-ws-client.py >/dev/null 2>&1 || true
}

# ------------------------------------------------------------------------------
# LF attributes and a simulated Windows (core.autocrlf=true) checkout.
# ------------------------------------------------------------------------------
check_lf_attributes() {
    local file attrs
    local -a required=()
    required+=(Dockerfile)
    while IFS= read -r file; do required+=("$file"); done \
        < <(git -C "$REPO_ROOT" ls-files -- '*.sh' '*.py' '*.yml' '*.yaml')
    while IFS= read -r file; do required+=("$file"); done \
        < <(git -C "$REPO_ROOT" ls-files -- 's6-overlay')

    [ "${#required[@]}" -gt 0 ] || fail "no files found for the LF attribute check"
    for file in "${required[@]}"; do
        attrs="$(git -C "$REPO_ROOT" check-attr text eol -- "$file")"
        case "$attrs" in
            *"eol: lf"*) ;;
            *) fail "missing eol=lf for $file ($attrs)" ;;
        esac
    done
    printf '[host-integration] eol=lf attribute verified for %s files (Dockerfile, *.sh, *.py, *.yml, *.yaml, s6-overlay/**)\n' \
        "${#required[@]}"

    while IFS= read -r file; do
        if grep -qU $'\r' "$REPO_ROOT/$file" 2>/dev/null; then
            fail "tracked file contains CRLF: $file"
        fi
    done < <(git -C "$REPO_ROOT" ls-files)
    printf '[host-integration] no CRLF bytes in any tracked file\n'
}

check_windows_checkout() {
    local sim_root sim_file
    sim_root="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-winsim.XXXXXX")"
    # Copy the working tree (including uncommitted changes), commit it in a
    # scratch repo, then re-check it out with core.autocrlf=true. eol=lf rules
    # must win over autocrlf, exactly as on a Windows checkout.
    if ! rsync -a --exclude='.git' --exclude='data' --exclude='workspace' \
            "$REPO_ROOT"/ "$sim_root"/; then
        rm -rf "$sim_root"
        fail "could not copy the worktree for the Windows checkout simulation"
    fi
    if ! (
        cd "$sim_root"
        git init -q
        git add -A
        git -c user.name=sim -c user.email=sim@example.invalid -c commit.gpgsign=false \
            commit -qm "windows checkout simulation"
        # Remove the tracked files (keep .gitattributes) so the next checkout
        # writes every file afresh; an up-to-date checkout may otherwise skip
        # files whose stat matches the index and never apply EOL conversion.
        while IFS= read -r -d '' path; do
            [ "$path" = ".gitattributes" ] || rm -f -- "$path"
        done < <(git ls-files -z)
        git -c core.autocrlf=true checkout -f -- .
    ); then
        rm -rf "$sim_root"
        fail "could not simulate a core.autocrlf=true checkout"
    fi

    # Prove the simulation actually converted an unprotected text file. Without
    # this, the LF assertions could pass vacuously.
    if ! grep -qU $'\r' "$sim_root/.env.example" 2>/dev/null; then
        rm -rf "$sim_root"
        fail "Windows checkout simulation did not apply CRLF to an unprotected file"
    fi

    local -a protected=(
        "$sim_root/Dockerfile"
        "$sim_root/docker-compose.yml"
        "$sim_root/scripts/entrypoint.sh"
        "$sim_root/scripts/holyclauder-chromium"
    )
    while IFS= read -r sim_file; do protected+=("$sim_file"); done \
        < <(find "$sim_root" -name '*.sh' -type f)
    while IFS= read -r sim_file; do protected+=("$sim_file"); done \
        < <(find "$sim_root/s6-overlay" -type f)

    for sim_file in "${protected[@]}"; do
        [ -f "$sim_file" ] || { rm -rf "$sim_root"; fail "simulated checkout is missing $sim_file"; }
        if grep -qU $'\r' "$sim_file" 2>/dev/null; then
            rm -rf "$sim_root"
            fail "Windows checkout introduced CRLF in ${sim_file#"$sim_root"/}"
        fi
    done
    printf '[host-integration] Windows simulation: protected files stayed LF; unprotected .env.example became CRLF\n'

    local -a scripts=(
        "$sim_root/scripts/entrypoint.sh"
        "$sim_root/scripts/holyclauder-chromium"
    )
    while IFS= read -r sim_file; do scripts+=("$sim_file"); done \
        < <(find "$sim_root" -name '*.sh' -type f)
    while IFS= read -r sim_file; do scripts+=("$sim_file"); done \
        < <(find "$sim_root/s6-overlay/s6-rc.d" -name run -type f)
    for sim_file in "${scripts[@]}"; do
        bash -n "$sim_file" || { rm -rf "$sim_root"; fail "bash -n failed for ${sim_file#"$sim_root"/}"; }
    done
    printf '[host-integration] bash -n passed for %s shell scripts in the simulated checkout\n' "${#scripts[@]}"
    rm -rf "$sim_root"
}

# ------------------------------------------------------------------------------
# Invalid PUID/PGID: 0 is replaced with 1000 and the container still starts as dev.
# ------------------------------------------------------------------------------
check_invalid_ids() {
    local logs invalid_uid invalid_who
    invalid_compose up -d --no-build || fail "compose with PUID=0/PGID=0 did not start"
    INVALID_CONTAINER_ID="$(invalid_compose ps -q "$SERVICE")"
    [ -n "$INVALID_CONTAINER_ID" ] || fail "invalid-PUID compose did not start a container"
    wait_for_router "$INVALID_PORT" "$INVALID_CONTAINER_ID"

    invalid_uid="$(invalid_compose exec -T -u dev -e HOME=/home/dev "$SERVICE" id -u | tr -d '\r')"
    invalid_who="$(invalid_compose exec -T -u dev -e HOME=/home/dev "$SERVICE" whoami | tr -d '\r')"
    [ "$invalid_who" = "dev" ] || fail "invalid-PUID container runs as '$invalid_who', expected dev"
    [ "$invalid_uid" != "0" ] || fail "invalid-PUID container started dev with uid 0"
    [ "$invalid_uid" = "1000" ] \
        || fail "PUID=0 fallback produced uid $invalid_uid, expected the documented 1000"

    logs="$(docker logs "$INVALID_CONTAINER_ID" 2>&1)"
    printf '%s\n' "$logs" | grep -q 'invalid PUID' \
        || fail "entrypoint did not warn about invalid PUID=0"
    printf '%s\n' "$logs" | grep -q 'invalid PGID' \
        || fail "entrypoint did not warn about invalid PGID=0"
    printf '[host-integration] invalid IDs: whoami=%s uid=%s, entrypoint warned for PUID/PGID 0\n' \
        "$invalid_who" "$invalid_uid"

    docker exec -u 0 "$INVALID_CONTAINER_ID" chown -R "$HOST_UID:$HOST_GID" \
        /workspace /home/dev/.claude /home/dev/.local/state \
        /home/dev/.config/gh /home/dev/.config/glab-cli \
        /home/dev/.config/brightdata-cli >/dev/null 2>&1 || true
    invalid_compose down --volumes --remove-orphans >/dev/null 2>&1 || true
    INVALID_CONTAINER_ID=""
}

# ------------------------------------------------------------------------------
# Run.
# ------------------------------------------------------------------------------
docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || fail "image '$IMAGE' not found; build it first (see tests/host_integration_smoke.sh header)"

printf '[host-integration] PUID=%s PGID=%s workspace=%s agent=%s terminal=%s\n' \
    "$PUID" "$PGID" "$WORKSPACE_DIR" "$AGENT_DIR" "$TERMINAL_DIR"

check_compose_config

printf '[host-integration] starting %s (project=%s port=%s)\n' "$IMAGE" "$PROJECT" "$PORT"
main_compose up -d --no-build || fail "compose up failed"
CONTAINER_ID="$(main_compose ps -q "$SERVICE")"
[ -n "$CONTAINER_ID" ] || fail "compose did not start a container"
wait_for_router "$PORT" "$CONTAINER_ID"
check_database_route

check_identity
check_mount_overrides
check_ownership
check_process_ownership

# Container-dependent checks are done; free the stack before the next one.
main_compose down --volumes --remove-orphans >/dev/null 2>&1 || true
CONTAINER_ID=""

check_lf_attributes
check_windows_checkout
check_invalid_ids

printf '[host-integration] PASS: PUID=%s PGID=%s ownership=workspace+agent+terminal process=dev-only loopback=127.0.0.1 lf=enforced windows-autocrlf=safe invalid-ids=rejected\n' \
    "$PUID" "$PGID"
