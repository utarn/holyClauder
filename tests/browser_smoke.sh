#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — remote browser smoke check
#
# Runs the already-built image directly (no Compose port collisions) and
# asserts the product boundary:
#   - the authenticated browser surface is 401 unauthenticated and 200 with
#     noVNC after Basic auth; the origin-root redirect stub points at noVNC,
#     which scales the fixed display and ships its clipboard/touch UI
#   - noVNC's WebSocket handshake works through the router listener
#   - keyboard and mouse input reach Chromium on Xvfb (xdotool), and text
#     clipboard synchronizes both directions over the authenticated RFB stream
#   - the noVNC client fits desktop and phone viewports without horizontal
#     overflow or cropping, and a touch tap moves the remote X pointer
#   - the loopback-only Chromium start page lists the fixture app at its native
#     origin with no /preview prefix and is never published to the host
#   - Xvfb + openbox + Chromium render on the virtual display (CDP + PNG
#     screenshot), and navigating to a fixture at http://127.0.0.1:<port>/
#     emits absolute requests to the native origin with no /preview prefix
#   - VNC (5900), noVNC (6080), and Chromium CDP (9222) are loopback-only
#     inside the container and absent from published host ports
#   - the profile mount is 0700 and owned by PUID:PGID, Chromium's seeded
#     Preferences save downloads to /workspace/.downloads, and the Files route
#     lists and serves them
#   - a cookie/localStorage value set in the browser survives container
#     recreation, and removing the profile directory yields a clean session
#   - the image itself bakes no profile, cookie, Preferences, or download state
#   - a disabled configuration returns a clear 503 and starts no Chromium or
#     noVNC/VNC listeners
#   - a local-mode configuration is browser-free: no Xvfb/Chromium/x11vnc/
#     websockify processes, no 5900/6080/9222/7685 listeners, the browser
#     surface returns the local-mode 503, /api/apps reports browser_mode=local,
#     and the terminal router still serves /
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
BROWSER_PICKER_CONTAINER_PORT=7685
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
LOCAL_NAME="holyclauder-browser-local-$$"
ENABLED_TERM_PORT="${HOLYCLAUDER_SMOKE_PORT:-17685}"
ENABLED_BROWSER_PORT="${HOLYCLAUDER_SMOKE_BROWSER_PORT:-17686}"
DISABLED_TERM_PORT="${HOLYCLAUDER_SMOKE_DISABLED_PORT:-17689}"
DISABLED_BROWSER_PORT="${HOLYCLAUDER_SMOKE_DISABLED_BROWSER_PORT:-17690}"
LOCAL_TERM_PORT="${HOLYCLAUDER_SMOKE_LOCAL_PORT:-17691}"
LOCAL_BROWSER_PORT="${HOLYCLAUDER_SMOKE_LOCAL_BROWSER_PORT:-17692}"
PUID_VALUE="${PUID:-$(id -u)}"
PGID_VALUE="${PGID:-$(id -g)}"
[ "$PUID_VALUE" -eq 0 ] && PUID_VALUE=1000
[ "$PGID_VALUE" -eq 0 ] && PGID_VALUE=1000

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    docker rm -f "$ENABLED_NAME" "$DISABLED_NAME" "$LOCAL_NAME" \
        >/dev/null 2>&1 || true
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

fail() {
    printf '[browser-smoke] FAIL: %s\n' "$*" >&2
    for name in "$ENABLED_NAME" "$DISABLED_NAME" "$LOCAL_NAME"; do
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
    local mode="${6:-}"
    local -a mode_env=()
    if [ -n "$mode" ]; then
        mode_env=(-e "HOLYCLAUDER_BROWSER_MODE=$mode")
    fi
    run_capped docker run -d --name "$name" \
        --shm-size=2g \
        -e TTYD_PASSWORD="$PASSWORD" \
        -e PUID="$PUID_VALUE" \
        -e PGID="$PGID_VALUE" \
        -e HOLYCLAUDER_BROWSER_ENABLED="$enabled" \
        "${mode_env[@]}" \
        -e HOLYCLAUDER_BROWSER_PORT="$browser_port" \
        -e HOLYCLAUDER_BROWSER_CONTAINER_PORT="$BROWSER_CONTAINER_PORT" \
        -e HOLYCLAUDER_BROWSER_PICKER_PORT="$BROWSER_PICKER_CONTAINER_PORT" \
        -e HOLYCLAUDER_BROWSER_NOVNC_PORT=6080 \
        -e HOLYCLAUDER_BROWSER_VNC_PORT=5900 \
        -e HOLYCLAUDER_BROWSER_CDP_PORT=9222 \
        -e HOLYCLAUDER_BROWSER_DISPLAY=:99 \
        -e HOLYCLAUDER_BROWSER_RESOLUTION=1440x900x24 \
        -e HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR=/home/dev/.config/holyclauder/browser \
        -e HOLYCLAUDER_BROWSER_DOWNLOAD_DIR=/workspace/.downloads \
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

start_fixture_server() {
    exec_in "$ENABLED_NAME" bash -c \
        "cd /workspace && nohup python3 -m http.server ${DEV_APP_PORT} --bind 127.0.0.1 </dev/null >/tmp/fixture.log 2>&1 &" \
        || fail "could not start the native-origin fixture server"
}

start_enabled_container() {
    run_stack "$ENABLED_NAME" "$ENABLED_TERM_PORT" "$ENABLED_BROWSER_PORT" 1 \
        "$TMP_ROOT/enabled"
    wait_for_http "http://127.0.0.1:${ENABLED_TERM_PORT}/" 401 \
        "terminal router after recreation"
    wait_for_http "http://127.0.0.1:${ENABLED_BROWSER_PORT}/" 200 \
        "browser surface after recreation" auth
    start_fixture_server
}

stop_enabled_container() {
    # Stop gracefully so Chromium flushes cookies/localStorage, then remove the
    # container. This is genuine container recreation, not an in-place restart.
    docker stop --time 10 "$ENABLED_NAME" >/dev/null 2>&1 || true
    docker rm -f "$ENABLED_NAME" >/dev/null 2>&1 || true
}

recreate_enabled_container() {
    stop_enabled_container
    start_enabled_container
}

make_mounts "$TMP_ROOT/enabled"
make_mounts "$TMP_ROOT/disabled"
make_mounts "$TMP_ROOT/local"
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

# --- Persistent profile mode/ownership and workspace downloads path ----------
HOST_PROFILE_MODE="$(stat -c '%a' "$TMP_ROOT/enabled/browser" 2>/dev/null || true)"
[ "$HOST_PROFILE_MODE" = "700" ] \
    || fail "host browser profile mode is '${HOST_PROFILE_MODE:-none}', expected 700"
HOST_PROFILE_OWNER="$(stat -c '%u:%g' "$TMP_ROOT/enabled/browser" 2>/dev/null || true)"
[ "$HOST_PROFILE_OWNER" = "${PUID_VALUE}:${PGID_VALUE}" ] \
    || fail "host browser profile owner is '${HOST_PROFILE_OWNER:-none}', expected ${PUID_VALUE}:${PGID_VALUE}"
CONTAINER_PROFILE_MODE="$(exec_in "$ENABLED_NAME" bash -c \
    'stat -c "%a" /home/dev/.config/holyclauder/browser' 2>/dev/null | tr -d '\r' || true)"
[ "$CONTAINER_PROFILE_MODE" = "700" ] \
    || fail "container browser profile mode is '${CONTAINER_PROFILE_MODE:-none}', expected 700"
exec_in "$ENABLED_NAME" bash -c 'test -d /workspace/.downloads' \
    || fail "/workspace/.downloads was not prepared inside the workspace mount"
PROFILE_PREFS="$TMP_ROOT/enabled/browser/Default/Preferences"
[ -f "$PROFILE_PREFS" ] || fail "Chromium Preferences were not seeded at ${PROFILE_PREFS}"
python3 - "$PROFILE_PREFS" <<'PY' || fail "Chromium Preferences do not enforce the workspace download directory"
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
download = data.get("download") or {}
assert download.get("default_directory") == "/workspace/.downloads", download
assert download.get("prompt_for_download") is False, download
assert download.get("directory_upgrade") is True, download
PY
printf '[browser-smoke] profile: host+container mode 0700 owned by %s:%s; downloads Preferences -> /workspace/.downloads\n' \
    "$PUID_VALUE" "$PGID_VALUE"

UNAUTH="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$BASE/" || true)"
[ "$UNAUTH" = "401" ] || fail "unauthenticated browser surface returned ${UNAUTH}"
BODY="$(curl -s --max-time 5 -u ":${PASSWORD}" "$BASE/" || true)"
case "$BODY" in
    *noVNC*|*novnc*|*vnc*|*HolyClauder\ Remote\ Browser*) ;;
    *) fail "authenticated browser surface did not serve noVNC: ${BODY:0:120}" ;;
