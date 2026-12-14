#!/bin/bash
# ==============================================================================
# HolyClauder — remote browser stack supervisor
#
# Runs as the non-root `dev` user under the s6 `terminal-browser` service:
#   Xvfb (:99)  ->  openbox  ->  Chromium (persistent profile)
#                     |
#              x11vnc (127.0.0.1:5900)  ->  websockify/noVNC (127.0.0.1:6080)
#
# x11vnc, websockify/noVNC, and Chromium's DevTools endpoint bind loopback
# only. The only public entry point is the terminal router's authenticated
# browser surface, which proxies noVNC at the origin root.
#
# HOLYCLAUDER_BROWSER_MODE selects how a browser is provided. Only `remote`
# (the default) runs the in-container stack. `local` uses the browser on the
# machine running Docker, and `off` disables browser affordances; both start
# nothing and block on a harmless sleep so s6 does not restart-loop. The legacy
# HOLYCLAUDER_BROWSER_ENABLED alias still works when the mode is unset/empty;
# the mode wins when both are set.
# ==============================================================================
set -u

log() { printf '[terminal-browser] %s\n' "$*" >&2; }

# BEGIN browser-mode gate
resolve_browser_mode() {
    local raw_mode legacy_mode
    raw_mode="$(printf '%s' "${HOLYCLAUDER_BROWSER_MODE:-}" \
        | tr '[:upper:]' '[:lower:]' \
        | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    case "$raw_mode" in
        remote|local|off)
            printf '%s' "$raw_mode"
            return 0
            ;;
    esac
    if [ -n "$raw_mode" ]; then
        log "unrecognized HOLYCLAUDER_BROWSER_MODE='${HOLYCLAUDER_BROWSER_MODE}'; falling back to HOLYCLAUDER_BROWSER_ENABLED"
    fi
    legacy_mode="${HOLYCLAUDER_BROWSER_ENABLED:-1}"
    legacy_mode="$(printf '%s' "$legacy_mode" \
        | tr '[:upper:]' '[:lower:]' \
        | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    case "$legacy_mode" in
        0|false|no|off)
            printf '%s' 'off'
            ;;
        *)
            printf '%s' 'remote'
            ;;
    esac
}

browser_mode_starts_stack() {
    [ "$1" = "remote" ]
}
# END browser-mode gate

BROWSER_MODE="$(resolve_browser_mode)"
if ! browser_mode_starts_stack "$BROWSER_MODE"; then
    log "browser mode is ${BROWSER_MODE}; not starting Xvfb, Chromium, x11vnc, or noVNC"
    exec sleep infinity
fi

DISPLAY_NUM="${HOLYCLAUDER_BROWSER_DISPLAY:-:99}"
RESOLUTION="${HOLYCLAUDER_BROWSER_RESOLUTION:-1440x900x24}"
PROFILE_DIR="${HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR:-/home/dev/.config/holyclauder/browser}"
# Downloads land in the workspace mount so the Files route can list and
# retrieve them. `.downloads` is hidden from project discovery, like `.uploads`.
DOWNLOAD_DIR="${HOLYCLAUDER_BROWSER_DOWNLOAD_DIR:-/workspace/.downloads}"
VNC_PORT="${HOLYCLAUDER_BROWSER_VNC_PORT:-5900}"
NOVNC_PORT="${HOLYCLAUDER_BROWSER_NOVNC_PORT:-6080}"
CDP_PORT="${HOLYCLAUDER_BROWSER_CDP_PORT:-9222}"
# Loopback-only start-page app picker served by the terminal router. It is never
# published; Chromium (same network namespace) opens it as its home page.
PICKER_PORT="${HOLYCLAUDER_BROWSER_PICKER_PORT:-7685}"
CHROMIUM_BIN="${HOLYCLAUDER_CHROMIUM_BINARY:-/usr/lib/chromium/chromium}"

case "$DISPLAY_NUM" in
    :[0-9]*) ;;
    *)
        log "invalid HOLYCLAUDER_BROWSER_DISPLAY='${DISPLAY_NUM}' (expected :N)"
        exit 1
        ;;
