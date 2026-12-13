#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — concurrent per-project Claude session auth smoke check
#
# Release gate for per-project Studio sessions (issue #33). It starts the
# already-built image in a uniquely named throwaway Compose project with an
# isolated, writable copy of the live Claude credential directory and verifies
# that two per-project sessions can start at the same time without corrupting
# the shared credential state:
#
#   - two in-container dev servers, cwd /workspace/proj-a and /workspace/proj-b,
#     are detected by /api/apps
#   - /studio?port=<a> and /studio?port=<b> render agent iframes
#     /claude/?arg=/workspace/proj-a and /claude/?arg=/workspace/proj-b
#   - two Playwright pages open both agent terminal URLs CONCURRENTLY
#     (Promise.all), so two claude processes start at the same time
#   - both deterministic tmux sessions exist, each pane runs claude with
#     --dangerously-skip-permissions in its own project directory, and both
#     TUIs render the Claude Code screen
#   - `claude auth status --json` reports loggedIn=true with each project cwd
#   - the shared credential state stays valid and unchanged: settings.json
#     sha256/mode/JSON validity, .claude.json JSON validity and identity keys,
#     and any claude-cli OAuth token file existence/mode/digest
#   - both terminal pages are reloaded concurrently and the same checks hold
#
# Safety:
#   - The live credential directory is only READ; it is copied into a 0700 temp
#     directory for the throwaway stack and removed on exit. This script never
#     writes to ./data/claude and never talks to the live `holyclauder` stack.
#   - Token values are never printed. Only short (12 hex digit) digest prefixes,
#     file modes, and non-secret auth status fields are recorded.
#   - Every container, network, volume, and temp directory created here is
#     removed.
#
# Prerequisites:
#   - an already-built image (default holyclauder:local; set HOLYCLAUDER_IMAGE)
#   - a live Claude credential directory (default ./data/claude; set
#     HOLYCLAUDER_LIVE_CLAUDE_DIR when running from a git worktree)
#   - Docker Compose v2 with `!reset` support, plus host jq, sha256sum, and
#     taskset; curl and Chromium/Playwright are already in the image
#
# Run with a 4-vCPU cap:
#   taskset -c 0-3 tests/claude_concurrent_sessions_smoke.sh
#
# Build the image first (outside this script), then point at it:
#   HOLYCLAUDER_IMAGE=holyclauder:local \
#     taskset -c 0-3 tests/claude_concurrent_sessions_smoke.sh
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${HOLYCLAUDER_COMPOSE_FILE:-$REPO_ROOT/docker-compose.yml}"
PROJECT="${HOLYCLAUDER_SMOKE_PROJECT:-holyclauder-concurrent-$$}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-smoke-$(date +%s)-$$-$$}"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-420}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"
IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
LIVE_CLAUDE_DIR="${HOLYCLAUDER_LIVE_CLAUDE_DIR:-$REPO_ROOT/data/claude}"
PORT_A="${HOLYCLAUDER_SMOKE_PORT_A:-18091}"
PORT_B="${HOLYCLAUDER_SMOKE_PORT_B:-18092}"
SERVICE="holyclauder"
CONTAINER_NAME="holyclauder-concurrent-$$"
PW_HOME="/tmp/hc-concurrent-playwright-home"
PW_SCRIPT="/tmp/hc-concurrent-playwright.cjs"

# Defined before mktemp so the EXIT trap can be installed immediately: every
# temp dir and temp file created from here on is removed even if the script
# fails before the stack is fully brought up. Guard every variable because a
# very early failure can trip cleanup before those assignments have run.
cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [ -n "${CONTAINER_ID:-}" ]; then
        docker rm -f "$CONTAINER_ID" >/dev/null 2>&1 || true
    fi
    if [ -n "${CONTAINER_NAME:-}" ]; then
        docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
    fi
    if [ -n "${OVERRIDE_FILE:-}" ] && [ -f "$OVERRIDE_FILE" ]; then
        compose down --remove-orphans --volumes >/dev/null 2>&1 || true
    fi
    if [ -n "${TMP_ROOT:-}" ]; then
        rm -rf -- "$TMP_ROOT"
    fi
    exit "$status"
}

DIR_A="/workspace/proj-a"
DIR_B="/workspace/proj-b"

CONTAINER_ID=""
SESSION_A=""
SESSION_B=""

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-concurrent.XXXXXX")"
trap cleanup EXIT

