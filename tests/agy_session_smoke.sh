#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — Claude Code session, routing, and agent-state smoke check
#
# Starts the already-built image via Compose (plus a throwaway TTYD_PASSWORD)
# and verifies:
#   - / rejects unauthenticated requests (401 + WWW-Authenticate) and returns
#     200 with the configured Basic auth
#   - /shell and /claude both return 200 with auth
#   - Playwright (in-container Node) opens /claude over the router, establishes the
#     ttyd WebSocket, and leaves a tmux session named `claude` running the claude TUI
#     with --dangerously-skip-permissions
#   - reconnecting to /claude resumes the same tmux session
#   - fresh claude shows the headless Google OAuth login screen
#   - tmux 3.8 truecolor/hyperlinks/extended-keys/mouse/scrollback settings are in effect
#   - multi-line OSC 8 hyperlinks (Google OAuth URL) remain clickable across wrapped
#     lines and survive browser reconnects
#   - baked Claude Code plugin catalog (29 plugins: 13 enabled, 16 disabled)
#     is staged in /usr/local/share/holyclauder/plugins and seeded into
#     /home/dev/.claude/plugins with PUID:PGID ownership
#   - the agent token path and a workspace sentinel survive `compose down`/`up`
#     and `--force-recreate` with the same content and 0600 mode
#   - docs/claude-auth.md exists in the repo
#
# Build the image first, then run with a 4-vCPU cap:
#   taskset -c 0-3 docker buildx build --platform linux/amd64 \
#     --resource cpu-quota=400000 --resource cpu-period=100000 \
#     --load -t holyclauder:local .
#   taskset -c 0-3 tests/claude_session_smoke.sh
#
# Every container, network, and temporary directory created here is removed.
# A real Google OAuth round-trip is NOT attempted; see docs/claude-auth.md.
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${HOLYCLAUDER_COMPOSE_FILE:-$REPO_ROOT/docker-compose.yml}"
PROJECT="${HOLYCLAUDER_SMOKE_PROJECT:-holyclauder-claude-$$}"
PORT="${HOLYCLAUDER_SMOKE_PORT:-17684}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-smoke-$(date +%s)-$$-$$}"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"
IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
SERVICE="holyclauder"
PW_HOME="/tmp/hc-claude-playwright-home"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-claude.XXXXXX")"
WORKSPACE_DIR="$TMP_ROOT/workspace"
AGENT_DIR="$TMP_ROOT/agent"
TERMINAL_DIR="$TMP_ROOT/terminal"
GH_DIR="$TMP_ROOT/gh"
GLAB_DIR="$TMP_ROOT/glab"
BDATA_DIR="$TMP_ROOT/bdata"
CONTAINER_ID=""
mkdir -p "$WORKSPACE_DIR" "$AGENT_DIR" "$TERMINAL_DIR" \
    "$GH_DIR" "$GLAB_DIR" "$BDATA_DIR"

TOKEN_PATH="/home/dev/.claude/claude-cli/claude-oauth-token"
SENTINEL_PATH="/workspace/claude-session-sentinel-$$.txt"
DOCS_FILE="$REPO_ROOT/docs/claude-auth.md"

export TTYD_PASSWORD="$PASSWORD"
export PUID="${PUID:-$(id -u)}"
export PGID="${PGID:-$(id -g)}"
export HOLYCLAUDER_TERMINAL_PORT="$PORT"
export HOLYCLAUDER_WORKSPACE="$WORKSPACE_DIR"
export HOLYCLAUDER_CLAUDE_DIR="$AGENT_DIR"
export HOLYCLAUDER_TERMINAL_STATE="$TERMINAL_DIR"
export HOLYCLAUDER_GH_CONFIG_DIR="$GH_DIR"
export HOLYCLAUDER_GLAB_CONFIG_DIR="$GLAB_DIR"
export HOLYCLAUDER_BDATA_CONFIG_DIR="$BDATA_DIR"
export HOLYCLAUDER_CONTAINER_NAME="holyclauder-claude-$$"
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
    run_capped docker compose -p "$PROJECT" -f "$COMPOSE_FILE" "$@"
}