esac
# The origin-root stub must be a responsive redirect that configures
# client-side scaling and a path noVNC resolves to a same-origin WebSocket
# URL; all requests stay on the authenticated surface origin.
case "$BODY" in
    *'name="viewport"'*) ;;
    *) fail "browser surface wrapper has no viewport meta: ${BODY:0:200}" ;;
esac
for needle in \
    'vnc.html?autoconnect=1' \
    'resize=scale' \
    'reconnect=1' \
    'show_dot=1' \
    'path=websockify'; do
    case "$BODY" in
        *"$needle"*) ;;
        *) fail "browser surface wrapper missing '${needle}': ${BODY:0:200}" ;;
    esac
done
VNC_HTML="$(curl -s --max-time 10 -u ":${PASSWORD}" "$BASE/vnc.html" || true)"
for needle in 'noVNC_clipboard_text' 'noVNC_mobile_buttons' 'width=device-width'; do
    case "$VNC_HTML" in
        *"$needle"*) ;;
        *) fail "noVNC client is missing '${needle}' (clipboard/touch UI): ${VNC_HTML:0:200}" ;;
    esac
done
printf '[browser-smoke] browser surface: unauth=401 auth=200 noVNC redirect stub at / (scale, reconnect, clipboard/touch UI)\n'

# --- Chromium start-page app picker (loopback-only) --------------------------
# The fixture app runs as `dev` inside the container, so the picker inventory
# must list it at its native origin and never behind /preview.
start_fixture_server
PICKER_DEADLINE=$((SECONDS + TIMEOUT))
PICKER_BODY=""
while :; do
    PICKER_BODY="$(exec_in "$ENABLED_NAME" python3 -c '
import sys
import urllib.request

sys.stdout.write(
    urllib.request.urlopen(
        "http://127.0.0.1:7685/", timeout=5
    ).read().decode("utf-8", "replace")
)
' 2>/dev/null || true)"
    case "$PICKER_BODY" in
        *"http://localhost:${DEV_APP_PORT}/"*) break ;;
    esac
    [ "$SECONDS" -lt "$PICKER_DEADLINE" ] \
        || fail "app picker did not list http://localhost:${DEV_APP_PORT}/: ${PICKER_BODY:0:200}"
    sleep 1
done
case "$PICKER_BODY" in
    *"/preview/"*) fail "app picker leaked /preview links: ${PICKER_BODY:0:200}" ;;
esac
exec_in "$ENABLED_NAME" python3 -c '
import json
import urllib.request

data = json.load(urllib.request.urlopen("http://127.0.0.1:7685/api/apps", timeout=5))
apps = [a for a in data.get("apps", []) if a.get("port") == 8000]
assert apps, data
assert apps[0]["browser_url"] == "http://localhost:8000/", apps[0]
assert apps[0]["browser_source"] == "container", apps[0]
print("picker-api-ok")
' >/dev/null || fail "app picker /api/apps did not expose native browser_url/browser_source"
printf '[browser-smoke] app picker: loopback-only, lists http://localhost:%s/ with no /preview prefix\n' \
    "$DEV_APP_PORT"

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

# --- Client fits desktop/phone viewports and touch moves the pointer ---------
# Image-gated: the image ships Python Playwright. Load the authenticated noVNC
# surface in headless Chromium at a desktop and a phone viewport, wait for the
# RFB stream, and assert the page does not overflow horizontally and the
# scaled canvas stays inside the viewport (no cropping). Then tap the canvas
# from the phone context; noVNC maps the tap to a pointer event, so the X
# pointer on the Xvfb display (which x11vnc serves) must move to the advertised
# framebuffer coordinate.
LAYOUT_TOUCH_OUT="$(
    exec_in "$ENABLED_NAME" python3 - "$BROWSER_CONTAINER_PORT" "$PASSWORD" <<'PY' 2>&1
import asyncio
import os
import subprocess
import sys

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("layout-touch-skip playwright-unavailable")
    raise SystemExit(0)