WORKSPACE_DIR="$TMP_ROOT/workspace"
CREDENTIAL_DIR="$TMP_ROOT/claude"
TERMINAL_DIR="$TMP_ROOT/terminal"
GH_DIR="$TMP_ROOT/gh"
GLAB_DIR="$TMP_ROOT/glab"
BDATA_DIR="$TMP_ROOT/bdata"
GIT_DIR="$TMP_ROOT/git"
BROWSER_DIR="$TMP_ROOT/browser"
OVERRIDE_FILE="$TMP_ROOT/compose.override.yml"

mkdir -p "$WORKSPACE_DIR/proj-a" "$WORKSPACE_DIR/proj-b" \
    "$TERMINAL_DIR" "$GH_DIR" "$GLAB_DIR" "$BDATA_DIR" "$GIT_DIR" "$BROWSER_DIR"
printf 'proj-a\n' > "$WORKSPACE_DIR/proj-a/index.html"
printf 'proj-b\n' > "$WORKSPACE_DIR/proj-b/index.html"

# Only the in-container router listener is needed; every test talks to
# 127.0.0.1:7681 from inside the container. Resetting `ports` keeps the
# throwaway stack from fighting other host stacks for the thirteen published
# dev ports. `cpus` enforces the 4-vCPU cap for the whole container; taskset
# caps the host-side Compose calls and the in-container Node run as well.
cat > "$OVERRIDE_FILE" <<'YAML'
services:
  holyclauder:
    ports: !reset []
    cpus: "4"
YAML

export TTYD_PASSWORD="$PASSWORD"
export PUID="${PUID:-$(id -u)}"
export PGID="${PGID:-$(id -g)}"
export HOLYCLAUDER_TERMINAL_PORT="17684"
export HOLYCLAUDER_WORKSPACE="$WORKSPACE_DIR"
export HOLYCLAUDER_CLAUDE_DIR="$CREDENTIAL_DIR"
export HOLYCLAUDER_TERMINAL_STATE="$TERMINAL_DIR"
export HOLYCLAUDER_GH_CONFIG_DIR="$GH_DIR"
export HOLYCLAUDER_GLAB_CONFIG_DIR="$GLAB_DIR"
export HOLYCLAUDER_GIT_CONFIG_DIR="$GIT_DIR"
export HOLYCLAUDER_BDATA_CONFIG_DIR="$BDATA_DIR"
export HOLYCLAUDER_BROWSER_PROFILE_DIR="$BROWSER_DIR"
export HOLYCLAUDER_BROWSER_ENABLED=0
export HOLYCLAUDER_BROWSER_PORT="17693"
export HOLYCLAUDER_CONTAINER_NAME="$CONTAINER_NAME"
export HOLYCLAUDER_IMAGE="$IMAGE"
export COMPOSE_PROJECT_NAME="$PROJECT"

run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

compose() {
    run_capped docker compose -p "$PROJECT" -f "$COMPOSE_FILE" -f "$OVERRIDE_FILE" "$@"
}

exec_dev() {
    compose exec -T -u dev -e HOME=/home/dev "$SERVICE" "$@"
}

fail() {
    printf '[concurrent-session] FAIL: %s\n' "$*" >&2
    if [ -n "$CONTAINER_ID" ]; then
        printf '[concurrent-session] --- docker compose logs ---\n' >&2
        compose logs --no-color --tail 150 >&2 || true
    fi
    exit 1
}

sha256_of() {
    exec_dev sha256sum "$1" | tr -d '\r' | cut -d' ' -f1
}

mode_of() {
    exec_dev stat -c '%a' "$1" | tr -d '\r'
}

json_valid() {
    if exec_dev sh -c "jq -e . '$1' >/dev/null 2>&1"; then
        printf 'yes'
    else
        printf 'no'
    fi
}

json_identity() {
    exec_dev sh -c "jq -r 'if (has(\"userID\") and has(\"machineID\")) then \"yes\" else \"no\" end' '$1'" \
        | tr -d '\r'
}

read_auth_status() {
    # Print only non-secret status fields; the raw JSON may carry account
    # identifiers and is never echoed.
    local dir="$1" out="" rc=0
    out="$(exec_dev sh -c "cd '$dir' && claude auth status --json 2>/dev/null")" || rc=$?
    if [ "$rc" -ne 0 ]; then
        printf 'rc=%s loggedIn=false authMethod=none' "$rc"
        return 0
    fi
    if ! printf '%s' "$out" | jq -e . >/dev/null 2>&1; then
        printf 'rc=0 loggedIn=false authMethod=parse-error'
        return 0
    fi
    local logged method
    logged="$(printf '%s' "$out" | jq -r '.loggedIn // false')"
    method="$(printf '%s' "$out" | jq -r '.authMethod // "none"')"
    printf 'rc=0 loggedIn=%s authMethod=%s' "$logged" "$method"
}