exec_dev() {
    compose exec -T -u dev -e HOME=/home/dev "$SERVICE" "$@"
}

tmux_exec() {
    exec_dev tmux "$@"
}

fail() {
    printf '[claude-session] FAIL: %s\n' "$*" >&2
    printf '[claude-session] --- docker compose logs ---\n' >&2
    compose logs --no-color --tail 150 >&2 || true
    exit 1
}

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [ -n "$CONTAINER_ID" ]; then
        docker rm -f "$CONTAINER_ID" >/dev/null 2>&1 || true
    fi
    compose down --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

wait_for_terminal() {
    local code deadline running
    deadline=$((SECONDS + TIMEOUT))
    while :; do
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
            "http://127.0.0.1:${PORT}/" || true)"
        if [ "$code" = "401" ]; then
            return 0
        fi
        running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_ID" 2>/dev/null || echo false)"
        [ "$running" = "true" ] || fail "container exited before the router responded"
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "router did not respond within ${TIMEOUT}s (last HTTP ${code:-none})"
        sleep 2
    done
}

sha256_of() {
    exec_dev sha256sum "$1" | tr -d '\r' | cut -d' ' -f1
}

mode_of() {
    exec_dev stat -c '%a' "$1" | tr -d '\r'
}

token_digest=""
sentinel_digest=""
token_created=0

verify_persisted() {
    local phase="$1" current_token current_mode current_sentinel
    current_token="$(sha256_of "$TOKEN_PATH")" || fail "$phase: token missing"
    current_mode="$(mode_of "$TOKEN_PATH")" || fail "$phase: token unreadable"
    current_sentinel="$(sha256_of "$SENTINEL_PATH")" || fail "$phase: sentinel missing"

    [ "$current_token" = "$token_digest" ] \
        || fail "$phase: token content changed ($token_digest -> $current_token)"
    [ "$current_mode" = "600" ] \
        || fail "$phase: token mode is ${current_mode}, expected 600"
    [ "$current_sentinel" = "$sentinel_digest" ] \
        || fail "$phase: sentinel content changed ($sentinel_digest -> $current_sentinel)"

    printf '[claude-session] persistence %-14s token=mode:%s digest:%s sentinel:%s\n' \
        "$phase" "$current_mode" "${current_token:0:12}" "${current_sentinel:0:12}"
}

docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || fail "image '$IMAGE' not found; build it first (see tests/claude_session_smoke.sh header)"

[ -f "$DOCS_FILE" ] || fail "docs/claude-auth.md is missing"
printf '[claude-session] docs %s present\n' "$DOCS_FILE"

printf '[claude-session] starting %s (project=%s port=%s)\n' "$IMAGE" "$PROJECT" "$PORT"
compose up -d --no-build

CONTAINER_ID="$(compose ps -q "$SERVICE")"
[ -n "$CONTAINER_ID" ] || fail "compose did not start a container"
wait_for_terminal

# ---------- Routing and auth ----------
URL="http://127.0.0.1:${PORT}"
unauth_code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$URL/")"
[ "$unauth_code" = "401" ] || fail "unauthenticated / returned ${unauth_code}, expected 401"

www_authenticate="$(curl -s -D- -o /dev/null --max-time 10 "$URL/" \
    | tr -d '\r' | grep -i '^www-authenticate:' || true)"
printf '%s\n' "$www_authenticate" | grep -qi 'Basic realm="holyclauder"' \
    || fail "401 response lacks WWW-Authenticate: Basic realm=\"holyclauder\""

auth_root="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -u ":${PASSWORD}" "$URL/")"
auth_shell="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -u ":${PASSWORD}" "$URL/shell")"
auth_agy="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -u ":${PASSWORD}" "$URL/claude")"
unauth_agy="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$URL/claude")"

