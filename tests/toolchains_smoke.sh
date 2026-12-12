#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — language/compiler toolchain smoke check
#
# Starts the already-built image via Compose (plus a throwaway
# TTYD_PASSWORD) and asserts, as the non-root `dev` user:
#   - every pinned runtime/compiler reports its expected version
#   - the toolchain PATH is present in non-login and login environments
#   - the s6-supervised ttyd process runs as dev with the image PATH
#   - Python 3.14 development headers and libpython are installed
#
# Build the image first, then run with a 4-vCPU cap:
#   taskset -c 0-3 docker buildx build --platform linux/amd64 \
#     --resource cpu-quota=400000 --resource cpu-period=100000 \
#     --load -t holyclauder:local .
#   taskset -c 0-3 tests/toolchains_smoke.sh
#
# Every container, network, and temporary directory created here is removed.
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${HOLYCLAUDER_COMPOSE_FILE:-$REPO_ROOT/docker-compose.yml}"
PROJECT="${HOLYCLAUDER_SMOKE_PROJECT:-holyclauder-toolchains-$$}"
PORT="${HOLYCLAUDER_SMOKE_PORT:-17682}"
BROWSER_PORT="${HOLYCLAUDER_SMOKE_BROWSER_PORT:-17692}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-smoke-$(date +%s)-$$-$$}"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"
IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
SERVICE="holyclauder"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-toolchains.XXXXXX")"
WORKSPACE_DIR="$TMP_ROOT/workspace"
AGENT_DIR="$TMP_ROOT/agent"
TERMINAL_DIR="$TMP_ROOT/terminal"
GH_DIR="$TMP_ROOT/gh"
GLAB_DIR="$TMP_ROOT/glab"
BDATA_DIR="$TMP_ROOT/bdata"
BROWSER_DIR="$TMP_ROOT/browser"
CONTAINER_ID=""
mkdir -p "$WORKSPACE_DIR" "$AGENT_DIR" "$TERMINAL_DIR" \
    "$GH_DIR" "$GLAB_DIR" "$BDATA_DIR" "$BROWSER_DIR"

export TTYD_PASSWORD="$PASSWORD"
# Match the container's dev user to the host user so bind-mounted state written
# by the test is host-owned and cleans up without permission errors.
export PUID="${PUID:-$(id -u)}"
export PGID="${PGID:-$(id -g)}"
export HOLYCLAUDER_TERMINAL_PORT="$PORT"
export HOLYCLAUDER_WORKSPACE="$WORKSPACE_DIR"
export HOLYCLAUDER_CLAUDE_DIR="$AGENT_DIR"
export HOLYCLAUDER_TERMINAL_STATE="$TERMINAL_DIR"
export HOLYCLAUDER_GH_CONFIG_DIR="$GH_DIR"
export HOLYCLAUDER_GLAB_CONFIG_DIR="$GLAB_DIR"
export HOLYCLAUDER_BDATA_CONFIG_DIR="$BDATA_DIR"
export HOLYCLAUDER_BROWSER_PROFILE_DIR="$BROWSER_DIR"
export HOLYCLAUDER_BROWSER_ENABLED=0
export HOLYCLAUDER_BROWSER_PORT="$BROWSER_PORT"
export HOLYCLAUDER_CONTAINER_NAME="holyclauder-toolchains-$$"
export HOLYCLAUDER_IMAGE="$IMAGE"
export COMPOSE_PROJECT_NAME="$PROJECT"

# Apply the repository-wide 4-vCPU cap when possible.
run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

compose() {
    run_capped docker compose -p "$PROJECT" -f "$COMPOSE_FILE" "$@"
}

dev_exec() {
    compose exec -T -u dev -e HOME=/home/dev "$SERVICE" "$@"
}