esac
DISPLAY_INDEX="${DISPLAY_NUM#:}"
DISPLAY_INDEX="${DISPLAY_INDEX%%.*}"
DISPLAY_SOCKET="/tmp/.X11-unix/X${DISPLAY_INDEX}"

for port in "$VNC_PORT" "$NOVNC_PORT" "$CDP_PORT"; do
    case "$port" in
        ''|*[!0-9]*)
            log "invalid browser port '${port}'"
            exit 1
            ;;
    esac
done

# The picker is a convenience start page, so a bad override must never take
# down Xvfb, Chromium, or noVNC. Fall back to the router's default port (7685),
# matching parse_port()'s 1..65535 range.
# BEGIN picker-port fallback
case "$PICKER_PORT" in
    ''|*[!0-9]*)
        log "invalid HOLYCLAUDER_BROWSER_PICKER_PORT='${PICKER_PORT}'; falling back to 7685"
        PICKER_PORT=7685
        ;;
    *)
        if [ "$PICKER_PORT" -eq 0 ] || [ "$PICKER_PORT" -gt 65535 ]; then
            log "invalid HOLYCLAUDER_BROWSER_PICKER_PORT='${PICKER_PORT}'; falling back to 7685"
            PICKER_PORT=7685
        fi
        ;;
esac
# END picker-port fallback

for command in Xvfb openbox x11vnc websockify "$CHROMIUM_BIN"; do
    if ! command -v "$command" >/dev/null 2>&1; then
        log "required browser command is missing: ${command}"
        exit 127
    fi
done
if [ ! -f /usr/share/novnc/vnc.html ]; then
    log "noVNC web root is missing (/usr/share/novnc/vnc.html)"
    exit 127
fi

mkdir -p "$PROFILE_DIR" "$DOWNLOAD_DIR"
chmod 0700 "$PROFILE_DIR" 2>/dev/null || true

# Chromium keeps its download directory inside the profile's Preferences JSON,
# not only XDG_DOWNLOAD_DIR. Seed (or patch) only the download-related keys so a
# persistent profile keeps its cookies, history, and user preferences across
# restarts while downloads reliably land where the Files route can see them.
seed_download_preferences() {
    local prefs_dir="$PROFILE_DIR/Default"
    local prefs_file="$prefs_dir/Preferences"
    if ! mkdir -p "$prefs_dir" 2>/dev/null; then
        log "WARNING: cannot create the Chromium profile Default dir at ${prefs_dir}; downloads may use Chromium's default path"
        return 0
    fi
    python3 -I - "$prefs_file" "$DOWNLOAD_DIR" <<'PY' || log "WARNING: could not seed Chromium download preferences at ${prefs_file}"
import json
import os
import sys
import tempfile
import time

prefs_path, download_dir = sys.argv[1], sys.argv[2]
prefs_dir = os.path.dirname(prefs_path)
data = {}
try:
    with open(prefs_path, "r", encoding="utf-8") as handle:
        loaded = json.load(handle)
    if isinstance(loaded, dict):
        data = loaded
    else:
        raise ValueError("Preferences root is not an object")
except FileNotFoundError:
    pass
except (OSError, ValueError, json.JSONDecodeError) as error:
    # Never silently destroy an unreadable profile: move it aside so the user
    # can recover it, then seed a fresh Preferences file.
    backup = f"{prefs_path}.corrupt-{os.getpid()}-{time.time_ns()}"
    try:
        os.replace(prefs_path, backup)
    except OSError:
        pass
    print(f"moved unreadable Preferences to {backup}: {error}", file=sys.stderr)
    data = {}

download = data.get("download")
if not isinstance(download, dict):
    download = {}
download.update(
    {
        "default_directory": download_dir,
        "prompt_for_download": False,
        "directory_upgrade": True,
    }
)
data["download"] = download

# Chromium's own save-as helper also consults savefile.default_directory.
savefile = data.get("savefile")
if not isinstance(savefile, dict):
    savefile = {}
savefile["default_directory"] = download_dir
data["savefile"] = savefile

serialized = json.dumps(data, indent=2, sort_keys=True) + "\n"
try:
    with open(prefs_path, "r", encoding="utf-8") as handle:
        if handle.read() == serialized:
            sys.exit(0)
except OSError:
    pass

fd, tmp_path = tempfile.mkstemp(prefix=".Preferences.", dir=prefs_dir)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(serialized)
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, prefs_path)
finally:
    try:
        os.unlink(tmp_path)
    except OSError:
        pass