PORT, PASSWORD = sys.argv[1], sys.argv[2]
SURFACE = f"http://127.0.0.1:{PORT}/"
CHROMIUM = os.environ.get("HOLYCLAUDER_CHROMIUM_BINARY", "/usr/lib/chromium/chromium")
DISPLAY = os.environ.get("DISPLAY", ":99")
POINTER_TOLERANCE = 40
ENV = dict(os.environ, DISPLAY=DISPLAY)


def xdotool(*args):
    return subprocess.run(
        ["xdotool", *args], capture_output=True, text=True, env=ENV, check=False
    )


def mouse_location():
    result = xdotool("getmouselocation", "--shell")
    if result.returncode != 0:
        raise SystemExit(f"xdotool getmouselocation failed: {result.stderr}")
    values = dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )
    return int(values["X"]), int(values["Y"])


LAYOUT_JS = """() => {
    const canvas = document.querySelector('#noVNC_container canvas');
    const rect = canvas.getBoundingClientRect();
    return {
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        innerHeight: window.innerHeight,
        width: rect.width,
        height: rect.height,
        left: rect.left,
        top: rect.top,
        right: rect.right,
        bottom: rect.bottom,
        framebufferWidth: canvas.width,
        framebufferHeight: canvas.height,
    };
}"""


async def open_client(browser, label, viewport, mobile):
    context = await browser.new_context(
        viewport=viewport,
        is_mobile=mobile,
        has_touch=mobile,
        device_scale_factor=1,
        # The surface root requires empty-username Basic auth (":<password>").
        http_credentials={"username": "", "password": PASSWORD},
    )
    page = await context.new_page()
    # "commit" avoids a race with the stub's immediate meta refresh; the
    # redirected vnc.html is then awaited below.
    await page.goto(SURFACE, wait_until="commit", timeout=60000)
    await page.wait_for_function(
        "() => location.pathname.endsWith('/vnc.html')", timeout=30000
    )
    await page.wait_for_function(
        "() => document.documentElement.classList.contains('noVNC_connected')",
        timeout=90000,
    )
    await page.wait_for_selector(
        "#noVNC_container canvas", state="attached", timeout=30000
    )
    await asyncio.sleep(1.0)  # let noVNC finish its autoscale/centering pass
    layout = await page.evaluate(LAYOUT_JS)
    if layout["scrollWidth"] > layout["innerWidth"] + 1:
        raise SystemExit(
            f"{label}: page overflows horizontally "
            f"(scrollWidth {layout['scrollWidth']} > innerWidth {layout['innerWidth']})"
        )
    cropped = not (
        layout["width"] > 0
        and layout["height"] > 0
        and layout["left"] >= -1
        and layout["top"] >= -1
        and layout["right"] <= layout["innerWidth"] + 1
        and layout["bottom"] <= layout["innerHeight"] + 1
    )
    if cropped:
        raise SystemExit(
            f"{label}: scaled client canvas is cropped or outside the viewport: {layout}"
        )
    print(
        f"layout-{label}-ok scrollWidth={layout['scrollWidth']} "
        f"viewport={layout['innerWidth']}x{layout['innerHeight']} "
        f"canvas={layout['width']:.0f}x{layout['height']:.0f}"
    )
    return context, page


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=CHROMIUM,
            headless=True,
            args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
        )
        try:
            desktop, _ = await open_client(
                browser, "desktop", {"width": 1280, "height": 800}, False
            )
            await desktop.close()  # free the extra VNC session before tapping
            _, phone = await open_client(
                browser, "mobile", {"width": 390, "height": 844}, True
            )
            layout = await phone.evaluate(LAYOUT_JS)
            xdotool("mousemove", "3", "3")
            await asyncio.sleep(0.3)
            start = mouse_location()
            tap_x = layout["left"] + layout["width"] * 0.75
            tap_y = layout["top"] + layout["height"] * 0.60
            expected_x = round(
                (tap_x - layout["left"]) * layout["framebufferWidth"] / layout["width"]
            )
            expected_y = round(
                (tap_y - layout["top"]) * layout["framebufferHeight"] / layout["height"]
            )
            await phone.touchscreen.tap(tap_x, tap_y)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 10
            current = start
            while loop.time() < deadline:
                current = mouse_location()
                if (
                    abs(current[0] - expected_x) <= POINTER_TOLERANCE
                    and abs(current[1] - expected_y) <= POINTER_TOLERANCE
                ):
                    break
                await asyncio.sleep(0.2)
            else:
                raise SystemExit(
                    f"touch did not move the remote pointer: start={start} "
                    f"expected~({expected_x},{expected_y}) last={current}"
                )
            print(
                f"touch-ok start={start} now={current} "
                f"expected~({expected_x},{expected_y})"
            )
        finally:
            await browser.close()


asyncio.run(main())
PY
)" || fail "noVNC viewport/touch check failed: ${LAYOUT_TOUCH_OUT}"
case "$LAYOUT_TOUCH_OUT" in
    *layout-touch-skip*)
        printf '[browser-smoke] viewport/touch: SKIP (Python Playwright unavailable in the image)\n'
        ;;
    *)
        for marker in layout-desktop-ok layout-mobile-ok touch-ok; do
            case "$LAYOUT_TOUCH_OUT" in
                *"$marker"*) ;;
                *) fail "noVNC viewport/touch check missing '${marker}': ${LAYOUT_TOUCH_OUT}" ;;
            esac
        done
        printf '[browser-smoke] viewport/touch: desktop+mobile client fits without overflow/cropping; tap moved the remote pointer\n'
        ;;
esac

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
    *"5900/tcp"*|*"6080/tcp"*|*"9222/tcp"*|*"7685/tcp"*)
        fail "VNC/noVNC/CDP/picker leaked into published host ports: $PUBLISHED"
        ;;
esac
printf '[browser-smoke] ports: 5900/6080/9222 loopback-only and unpublished\n'

# --- Chromium render and native-origin navigation via CDP -------------------
start_fixture_server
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

# --- Keyboard, mouse, and text clipboard through the remote display ---------
# Keyboard/mouse are exercised with xdotool on the Xvfb display (the same seam
# x11vnc injects into), and the text clipboard is exercised end-to-end over the
# authenticated /websockify RFB stream: ClientCutText into x11vnc becomes the X
# CLIPBOARD selection consumed by Chromium, and a Chromium copy is sent back as
# ServerCutText. Both directions are text-only.
REMOTE_INPUT_OUT="$(
    exec_in "$ENABLED_NAME" python3 - "http://127.0.0.1:${DEV_APP_PORT}/" \
        "$BROWSER_CONTAINER_PORT" "$PASSWORD" "$$" <<'PY' 2>&1