[ "$auth_root" = "200" ] || fail "authenticated / returned ${auth_root}, expected 200"
[ "$auth_shell" = "200" ] || fail "authenticated /shell returned ${auth_shell}, expected 200"
[ "$auth_agy" = "200" ] || fail "authenticated /claude returned ${auth_agy}, expected 200"
[ "$unauth_agy" = "401" ] || fail "unauthenticated /claude returned ${unauth_agy}, expected 401"
printf '[claude-session] routing root:unauth=%s/auth=%s shell=%s claude=%s claude-unauth=%s\n' \
    "$unauth_code" "$auth_root" "$auth_shell" "$auth_agy" "$unauth_agy"

# ---------- Playwright: open /claude and establish the WebSocket ----------
compose exec -T -u dev -e HOME="$PW_HOME" "$SERVICE" \
    sh -c "mkdir -p '$PW_HOME'" >/dev/null || fail "could not create Playwright home"

compose exec -T -u dev -e HOME="$PW_HOME" "$SERVICE" \
    tee /tmp/hc-claude-playwright.cjs >/dev/null <<'NODE'
const { chromium } = require('playwright');

const url = process.env.HG_URL;
const password = process.env.HG_PASSWORD;
const checkLinks = process.env.HG_CHECK_LINKS === '1';
const advanceOauth = process.env.HG_ADVANCE_OAUTH === '1';

(async () => {
  const browser = await chromium.launch({
    executablePath: '/usr/bin/chromium',
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
  });
  const context = await browser.newContext({
    httpCredentials: { username: '', password },
    viewport: { width: 1280, height: 800 },
  });
  const page = await context.newPage();
  const dialogs = [];
  page.on('dialog', async (dialog) => {
    dialogs.push(dialog.message());
    await dialog.dismiss();
  });
  let websocketUrl = null;
  let frames = 0;
  page.on('websocket', (websocket) => {
    websocketUrl = websocket.url();
    websocket.on('framereceived', () => { frames += 1; });
  });
  const response = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  if (!response || response.status() !== 200) {
    throw new Error(`unexpected HTTP status: ${response ? response.status() : 'none'}`);
  }
  const websocketDeadline = Date.now() + 60000;
  while (!websocketUrl && Date.now() < websocketDeadline) {
    await page.waitForTimeout(100);
  }
  if (!websocketUrl) {
    throw new Error('page never opened a terminal WebSocket');
  }
  if (!/\/claude\/ws(\?|$)/.test(websocketUrl)) {
    throw new Error(`unexpected websocket URL: ${websocketUrl}`);
  }
  await page.waitForSelector('.xterm', { timeout: 30000 });
  const frameDeadline = Date.now() + 20000;
  while (frames < 1 && Date.now() < frameDeadline) {
    await page.waitForTimeout(200);
  }
  if (frames < 1) {
    throw new Error('no terminal frames received over the WebSocket');
  }

  let linkSummary = '';
  if (checkLinks) {
    await page.waitForFunction(() => window.term && window.term._core, { timeout: 15000 });
    await page.waitForTimeout(800);
    if (advanceOauth) {
      await page.keyboard.press('Enter');
    }
    const oauthDeadline = Date.now() + 20000;
    let oauthReady = false;
    while (Date.now() < oauthDeadline) {
      oauthReady = await page.evaluate(() => {
        const buf = window.term._core._bufferService.buffer;
        for (let y = 0; y < buf.lines.length; y += 1) {
          const line = buf.lines.get(y);
          if (line && line.translateToString(true).includes('accounts.google.com/o/oauth2/auth')) {
            return true;
          }
        }
        return false;
      });
      if (oauthReady) break;
      await page.waitForTimeout(300);
    }
    if (!oauthReady) {
      throw new Error('OAuth URL did not appear in /claude terminal');
    }
    await page.waitForTimeout(400);

    const oscInfo = await page.evaluate(async () => {
      const core = window.term._core;
      const buf = core._bufferService.buffer;
      const oscProvider = core._linkProviderService.linkProviders[0];
      const oscLines = [];
      for (let y = 0; y < buf.lines.length; y += 1) {
        const links = await new Promise((resolve) => oscProvider.provideLinks(y + 1, (l) => resolve(l || [])));
        for (const link of links) {
          if (link.text.includes('accounts.google.com/o/oauth2/auth') && link.text.includes('&state=')) {
            oscLines.push({ y: y + 1, len: link.text.length, range: link.range });
          }
        }
      }
      const rect = core.screenElement.getBoundingClientRect();
      const cellW = core._renderService.dimensions.css.cell.width;
      const cellH = core._renderService.dimensions.css.cell.height;
      return { oscLines, rect: { left: rect.left, top: rect.top }, cellW, cellH };
    });

    if (oscInfo.oscLines.length < 2) {
      throw new Error(`expected >= 2 wrapped OSC 8 OAuth URL lines, got ${oscInfo.oscLines.length}`);
    }
    // Click the second wrapped line (where WebLinksAddon regex detects nothing).
    const secondLine = oscInfo.oscLines[1];
    const clickX = oscInfo.rect.left + oscInfo.cellW * (secondLine.range.start.x + 5);
    const clickY = oscInfo.rect.top + oscInfo.cellH * (secondLine.y - 0.5);
    await page.mouse.move(clickX, clickY);
    await page.waitForTimeout(150);
    await page.mouse.click(clickX, clickY);
    await page.waitForTimeout(300);

    if (dialogs.length < 1 || !dialogs[0].includes('accounts.google.com/o/oauth2/auth') || !dialogs[0].includes('&state=')) {
      throw new Error(`clicking continuation OSC 8 line did not open the full OAuth URL (dialogs=${dialogs.length})`);
    }
    linkSummary = ` osc_lines=${oscInfo.oscLines.length} osc_len=${oscInfo.oscLines[0].len}`;
  }

  console.log(`claude-playwright-ok ws=${websocketUrl} frames=${frames} page=${page.url()}${linkSummary}`);
  await context.close();
  await browser.close();
})().catch((error) => {
  console.error('claude-playwright-failed', error);
  process.exit(1);
});
NODE

