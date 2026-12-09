#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — idempotent Claude Code CLI published-ports rule seeder
#
# Writes one global Claude Code CLI rule (default:
# ~/.claude/config/rules/holyclauder-ports.md) listing the container's published
# application ports from HOLYCLAUDER_PUBLISHED_PORTS so `claude` prefers running
# dev servers and web apps on ports reachable from the host.
#
# Accepted HOLYCLAUDER_PUBLISHED_PORTS formats (comma- or whitespace-separated,
# optional /tcp or /udp suffix; defaults to 127.0.0.1 and tcp):
#   3000                      -> container 3000, host 127.0.0.1:3000 (tcp)
#   13000:3000                -> container 3000, host 127.0.0.1:13000 (tcp)
#   127.0.0.1:3000:3000       -> container 3000, host 127.0.0.1:3000 (tcp)
#   [::1]:3000:3000/tcp       -> container 3000, host [::1]:3000 (tcp)
#
# Safety guarantees:
#   - Idempotent: re-running with the same ports is a no-op; clearing
#     HOLYCLAUDER_PUBLISHED_PORTS removes only a HolyClauder-managed rule.
#   - Non-destructive: user-authored rules without the managed marker, symlinks,
#     and directories at the target path are preserved and never overwritten or
#     deleted.
#   - Non-root / read-only friendly: warns and exits 0 when the destination is
#     unusable so container startup succeeds.
#
# Usage:
#   seed-claude-ports-rule.sh [--dest-dir DIR] [--owner UID:GID] \
#                          [--check-user USER] [--log-prefix PREFIX]
# ==============================================================================
set -Eeuo pipefail

RULE_NAME="holyclauder-ports.md"
MARKER="<!-- managed-by: holyclauder -->"
DEST_DIR="${HOME:-/home/dev}/.claude/config/rules"
LOG_PREFIX="claude-ports-rule"
OWNER=""
CHECK_USER=""

log() { printf '[%s] %s\n' "$LOG_PREFIX" "$*"; }
warn() { printf '[%s] WARNING: %s\n' "$LOG_PREFIX" "$*" >&2; }
is_root() { [ "$(id -u)" -eq 0 ]; }

while [ "$#" -gt 0 ]; do
    case "$1" in
        --dest-dir)
            DEST_DIR="${2:?--dest-dir requires a value}"
            shift 2
            ;;
        --owner)
            OWNER="${2:?--owner requires a value}"
            shift 2
            ;;
        --check-user)
            CHECK_USER="${2:?--check-user requires a value}"
            shift 2
            ;;
        --log-prefix)
            LOG_PREFIX="${2:?--log-prefix requires a value}"
            shift 2
            ;;
        *)
            warn "unknown argument: $1"
            exit 2
            ;;
    esac
done

RAW_PORTS="${HOLYCLAUDER_PUBLISHED_PORTS:-}"

case "$RAW_PORTS" in
    *$'\n'*|*$'\r'*)
        warn "invalid HOLYCLAUDER_PUBLISHED_PORTS: value must not contain a newline or carriage return"
        exit 0
        ;;
esac

dest_is_writable() {
    if is_root && [ -n "$CHECK_USER" ]; then
        runuser -u "$CHECK_USER" -- test -w "$DEST_DIR" 2>/dev/null
    else
        [ -w "$DEST_DIR" ]
    fi
}

target="${DEST_DIR}/${RULE_NAME}"

