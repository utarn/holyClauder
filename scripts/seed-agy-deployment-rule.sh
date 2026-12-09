#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — idempotent Claude Code CLI app-deployment rule seeder
#
# Writes one global Claude Code CLI rule (default:
# ~/.claude/config/rules/holyclauder-app-deployment.md) requiring every app
# created in this container to deploy with Docker Compose, ship run.sh/run.ps1,
# and use PostgreSQL for persistence.
#
# The rule is static: it takes no environment input and produces the same text
# on every run.
#
# Safety guarantees:
#   - Idempotent: re-running is a no-op.
#   - Non-destructive: user-authored rules without the managed marker, and any
#     symlink or directory at the target path, are preserved and never
#     overwritten.
#   - Non-root / read-only friendly: warns and exits 0 when the destination is
#     unusable so container startup succeeds.
#
# Usage:
#   seed-claude-deployment-rule.sh [--dest-dir DIR] [--owner UID:GID] \
#                               [--check-user USER] [--log-prefix PREFIX]
# ==============================================================================
set -Eeuo pipefail

RULE_NAME="holyclauder-app-deployment.md"
MARKER="<!-- managed-by: holyclauder -->"
DEST_DIR="${HOME:-/home/dev}/.claude/config/rules"
LOG_PREFIX="claude-deployment-rule"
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

if [ -e "$DEST_DIR" ] && [ ! -d "$DEST_DIR" ]; then
    warn "${DEST_DIR} is not a directory; skipping app-deployment rule seeding"
    exit 0
fi

if [ ! -d "$DEST_DIR" ]; then
    if ! mkdir -p "$DEST_DIR" 2>/dev/null; then
        warn "cannot create ${DEST_DIR}; skipping app-deployment rule seeding"
        exit 0
    fi
    if is_root && [ -n "$OWNER" ]; then
        chown "$OWNER" "$DEST_DIR" 2>/dev/null \
            || warn "could not chown ${DEST_DIR} to ${OWNER}"
    fi
fi

dir_writable=0
if is_root && [ -n "$CHECK_USER" ]; then
    if runuser -u "$CHECK_USER" -- test -w "$DEST_DIR" 2>/dev/null; then
        dir_writable=1
    fi
elif [ -w "$DEST_DIR" ]; then
    dir_writable=1
fi

if [ "$dir_writable" -ne 1 ]; then
    warn "${DEST_DIR} is not writable; skipping app-deployment rule seeding"
    exit 0
fi

target="${DEST_DIR}/${RULE_NAME}"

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

# The heredoc is deliberately quoted: it is static text, so no expansion or
# command substitution can run against the environment.
body="$(cat <<'RULE'
<!-- managed-by: holyclauder -->
# App deployment conventions

Every application you create in this container must follow these conventions.

## Deploy with Docker Compose

- Package and deploy every app with Docker Compose. The app root must contain a `docker-compose.yml`.
- Do not present bare `npm run dev`, `python app.py`, or ad-hoc background processes as the deployment path.
- Bind the app to `0.0.0.0` inside its container so Docker can forward traffic from the host mapping.
- **In-container dev servers vs. sibling Docker Compose apps:** The published ports listed in `holyclauder-ports.md` (configured via `HOLYCLAUDER_PUBLISHED_PORTS`, such as `3000`, `5173`–`5175`, `4321`–`4323`, `4173`–`4175`, `8000`–`8002`, and `8080`, plus `7681` and `2222`) are **already bound on the Docker host by the `holyclauder` container** and are reserved for **in-container dev servers** running directly inside HolyClauder.
- For **sibling Docker Compose apps** launched via `docker compose up`, you must choose a **free host port outside HolyClauder's published port set** (for example `127.0.0.1:9000:<container-port>`, `9001`, `9080`, etc., after verifying with `docker ps`) so sibling containers never fail with `port is already allocated`.

## Ship run.sh and run.ps1

Every app must include both scripts at its repository root. Copy and adapt the reference implementations:

- `/usr/local/share/holyclauder/templates/run.sh`
- `/usr/local/share/holyclauder/templates/run.ps1`

They must support:

- `start` — `docker compose up -d --build`, then print every access URL.
- `stop` — `docker compose down`.
- `restart` — recreate the services.
- `list` — show the defined and running services plus every published port.

Keep `run.sh` executable (`chmod +x run.sh`). The default compose file is `docker-compose.yml`; allow an override.

## Use PostgreSQL

- Prefer PostgreSQL for persistence. Do not use SQLite, an in-memory database, or JSON files as the primary store.
- Use the `postgres` service from HolyClauder's `docker-compose.yml`: image `postgres:19.0-trixie`, standard `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` variables, and a named volume at `/var/lib/postgresql`.
- For local deployment outside the HolyClauder container, include that `postgres` service in the app's own `docker-compose.yml` so `run.sh start` brings up the app and database together. Do not require the HolyClauder stack to be running.
- Read the password from the environment; never hardcode or commit it.
RULE
)"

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
    warn "cannot create a temporary file in ${DEST_DIR}; skipping app-deployment rule seeding"
    exit 0
fi

if ! printf '%s\n' "$body" > "$tmp_file"; then
    warn "cannot write temporary rule file ${tmp_file}; skipping app-deployment rule seeding"
    exit 0
fi
if ! chmod 0644 "$tmp_file"; then
    warn "cannot set mode on ${tmp_file}; skipping app-deployment rule seeding"
    exit 0
fi
if is_root && [ -n "$OWNER" ]; then
    chown "$OWNER" "$tmp_file" 2>/dev/null \
        || warn "could not chown ${tmp_file} to ${OWNER}"
fi

if ! mv -f "$tmp_file" "$target"; then
    warn "cannot replace ${target}; skipping app-deployment rule seeding"
    exit 0
fi
tmp_file=""

log "wrote ${target}"