fail() {
    printf '[toolchains] FAIL: %s\n' "$*" >&2
    printf '[toolchains] --- docker compose logs ---\n' >&2
    compose logs --no-color --tail 100 >&2 || true
    exit 1
}

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [ -n "$CONTAINER_ID" ]; then
        docker rm -f "$CONTAINER_ID" >/dev/null 2>&1 || true
    fi
    compose down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

check_exact() {
    # $1 = label, $2 = expected, $3 = actual
    printf '[toolchains] %-20s %s\n' "$1" "$3"
    [ "$3" = "$2" ] || fail "$1 expected '$2', got '$3'"
}

check_contains() {
    # $1 = label, $2 = expected substring, $3 = actual
    printf '[toolchains] %-20s %s\n' "$1" "$3"
    case "$3" in
        *"$2"*) ;;
        *) fail "$1 expected to contain '$2', got '$3'" ;;
    esac
}

check_nonempty() {
    # $1 = label, $2 = actual
    printf '[toolchains] %-20s %s\n' "$1" "$2"
    [ -n "$2" ] || fail "$1 returned nothing"
}

docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || fail "image '$IMAGE' not found; build it first (see tests/toolchains_smoke.sh header)"

printf '[toolchains] starting %s (project=%s port=%s)\n' "$IMAGE" "$PROJECT" "$PORT"
compose up -d --no-build

CONTAINER_ID="$(compose ps -q "$SERVICE")"
[ -n "$CONTAINER_ID" ] || fail "compose did not start a container"

URL="http://127.0.0.1:${PORT}/"
deadline=$((SECONDS + TIMEOUT))
while :; do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$URL" || true)"
    if [ "$code" = "401" ] || [ "$code" = "403" ]; then
        break
    fi
    running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_ID" 2>/dev/null || echo false)"
    [ "$running" = "true" ] || fail "container exited before the terminal responded"
    [ "$SECONDS" -lt "$deadline" ] || fail "terminal did not respond within ${TIMEOUT}s (last HTTP ${code:-none})"
    sleep 2
done
printf '[toolchains] terminal is up (HTTP %s unauthenticated)\n' "$code"

# ---------- Identity and non-login PATH ----------
who="$(dev_exec whoami | tr -d '\r')"
[ "$who" = "dev" ] || fail "whoami is '$who', expected 'dev'"
printf '[toolchains] %-20s %s\n' "whoami" "$who"

# shellcheck disable=SC2016
dev_exec bash -c 'for cmd in node npm python3 pip gcc g++ clang cmake ninja gdb make go rustc cargo dotnet flutter dart tsc uv; do command -v "$cmd" >/dev/null || { echo "missing $cmd" >&2; exit 1; }; done' \
    || fail "one or more toolchain commands are missing from the non-login PATH"

# ---------- Pinned versions (non-root dev, plain exec) ----------
check_exact "node --version" "v26.14.0" "$(dev_exec node --version | tr -d '\r')"
check_nonempty "npm --version" "$(dev_exec npm --version | tr -d '\r')"
check_exact "python3 --version" "Python 3.14.10" "$(dev_exec python3 --version | tr -d '\r')"
check_nonempty "pip --version" "$(dev_exec pip --version | tr -d '\r')"
check_contains "go version" "go1.27.4" "$(dev_exec go version | tr -d '\r')"
check_contains "rustc --version" "rustc 1.100.1" "$(dev_exec rustc --version | tr -d '\r')"
check_contains "cargo --version" "cargo 1.100.1" "$(dev_exec cargo --version | tr -d '\r')"
check_exact "dotnet --version" "10.0.404" "$(dev_exec dotnet --version | tr -d '\r')"
check_contains "flutter --version" "Flutter 3.50.2" "$(dev_exec flutter --version 2>&1 | tr -d '\r' | grep -m1 'Flutter 3\.50\.2' || true)"
check_nonempty "dart --version" "$(dev_exec dart --version 2>&1 | tr -d '\r')"
check_contains "clang --version" "clang version" "$(dev_exec clang --version | head -n 1 | tr -d '\r')"
check_contains "llvm-config-14" "14." "$(dev_exec llvm-config-14 --version | head -n 1 | tr -d '\r')"
check_contains "ld.lld --version" "LLD" "$(dev_exec ld.lld --version | head -n 1 | tr -d '\r')"
check_contains "cmake --version" "cmake version" "$(dev_exec cmake --version | head -n 1 | tr -d '\r')"
check_nonempty "ninja --version" "$(dev_exec ninja --version | tr -d '\r')"
check_contains "gdb --version" "GNU gdb" "$(dev_exec gdb --version | head -n 1 | tr -d '\r')"
check_contains "make --version" "GNU Make" "$(dev_exec make --version | head -n 1 | tr -d '\r')"
check_contains "tsc --version" "Version 7.0.2" "$(dev_exec tsc --version | tr -d '\r')"
check_contains "tsx --version" "4.23.15" "$(dev_exec tsx --version | tr -d '\r')"
check_contains "uv --version" "uv 0.13.13" "$(dev_exec uv --version | tr -d '\r')"