import asyncio
import base64
import json
import os
import struct
import subprocess
import sys
import time

import aiohttp

FIXTURE, SURFACE_PORT, PASSWORD, RUN_ID = sys.argv[1:5]
ENV = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":99"))


def xdotool(*args):
    return subprocess.run(
        ["xdotool", *args], capture_output=True, text=True, env=ENV, check=False
    )


def window_size(window):
    result = xdotool("getwindowgeometry", "--shell", window)
    values = dict(
        line.split("=", 1)
        for line in result.stdout.splitlines()
        if "=" in line
    )

    def dimension(key):
        raw = values.get(key, "0")
        return int(raw) if raw.isdigit() else 0

    return dimension("WIDTH"), dimension("HEIGHT")


def find_window():
    # Chromium creates small hidden helper windows whose names also contain
    # "Chromium" (for example "Chromium clipboard"). Pick the largest visible
    # window: that is the real browser window and the one the display's user
    # sees. Focusing a hidden helper fails and leaves keyboard input lost.
    for _ in range(40):
        result = xdotool("search", "--name", "Chromium")
        windows = [
            line.strip() for line in result.stdout.splitlines() if line.strip()
        ]
        visible = []
        for window in windows:
            width, height = window_size(window)
            if width >= 100 and height >= 100:
                visible.append((width * height, window))
        if visible:
            visible.sort(reverse=True)
            return visible[0][1]
        time.sleep(0.25)
    raise SystemExit("xdotool could not find a visible Chromium window")


class FrameReader:
    def __init__(self, websocket):
        self.ws = websocket
        self.buf = b""

    async def read(self, size, timeout=15):
        while len(self.buf) < size:
            message = await self.ws.receive(timeout=timeout)
            if message.type == aiohttp.WSMsgType.BINARY:
                self.buf += message.data
            elif message.type in (
                aiohttp.WSMsgType.CLOSE,
                aiohttp.WSMsgType.CLOSED,
                aiohttp.WSMsgType.ERROR,
            ):
                raise SystemExit(f"VNC websocket closed: {message.type}")
        data, self.buf = self.buf[:size], self.buf[size:]
        return data

    async def find(self, token, timeout=25):
        deadline = time.monotonic() + timeout
        if token in self.buf:
            return
        while time.monotonic() < deadline:
            remaining = max(0.1, deadline - time.monotonic())
            message = await self.ws.receive(timeout=remaining)
            if message.type == aiohttp.WSMsgType.BINARY:
                self.buf += message.data
                if token in self.buf:
                    return
                if len(self.buf) > 4 * 1024 * 1024:
                    self.buf = self.buf[-1024 * 1024:]
            elif message.type in (
                aiohttp.WSMsgType.CLOSE,
                aiohttp.WSMsgType.CLOSED,
                aiohttp.WSMsgType.ERROR,
            ):
                raise SystemExit(f"VNC websocket closed: {message.type}")
        raise SystemExit(f"remote clipboard text never arrived over VNC: {token!r}")