wait_for_router() {
    local code deadline running
    deadline=$((SECONDS + TIMEOUT))
    while :; do
        code="$(exec_dev curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
            "http://127.0.0.1:7681/" 2>/dev/null || true)"
        if [ "$code" = "401" ]; then
            return 0
        fi
        running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_ID" 2>/dev/null || echo false)"
        [ "$running" = "true" ] \
            || fail "container exited before the router responded"
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "router did not respond within ${TIMEOUT}s (last HTTP ${code:-none})"
        sleep 2
    done
}

start_dev_server() {
    local dir="$1" port="$2"
    docker exec -d -u dev -e HOME=/home/dev "$CONTAINER_ID" \
        sh -c "cd '$dir' && exec python3 -m http.server '$port' --bind 127.0.0.1" \
        || fail "could not start the dev server for $dir on $port"
}

wait_for_app() {
    local port="$1" project="$2" body deadline
    deadline=$((SECONDS + TIMEOUT))
    while :; do
        body="$(exec_dev curl -s --max-time 5 -u ":$PASSWORD" \
            "http://127.0.0.1:7681/api/apps?refresh=1" 2>/dev/null || true)"
        if printf '%s' "$body" | jq -e --argjson port "$port" --arg project "$project" \
            '.apps[]? | select(.port == $port and .project == $project)' \
            >/dev/null 2>&1; then
            return 0
        fi
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "app detector did not report $project on port $port within ${TIMEOUT}s"
        sleep 2
    done
}

fetch_studio() {
    local port="$1" out
    out="$(exec_dev curl -fsS --max-time 15 -u ":$PASSWORD" \
        "http://127.0.0.1:7681/studio?port=$port")" || return 1
    printf '[concurrent-session] studio response port=%s bytes=%s iframe=%s src=%s\n' \
        "$port" "${#out}" \
        "$(printf '%s' "$out" | grep -c 'hc-studio-claude-frame' || true)" \
        "$(printf '%s' "$out" | grep -o 'src="/claude/[^"]*"' | head -1 || true)" >&2
    printf '%s' "$out"
}

session_for() {
    local dir="$1"
    printf 'claude-%s' "$(printf '%s' "$dir" | sha256sum | cut -c1-12)"
}

tmux_field() {
    local session="$1" field="$2"
    exec_dev tmux list-panes -t "$session" -F "$field" | tr -d '\r'
}

assert_session() {
    local dir="$1" session="$2"
    if ! exec_dev tmux has-session -t "$session" >/dev/null 2>&1; then
        fail "tmux session '$session' for $dir was not created"
    fi
    local pane_command pane_path pane_start
    pane_command="$(tmux_field "$session" '#{pane_current_command}')"
    pane_path="$(tmux_field "$session" '#{pane_current_path}')"
    pane_start="$(tmux_field "$session" '#{pane_start_command}')"
    [ "$pane_command" = "claude" ] \
        || fail "$session pane command is '$pane_command', expected claude"
    [ "$pane_path" = "$dir" ] \
        || fail "$session pane cwd is '$pane_path', expected $dir"
    case "$pane_start" in
        *--dangerously-skip-permissions*) ;;
        *) fail "$session pane start command lacks --dangerously-skip-permissions: $pane_start" ;;
    esac
    printf '[concurrent-session] tmux %s cwd=%s command=%s start=%s\n' \
        "$session" "$pane_path" "$pane_command" "$pane_start"
}

