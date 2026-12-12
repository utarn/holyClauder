#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — remote browser smoke check
#
# Runs the already-built image directly (no Compose port collisions) and
# asserts the product boundary:
#   - the authenticated browser surface is 401 unauthenticated and 200 with
#     noVNC after Basic auth
#   - noVNC's WebSocket handshake works through the router listener
#   - Xvfb + openbox + Chromium render on the virtual display (CDP + PNG
#     screenshot), and navigating to a fixture at http://127.0.0.1:<port>/
#     emits absolute requests to the native origin with no /preview prefix
#   - VNC (5900), noVNC (6080), and Chromium CDP (9222) are loopback-only
#     inside the container and absent from published host ports
#   - a disabled configuration returns a clear 503 and starts no Chromium or
#     noVNC/VNC listeners
#
# Skipped (exit 0) when the image is not present, so it is safe in a checkout
# without a local build. Run with a 4-vCPU cap after building:
#   taskset -c 0-3 tests/browser_smoke.sh
# ==============================================================================
set -Eeuo pipefail

IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-browser-smoke-$(date +%s)-$$}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"
BROWSER_CONTAINER_PORT=7684
DEV_APP_PORT=8000

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    printf '[browser-smoke] SKIP: image %s not found; build it first\n' "$IMAGE"
    exit 0
fi

run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-browser.XXXXXX")"
ENABLED_NAME="holyclauder-browser-smoke-$$"
DISABLED_NAME="holyclauder-browser-disabled-$$"
ENABLED_TERM_PORT="${HOLYCLAUDER_SMOKE_PORT:-17685}"
ENABLED_BROWSER_PORT="${HOLYCLAUDER_SMOKE_BROWSER_PORT:-17686}"
DISABLED_TERM_PORT="${HOLYCLAUDER_SMOKE_DISABLED_PORT:-17689}"
DISABLED_BROWSER_PORT="${HOLYCLAUDER_SMOKE_DISABLED_BROWSER_PORT:-17690}"
PUID_VALUE="${PUID:-$(id -u)}"
PGID_VALUE="${PGID:-$(id -g)}"
[ "$PUID_VALUE" -eq 0 ] && PUID_VALUE=1000
[ "$PGID_VALUE" -eq 0 ] && PGID_VALUE=1000

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    docker rm -f "$ENABLED_NAME" "$DISABLED_NAME" >/dev/null 2>&1 || true
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

fail() {
    printf '[browser-smoke] FAIL: %s\n' "$*" >&2
    for name in "$ENABLED_NAME" "$DISABLED_NAME"; do
        if docker inspect "$name" >/dev/null 2>&1; then
            printf '[browser-smoke] --- logs: %s ---\n' "$name" >&2
            docker logs --tail 80 "$name" >&2 || true
        fi
    done
    exit 1
}

make_mounts() {
    local root="$1"
    mkdir -p "$root/workspace" "$root/agent" "$root/terminal" "$root/browser"
    chmod 0700 "$root/agent" "$root/browser"
}

run_stack() {
    local name="$1" terminal_port="$2" browser_port="$3" enabled="$4" root="$5"
    run_capped docker run -d --name "$name" \
        --shm-size=2g \
        -e TTYD_PASSWORD="$PASSWORD" \
        -e PUID="$PUID_VALUE" \
        -e PGID="$PGID_VALUE" \
        -e HOLYCLAUDER_BROWSER_ENABLED="$enabled" \
        -e HOLYCLAUDER_BROWSER_CONTAINER_PORT="$BROWSER_CONTAINER_PORT" \
        -e HOLYCLAUDER_BROWSER_NOVNC_PORT=6080 \
        -e HOLYCLAUDER_BROWSER_VNC_PORT=5900 \
        -e HOLYCLAUDER_BROWSER_CDP_PORT=9222 \
        -e HOLYCLAUDER_BROWSER_DISPLAY=:99 \
        -e HOLYCLAUDER_BROWSER_RESOLUTION=1440x900x24 \
        -e HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR=/home/dev/.config/holyclauder/browser \
        -e HOLYCLAUDER_BROWSER_DOWNLOAD_DIR=/home/dev/.local/state/browser/downloads \
        -e HOLYCLAUDER_PUBLISHED_PORTS= \
        -v "$root/workspace:/workspace" \
        -v "$root/agent:/home/dev/.claude" \
        -v "$root/terminal:/home/dev/.local/state" \
        -v "$root/browser:/home/dev/.config/holyclauder/browser" \
        -p "127.0.0.1:${terminal_port}:7681" \
        -p "127.0.0.1:${browser_port}:${BROWSER_CONTAINER_PORT}" \
        "$IMAGE" >/dev/null
}