PY
}

seed_download_preferences

export HOME="${HOME:-/home/dev}"
export DISPLAY="$DISPLAY_NUM"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/home/dev/.config}"
export XDG_DOWNLOAD_DIR="$DOWNLOAD_DIR"

pids=()
CHROMIUM_PID=""

# Close Chromium through CDP on shutdown. Chromium does not flush the cookie /
# history databases on SIGTERM; Browser.close is a clean shutdown that persists
# them to the profile. Keep it short so s6's stop window is respected.
cdp_close_chromium() {
    [ -n "$CHROMIUM_PID" ] || return 0
    kill -0 "$CHROMIUM_PID" 2>/dev/null || return 0
    python3 -I - "$CDP_PORT" <<'PY' 2>/dev/null || true
import asyncio
import sys

import aiohttp


async def main() -> None:
    port = sys.argv[1]
    timeout = aiohttp.ClientTimeout(total=2)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(f"http://127.0.0.1:{port}/json/version") as response:
            if response.status != 200:
                return
            info = await response.json()
        ws_url = info.get("webSocketDebuggerUrl")
        if not ws_url:
            return
        async with session.ws_connect(ws_url) as ws:
            await ws.send_json({"id": 1, "method": "Browser.close"})


asyncio.run(main())
PY
    for _ in $(seq 1 30); do
        kill -0 "$CHROMIUM_PID" 2>/dev/null || break
        sleep 0.1
    done
}

cleanup() {
    trap - TERM INT EXIT
    cdp_close_chromium
    for pid in "${pids[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
}
trap cleanup TERM INT EXIT

Xvfb "$DISPLAY_NUM" \
    -screen 0 "$RESOLUTION" \
    -ac -nolisten tcp \
    +extension GLX +render -noreset &
pids+=("$!")
log "Xvfb started on ${DISPLAY_NUM} (${RESOLUTION})"

for _ in $(seq 1 100); do
    [ -S "$DISPLAY_SOCKET" ] && break
    sleep 0.1
done
if [ ! -S "$DISPLAY_SOCKET" ]; then
    log "Xvfb did not create ${DISPLAY_SOCKET}"
    exit 1
fi

openbox --sm-disable &
pids+=("$!")
log "openbox started"

# Text clipboard bridging is on by default in x11vnc (it watches the CLIPBOARD
# selection for remote -> client updates and sets it for client -> remote
# updates). `-seldir send,recv` states that both directions are intentional;
# do not add -noclipboard/-nosetclipboard. Clipboard is text-only and is
# carried over the existing loopback-only VNC stream, so this does not widen
# any binding. `X11VNC_AVOID_WINDOWS=never` skips x11vnc's display-manager
# heuristic, which otherwise delays creating its selection-owner window for
# 8-45s after a viewer connects and drops an early ClientCutText; this is a
# container, so there is no display manager to wait for.
X11VNC_AVOID_WINDOWS=never x11vnc -display "$DISPLAY_NUM" \
    -rfbport "$VNC_PORT" \
    -listen 127.0.0.1 \
    -localhost \
    -seldir send,recv \
    -nopw -forever -shared -quiet -noxdamage &
pids+=("$!")
log "x11vnc started on 127.0.0.1:${VNC_PORT}"

for _ in $(seq 1 50); do
    if (exec 3<>"/dev/tcp/127.0.0.1/${VNC_PORT}") 2>/dev/null; then
        exec 3>&-
        break
    fi
    sleep 0.1
done

websockify --web=/usr/share/novnc \
    "127.0.0.1:${NOVNC_PORT}" "127.0.0.1:${VNC_PORT}" &
pids+=("$!")
log "noVNC/websockify started on 127.0.0.1:${NOVNC_PORT} -> 127.0.0.1:${VNC_PORT}"

# Wait for the WebSocket proxy before Chromium renders the start page.
for _ in $(seq 1 50); do
    if (exec 3<>"/dev/tcp/127.0.0.1/${NOVNC_PORT}") 2>/dev/null; then
        exec 3>&-
        break
    fi
    sleep 0.1
