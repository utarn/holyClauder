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
# When HOLYCLAUDER_BROWSER_ENABLED=0 the script starts nothing and blocks on a
# harmless sleep so s6 does not restart-loop; the router surface returns a clear
# 503 for the disabled state.
# ==============================================================================
set -u

log() { printf '[terminal-browser] %s\n' "$*" >&2; }

enabled="${HOLYCLAUDER_BROWSER_ENABLED:-1}"
case "$(printf '%s' "$enabled" | tr '[:upper:]' '[:lower:]')" in
    0|false|no|off)
        log "disabled (HOLYCLAUDER_BROWSER_ENABLED=${enabled}); not starting Xvfb, Chromium, x11vnc, or noVNC"
        exec sleep infinity
        ;;
esac

DISPLAY_NUM="${HOLYCLAUDER_BROWSER_DISPLAY:-:99}"
RESOLUTION="${HOLYCLAUDER_BROWSER_RESOLUTION:-1440x900x24}"
PROFILE_DIR="${HOLYCLAUDER_BROWSER_CONTAINER_PROFILE_DIR:-/home/dev/.config/holyclauder/browser}"
DOWNLOAD_DIR="${HOLYCLAUDER_BROWSER_DOWNLOAD_DIR:-/home/dev/.local/state/browser/downloads}"
VNC_PORT="${HOLYCLAUDER_BROWSER_VNC_PORT:-5900}"
NOVNC_PORT="${HOLYCLAUDER_BROWSER_NOVNC_PORT:-6080}"
CDP_PORT="${HOLYCLAUDER_BROWSER_CDP_PORT:-9222}"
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

export HOME="${HOME:-/home/dev}"
export DISPLAY="$DISPLAY_NUM"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/home/dev/.config}"
export XDG_DOWNLOAD_DIR="$DOWNLOAD_DIR"

pids=()

cleanup() {
    trap - TERM INT EXIT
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

x11vnc -display "$DISPLAY_NUM" \
    -rfbport "$VNC_PORT" \
    -listen 127.0.0.1 \
    -localhost \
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
    --new-window about:blank &
pids+=("$!")
log "Chromium started (profile=${PROFILE_DIR}, CDP=127.0.0.1:${CDP_PORT})"

wait -n
status=$?
log "a browser process exited (status ${status}); shutting down for s6 restart"
exit "$status"