wait_for_http() {
    local url="$1" expected="$2" label="$3" auth="${4:-}"
    local deadline=$((SECONDS + TIMEOUT)) code
    while :; do
        if [ -n "$auth" ]; then
            code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
                -u ":${PASSWORD}" "$url" || true)"
        else
            code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
                "$url" || true)"
        fi
        [ "$code" = "$expected" ] && return 0
        [ "$SECONDS" -lt "$deadline" ] \
            || fail "$label did not return $expected within ${TIMEOUT}s (last $code)"
        sleep 1
    done
}

exec_in() {
    local name="$1"
    shift
    run_capped docker exec -i -u dev -e HOME=/home/dev "$name" "$@"
}

make_mounts "$TMP_ROOT/enabled"
make_mounts "$TMP_ROOT/disabled"
printf 'holyclauder-browser-smoke-native-origin\n' \
    > "$TMP_ROOT/enabled/workspace/asset.txt"
cat > "$TMP_ROOT/enabled/workspace/index.html" <<'HTML'
<!doctype html>
<html><head><title>Native origin fixture</title></head>
<body>
<h1>native origin</h1>
<script>
fetch('/asset.txt')
  .then((response) => response.text())
  .then((text) => {
    document.body.dataset.asset = text.trim();
    window.__hcFixtureDone = true;
  });
</script>
</body></html>
HTML

run_stack "$ENABLED_NAME" "$ENABLED_TERM_PORT" "$ENABLED_BROWSER_PORT" 1 "$TMP_ROOT/enabled"
wait_for_http "http://127.0.0.1:${ENABLED_TERM_PORT}/" 401 "terminal router"

BASE="http://127.0.0.1:${ENABLED_BROWSER_PORT}"
wait_for_http "$BASE/" 401 "browser surface (unauthenticated)"
wait_for_http "$BASE/" 200 "browser surface (authenticated)" auth

UNAUTH="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$BASE/" || true)"
[ "$UNAUTH" = "401" ] || fail "unauthenticated browser surface returned ${UNAUTH}"
BODY="$(curl -s --max-time 5 -u ":${PASSWORD}" "$BASE/" || true)"
case "$BODY" in
    *noVNC*|*novnc*|*vnc*) ;;
    *) fail "authenticated browser surface did not serve noVNC: ${BODY:0:120}" ;;
esac
printf '[browser-smoke] browser surface: unauth=401 auth=200 noVNC served at /\n'

# --- WebSocket through the authenticated router listener ---------------------
wait_for_http "http://127.0.0.1:${ENABLED_BROWSER_PORT}/" 200 "noVNC startup" auth
WS_OUT="$(
    exec_in "$ENABLED_NAME" python3 - "$BROWSER_CONTAINER_PORT" "$PASSWORD" <<'PY' 2>&1
import asyncio
import base64
import sys

import aiohttp