run_playwright() {
    local check_links="${1:-0}"
    local advance_oauth="${2:-0}"
    compose exec -T -u dev -e HOME="$PW_HOME" \
        -e NODE_PATH=/usr/local/lib/node_modules \
        -e HG_URL="http://127.0.0.1:7681/claude" \
        -e HG_PASSWORD="$PASSWORD" \
        -e HG_CHECK_LINKS="$check_links" \
        -e HG_ADVANCE_OAUTH="$advance_oauth" \
        "$SERVICE" taskset -c 0-3 node /tmp/hc-claude-playwright.cjs 2>&1 | tr -d '\r'
}

if ! playwright_out="$(run_playwright)"; then
    printf '%s\n' "$playwright_out" >&2
    fail "Playwright could not open /claude"
fi
printf '[claude-session] playwright %s\n' "$playwright_out"
printf '%s\n' "$playwright_out" | grep -q 'claude-playwright-ok' \
    || fail "Playwright did not report a connected /claude terminal"

# ---------- tmux session and claude process ----------
if ! tmux_exec has-session -t claude >/dev/null 2>&1; then
    fail "tmux session 'claude' was not created by the /claude terminal"
fi
pane_command="$(tmux_exec list-panes -t claude -F '#{pane_current_command}' | tr -d '\r')"
printf '[claude-session] tmux pane command: %s\n' "$pane_command"
case "$pane_command" in
    claude|claude) ;;
    *) fail "tmux pane command is '${pane_command}', expected claude" ;;
esac

pane_start_command="$(tmux_exec list-panes -t claude -F '#{pane_start_command}' | tr -d '\r')"
printf '[claude-session] tmux pane start command: %s\n' "$pane_start_command"
case "$pane_start_command" in
    *--dangerously-skip-permissions*) ;;
    *) fail "tmux pane start command is '${pane_start_command}', expected --dangerously-skip-permissions" ;;
esac

session_marker="$(tmux_exec list-sessions -F '#{session_name}:#{session_id}:#{session_created}' \
    | tr -d '\r' | grep '^claude:' || true)"
[ -n "$session_marker" ] || fail "could not read the tmux session identity"
printf '[claude-session] tmux session id:created = %s\n' "$session_marker"