async def vnc_handshake(websocket):
    reader = FrameReader(websocket)
    version = await reader.read(12)
    if not version.startswith(b"RFB "):
        raise SystemExit(f"unexpected VNC banner: {version!r}")
    major, minor = int(version[4:7]), int(version[8:11])
    if major != 3:
        raise SystemExit(f"unsupported VNC version: {version!r}")
    chosen_minor = 8 if minor >= 8 else 7 if minor >= 7 else 3
    await websocket.send_bytes(b"RFB 003.00%d\n" % chosen_minor)
    count = (await reader.read(1))[0]
    if count == 0:
        reason_length = struct.unpack(">I", await reader.read(4))[0]
        reason = await reader.read(reason_length)
        raise SystemExit(f"VNC security negotiation failed: {reason!r}")
    types = set(await reader.read(count))
    if 1 not in types:
        raise SystemExit(f"VNC server offers no None security type: {sorted(types)}")
    await websocket.send_bytes(b"\x01")
    if chosen_minor >= 8:
        result = struct.unpack(">I", await reader.read(4))[0]
        if result != 0:
            raise SystemExit(f"VNC security result failed: {result}")
    await websocket.send_bytes(b"\x01")  # shared ClientInit
    head = await reader.read(24)
    width, height = struct.unpack(">HH", head[0:4])
    name_length = struct.unpack(">I", head[20:24])[0]
    if name_length:
        await reader.read(name_length)
    if width <= 0 or height <= 0:
        raise SystemExit(f"invalid VNC framebuffer: {width}x{height}")
    # Initialize the viewer the way noVNC does: choose the 32bpp true-color
    # pixel format and the raw encoding, then request an update. x11vnc only
    # processes the viewer's ClientCutText after this initialization.
    await websocket.send_bytes(
        struct.pack(">B3xBBBBHHHBBB3x", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
    )
    await websocket.send_bytes(struct.pack(">BBHi", 2, 0, 1, 0))  # SetEncodings: Raw
    await websocket.send_bytes(
        struct.pack(">BBHHHH", 3, 0, 0, 0, width, height)
    )
    return reader, (width, height)


async def send_clipboard(websocket, text):
    payload = text.encode("utf-8")
    await websocket.send_bytes(
        b"\x06\x00\x00\x00" + struct.pack(">I", len(payload)) + payload
    )


async def main():
    token = f"hc-{RUN_ID}"
    async with aiohttp.ClientSession() as session:
        async with session.get("http://127.0.0.1:9222/json/list") as response:
            targets = await response.json()
        pages = [target for target in targets if target.get("type") == "page"]
        if not pages:
            raise SystemExit("no CDP page target")
        async with session.ws_connect(
            pages[0]["webSocketDebuggerUrl"], max_msg_size=0
        ) as cdp:
            sequence = 0

            async def call(method, params=None):
                nonlocal sequence
                sequence += 1
                await cdp.send_json(
                    {"id": sequence, "method": method, "params": params or {}}
                )
                while True:
                    message = await cdp.receive_json(timeout=30)
                    if message.get("id") == sequence:
                        if "error" in message:
                            raise RuntimeError(message["error"])
                        return message.get("result", {})

            async def evaluate(expression):
                result = await call(
                    "Runtime.evaluate",
                    {"expression": expression, "returnByValue": True},
                )
                return result.get("result", {}).get("value")

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Page.navigate", {"url": FIXTURE})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                href = await evaluate("location.href")
                ready = await evaluate("document.readyState")
                if (
                    isinstance(href, str)
                    and href.startswith(FIXTURE)
                    and ready in ("interactive", "complete")
                ):
                    break
                await asyncio.sleep(0.2)
            else:
                raise SystemExit("fixture page did not load")

            setup = (
                "(function () {"
                "document.body.innerHTML = '<input id=\"hc-input\""
                " autocomplete=\"off\""
                " style=\"position:fixed;left:10px;top:10px;width:640px;height:44px;z-index:9999\">'"
                " + '<div id=\"hc-click\" style=\"position:fixed;left:10px;top:80px\">clicks:0</div>';"
                "window.__hcClicks = 0;"
                "document.addEventListener('click', function () {"
                " window.__hcClicks += 1;"
                " document.getElementById('hc-click').textContent = 'clicks:' + window.__hcClicks;"
                "});"
                "var input = document.getElementById('hc-input');"
                "input.value = ''; input.focus(); return true;"
                "})();"
            )
            if not await evaluate(setup):
                raise SystemExit("could not install the input fixture")

            window = find_window()
            activate = xdotool("windowactivate", "--sync", window)
            focus = xdotool("windowfocus", "--sync", window)
            if activate.returncode != 0 or focus.returncode != 0:
                raise SystemExit(
                    "could not focus the visible Chromium window: "
                    f"{activate.stderr}{focus.stderr}"
                )
            # Regaining X focus can move Chromium's internal focus, so put the
            # page input back under the keyboard before typing.
            await evaluate(
                "var i = document.getElementById('hc-input');"
                "i.value = ''; i.focus(); true"
            )
            await asyncio.sleep(0.2)
            typed = f"hc-type-{token}"
            type_result = xdotool(
                "type", "--clearmodifiers", "--delay", "60", typed
            )
            if type_result.returncode != 0:
                raise SystemExit(f"xdotool type failed: {type_result.stderr}")
            click_result = xdotool(
                "mousemove", "--window", window, "700", "500", "click", "1"
            )
            if click_result.returncode != 0:
                raise SystemExit(f"xdotool click failed: {click_result.stderr}")
            await asyncio.sleep(0.6)
            value = await evaluate("document.getElementById('hc-input').value")
            clicks = await evaluate("window.__hcClicks")
            if typed not in (value or ""):
                raise SystemExit(f"keyboard input did not reach Chromium: {value!r}")
            if not isinstance(clicks, (int, float)) or clicks < 1:
                raise SystemExit(f"mouse click did not reach Chromium: {clicks!r}")
            print("input-ok")

            auth = base64.b64encode(f":{PASSWORD}".encode("utf-8")).decode("ascii")
            async with session.ws_connect(
                f"ws://127.0.0.1:{SURFACE_PORT}/websockify",
                headers={"Authorization": f"Basic {auth}"},
                max_msg_size=0,
            ) as vnc:
                reader, geometry = await vnc_handshake(vnc)
                # Drain the initial framebuffer update. If the viewer leaves
                # the screen data unread, websockify can block on the pending
                # frames and never forward the viewer's ClientCutText to
                # x11vnc, so the clipboard text never reaches the X selection.
                drain_deadline = time.monotonic() + 1.5
                while time.monotonic() < drain_deadline:
                    try:
                        message = await vnc.receive(
                            timeout=max(0.05, drain_deadline - time.monotonic())
                        )
                    except asyncio.TimeoutError:
                        break
                    if message.type == aiohttp.WSMsgType.BINARY:
                        continue
                    if message.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.ERROR,
                    ):
                        raise SystemExit(
                            f"VNC websocket closed while draining: {message.type}"
                        )
                reader.buf = b""
                client_text = f"hc-clip-client-{token}"
                # The proxy can stay blocked on screen data for a moment even
                # after the initial drain, so retry the real ClientCutText +
                # paste rather than assuming the first attempt reaches x11vnc.
                pasted = ""
                for attempt in range(6):
                    await send_clipboard(vnc, client_text)
                    drain_end = time.monotonic() + 0.5
                    while time.monotonic() < drain_end:
                        try:
                            message = await vnc.receive(
                                timeout=max(0.05, drain_end - time.monotonic())
                            )
                        except asyncio.TimeoutError:
                            break
                        if message.type in (
                            aiohttp.WSMsgType.CLOSE,
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            raise SystemExit(
                                "VNC websocket closed while sending the clipboard"
                            )
                    # Focus the X window first; regaining focus can move
                    # Chromium's internal focus, so put the page input back
                    # under the keyboard only after the window is active.
                    xdotool("windowactivate", "--sync", window)
                    xdotool("windowfocus", "--sync", window)
                    await evaluate(
                        "var i = document.getElementById('hc-input');"
                        "i.value = ''; i.focus(); i.select(); true"
                    )
                    await asyncio.sleep(0.2)
                    paste = xdotool("key", "--clearmodifiers", "ctrl+v")
                    if paste.returncode != 0:
                        raise SystemExit(f"xdotool paste failed: {paste.stderr}")
                    deadline = time.monotonic() + 1.5
                    while time.monotonic() < deadline:
                        pasted = (
                            await evaluate(
                                "document.getElementById('hc-input').value"
                            )
                            or ""
                        )
                        if client_text in pasted:
                            break
                        await asyncio.sleep(0.2)
                    if client_text in pasted:
                        break
                    await asyncio.sleep(0.5)
                if client_text not in pasted:
                    raise SystemExit(
                        "client-to-remote clipboard text was not pasted after "
                        f"retries (attempt {attempt + 1}): {pasted!r}"
                    )

                remote_text = f"hc-clip-remote-{token}"
                # Same ordering as the paste path: activate the X window, then
                # focus and select the input it hosts.
                xdotool("windowactivate", "--sync", window)
                xdotool("windowfocus", "--sync", window)
                await evaluate(
                    "var i = document.getElementById('hc-input');"
                    f"i.value = {json.dumps(remote_text)};"
                    "i.focus(); i.select(); true"
                )
                await asyncio.sleep(0.2)
                copy = xdotool("key", "--clearmodifiers", "ctrl+c")
                if copy.returncode != 0:
                    raise SystemExit(f"xdotool copy failed: {copy.stderr}")
                await reader.find(remote_text.encode("utf-8"), timeout=25)
                print(f"clipboard-ok geometry={geometry[0]}x{geometry[1]}")


asyncio.run(main())
PY
)" || fail "remote input/clipboard check failed: ${REMOTE_INPUT_OUT}"
case "$REMOTE_INPUT_OUT" in
    *input-ok*) ;;
    *) fail "keyboard/mouse input did not reach Chromium: ${REMOTE_INPUT_OUT}" ;;