async def main() -> None:
    port, password = sys.argv[1], sys.argv[2]
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    headers = {"Authorization": f"Basic {token}"}
    deadline = __import__("time").monotonic() + 60
    last = None
    while __import__("time").monotonic() < deadline:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(
                    f"ws://127.0.0.1:{port}/websockify", headers=headers
                ) as ws:
                    message = await ws.receive(timeout=5)
                    if message.type in (aiohttp.WSMsgType.BINARY, aiohttp.WSMsgType.TEXT):
                        print("ws-ok")
                        return
                    last = message.type
        except Exception as error:  # retry while noVNC/x11vnc warm up
            last = repr(error)
        await asyncio.sleep(0.5)
    raise SystemExit(f"websocket handshake failed: {last}")


asyncio.run(main())
PY
)" || fail "noVNC WebSocket through the router failed: ${WS_OUT}"
case "$WS_OUT" in
    *ws-ok*) ;;
    *) fail "noVNC WebSocket did not return a VNC frame: ${WS_OUT}" ;;
esac
printf '[browser-smoke] websocket: authenticated /websockify returns VNC data\n'

# --- Direct VNC/noVNC/CDP ports stay loopback-only and unpublished ----------
PORT_DEADLINE=$((SECONDS + TIMEOUT))
while :; do
    LISTENERS="$(exec_in "$ENABLED_NAME" bash -c 'ss -ltn 2>/dev/null' || true)"
    missing=""
    for port in 5900 6080 9222; do
        printf '%s\n' "$LISTENERS" | grep -Eq "127\\.0\\.0\\.1:${port}[[:space:]]" \
            || missing="$missing $port"
    done
    [ -z "$missing" ] && break
    [ "$SECONDS" -lt "$PORT_DEADLINE" ] \
        || fail "browser stack ports not loopback-listening:${missing}: ${LISTENERS}"
    sleep 1
done
printf '%s\n' "$LISTENERS" | grep -Eq '0\.0\.0\.0:(5900|6080|9222)[[:space:]]' \
    && fail "browser stack port is bound to 0.0.0.0"
PUBLISHED="$(docker port "$ENABLED_NAME" 2>/dev/null || true)"
case "$PUBLISHED" in
    *"5900/tcp"*|*"6080/tcp"*|*"9222/tcp"*)
        fail "VNC/noVNC/CDP leaked into published host ports: $PUBLISHED"
        ;;
esac
printf '[browser-smoke] ports: 5900/6080/9222 loopback-only and unpublished\n'

# --- Chromium render and native-origin navigation via CDP -------------------
exec_in "$ENABLED_NAME" bash -c \
    "cd /workspace && nohup python3 -m http.server ${DEV_APP_PORT} --bind 127.0.0.1 </dev/null >/tmp/fixture.log 2>&1 &" \
    || fail "could not start the native-origin fixture server"
CDP_OUT="$(
    exec_in "$ENABLED_NAME" python3 - "http://127.0.0.1:${DEV_APP_PORT}/" <<'PY' 2>&1
import asyncio
import base64
import sys
import time

import aiohttp


async def main() -> None:
    fixture = sys.argv[1]
    async with aiohttp.ClientSession() as session:
        for _ in range(120):
            try:
                async with session.get("http://127.0.0.1:9222/json/list") as response:
                    if response.status == 200:
                        targets = await response.json()
                        pages = [t for t in targets if t.get("type") == "page"]
                        if pages:
                            break
            except Exception:
                pass
            await asyncio.sleep(0.5)
        else:
            raise SystemExit("no CDP page target")
        async with session.ws_connect(pages[0]["webSocketDebuggerUrl"], max_msg_size=0) as ws:
            seq = 0

            async def call(method, params=None):
                nonlocal seq
                seq += 1
                await ws.send_json({"id": seq, "method": method, "params": params or {}})
                while True:
                    message = await ws.receive_json(timeout=30)
                    if message.get("id") == seq:
                        if "error" in message:
                            raise RuntimeError(message["error"])
                        return message.get("result", {})

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Page.navigate", {"url": fixture})
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                result = await call(
                    "Runtime.evaluate",
                    {"expression": "window.__hcFixtureDone === true", "returnByValue": True},
                )
                if result.get("result", {}).get("value"):
                    break
                await asyncio.sleep(0.2)
            else:
                raise SystemExit("fixture page did not finish loading")

            href = (await call(
                "Runtime.evaluate",
                {"expression": "location.href", "returnByValue": True},
            ))["result"]["value"]
            resources = (await call(
                "Runtime.evaluate",
                {
                    "expression": "performance.getEntriesByType('resource').map((e) => e.name)",
                    "returnByValue": True,
                },
            ))["result"]["value"]
            screenshot = await call("Page.captureScreenshot", {"format": "png"})
            png = base64.b64decode(screenshot["data"])
            if not href.startswith(fixture):
                raise SystemExit(f"unexpected native origin: {href}")
            if any("/preview/" in str(url) for url in resources):
                raise SystemExit(f"preview-prefixed resources: {resources}")
            if not any(str(url).startswith(fixture + "asset.txt") for url in resources):
                raise SystemExit(f"absolute asset did not reach native origin: {resources}")
            if len(png) < 1000 or not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise SystemExit("CDP screenshot is not a PNG")
            print(f"cdp-ok href={href} png={len(png)}")