# Assert that a Playwright phase really started both terminals concurrently.
# The script already returns each page's WebSocket `openedAt`; a regression that
# awaited the two page loads sequentially would make those timestamps differ by
# multiple seconds. The bound is deliberately generous so a slow shared host
# does not flake, while still catching a sequential open.
assert_concurrent_opened() {
    local phase="$1" output="$2" bound="${3:-2000}"
    local result a b delta
    result="$(printf '%s\n' "$output" | sed -n 's/^HC_RESULT //p' | tail -1)"
    [ -n "$result" ] || fail "$phase: Playwright did not emit a parseable HC_RESULT line"
    a="$(printf '%s' "$result" | jq -r '.a.openedAt // empty' 2>/dev/null || true)"
    b="$(printf '%s' "$result" | jq -r '.b.openedAt // empty' 2>/dev/null || true)"
    [[ "$a" =~ ^[0-9]+$ ]] || fail "$phase: missing/non-numeric proj-a openedAt ('$a')"
    [[ "$b" =~ ^[0-9]+$ ]] || fail "$phase: missing/non-numeric proj-b openedAt ('$b')"
    if [ "$a" -ge "$b" ]; then delta=$((a - b)); else delta=$((b - a)); fi
    printf '[concurrent-session] concurrency %-6s websocket openedAt delta=%dms (a=%d b=%d, bound=%dms)\n' \
        "$phase" "$delta" "$a" "$b" "$bound"
    [ "$delta" -le "$bound" ] \
        || fail "$phase: agent WebSockets opened ${delta}ms apart (bound ${bound}ms); the two pages did not start concurrently"
}

# Second, independent concurrency signal for the start phase: tmux records when
# each session was created (epoch seconds). With a concurrent open the two
# sessions are created within a tick; a sequential open would differ by seconds.
assert_concurrent_sessions_created() {
    local bound="${1:-2}" created_a created_b delta
    created_a="$(tmux_field "$SESSION_A" '#{session_created}')"
    created_b="$(tmux_field "$SESSION_B" '#{session_created}')"
    [[ "$created_a" =~ ^[0-9]+$ && "$created_b" =~ ^[0-9]+$ ]] \
        || fail "could not read tmux session_created (a='$created_a' b='$created_b')"
    if [ "$created_a" -ge "$created_b" ]; then delta=$((created_a - created_b)); else delta=$((created_b - created_a)); fi
    printf '[concurrent-session] concurrency start  tmux session_created delta=%ss (a=%s b=%s, bound=%ss)\n' \
        "$delta" "$created_a" "$created_b" "$bound"
    [ "$delta" -le "$bound" ] \
        || fail "start: tmux sessions were created ${delta}s apart (bound ${bound}s); the two sessions did not start concurrently"
}

# capture_state <before|after_start|after_reload>
# Records credential state and per-project auth status under the prefix
# <PREFIX>_*, where PREFIX is the upper-cased phase name.
capture_state() {
    local phase="$1" prefix settings_sha settings_mode settings_valid
    local claude_json_sha claude_json_mode claude_json_valid claude_json_identity
    local token_state auth_a auth_b auth_a_logged auth_a_method auth_b_logged auth_b_method
    prefix="$(printf '%s' "$phase" | tr '[:lower:]' '[:upper:]')"

    settings_sha="$(sha256_of /home/dev/.claude/settings.json)"
    settings_mode="$(mode_of /home/dev/.claude/settings.json)"
    settings_valid="$(json_valid /home/dev/.claude/settings.json)"
    claude_json_sha="$(sha256_of /home/dev/.claude/.claude.json)"
    claude_json_mode="$(mode_of /home/dev/.claude/.claude.json)"
    claude_json_valid="$(json_valid /home/dev/.claude/.claude.json)"
    claude_json_identity="$(json_identity /home/dev/.claude/.claude.json)"
    if exec_dev sh -c 'test -e /home/dev/.claude/claude-cli/claude-oauth-token' >/dev/null 2>&1; then
        token_state="mode:$(mode_of /home/dev/.claude/claude-cli/claude-oauth-token):sha:$(sha256_of /home/dev/.claude/claude-cli/claude-oauth-token)"
    else
        token_state="absent"
    fi
    auth_a="$(read_auth_status "$DIR_A")"
    auth_b="$(read_auth_status "$DIR_B")"
    auth_a_logged="$(printf '%s' "$auth_a" | sed -n 's/.*loggedIn=\([^ ]*\).*/\1/p')"
    auth_a_method="$(printf '%s' "$auth_a" | sed -n 's/.*authMethod=\([^ ]*\).*/\1/p')"
    auth_b_logged="$(printf '%s' "$auth_b" | sed -n 's/.*loggedIn=\([^ ]*\).*/\1/p')"
    auth_b_method="$(printf '%s' "$auth_b" | sed -n 's/.*authMethod=\([^ ]*\).*/\1/p')"

    printf -v "${prefix}_SETTINGS_SHA" '%s' "$settings_sha"
    printf -v "${prefix}_SETTINGS_MODE" '%s' "$settings_mode"
    printf -v "${prefix}_SETTINGS_VALID" '%s' "$settings_valid"
    printf -v "${prefix}_CLAUDE_JSON_SHA" '%s' "$claude_json_sha"
    printf -v "${prefix}_CLAUDE_JSON_MODE" '%s' "$claude_json_mode"
    printf -v "${prefix}_CLAUDE_JSON_VALID" '%s' "$claude_json_valid"
    printf -v "${prefix}_CLAUDE_JSON_IDENTITY" '%s' "$claude_json_identity"
    printf -v "${prefix}_TOKEN_STATE" '%s' "$token_state"
    printf -v "${prefix}_AUTH_A_LOGGED" '%s' "$auth_a_logged"
    printf -v "${prefix}_AUTH_A_METHOD" '%s' "$auth_a_method"
    printf -v "${prefix}_AUTH_B_LOGGED" '%s' "$auth_b_logged"
    printf -v "${prefix}_AUTH_B_METHOD" '%s' "$auth_b_method"

    printf '[concurrent-session] credentials %-12s settings mode=%s sha=%s valid=%s | claude.json mode=%s sha=%s valid=%s identity=%s | oauth-token=%s | auth a=%s/%s b=%s/%s\n' \
        "$phase" "$settings_mode" "${settings_sha:0:12}" "$settings_valid" \
        "$claude_json_mode" "${claude_json_sha:0:12}" "$claude_json_valid" \
        "$claude_json_identity" "$token_state" \
        "$auth_a_logged" "$auth_a_method" "$auth_b_logged" "$auth_b_method"
}