esac
case "$REMOTE_INPUT_OUT" in
    *clipboard-ok*) ;;
    *) fail "text clipboard did not round-trip over VNC: ${REMOTE_INPUT_OUT}" ;;
esac
printf '[browser-smoke] input/clipboard: xdotool keyboard+mouse and RFB text clipboard both directions ok\n'

# --- Downloads land in /workspace/.downloads and the Files route serves them -
DOWNLOAD_NAME="hc-browser-download-$$.txt"
DL_OUT="$(
    exec_in "$ENABLED_NAME" python3 - "http://127.0.0.1:${DEV_APP_PORT}/" "$DOWNLOAD_NAME" <<'PY' 2>&1
import asyncio
import json
import sys
import time

import aiohttp


async def main() -> None:
    fixture, name = sys.argv[1], sys.argv[2]
    async with aiohttp.ClientSession() as session:
        pages = None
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
        if not pages:
            raise SystemExit("no CDP page target")
        async with session.ws_connect(
            pages[0]["webSocketDebuggerUrl"], max_msg_size=0
        ) as ws:
            seq = 0

            async def call(method, params=None):
                nonlocal seq
                seq += 1
                await ws.send_json(
                    {"id": seq, "method": method, "params": params or {}}
                )
                while True:
                    message = await ws.receive_json(timeout=30)
                    if message.get("id") == seq:
                        if "error" in message:
                            raise RuntimeError(message["error"])
                        return message.get("result", {})

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Page.navigate", {"url": fixture})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                ready = await call(
                    "Runtime.evaluate",
                    {"expression": "document.readyState", "returnByValue": True},
                )
                if ready.get("result", {}).get("value") in ("interactive", "complete"):
                    break
                await asyncio.sleep(0.2)
            expression = (
                "(function () {"
                "var a = document.createElement('a');"
                "a.href = URL.createObjectURL(new Blob(['holyclauder-download-ok'],"
                "{type: 'text/plain'}));"
                f"a.download = {json.dumps(name)};"
                "document.body.appendChild(a);"
                "a.click();"
                "a.remove();"
                "return true;"
                "})();"
            )
            result = await call(
                "Runtime.evaluate",
                {
                    "expression": expression,
                    "userGesture": True,
                    "returnByValue": True,
                },
            )
            if not result.get("result", {}).get("value"):
                raise SystemExit(f"download click failed: {result}")
            print("download-triggered")


asyncio.run(main())
PY
)" || fail "could not trigger a Chromium download over CDP: ${DL_OUT}"
case "$DL_OUT" in
    *download-triggered*) ;;
    *) fail "unexpected CDP download output: ${DL_OUT}" ;;
esac

DOWNLOAD_PATH="$TMP_ROOT/enabled/workspace/.downloads/$DOWNLOAD_NAME"
DOWNLOAD_DEADLINE=$((SECONDS + 60))
while [ ! -f "$DOWNLOAD_PATH" ]; do
    [ "$SECONDS" -lt "$DOWNLOAD_DEADLINE" ] \
        || fail "Chromium did not save the download under /workspace/.downloads (expected ${DOWNLOAD_PATH})"
    sleep 1
done
DOWNLOAD_CONTENT="$(<"$DOWNLOAD_PATH")"
[ "$DOWNLOAD_CONTENT" = "holyclauder-download-ok" ] \
    || fail "downloaded file content mismatch: ${DOWNLOAD_CONTENT}"
TERM_BASE="http://127.0.0.1:${ENABLED_TERM_PORT}"
LIST_BODY="$(curl -s --max-time 10 -u ":${PASSWORD}" \
    "${TERM_BASE}/api/files/list?path=.downloads&show_hidden=1" || true)"
case "$LIST_BODY" in
    *"$DOWNLOAD_NAME"*) ;;
    *) fail "Files route did not list the browser download: ${LIST_BODY:0:200}" ;;
esac
RETRIEVED="$(curl -s --max-time 10 -u ":${PASSWORD}" \
    "${TERM_BASE}/api/files/download?path=.downloads/${DOWNLOAD_NAME}" || true)"
[ "$RETRIEVED" = "holyclauder-download-ok" ] \
    || fail "Files route download content mismatch: ${RETRIEVED}"
printf '[browser-smoke] downloads: Chromium saved %s under /workspace/.downloads; Files route lists and serves it\n' \
    "$DOWNLOAD_NAME"

# --- Persistence across container recreation ---------------------------------
COOKIE_VALUE="hc-cookie-$$"
STORAGE_VALUE="hc-storage-$$"
PERSIST_SET="$(
    exec_in "$ENABLED_NAME" python3 - "http://127.0.0.1:${DEV_APP_PORT}/" \
        "$COOKIE_VALUE" "$STORAGE_VALUE" <<'PY' 2>&1
import asyncio
import json
import sys
import time

import aiohttp


async def main() -> None:
    fixture, cookie, storage = sys.argv[1], sys.argv[2], sys.argv[3]
    async with aiohttp.ClientSession() as session:
        pages = None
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
        if not pages:
            raise SystemExit("no CDP page target")
        async with session.ws_connect(
            pages[0]["webSocketDebuggerUrl"], max_msg_size=0
        ) as ws:
            seq = 0

            async def call(method, params=None):
                nonlocal seq
                seq += 1
                await ws.send_json(
                    {"id": seq, "method": method, "params": params or {}}
                )
                while True:
                    message = await ws.receive_json(timeout=30)
                    if message.get("id") == seq:
                        if "error" in message:
                            raise RuntimeError(message["error"])
                        return message.get("result", {})

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Page.navigate", {"url": fixture})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                ready = await call(
                    "Runtime.evaluate",
                    {"expression": "document.readyState", "returnByValue": True},
                )
                if ready.get("result", {}).get("value") in ("interactive", "complete"):
                    break
                await asyncio.sleep(0.2)
            expression = (
                "document.cookie = 'hc_persist=' + "
                f"{json.dumps(cookie)} + '; path=/; max-age=86400';"
                f"localStorage.setItem('hc_persist', {json.dumps(storage)});"
                "document.cookie + '|' + localStorage.getItem('hc_persist')"
            )
            value = (
                await call(
                    "Runtime.evaluate",
                    {"expression": expression, "returnByValue": True},
                )
            )["result"]["value"]
            if cookie not in value or storage not in value:
                raise SystemExit(f"could not set persistent state: {value!r}")
            print("persist-set")