asyncio.run(main())
PY
)" || fail "Chromium CDP navigation/screenshot failed: ${CDP_OUT}"
case "$CDP_OUT" in
    *cdp-ok*) ;;
    *) fail "unexpected CDP output: ${CDP_OUT}" ;;
esac
XDOUT="$(exec_in "$ENABLED_NAME" bash -c \
    'DISPLAY=:99 xdotool search --name "Chromium" 2>/dev/null | head -n 1' || true)"
[ -n "$XDOUT" ] || fail "xdotool could not find a Chromium window on the Xvfb display"
printf '[browser-smoke] render: %s\n' "$CDP_OUT"

# --- Disabled configuration: clear error, no browser processes or ports -----
run_stack "$DISABLED_NAME" "$DISABLED_TERM_PORT" "$DISABLED_BROWSER_PORT" 0 "$TMP_ROOT/disabled"
wait_for_http "http://127.0.0.1:${DISABLED_TERM_PORT}/" 401 "disabled terminal router"
wait_for_http "http://127.0.0.1:${DISABLED_BROWSER_PORT}/" 503 "disabled browser surface" auth
DISABLED_BODY="$(curl -s --max-time 5 -u ":${PASSWORD}" \
    "http://127.0.0.1:${DISABLED_BROWSER_PORT}/" || true)"
printf '%s' "$DISABLED_BODY" | grep -qi 'disabled' \
    || fail "disabled browser surface did not explain the state: ${DISABLED_BODY}"
if exec_in "$DISABLED_NAME" bash -c 'pgrep -x chromium >/dev/null 2>&1'; then
    fail "disabled configuration started Chromium"
fi
if exec_in "$DISABLED_NAME" bash -c 'pgrep -x Xvfb >/dev/null 2>&1'; then
    fail "disabled configuration started Xvfb"
fi
if exec_in "$DISABLED_NAME" bash -c 'pgrep -x x11vnc >/dev/null 2>&1'; then
    fail "disabled configuration started x11vnc"
fi
if exec_in "$DISABLED_NAME" bash -c 'pgrep -f "[w]ebsockify" >/dev/null 2>&1'; then
    fail "disabled configuration started websockify/noVNC"
fi
DISABLED_LISTENERS="$(exec_in "$DISABLED_NAME" bash -c 'ss -ltn 2>/dev/null' || true)"
for port in 5900 6080 9222; do
    printf '%s\n' "$DISABLED_LISTENERS" | grep -Eq ":${port}[[:space:]]" \
        && fail "disabled configuration reserved browser port ${port}"
done
printf '[browser-smoke] disabled: 503 clear error, no Chromium/Xvfb/x11vnc/websockify, no 5900/6080/9222 listeners\n'

printf '[browser-smoke] PASS: auth/exposure, noVNC WebSocket, Chromium CDP render, loopback-only VNC/noVNC/CDP, disabled mode starts no browser processes\n'