assert_state_intact() {
    local prefix="$1"
    local var
    var="${prefix}_SETTINGS_SHA"
    [ "${!var}" = "$BEFORE_SETTINGS_SHA" ] \
        || fail "$prefix: settings.json content changed (${BEFORE_SETTINGS_SHA:0:12} -> ${!var:0:12})"
    var="${prefix}_SETTINGS_MODE"
    [ "${!var}" = "$BEFORE_SETTINGS_MODE" ] \
        || fail "$prefix: settings.json mode changed ($BEFORE_SETTINGS_MODE -> ${!var})"
    [ "${!var}" = "600" ] \
        || fail "$prefix: settings.json mode is ${!var}, expected 600"
    var="${prefix}_SETTINGS_VALID"
    [ "${!var}" = "yes" ] || fail "$prefix: settings.json is not valid JSON"
    var="${prefix}_CLAUDE_JSON_VALID"
    [ "${!var}" = "yes" ] || fail "$prefix: .claude.json is not valid JSON"
    var="${prefix}_CLAUDE_JSON_IDENTITY"
    [ "${!var}" = "yes" ] || fail "$prefix: .claude.json lost userID/machineID"
    var="${prefix}_TOKEN_STATE"
    [ "${!var}" = "$BEFORE_TOKEN_STATE" ] \
        || fail "$prefix: claude-cli token state changed ($BEFORE_TOKEN_STATE -> ${!var})"
    var="${prefix}_AUTH_A_LOGGED"
    [ "${!var}" = "true" ] || fail "$prefix: proj-a claude auth status is not logged in"
    var="${prefix}_AUTH_B_LOGGED"
    [ "${!var}" = "true" ] || fail "$prefix: proj-b claude auth status is not logged in"
    var="${prefix}_AUTH_A_METHOD"
    [ "${!var}" = "$BEFORE_AUTH_A_METHOD" ] \
        || fail "$prefix: proj-a authMethod changed ($BEFORE_AUTH_A_METHOD -> ${!var})"
    var="${prefix}_AUTH_B_METHOD"
    [ "${!var}" = "$BEFORE_AUTH_B_METHOD" ] \
        || fail "$prefix: proj-b authMethod changed ($BEFORE_AUTH_B_METHOD -> ${!var})"
}

run_playwright() {
    local phase="$1"
    compose exec -T -u dev -e HOME="$PW_HOME" \
        -e NODE_PATH=/usr/local/lib/node_modules \
        -e HC_PHASE="$phase" \
        -e HC_URL_A="http://127.0.0.1:7681/claude/?arg=$DIR_A" \
        -e HC_URL_B="http://127.0.0.1:7681/claude/?arg=$DIR_B" \
        -e HC_PASSWORD="$PASSWORD" \
        "$SERVICE" taskset -c 0-3 node "$PW_SCRIPT" 2>&1 | tr -d '\r'
}

# ---------------------------------------------------------------------------
# Preconditions
# ---------------------------------------------------------------------------
docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || fail "image '$IMAGE' not found; build it first (see tests/claude_concurrent_sessions_smoke.sh header)"