asyncio.run(main())
PY
)" || fail "could not set browser cookie/localStorage: ${PERSIST_SET}"
case "$PERSIST_SET" in
    *persist-set*) ;;
    *) fail "unexpected persistence-set output: ${PERSIST_SET}" ;;
esac
printf '[browser-smoke] persistence: cookie and localStorage set; recreating the container\n'
sleep 2
recreate_enabled_container
# Re-check the persisted profile contract after recreation: the host mount must
# remain private and the seeded Preferences must still target the workspace.
RECREATED_PROFILE_MODE="$(stat -c '%a' "$TMP_ROOT/enabled/browser" 2>/dev/null || true)"
[ "$RECREATED_PROFILE_MODE" = "700" ] \
    || fail "host browser profile mode after recreation is '${RECREATED_PROFILE_MODE:-none}', expected 700"
RECREATED_PREFS="$TMP_ROOT/enabled/browser/Default/Preferences"
[ -f "$RECREATED_PREFS" ] \
    || fail "Chromium Preferences were not present after recreation at ${RECREATED_PREFS}"
python3 - "$RECREATED_PREFS" <<'PY' || fail "Chromium Preferences after recreation do not enforce the workspace download directory"
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
download = data.get("download") or {}
assert download.get("default_directory") == "/workspace/.downloads", download
assert download.get("prompt_for_download") is False, download
assert download.get("directory_upgrade") is True, download
PY
printf '[browser-smoke] persistence: profile mode 0700 and download Preferences survived container recreation\n'
PERSIST_CHECK="$(
    exec_in "$ENABLED_NAME" python3 - "http://127.0.0.1:${DEV_APP_PORT}/" \
        "$COOKIE_VALUE" "$STORAGE_VALUE" <<'PY' 2>&1
import asyncio
import json
import sys
import time

import aiohttp


async def main() -> None:
    fixture, cookie, storage = sys.argv[1], sys.argv[2], sys.argv[3]
    async with aiohttp.ClientSession() as session:
        pages = None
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
        if not pages:
            raise SystemExit("no CDP page target")
        async with session.ws_connect(
            pages[0]["webSocketDebuggerUrl"], max_msg_size=0
        ) as ws:
            seq = 0

            async def call(method, params=None):
                nonlocal seq
                seq += 1
                await ws.send_json(
                    {"id": seq, "method": method, "params": params or {}}
                )
                while True:
                    message = await ws.receive_json(timeout=30)
                    if message.get("id") == seq:
                        if "error" in message:
                            raise RuntimeError(message["error"])
                        return message.get("result", {})

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Page.navigate", {"url": fixture})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                ready = await call(
                    "Runtime.evaluate",
                    {"expression": "document.readyState", "returnByValue": True},
                )
                if ready.get("result", {}).get("value") in ("interactive", "complete"):
                    break
                await asyncio.sleep(0.2)
            expression = (
                "document.cookie + '|' + (localStorage.getItem('hc_persist') || '')"
            )
            value = (
                await call(
                    "Runtime.evaluate",
                    {"expression": expression, "returnByValue": True},
                )
            )["result"]["value"]
            if cookie not in value or storage not in value:
                raise SystemExit(f"persistent state was lost: {value!r}")
            print("persist-ok")


asyncio.run(main())
PY
)" || fail "browser cookie/localStorage did not survive container recreation: ${PERSIST_CHECK}"
case "$PERSIST_CHECK" in
    *persist-ok*) ;;
    *) fail "unexpected persistence-check output: ${PERSIST_CHECK}" ;;
esac
printf '[browser-smoke] persistence: cookie and localStorage survived container recreation\n'

# --- Removing the profile yields a clean session -----------------------------
# Tear the container down first so no running Chromium writes into an unlinked
# profile mount, then delete the host profile and start a fresh container.
stop_enabled_container
rm -rf "$TMP_ROOT/enabled/browser"
start_enabled_container
CLEAN_CHECK="$(
    exec_in "$ENABLED_NAME" python3 - "http://127.0.0.1:${DEV_APP_PORT}/" \
        "$COOKIE_VALUE" <<'PY' 2>&1
import asyncio
import sys
import time

import aiohttp


async def main() -> None:
    fixture, cookie = sys.argv[1], sys.argv[2]
    async with aiohttp.ClientSession() as session:
        pages = None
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
        if not pages:
            raise SystemExit("no CDP page target")
        async with session.ws_connect(
            pages[0]["webSocketDebuggerUrl"], max_msg_size=0
        ) as ws:
            seq = 0

            async def call(method, params=None):
                nonlocal seq
                seq += 1
                await ws.send_json(
                    {"id": seq, "method": method, "params": params or {}}
                )
                while True:
                    message = await ws.receive_json(timeout=30)
                    if message.get("id") == seq:
                        if "error" in message:
                            raise RuntimeError(message["error"])
                        return message.get("result", {})

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Page.navigate", {"url": fixture})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                ready = await call(
                    "Runtime.evaluate",
                    {"expression": "document.readyState", "returnByValue": True},
                )
                if ready.get("result", {}).get("value") in ("interactive", "complete"):
                    break
                await asyncio.sleep(0.2)
            expression = (
                "(document.cookie || '') + '|' +"
                " (localStorage.getItem('hc_persist') || '')"
            )
            value = (
                await call(
                    "Runtime.evaluate",
                    {"expression": expression, "returnByValue": True},
                )
            )["result"]["value"]
            if cookie in value or "hc_persist=" in value:
                raise SystemExit(f"removed profile still has state: {value!r}")
            print("clean-ok")


asyncio.run(main())
PY
)" || fail "removing the profile did not yield a clean browser session: ${CLEAN_CHECK}"
case "$CLEAN_CHECK" in
    *clean-ok*) ;;
    *) fail "unexpected clean-session output: ${CLEAN_CHECK}" ;;
esac
printf '[browser-smoke] clean: removing the profile directory produced a fresh browser session\n'

# --- No baked profile, cookie, or download state in the image --------------
run_capped docker run --rm --entrypoint /bin/sh "$IMAGE" -c '
    test ! -e /home/dev/.config/holyclauder/browser
    test ! -e /home/dev/.local/state/browser
    test ! -e /workspace/.downloads
    if [ -d /home/dev/.config/holyclauder ]; then
        test -z "$(find /home/dev/.config/holyclauder -type f -print -quit)"
    fi