done

# The terminal router's loopback-only app picker is Chromium's start page. Wait
# briefly so the first paint is the picker instead of a connection error; if the
# router is still starting, Chromium keeps this URL and the user can reload.
for _ in $(seq 1 100); do
    if (exec 3<>"/dev/tcp/127.0.0.1/${PICKER_PORT}") 2>/dev/null; then
        exec 3>&-
        break
    fi
    sleep 0.1
done
PICKER_URL="http://127.0.0.1:${PICKER_PORT}/"

# Chromium refuses to use a profile whose SingletonLock names another host,
# which is exactly what happens after the container is recreated with the same
# persistent profile mount. Remove only the singleton files; cookies, history,
# logins, and Preferences stay intact.
rm -f "$PROFILE_DIR/SingletonLock" \
    "$PROFILE_DIR/SingletonCookie" \
    "$PROFILE_DIR/SingletonSocket" 2>/dev/null || true

# shellcheck disable=SC2086  # CHROMIUM_FLAGS is intentionally word-split
"$CHROMIUM_BIN" ${CHROMIUM_FLAGS:-} \
    --no-sandbox --disable-gpu --disable-dev-shm-usage \
    --user-data-dir="$PROFILE_DIR" \
    --remote-debugging-address=127.0.0.1 \
    --remote-debugging-port="$CDP_PORT" \
    --no-first-run --no-default-browser-check \
    --disable-sync --disable-background-networking \
    --disable-component-update --disable-default-apps \
    --password-store=basic --use-mock-keychain \
    --new-window "$PICKER_URL" &
CHROMIUM_PID=$!
pids+=("$CHROMIUM_PID")
log "Chromium started (profile=${PROFILE_DIR}, CDP=127.0.0.1:${CDP_PORT}, start=${PICKER_URL})"

# Belt-and-suspenders for the seeded Preferences: ask Chromium over CDP to save
# downloads into the workspace path too. Some Chromium versions can reset
# MAC-tracked preferences on launch; the runtime behavior keeps the contract.
set_download_behavior_cdp() {
    local attempt delay
    # A cold Chromium start can take a while to expose the DevTools endpoint.
    # Retry for roughly a minute with exponential backoff so the runtime
    # enforcement still applies on slow hosts without hanging startup: the
    # schedule below sleeps for about 63s in total across 55 attempts.
    for attempt in $(seq 1 55); do
        if python3 -I - "$CDP_PORT" "$DOWNLOAD_DIR" <<'PY'
import asyncio
import sys

import aiohttp


async def main() -> None:
    port, download_dir = sys.argv[1], sys.argv[2]
    async with aiohttp.ClientSession() as session:
        async with session.get(
            f"http://127.0.0.1:{port}/json/version"
        ) as response:
            if response.status != 200:
                raise SystemExit(1)
            info = await response.json()
        ws_url = info.get("webSocketDebuggerUrl")
        if not ws_url:
            raise SystemExit(1)
        async with session.ws_connect(ws_url, max_msg_size=0) as ws:
            await ws.send_json(
                {
                    "id": 1,
                    "method": "Browser.setDownloadBehavior",
                    "params": {
                        "behavior": "allow",
                        "downloadPath": download_dir,
                        "eventsEnabled": True,
                    },
                }
            )
            while True:
                message = await ws.receive_json(timeout=10)
                if message.get("id") == 1:
                    if "error" in message:
                        raise SystemExit(f"{message['error']}")
                    print("cdp-download-behavior-ok")
                    return


asyncio.run(main())
PY
        then
            log "Chromium download behavior set to ${DOWNLOAD_DIR} via CDP"
            return 0
        fi
        if [ "$attempt" -le 8 ]; then
            delay=0.25
        elif [ "$attempt" -le 20 ]; then
            delay=0.5
        elif [ "$attempt" -le 35 ]; then
            delay=1
        else
            delay=2
        fi
        sleep "$delay"
    done
    log "WARNING: could not set Chromium download behavior via CDP; relying on the seeded Preferences"
    return 0
}

set_download_behavior_cdp

wait -n
status=$?
log "a browser process exited (status ${status}); shutting down for s6 restart"
exit "$status"