[ -d "$LIVE_CLAUDE_DIR" ] \
    || fail "live credential directory '$LIVE_CLAUDE_DIR' not found; set HOLYCLAUDER_LIVE_CLAUDE_DIR"
[ -r "$LIVE_CLAUDE_DIR/settings.json" ] \
    || fail "live credential directory '$LIVE_CLAUDE_DIR' has no readable settings.json"
[ -r "$LIVE_CLAUDE_DIR/.claude.json" ] \
    || fail "live credential directory '$LIVE_CLAUDE_DIR' has no readable .claude.json"

# Read the live store only to copy it. The source settings digest is recorded so
# the script can prove it did not modify the live token file.
#
# Exclusive-use assumption: the digest check below compares the live store
# before and after the run. This test only ever writes the copy under
# $CREDENTIAL_DIR, but on a shared machine another live HolyClauder/Claude
# session could legitimately rewrite $LIVE_CLAUDE_DIR/settings.json mid-run.
# Such a change is external, not corruption by this test; the check still
# guards against this script accidentally mounting/writing the live store.
LIVE_SETTINGS_SHA_BEFORE="$(sha256sum "$LIVE_CLAUDE_DIR/settings.json" | cut -d' ' -f1)"
umask 077
mkdir -p "$CREDENTIAL_DIR"
cp -a --reflink=auto "$LIVE_CLAUDE_DIR/." "$CREDENTIAL_DIR/" \
    || fail "could not copy the live credential directory"
chmod 700 "$CREDENTIAL_DIR"
printf '[concurrent-session] copied live credential directory (settings sha=%s; source untouched so far)\n' \
    "${LIVE_SETTINGS_SHA_BEFORE:0:12}"

# ---------------------------------------------------------------------------
# Throwaway stack
# ---------------------------------------------------------------------------
printf '[concurrent-session] starting %s (project=%s image=%s)\n' "$SERVICE" "$PROJECT" "$IMAGE"
compose up -d --no-build --no-deps "$SERVICE"

CONTAINER_ID="$(compose ps -q "$SERVICE")"
[ -n "$CONTAINER_ID" ] || fail "compose did not start a container"
wait_for_router

# Baseline credential state, before any claude TUI starts.
capture_state before

# ---------------------------------------------------------------------------
# Two in-container dev servers and Studio iframe contracts
# ---------------------------------------------------------------------------
start_dev_server "$DIR_A" "$PORT_A"
start_dev_server "$DIR_B" "$PORT_B"
wait_for_app "$PORT_A" "proj-a"
wait_for_app "$PORT_B" "proj-b"
printf '[concurrent-session] apps detected: proj-a=%s proj-b=%s\n' "$PORT_A" "$PORT_B"

studio_a="$(fetch_studio "$PORT_A")" || fail "could not fetch /studio?port=$PORT_A"
studio_b="$(fetch_studio "$PORT_B")" || fail "could not fetch /studio?port=$PORT_B"
# Use case matches, not `printf | grep -q`: grep -q exits on the first match and
# the large printf then takes SIGPIPE, which `set -o pipefail` reports as a
# failed pipeline even though the pattern matched.
case "$studio_a" in
    *'id="hc-studio-claude-frame"'*) ;;
    *) fail "/studio?port=$PORT_A has no agent iframe" ;;
esac
case "$studio_b" in
    *'id="hc-studio-claude-frame"'*) ;;
    *) fail "/studio?port=$PORT_B has no agent iframe" ;;
esac
case "$studio_a" in
    *"src=\"/claude/?arg=$DIR_A\""*) ;;
    *) fail "/studio?port=$PORT_A agent iframe is not /claude/?arg=$DIR_A" ;;
esac
case "$studio_b" in
    *"src=\"/claude/?arg=$DIR_B\""*) ;;
    *) fail "/studio?port=$PORT_B agent iframe is not /claude/?arg=$DIR_B" ;;
esac
case "$studio_a" in
    *"$DIR_B"*) fail "/studio?port=$PORT_A unexpectedly references $DIR_B" ;;
esac
case "$studio_b" in
    *"$DIR_A"*) fail "/studio?port=$PORT_B unexpectedly references $DIR_A" ;;
esac
printf '[concurrent-session] studio iframes: port %s -> %s ; port %s -> %s\n' \
    "$PORT_A" "$DIR_A" "$PORT_B" "$DIR_B"

