#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — idempotent Claude Code CLI PostgreSQL rule seeder
#
# Writes one global Claude Code CLI rule (default:
# ~/.claude/config/rules/holyclauder-postgresql.md) describing the companion
# PostgreSQL database. Connection details are taken from the runtime PG* and
# DATABASE_URL environment so the rule always matches the running container.
#
# Safety guarantees:
#   - Idempotent: re-running with the same environment is a no-op.
#   - Non-destructive: user-authored rules without the managed marker, and any
#     symlink at the target path, are preserved and never overwritten.
#   - Secrets stay out of the rule: password values are never written, only the
#     variable names that hold them.
#   - Non-root / read-only friendly: warns and exits 0 when the destination is
#     unusable so container startup succeeds.
#
# Usage:
#   seed-claude-database-rule.sh [--dest-dir DIR] [--owner UID:GID] \
#                             [--check-user USER] [--log-prefix PREFIX]
# ==============================================================================
set -Eeuo pipefail

RULE_NAME="holyclauder-postgresql.md"
MARKER="<!-- managed-by: holyclauder -->"
DEST_DIR="${HOME:-/home/dev}/.claude/config/rules"
LOG_PREFIX="claude-db-rule"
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

# Detect availability before applying defaults so an unconfigured database is a
# clean skip rather than a rule that points at nothing.
if [ -z "${PGHOST:-}" ] && [ -z "${DATABASE_URL:-}" ]; then
    warn "no companion PostgreSQL configured (PGHOST and DATABASE_URL are unset); skipping"
    exit 0
fi

PGHOST="${PGHOST:-postgres}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-holyclauder}"
PGDATABASE="${PGDATABASE:-holyclauder}"

reject_multiline() {
    local name="$1"
    local value="$2"
    case "$value" in
        *$'\n'*|*$'\r'*)
            warn "invalid ${name}: value must not contain a newline or carriage return"
            return 1
            ;;
    esac
    return 0
}

reject_multiline PGHOST "${PGHOST:-}" || exit 0
reject_multiline PGPORT "$PGPORT" || exit 0
reject_multiline PGUSER "$PGUSER" || exit 0
reject_multiline PGDATABASE "$PGDATABASE" || exit 0

if [ -e "$DEST_DIR" ] && [ ! -d "$DEST_DIR" ]; then
    warn "${DEST_DIR} is not a directory; skipping PostgreSQL rule seeding"
    exit 0
fi

if [ ! -d "$DEST_DIR" ]; then
    if ! mkdir -p "$DEST_DIR" 2>/dev/null; then
        warn "cannot create ${DEST_DIR}; skipping PostgreSQL rule seeding"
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
    warn "${DEST_DIR} is not writable; skipping PostgreSQL rule seeding"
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

# The heredoc is deliberately quoted: $PGPASSWORD and $DATABASE_URL stay literal
# and no command substitution runs against untrusted environment values.
body="$(cat <<'RULE'
<!-- managed-by: holyclauder -->
# Companion PostgreSQL database

The companion PostgreSQL database is available to this container.

| Setting | Value |
| --- | --- |
| Host | %s |
| Port | %s |
| Database | %s |
| User | %s |
| Password | from $PGPASSWORD or $DATABASE_URL — never write it into source |

Connection details come from the environment variables `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, and `DATABASE_URL`. Never hardcode, print, or commit the password.

Verify the connection with:

```bash
psql -c 'select 1'
```

## How to build apps here

- Prefer PostgreSQL for persistence.
- Do not use SQLite, in-memory databases, or JSON files as the primary store unless explicitly asked.
- Point ORMs at `DATABASE_URL`, or point the `PG*` variables at the existing instance.
- The database is the `postgres` service defined in HolyClauder's `docker-compose.yml`.
- Do not start or install another PostgreSQL server or change the existing credentials.
- For local deployment outside the container, include that `postgres` service in the app's own `docker-compose.yml` so `run.sh start` brings up the app and the database together.
- Use your project's migrations to manage schema changes.
- The database is not published to the host by default (it is at %s:%s).
RULE
)"

# Render the injected values with printf rather than ${body//...}: bash 5.2's
# patsub_replacement treats "&" in the replacement as the matched text, which
# would corrupt values containing an ampersand.
#
# Escape "|" so a value cannot break the Markdown table. The replacement is a
# literal backslash-pipe (no "&"), so the bash 5.2 patsub_replacement quirk does
# not apply here.
PGHOST_CELL="${PGHOST//|/\\|}"
PGPORT_CELL="${PGPORT//|/\\|}"
PGDATABASE_CELL="${PGDATABASE//|/\\|}"
PGUSER_CELL="${PGUSER//|/\\|}"
# shellcheck disable=SC2059 # the rule body is the trusted format string (literal text + %s cells)
printf -v body "$body" \
    "$PGHOST_CELL" "$PGPORT_CELL" "$PGDATABASE_CELL" "$PGUSER_CELL" \
    "$PGHOST" "$PGPORT"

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
    warn "cannot create a temporary file in ${DEST_DIR}; skipping PostgreSQL rule seeding"
    exit 0
fi

if ! printf '%s\n' "$body" > "$tmp_file"; then
    warn "cannot write temporary rule file ${tmp_file}; skipping PostgreSQL rule seeding"
    exit 0
fi
if ! chmod 0644 "$tmp_file"; then
    warn "cannot set mode on ${tmp_file}; skipping PostgreSQL rule seeding"
    exit 0
fi
if is_root && [ -n "$OWNER" ]; then
    chown "$OWNER" "$tmp_file" 2>/dev/null \
        || warn "could not chown ${tmp_file} to ${OWNER}"
fi

if ! mv -f "$tmp_file" "$target"; then
    warn "cannot replace ${target}; skipping PostgreSQL rule seeding"
    exit 0
fi
tmp_file=""

log "wrote ${target}"