# Trim spaces/tabs to detect unset or blank values.
trimmed_ports="${RAW_PORTS#"${RAW_PORTS%%[![:space:]]*}"}"
trimmed_ports="${trimmed_ports%"${trimmed_ports##*[![:space:]]}"}"

if [ -z "$trimmed_ports" ]; then
    if [ ! -e "$target" ] && [ ! -L "$target" ]; then
        log "no published app ports configured (HOLYCLAUDER_PUBLISHED_PORTS is unset or empty); skipping"
        exit 0
    fi
    if [ -d "$target" ]; then
        warn "preserving user-managed rule at ${target} (directory)"
        exit 0
    fi
    if [ -L "$target" ]; then
        warn "preserving user-managed rule at ${target} (symlink)"
        exit 0
    fi
    if [ -f "$target" ] && ! head -n1 "$target" | grep -qxF "$MARKER"; then
        warn "preserving user-managed rule at ${target} (managed marker not found on first line)"
        exit 0
    fi
    if ! dest_is_writable; then
        warn "${DEST_DIR} is not writable; cannot remove stale rule ${target}"
        exit 0
    fi
    if rm -f "$target"; then
        log "removed ${target} (HOLYCLAUDER_PUBLISHED_PORTS is unset or empty)"
    else
        warn "could not remove stale rule ${target}"
    fi
    exit 0
fi

is_valid_port() {
    local port="$1"
    [[ "$port" =~ ^[1-9][0-9]*$ ]] || return 1
    [ "$port" -ge 1 ] && [ "$port" -le 65535 ]
}

# Split on commas, spaces, and tabs without filename globbing.
IFS=$', \t' read -r -a raw_tokens <<< "$trimmed_ports"

declare -a host_addrs=()
declare -a container_ports=()
declare -a protocols=()
declare -a unique_container_ports=()
declare -A seen_mappings=()
declare -A seen_container_ports=()

for token in "${raw_tokens[@]}"; do
    [ -n "$token" ] || continue

    spec="$token"
    proto="tcp"
    if [[ "$token" == */* ]]; then
        spec="${token%%/*}"
        proto="${token#*/}"
        proto="${proto,,}"
        if [ "$proto" != "tcp" ] && [ "$proto" != "udp" ]; then
            warn "ignoring invalid port entry '${token}' (unsupported protocol '${proto}')"
            continue
        fi
    fi

    host_ip=""
    host_port=""
    container_port=""
    if [[ "$spec" =~ ^([0-9]+)$ ]]; then
        host_ip="127.0.0.1"
        host_port="${BASH_REMATCH[1]}"
        container_port="${BASH_REMATCH[1]}"
    elif [[ "$spec" =~ ^([0-9]+):([0-9]+)$ ]]; then
        host_ip="127.0.0.1"
        host_port="${BASH_REMATCH[1]}"
        container_port="${BASH_REMATCH[2]}"
    elif [[ "$spec" =~ ^([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+):([0-9]+):([0-9]+)$ ]]; then
        host_ip="${BASH_REMATCH[1]}"
        host_port="${BASH_REMATCH[2]}"
        container_port="${BASH_REMATCH[3]}"
    elif [[ "$spec" =~ ^(\[[0-9A-Fa-f:]+\]):([0-9]+):([0-9]+)$ ]]; then
        host_ip="${BASH_REMATCH[1]}"
        host_port="${BASH_REMATCH[2]}"
        container_port="${BASH_REMATCH[3]}"
    else
        warn "ignoring invalid port entry '${token}'"
        continue
    fi

    if ! is_valid_port "$host_port" || ! is_valid_port "$container_port"; then
        warn "ignoring invalid port entry '${token}' (ports must be 1..65535)"
        continue
    fi

    dedup_key="${host_ip}|${host_port}|${container_port}|${proto}"
    if [ -n "${seen_mappings[$dedup_key]:-}" ]; then
        continue
    fi
    seen_mappings["$dedup_key"]=1

    host_addrs+=("${host_ip}:${host_port}")
    container_ports+=("$container_port")
    protocols+=("$proto")

    if [ -z "${seen_container_ports[$container_port]:-}" ]; then
        seen_container_ports["$container_port"]=1
        unique_container_ports+=("$container_port")
    fi
done

if [ "${#container_ports[@]}" -eq 0 ]; then
    warn "HOLYCLAUDER_PUBLISHED_PORTS contained no valid port entries; skipping"
    exit 0
fi

if [ -e "$DEST_DIR" ] && [ ! -d "$DEST_DIR" ]; then
    warn "${DEST_DIR} is not a directory; skipping published-ports rule seeding"
    exit 0
fi

if [ ! -d "$DEST_DIR" ]; then
    if ! mkdir -p "$DEST_DIR" 2>/dev/null; then
        warn "cannot create ${DEST_DIR}; skipping published-ports rule seeding"
        exit 0
    fi
    if is_root && [ -n "$OWNER" ]; then
        chown "$OWNER" "$DEST_DIR" 2>/dev/null \
            || warn "could not chown ${DEST_DIR} to ${OWNER}"
    fi
fi

if ! dest_is_writable; then
    warn "${DEST_DIR} is not writable; skipping published-ports rule seeding"
    exit 0
fi

if [ -d "$target" ]; then
    warn "preserving user-managed rule at ${target} (directory)"
    exit 0
fi

if [ -L "$target" ]; then
    warn "preserving user-managed rule at ${target} (symlink)"
    exit 0
fi

if [ -f "$target" ] && ! head -n1 "$target" | grep -qxF "$MARKER"; then
    warn "preserving user-managed rule at ${target} (managed marker not found on first line)"
    exit 0
fi

table_rows=""
for i in "${!container_ports[@]}"; do
    priority=$((i + 1))
    printf -v row '| %d | %s | %s | %s |' \
        "$priority" "${container_ports[$i]}" "${host_addrs[$i]}" "${protocols[$i]}"
    if [ -n "$table_rows" ]; then
        table_rows+=$'\n'
    fi
    table_rows+="$row"
done

preferred_list=""
for p in "${unique_container_ports[@]}"; do
    if [ -n "$preferred_list" ]; then
        preferred_list+=", "
    fi
    preferred_list+="\`${p}\`"
done

body="$(cat <<'RULE'
<!-- managed-by: holyclauder -->
# Published application ports

The following ports are published from this container to the Docker host (in preference order):

| Priority | Container port | Host address | Protocol |
| --- | --- | --- | --- |
%s

Preferred container ports (in order): %s

## How to run apps here

### In-container dev servers (inside this `holyclauder` container)

- Prefer listening on one of the published container ports listed above so the app is reachable from the host browser and HolyClauder's Running Apps dashboard.
- Bind dev servers and web apps to `0.0.0.0` (not `127.0.0.1`) inside the container so Docker can forward traffic from the host mapping.
- Check whether a preferred port is already in use (for example with `ss -tln`) and pick the next unused published port if it is occupied.
- Do not use ports `7681`, `7682`, or `7683` — they are reserved for HolyClauder's browser terminal router and ttyd backends.
- Share the corresponding host URL (for example `http://127.0.0.1:<host-port>`) when starting a web app.

### Sibling Docker Compose apps (`docker compose up` on the host daemon)

- The host ports in the table above (plus `7681` and `2222`) are **already bound on the Docker host by this `holyclauder` container** — they are for in-container dev servers only.
- Do **not** map a sibling Docker Compose service to any host port listed above, or Docker will fail with `port is already allocated`.
- Instead, pick a **free host port outside this published port set** (for example `127.0.0.1:9000:<container-port>`, `9001`, `9080`, etc., verified with `docker ps`) and share its `http://127.0.0.1:<free-host-port>` URL.
RULE
)"

# shellcheck disable=SC2059 # the rule body is the trusted format string (literal text + %s slots)
printf -v body "$body" "$table_rows" "$preferred_list"

if [ -f "$target" ] && printf '%s\n' "$body" | cmp -s - "$target"; then
    log "unchanged ${target}"
    exit 0
fi

tmp_file=""
cleanup() {
    if [ -n "$tmp_file" ]; then
        rm -f "$tmp_file" 2>/dev/null || true
    fi
}
trap cleanup EXIT

if ! tmp_file="$(mktemp "${DEST_DIR}/.${RULE_NAME}.XXXXXX")"; then
    warn "cannot create a temporary file in ${DEST_DIR}; skipping published-ports rule seeding"
    exit 0
fi

if ! printf '%s\n' "$body" > "$tmp_file"; then
    warn "cannot write temporary rule file ${tmp_file}; skipping published-ports rule seeding"
    exit 0
fi
if ! chmod 0644 "$tmp_file"; then
    warn "cannot set mode on ${tmp_file}; skipping published-ports rule seeding"
    exit 0
fi
if is_root && [ -n "$OWNER" ]; then
    chown "$OWNER" "$tmp_file" 2>/dev/null \
        || warn "could not chown ${tmp_file} to ${OWNER}"
fi

if ! mv -f "$tmp_file" "$target"; then
    warn "cannot replace ${target}; skipping published-ports rule seeding"
    exit 0
fi
tmp_file=""

log "wrote ${target}"