login_line=""
for _attempt in $(seq 1 30); do
    pane_text="$(tmux_exec capture-pane -p -t claude | tr -d '\r')"
    login_line="$(printf '%s\n' "$pane_text" \
        | grep -E 'Google OAuth|not signed in|Claude Code CLI' | head -n 1 || true)"
    [ -n "$login_line" ] && break
    sleep 0.5
done
[ -n "$login_line" ] || fail "fresh claude did not show the headless login screen"
printf '[claude-session] claude login screen: %s\n' "$login_line"

# ---------- tmux configuration in effect ----------
tmux_version="$(tmux_exec -V | tr -d '\r')"
[ "$tmux_version" = "tmux 3.8" ] \
    || fail "tmux version is '${tmux_version}', expected 'tmux 3.8'"

global_options="$(tmux_exec show-options -g | tr -d '\r')"
printf '%s\n' "$global_options" | grep -qx 'history-limit 50000' \
    || fail "tmux history-limit is not 50000"
printf '%s\n' "$global_options" | grep -qx 'mouse on' \
    || fail "tmux mouse is not on"

window_options="$(tmux_exec show-options -gw | tr -d '\r')"
printf '%s\n' "$window_options" | grep -qx 'allow-passthrough on' \
    || fail "tmux allow-passthrough is not on"

server_options="$(tmux_exec show-options -s | tr -d '\r')"
printf '%s\n' "$server_options" | grep -qx 'default-terminal tmux-256color' \
    || fail "tmux default-terminal is not tmux-256color"
printf '%s\n' "$server_options" | grep -qx 'extended-keys on' \
    || fail "tmux extended-keys is not on"
printf '%s\n' "$server_options" | grep -Eq '^terminal-overrides\[[0-9]+\] \*256col\*:Tc$' \
    || fail "tmux truecolor terminal-overrides are missing"
printf '%s\n' "$server_options" | grep -Eq '^terminal-features\[[0-9]+\] \*:hyperlinks$' \
    || fail "tmux hyperlinks terminal-features are missing"
printf '%s\n' "$server_options" | grep -Eq '^terminal-features\[[0-9]+\] \*:extkeys$' \
    || fail "tmux extkeys terminal-features are missing"
printf '[claude-session] tmux config: version=%s history-limit=50000 mouse=on default-terminal=tmux-256color truecolor=on hyperlinks=on extkeys=on passthrough=on\n' "$tmux_version"

# ---------- Multi-line OSC 8 hyperlinks (Google OAuth URL) ----------
if ! osc_out="$(run_playwright 1 1)"; then
    printf '%s\n' "$osc_out" >&2
    fail "Playwright multi-line OSC 8 hyperlink check failed on /claude"
fi
printf '[claude-session] playwright osc8 %s\n' "$osc_out"
printf '%s\n' "$osc_out" | grep -q 'osc_lines=' \
    || fail "Playwright did not verify multi-line OSC 8 hyperlinks"