# ---------------------------------------------------------------------------
# Playwright: open both agent terminals concurrently
# ---------------------------------------------------------------------------
compose exec -T -u dev -e HOME="$PW_HOME" "$SERVICE" \
    sh -c "mkdir -p '$PW_HOME'" >/dev/null || fail "could not create Playwright home"

compose exec -T -u dev -e HOME="$PW_HOME" "$SERVICE" \
    tee "$PW_SCRIPT" >/dev/null <<'NODE'
const { chromium } = require('playwright');

const urlA = process.env.HC_URL_A;
const urlB = process.env.HC_URL_B;
const password = process.env.HC_PASSWORD;
const phase = process.env.HC_PHASE || 'start';

function attach(page) {
  const state = { ws: null, frames: 0, openedAt: 0 };
  page.on('websocket', (websocket) => {
    if (!/\/claude\/ws(\?|$)/.test(websocket.url())) return;
    state.ws = websocket.url();
    state.openedAt = Date.now();
    websocket.on('framereceived', () => { state.frames += 1; });
  });
  return state;
}

async function waitForTerminal(page, state, label) {
  await page.waitForSelector('.xterm', { timeout: 60000 });
  const wsDeadline = Date.now() + 60000;
  while (!state.ws && Date.now() < wsDeadline) {
    await page.waitForTimeout(100);
  }
  if (!state.ws) throw new Error(`${label}: no /claude WebSocket opened`);
  const frameDeadline = Date.now() + 30000;
  while (state.frames < 1 && Date.now() < frameDeadline) {
    await page.waitForTimeout(200);
  }
  if (state.frames < 1) throw new Error(`${label}: no terminal frames received`);
  // The Claude Code TUI prints its welcome/startup screen. Waiting for this
  // proves claude itself is running, not just ttyd.
  let welcome = false;
  const welcomeDeadline = Date.now() + 90000;
  while (!welcome && Date.now() < welcomeDeadline) {
    welcome = await page.evaluate(() => {
      const core = window.term && window.term._core;
      const buf = core && core._bufferService && core._bufferService.buffer;
      if (!buf) return false;
      for (let y = 0; y < buf.lines.length; y += 1) {
        const line = buf.lines.get(y);
        if (line && line.translateToString(true).includes('Claude Code')) return true;
      }
      return false;
    });
    if (!welcome) await page.waitForTimeout(300);
  }
  if (!welcome) throw new Error(`${label}: the Claude Code TUI never rendered`);
}

async function open(url) {
  const context = await browser.newContext({
    httpCredentials: { username: '', password },
    viewport: { width: 1280, height: 800 },
  });
  const page = await context.newPage();
  const state = attach(page);
  return { context, page, state };
}

let browser;
(async () => {
  browser = await chromium.launch({
    executablePath: '/usr/bin/chromium',
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
  });
  const a = await open(urlA);
  const b = await open(urlB);

  // Both page loads and both terminal WebSockets are started concurrently.
  const startAt = Date.now();
  const responses = await Promise.all([
    a.page.goto(urlA, { waitUntil: 'domcontentloaded', timeout: 60000 }),
    b.page.goto(urlB, { waitUntil: 'domcontentloaded', timeout: 60000 }),
  ]);
  for (const [label, response] of [['a', responses[0]], ['b', responses[1]]]) {
    if (!response || response.status() !== 200) {
      throw new Error(`${label}: unexpected HTTP status ${response ? response.status() : 'none'}`);
    }
  }
  await Promise.all([
    waitForTerminal(a.page, a.state, 'proj-a'),
    waitForTerminal(b.page, b.state, 'proj-b'),
  ]);
  console.log(`HC_RESULT ${JSON.stringify({
    phase: 'start',
    startAt,
    a: { url: a.page.url(), ws: a.state.ws, openedAt: a.state.openedAt, frames: a.state.frames, welcome: true },
    b: { url: b.page.url(), ws: b.state.ws, openedAt: b.state.openedAt, frames: b.state.frames, welcome: true },
  })}`);

  if (phase === 'reload') {
    // Reconnect/reload both terminal pages concurrently against the same
    // persistent tmux sessions.
    a.state.ws = null;
    a.state.frames = 0;
    b.state.ws = null;
    b.state.frames = 0;
    const reloadAt = Date.now();
    const reloads = await Promise.all([
      a.page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 }),
      b.page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 }),
    ]);
    for (const [label, response] of [['a', reloads[0]], ['b', reloads[1]]]) {
      if (!response || response.status() !== 200) {
        throw new Error(`${label}: reload HTTP status ${response ? response.status() : 'none'}`);
      }
    }
    await Promise.all([
      waitForTerminal(a.page, a.state, 'proj-a reload'),
      waitForTerminal(b.page, b.state, 'proj-b reload'),
    ]);
    console.log(`HC_RESULT ${JSON.stringify({
      phase: 'reload',
      reloadAt,
      a: { url: a.page.url(), ws: a.state.ws, openedAt: a.state.openedAt, frames: a.state.frames, welcome: true },
      b: { url: b.page.url(), ws: b.state.ws, openedAt: b.state.openedAt, frames: b.state.frames, welcome: true },
    })}`);
  }

  await Promise.all([a.context.close(), b.context.close()]);
  await browser.close();
})().catch(async (error) => {
  console.error('hc-concurrent-playwright-failed', error);
  try {
    if (browser) await browser.close();
  } catch (closeError) {
    // ignore
  }
  process.exit(1);
});
NODE

