#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — black-box lifecycle smoke check
#
# Builds and starts the quick Compose stack, then verifies externally visible
# behavior only:
#   - ttyd rejects unauthenticated requests (401/403)
#   - ttyd accepts the configured Basic auth credential (200)
#   - `claude --version` reports the version fetched from the upstream manifest
#   - the auto-updater is disabled
#   - `docker stop` completes and the container exits 0
#
# When HOLYCLAUDER_IMAGE already exists locally, the stack starts with
# `--no-build` so the test exercises that exact artifact instead of rebuilding
# it. When the image is absent (standalone run), Compose builds it first.
#
# Run with a 4-vCPU cap:
#   taskset -c 0-3 tests/docker_lifecycle_smoke.sh
#
# Every container, network, and temporary directory created here is removed.
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${HOLYCLAUDER_COMPOSE_FILE:-$REPO_ROOT/docker-compose.yml}"
PROJECT="${HOLYCLAUDER_SMOKE_PROJECT:-holyclauder-smoke-$$}"
PORT="${HOLYCLAUDER_SMOKE_PORT:-17681}"
BROWSER_PORT="${HOLYCLAUDER_SMOKE_BROWSER_PORT:-17691}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-smoke-$(date +%s)-$$-$$}"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-smoke.XXXXXX")"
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
export HOLYCLAUDER_CONTAINER_NAME="holyclauder-smoke-$$"
export HOLYCLAUDER_IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
export COMPOSE_PROJECT_NAME="$PROJECT"

compose() {
    docker compose -p "$PROJECT" -f "$COMPOSE_FILE" "$@"
}

# Apply the repository-wide 4-vCPU cap to build/test commands when possible.
run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

fail() {
    printf '[smoke] FAIL: %s\n' "$*" >&2
    printf '[smoke] --- docker compose logs ---\n' >&2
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

if docker image inspect "$HOLYCLAUDER_IMAGE" >/dev/null 2>&1; then
    printf '[smoke] starting %s from the existing image (project=%s port=%s)\n' \
        "$HOLYCLAUDER_IMAGE" "$PROJECT" "$PORT"
    compose up -d --no-build
else
    printf '[smoke] building and starting %s (project=%s port=%s)\n' \
        "$HOLYCLAUDER_IMAGE" "$PROJECT" "$PORT"
    compose up -d --build
fi

CONTAINER_ID="$(compose ps -q holyclauder)"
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
printf '[smoke] terminal is up (HTTP %s unauthenticated)\n' "$code"

unauth_code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$URL")"
case "$unauth_code" in
    401|403) ;;
    *) fail "unauthenticated request returned ${unauth_code}, expected 401 or 403" ;;
esac

auth_code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -u ":${PASSWORD}" "$URL")"
[ "$auth_code" = "200" ] || fail "authenticated request returned ${auth_code}, expected 200"

claude_version="$(compose exec -T -u dev -e HOME=/home/dev holyclauder claude --version | tr -d '\r')"
claude_expected="$(compose exec -T holyclauder cat /usr/local/share/holyclauder/claude-version | tr -d '\r')"
printf '[smoke] claude --version: %s (build manifest: %s)\n' "$claude_version" "$claude_expected"
[ -n "$claude_expected" ] || fail "missing /usr/local/share/holyclauder/claude-version"
[ "$claude_version" = "${claude_expected} (Claude Code)" ] \
    || fail "claude --version '${claude_version}' did not equal '${claude_expected} (Claude Code)'"

auto_update="$(compose exec -T holyclauder printenv DISABLE_AUTOUPDATER | tr -d '\r')"
[ "$auto_update" = "1" ] || fail "DISABLE_AUTOUPDATER is '${auto_update}', expected '1'"

config_dir="$(compose exec -T holyclauder printenv CLAUDE_CONFIG_DIR | tr -d '\r')"
[ "$config_dir" = "/home/dev/.claude" ] \
    || fail "CLAUDE_CONFIG_DIR is '${config_dir}', expected '/home/dev/.claude'"

if ! run_capped docker stop --time 20 "$CONTAINER_ID" >/dev/null; then
    fail "docker stop returned non-zero"
fi
exit_code="$(docker inspect -f '{{.State.ExitCode}}' "$CONTAINER_ID")"
oom_killed="$(docker inspect -f '{{.State.OOMKilled}}' "$CONTAINER_ID")"
[ "$exit_code" = "0" ] || fail "container exit code ${exit_code}, expected 0"
[ "$oom_killed" = "false" ] || fail "container was OOM-killed"

printf '[smoke] PASS: unauth=%s auth=%s claude=%s auto-update=%s config-dir=%s exit=%s\n' \
    "$unauth_code" "$auth_code" "$claude_version" "$auto_update" "$config_dir" "$exit_code"