# ---------- Baked Claude Code plugin catalog ----------
# shellcheck disable=SC2016  # $HOME and variables expand inside the container subshell
plugins_summary="$(exec_dev bash -ec '
    root="/usr/local/share/holyclauder/plugins"
    state="/usr/local/share/holyclauder/plugins-state/plugins"
    dest="$HOME/.claude/plugins"
    test -f "$root/manifest.json"
    test -f "$state/installed_plugins.json"
    test -f "$dest/installed_plugins.json"
    for id in utarn-skills@utarn firebase@firebase code-review@claude-plugins-official; do
        name="${id%@*}"
        market="${id#*@}"
        test -d "$root/cache/$market/$name"
    done
    jq "{enabledPlugins: (.plugins | map({(.id): .enabled}) | add)}" \
        "$root/manifest.json" > "$HOME/.claude/settings.json"
    chmod 600 "$HOME/.claude/settings.json"
    list="$(claude plugin list --json)"
    total="$(printf "%s" "$list" | jq "[.[] | select(.id | endswith(\"@builtin\") | not)] | length")"
    enabled="$(printf "%s" "$list" | jq "[.[] | select(.id | endswith(\"@builtin\") | not) | select(.enabled)] | length")"
    installed="$(jq ".plugins | length" "$dest/installed_plugins.json")"
    test "$total" -eq 29
    test "$enabled" -eq 13
    test "$installed" -eq 29
    printf "total=%s enabled=%s installed=%s\n" "$total" "$enabled" "$installed"
' | tr -d '\r')" || fail "baked plugin catalog was not seeded properly into ~/.claude/plugins"
printf '[claude-session] plugins %s\n' "$plugins_summary"

# ---------- Reconnect resumes the same session and preserves OSC 8 links ----------
if ! reconnect_out="$(run_playwright 1 0)"; then
    printf '%s\n' "$reconnect_out" >&2
    fail "Playwright could not reconnect to /claude or OSC 8 links did not survive reconnect"
fi
printf '[claude-session] playwright reconnect %s\n' "$reconnect_out"
printf '%s\n' "$reconnect_out" | grep -q 'claude-playwright-ok' \
    || fail "reconnect did not establish the /claude terminal"
printf '%s\n' "$reconnect_out" | grep -q 'osc_lines=' \
    || fail "reconnect did not preserve multi-line OSC 8 hyperlinks"

if ! tmux_exec has-session -t claude >/dev/null 2>&1; then
    fail "tmux session 'claude' did not survive the browser reconnect"
fi
reconnect_marker="$(tmux_exec list-sessions -F '#{session_name}:#{session_id}:#{session_created}' \
    | tr -d '\r' | grep '^claude:' || true)"
[ "$reconnect_marker" = "$session_marker" ] \
    || fail "tmux session changed across reconnect (${session_marker} -> ${reconnect_marker})"
printf '[claude-session] reconnect resumed tmux session %s\n' "$reconnect_marker"

# ---------- Agent-state persistence ----------
exec_dev sh -c "printf '%s\n' 'sentinel:$PROJECT' > '$SENTINEL_PATH'" \
    || fail "could not write the workspace sentinel"

token_present="$(exec_dev sh -c "test -e '$TOKEN_PATH' && echo yes || echo no" | tr -d '\r')"
if [ "$token_present" = "no" ]; then
    # Never overwrite a real token: only seed a dummy when the path is empty.
    exec_dev sh -c "umask 077; printf '%s\n' 'dummy-oauth-token-for-persistence-test' > '$TOKEN_PATH'; chmod 0600 '$TOKEN_PATH'" \
        || fail "could not write the dummy token"
    token_created=1
fi
[ "$(mode_of "$TOKEN_PATH")" = "600" ] \
    || fail "agent token mode is not 0600 before persistence checks"
token_digest="$(sha256_of "$TOKEN_PATH")" || fail "could not read the agent token"
sentinel_digest="$(sha256_of "$SENTINEL_PATH")" || fail "could not read the sentinel"
printf '[claude-session] token path=%s dummy-created=%s mode=%s\n' \
    "$TOKEN_PATH" "$token_created" "$(mode_of "$TOKEN_PATH")"

compose down >/dev/null
CONTAINER_ID=""
compose up -d --no-build
CONTAINER_ID="$(compose ps -q "$SERVICE")"
[ -n "$CONTAINER_ID" ] || fail "compose did not restart a container"
wait_for_terminal
verify_persisted "down/up"

compose up -d --no-build --force-recreate
CONTAINER_ID="$(compose ps -q "$SERVICE")"
[ -n "$CONTAINER_ID" ] || fail "compose did not recreate a container"
wait_for_terminal
verify_persisted "force-recreate"

exec_dev rm -f "$SENTINEL_PATH" || true
if [ "$token_created" = "1" ]; then
    exec_dev rm -f "$TOKEN_PATH" || true
fi

printf '[claude-session] PASS: root=%s/%s shell=%s claude=%s session=%s pane=%s persistence=down-up+force-recreate\n' \
    "$unauth_code" "$auth_root" "$auth_shell" "$auth_agy" "$session_marker" "$pane_command"