' || fail "the image bakes browser profile, cookie, or download state"
printf '[browser-smoke] no-baked-state: image has no profile, cookies, Preferences, or downloads\n'

# --- Disabled configuration: clear error, no browser processes or ports -----
run_stack "$DISABLED_NAME" "$DISABLED_TERM_PORT" "$DISABLED_BROWSER_PORT" 0 "$TMP_ROOT/disabled"
wait_for_http "http://127.0.0.1:${DISABLED_TERM_PORT}/" 401 "disabled terminal router"
wait_for_http "http://127.0.0.1:${DISABLED_BROWSER_PORT}/" 503 "disabled browser surface" auth
DISABLED_BODY="$(curl -s --max-time 5 -u ":${PASSWORD}" \
    "http://127.0.0.1:${DISABLED_BROWSER_PORT}/" || true)"
printf '%s' "$DISABLED_BODY" | grep -qi 'disabled' \
    || fail "disabled browser surface did not explain the state: ${DISABLED_BODY}"
DISABLED_PICKER_OPEN="$(exec_in "$DISABLED_NAME" python3 -c '
import socket

sock = socket.socket()
sock.settimeout(2)
try:
    sock.connect(("127.0.0.1", 7685))
except OSError:
    raise SystemExit(1)
else:
    raise SystemExit(0)
finally:
    sock.close()
' 2>/dev/null && printf open || printf closed)"
[ "$DISABLED_PICKER_OPEN" = "closed" ] \
    || fail "disabled configuration bound the app picker on 127.0.0.1:7685"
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

# --- Local mode: browser-free image and an explanatory surface ---------------
# `local` uses the browser on the machine running Docker, so the in-container
# stack must not start. The router and browser-surface listeners stay up so the
# surface can explain the mode, but VNC/noVNC/CDP and the app picker must not be
# bound. Fail closed if the container is not actually running.
run_stack "$LOCAL_NAME" "$LOCAL_TERM_PORT" "$LOCAL_BROWSER_PORT" 1 \
    "$TMP_ROOT/local" local
LOCAL_RUNNING="$(docker inspect -f '{{.State.Running}}' "$LOCAL_NAME" 2>/dev/null || true)"
[ "$LOCAL_RUNNING" = "true" ] \
    || fail "local-mode container is not running (State.Running='${LOCAL_RUNNING:-none}')"
wait_for_http "http://127.0.0.1:${LOCAL_TERM_PORT}/" 401 "terminal router (local mode)"
wait_for_http "http://127.0.0.1:${LOCAL_BROWSER_PORT}/" 503 "browser surface (local mode)" auth
LOCAL_BODY="$(curl -s --max-time 5 -u ":${PASSWORD}" \
    "http://127.0.0.1:${LOCAL_BROWSER_PORT}/" || true)"
printf '%s' "$LOCAL_BODY" | grep -qi 'local mode' \
    || fail "local-mode browser surface did not explain local mode: ${LOCAL_BODY:0:200}"
printf '%s' "$LOCAL_BODY" | grep -q 'HOLYCLAUDER_BROWSER_MODE=remote' \
    || fail "local-mode browser surface did not explain how to switch back: ${LOCAL_BODY:0:200}"

LOCAL_APPS_JSON=""
LOCAL_APPS_DEADLINE=$((SECONDS + TIMEOUT))
while :; do
    LOCAL_APPS_JSON="$(curl -s --max-time 10 -u ":${PASSWORD}" \
        "http://127.0.0.1:${LOCAL_TERM_PORT}/api/apps" || true)"
    if [ -n "$LOCAL_APPS_JSON" ] && printf '%s' "$LOCAL_APPS_JSON" | python3 -c '
import json
import sys

data = json.load(sys.stdin)
assert data.get("ok") is True, data
assert data.get("browser_mode") == "local", data.get("browser_mode")
' 2>/dev/null; then
        break
    fi
    [ "$SECONDS" -lt "$LOCAL_APPS_DEADLINE" ] \
        || fail "GET /api/apps did not report ok=true browser_mode=local: ${LOCAL_APPS_JSON:0:200}"
    sleep 1
done

if exec_in "$LOCAL_NAME" bash -c 'pgrep -x chromium >/dev/null 2>&1'; then
    fail "local mode started Chromium"
fi
if exec_in "$LOCAL_NAME" bash -c 'pgrep -x Xvfb >/dev/null 2>&1'; then
    fail "local mode started Xvfb"
fi
if exec_in "$LOCAL_NAME" bash -c 'pgrep -x x11vnc >/dev/null 2>&1'; then
    fail "local mode started x11vnc"
fi
if exec_in "$LOCAL_NAME" bash -c 'pgrep -f "[w]ebsockify" >/dev/null 2>&1'; then
    fail "local mode started websockify/noVNC"
fi

LOCAL_LISTENERS="$(exec_in "$LOCAL_NAME" bash -c 'ss -ltn 2>/dev/null' || true)"
for port in 5900 6080 9222 7685; do
    printf '%s\n' "$LOCAL_LISTENERS" | grep -Eq ":${port}[[:space:]]" \
        && fail "local mode reserved browser port ${port}"
done

LOCAL_PUBLISHED="$(docker port "$LOCAL_NAME" 2>/dev/null || true)"
case "$LOCAL_PUBLISHED" in
    *"5900/tcp"*|*"6080/tcp"*|*"9222/tcp"*|*"7685/tcp"*)
        fail "local mode leaked VNC/noVNC/CDP/picker into published host ports: $LOCAL_PUBLISHED"
        ;;
esac
printf '%s\n' "$LOCAL_PUBLISHED" | grep -q '7681/tcp' \
    || fail "local mode did not publish the terminal router port 7681: ${LOCAL_PUBLISHED:-none}"
printf '%s\n' "$LOCAL_PUBLISHED" | grep -q '7684/tcp' \
    || fail "local mode did not publish the browser surface port 7684: ${LOCAL_PUBLISHED:-none}"
printf '[browser-smoke] local: healthy, local-mode 503, browser_mode=local, no browser processes, no 5900/6080/9222/7685 listeners\n'

printf '[browser-smoke] PASS: auth/exposure, noVNC WebSocket, desktop+mobile client fit and touch pointer, Chromium CDP render, loopback-only VNC/noVNC/CDP, 0700 profile, workspace downloads via Files route, persistence across recreation, clean-after-profile-removal, no baked state, disabled mode starts no browser processes, local mode is browser-free with an explanatory 503 and browser_mode=local\n'