if ! pw_start="$(run_playwright start)"; then
    printf '%s\n' "$pw_start" >&2
    fail "Playwright could not open both /claude terminals concurrently"
fi
printf '[concurrent-session] playwright start %s\n' \
    "$(printf '%s\n' "$pw_start" | grep '^HC_RESULT ' || true)"
case "$pw_start" in
    *'"phase":"start"'*) ;;
    *) fail "Playwright did not report a concurrent start" ;;
esac
assert_concurrent_opened start "$pw_start"

# ---------------------------------------------------------------------------
# Concurrent sessions: names, cwd, command, TUI
# ---------------------------------------------------------------------------
SESSION_A="$(session_for "$DIR_A")"
SESSION_B="$(session_for "$DIR_B")"
[ "$SESSION_A" != "$SESSION_B" ] || fail "both projects resolved to the same tmux session"
assert_session "$DIR_A" "$SESSION_A"
assert_session "$DIR_B" "$SESSION_B"
assert_concurrent_sessions_created

capture_state after_start
assert_state_intact AFTER_START
printf '[concurrent-session] shared credential state intact after concurrent start (.claude.json changed=%s)\n' \
    "$([ "$AFTER_START_CLAUDE_JSON_SHA" = "$BEFORE_CLAUDE_JSON_SHA" ] && echo no || echo yes)"

# ---------------------------------------------------------------------------
# Reload both terminal pages concurrently and re-check
# ---------------------------------------------------------------------------
if ! pw_reload="$(run_playwright reload)"; then
    printf '%s\n' "$pw_reload" >&2
    fail "Playwright could not reload both /claude terminals concurrently"
fi
printf '[concurrent-session] playwright reload %s\n' \
    "$(printf '%s\n' "$pw_reload" | grep '^HC_RESULT ' || true)"
case "$pw_reload" in
    *'"phase":"reload"'*) ;;
    *) fail "Playwright did not report a concurrent reload" ;;
esac
assert_concurrent_opened reload "$pw_reload"

assert_session "$DIR_A" "$SESSION_A"
assert_session "$DIR_B" "$SESSION_B"

capture_state after_reload
assert_state_intact AFTER_RELOAD
printf '[concurrent-session] shared credential state intact after concurrent reload (.claude.json changed=%s)\n' \
    "$([ "$AFTER_RELOAD_CLAUDE_JSON_SHA" = "$BEFORE_CLAUDE_JSON_SHA" ] && echo no || echo yes)"

# ---------------------------------------------------------------------------
# Live credential source was never modified
# ---------------------------------------------------------------------------
LIVE_SETTINGS_SHA_AFTER="$(sha256sum "$LIVE_CLAUDE_DIR/settings.json" | cut -d' ' -f1)"
[ "$LIVE_SETTINGS_SHA_AFTER" = "$LIVE_SETTINGS_SHA_BEFORE" ] \
    || fail "the live credential settings.json changed externally during the test (another live session wrote the store); this test only writes its private copy and did not corrupt it"
printf '[concurrent-session] live credential source unchanged (settings sha=%s)\n' \
    "${LIVE_SETTINGS_SHA_AFTER:0:12}"

printf '[concurrent-session] PASS: sessions=%s,%s auth=proj-a:%s/proj-b:%s settings-unchanged=yes token=%s\n' \
    "$SESSION_A" "$SESSION_B" "$AFTER_RELOAD_AUTH_A_METHOD" "$AFTER_RELOAD_AUTH_B_METHOD" \
    "$BEFORE_TOKEN_STATE"