# ---------- Python development headers ----------
dev_exec test -f /usr/local/include/python3.14/Python.h \
    || fail "Python 3.14 development headers are missing"
dev_exec bash -c 'python3-config --includes >/dev/null' \
    || fail "python3-config --includes failed"
python_lib="$(dev_exec python3 -c 'import sysconfig; print(sysconfig.get_config_var("LIBDIR") + "/libpython3.14.so")' | tr -d '\r')"
dev_exec test -f "$python_lib" || fail "libpython missing at $python_lib"
printf '[toolchains] %-20s %s\n' "python headers" "$python_lib"

# ---------- Login-shell (terminal) environment ----------
# shellcheck disable=SC2016
dev_exec bash -lc 'for cmd in node npm python3 pip gcc g++ clang cmake ninja gdb make go rustc cargo dotnet flutter dart tsc uv; do command -v "$cmd" >/dev/null || { echo "missing $cmd" >&2; exit 1; }; done' \
    || fail "one or more toolchain commands are missing from the login PATH"

# The s6-supervised ttyd must run as dev, and the container environment that s6
# hands to services must carry the toolchain PATH and DOTNET_ROOT. (Reading
# /proc/<pid>/environ is denied after s6-setuidgid drops the dumpable flag.)
ttyd_ps="$(compose exec -T "$SERVICE" sh -c 'ps -o user=,comm= -C ttyd' | tr -d '\r')"
printf '[toolchains] %-20s %s\n' "ttyd process" "$ttyd_ps"
case "$ttyd_ps" in
    *dev*ttyd*) ;;
    *) fail "ttyd does not appear to run as dev: '$ttyd_ps'" ;;
esac

container_env="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$CONTAINER_ID")"
printf '%s\n' "$container_env" | grep -q '^PATH=.*/usr/local/go/bin' \
    || fail "container PATH is missing /usr/local/go/bin"
printf '%s\n' "$container_env" | grep -q '^PATH=.*/usr/local/cargo/bin' \
    || fail "container PATH is missing /usr/local/cargo/bin"
printf '%s\n' "$container_env" | grep -q '^PATH=.*/opt/flutter/bin' \
    || fail "container PATH is missing /opt/flutter/bin"
printf '%s\n' "$container_env" | grep -qx 'DOTNET_ROOT=/usr/share/dotnet' \
    || fail "container DOTNET_ROOT is missing or wrong"
printf '[toolchains] %-20s %s\n' "container PATH" \
    "$(printf '%s\n' "$container_env" | grep '^PATH=' | cut -d= -f2-)"

printf '[toolchains] PASS: node=%s python=%s go=%s rust=%s dotnet=%s flutter=%s tsc=%s uv=%s\n' \
    "v26.14.0" "3.14.10" "1.27.4" "1.100.1" "10.0.404" "3.50.2" "7.0.2" "0.13.13"
