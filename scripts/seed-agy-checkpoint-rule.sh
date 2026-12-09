#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — idempotent Claude Code CLI checkpoint rule seeder
#
# Writes one global Claude Code CLI rule (default:
# ~/.claude/config/rules/holyclauder-checkpoints.md) instructing `claude` to
# initialize new projects with safe .gitignore defaults and save named
# checkpoints before risky edits and after working milestones.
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
#   seed-claude-checkpoint-rule.sh [--dest-dir DIR] [--owner UID:GID] \
#                               [--check-user USER] [--log-prefix PREFIX]
# ==============================================================================
set -Eeuo pipefail

RULE_NAME="holyclauder-checkpoints.md"
MARKER="<!-- managed-by: holyclauder -->"
DEST_DIR="${HOME:-/home/dev}/.claude/config/rules"
LOG_PREFIX="claude-checkpoint-rule"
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
    warn "${DEST_DIR} is not a directory; skipping checkpoint rule seeding"
    exit 0
fi

if [ ! -d "$DEST_DIR" ]; then
    if ! mkdir -p "$DEST_DIR" 2>/dev/null; then
        warn "cannot create ${DEST_DIR}; skipping checkpoint rule seeding"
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
    warn "${DEST_DIR} is not writable; skipping checkpoint rule seeding"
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
# Checkpoints and undo safety

HolyClauder uses standard Git commits inside each project (`/workspace/<project>`) as checkpoints for Time Machine / Undo. Follow these habits so the user can always recover cleanly from mistakes.

## Initialize new projects safely

- Whenever you create a new project directory under `/workspace/<project>`, initialize checkpoints with `hc-checkpoint init --dir /workspace/<project>` (or save an initial checkpoint with `hc-checkpoint save "Initial setup" --dir /workspace/<project>`).
- This sets up branch `main` and a safe default `.gitignore` covering `.env`, `.env*.local`, `*.pem`, `*.key`, `node_modules/`, `.venv/`, build outputs, and `.uploads/`.

## Save named checkpoints around risky changes

- Before multi-file refactors, database or schema migrations, framework upgrades, or destructive edits, save a clear named checkpoint:
  `hc-checkpoint save "Before <short description>"`
- After finishing a working feature or milestone, save a milestone checkpoint:
  `hc-checkpoint save "<short description>"`
- Keep checkpoint messages short and written in plain language so the user recognizes them in the Dashboard timeline and `hc-checkpoint list`.

## Prefer non-destructive undo and redo

- Never discard user edits with raw `git reset --hard` or `git clean -fd` unless the user explicitly asks.
- Use `hc-checkpoint undo` (or `hc-checkpoint undo --to <sha>`) so unsaved work is snapshotted onto `refs/holyclauder/undo-backups/*` first and clean restores append a new restore commit without rewriting branch history.
- Use `hc-checkpoint redo` to recover from an accidental undo and `hc-checkpoint status` to check unsaved changes.

## Never commit secrets

- Keep `.env`, `.env.local`, `.env.*.local`, `*.pem`, and `*.key` out of Git; only commit safe templates such as `.env.example`, `.env.sample`, or `.env.template`.
- `hc-checkpoint` enforces this secret guardrail automatically before every stage, ensuring untracked secrets are added to `.gitignore` and never committed.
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
    warn "cannot create a temporary file in ${DEST_DIR}; skipping checkpoint rule seeding"
    exit 0
fi

if ! printf '%s\n' "$body" > "$tmp_file"; then
    warn "cannot write temporary rule file ${tmp_file}; skipping checkpoint rule seeding"
    exit 0
fi
if ! chmod 0644 "$tmp_file"; then
    warn "cannot set mode on ${tmp_file}; skipping checkpoint rule seeding"
    exit 0
fi
if is_root && [ -n "$OWNER" ]; then
    chown "$OWNER" "$tmp_file" 2>/dev/null \
        || warn "could not chown ${tmp_file} to ${OWNER}"
fi

if ! mv -f "$tmp_file" "$target"; then
    warn "cannot replace ${target}; skipping checkpoint rule seeding"
    exit 0
fi
tmp_file=""

log "wrote ${target}"
