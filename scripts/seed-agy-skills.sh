#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — idempotent Claude Code CLI skill seeder
#
# Links every image-staged skill from STAGE_DIR (default:
# /usr/local/share/holyclauder/skills) into DEST_DIR (default:
# /home/dev/.claude/config/skills), the global Claude Code CLI discovery path.
#
# Safety guarantees:
#   - Idempotent: re-running on an already-seeded directory is a no-op.
#   - Non-destructive: existing user directories, files, or symlinks pointing
#     outside STAGE_DIR are never overwritten or removed.
#   - Upgrade-safe: broken symlinks that previously pointed into STAGE_DIR are
#     pruned if a skill is retired in a newer image; user symlinks elsewhere are
#     never touched.
#   - Non-root / read-only friendly: skips chown when not root and warns
#     without failing if DEST_DIR is unwritable so container startup succeeds.
#
# Usage:
#   seed-claude-skills.sh [--stage-dir DIR] [--dest-dir DIR] [--owner UID:GID] \
#                      [--check-user USER] [--log-prefix PREFIX]
# ==============================================================================
set -Eeuo pipefail

STAGE_DIR="${HOLYCLAUDER_SKILLS_STAGE_DIR:-/usr/local/share/holyclauder/skills}"
DEST_DIR="${HOLYCLAUDER_SKILLS_DEST_DIR:-/home/dev/.claude/config/skills}"
OWNER=""
CHECK_USER=""
LOG_PREFIX="skills"

log() { printf '[%s] %s\n' "$LOG_PREFIX" "$*"; }
warn() { printf '[%s] WARNING: %s\n' "$LOG_PREFIX" "$*" >&2; }

is_root() { [ "$(id -u)" -eq 0 ]; }

while [ "$#" -gt 0 ]; do
    case "$1" in
        --stage-dir)
            STAGE_DIR="${2:?--stage-dir requires a value}"
            shift 2
            ;;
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

STAGE_DIR="${STAGE_DIR%/}"
DEST_DIR="${DEST_DIR%/}"

if [ -z "$STAGE_DIR" ] || [ ! -d "$STAGE_DIR" ]; then
    warn "staged skills directory not found at ${STAGE_DIR:-<empty>}; skipping skill seeding"
    exit 0
fi

if [ -z "$DEST_DIR" ]; then
    warn "destination skills directory is empty; skipping skill seeding"
    exit 0
fi

# Guard against DEST_DIR being a regular file (not a directory or symlink to one).
if [ -e "$DEST_DIR" ] && [ ! -d "$DEST_DIR" ]; then
    warn "${DEST_DIR} exists and is not a directory; skipping skill seeding"
    exit 0
fi

# Guard against DEST_DIR resolving inside STAGE_DIR (prevents recursive links).
stage_real="$(readlink -f "$STAGE_DIR" 2>/dev/null || printf '%s' "$STAGE_DIR")"
if [ -L "$DEST_DIR" ]; then
    dest_real="$(readlink -f "$DEST_DIR" 2>/dev/null || true)"
    case "$dest_real" in
        "$stage_real"|"$stage_real"/*)
            warn "${DEST_DIR} resolves inside staged skills directory (${dest_real}); skipping skill seeding"
            exit 0
            ;;
    esac
fi

if [ ! -d "$DEST_DIR" ]; then
    if ! mkdir -p "$DEST_DIR" 2>/dev/null; then
        warn "cannot create ${DEST_DIR}; skipping skill seeding"
        exit 0
    fi
    if is_root && [ -n "$OWNER" ]; then
        chown "$OWNER" "$DEST_DIR" 2>/dev/null \
            || warn "could not chown ${DEST_DIR} to ${OWNER}"
    fi
fi

# Verify writability for the target runtime user (or current user if non-root).
dir_writable=0
if is_root && [ -n "$CHECK_USER" ]; then
    if runuser -u "$CHECK_USER" -- test -w "$DEST_DIR" 2>/dev/null; then
        dir_writable=1
    fi
elif [ -w "$DEST_DIR" ]; then
    dir_writable=1
fi

if [ "$dir_writable" -ne 1 ]; then
    warn "${DEST_DIR} is not writable; skipping Claude Code skill seeding"
    exit 0
fi

stage_prefix="${STAGE_DIR}/"
pruned=0
seeded=0
updated=0
unchanged=0
preserved=0

shopt -s nullglob

# Prune dangling symlinks that previously pointed into HolyClauder's stage dir.
for entry in "$DEST_DIR"/*; do
    if [ -L "$entry" ]; then
        link_target="$(readlink "$entry" 2>/dev/null || true)"
        case "$link_target" in
            "${stage_prefix}"*)
                if [ ! -e "$entry" ]; then
                    if rm -f "$entry" 2>/dev/null; then
                        pruned=$((pruned + 1))
                    else
                        warn "could not remove stale skill symlink ${entry}"
                    fi
                fi
                ;;
        esac
    fi
done

# Seed symlinks for each staged skill directory containing SKILL.md.
for skill_path in "$STAGE_DIR"/*/; do
    [ -f "${skill_path}SKILL.md" ] || continue
    skill_dir="${skill_path%/}"
    skill_name="$(basename "$skill_dir")"
    target="${DEST_DIR}/${skill_name}"

    if [ -L "$target" ]; then
        existing_target="$(readlink "$target" 2>/dev/null || true)"
        if [ "$existing_target" = "$skill_dir" ]; then
            if is_root && [ -n "$OWNER" ]; then
                chown -h "$OWNER" "$target" 2>/dev/null || true
            fi
            unchanged=$((unchanged + 1))
            continue
        fi
        case "$existing_target" in
            "${stage_prefix}"*)
                if ln -sfn "$skill_dir" "$target" 2>/dev/null; then
                    if is_root && [ -n "$OWNER" ]; then
                        chown -h "$OWNER" "$target" 2>/dev/null || true
                    fi
                    updated=$((updated + 1))
                else
                    warn "could not update managed skill symlink ${target}"
                fi
                ;;
            *)
                # User-managed symlink pointing elsewhere: never clobber.
                preserved=$((preserved + 1))
                ;;
        esac
    elif [ -e "$target" ]; then
        # User-managed directory or file: never clobber.
        preserved=$((preserved + 1))
    else
        if ln -s "$skill_dir" "$target" 2>/dev/null; then
            if is_root && [ -n "$OWNER" ]; then
                chown -h "$OWNER" "$target" 2>/dev/null || true
            fi
            seeded=$((seeded + 1))
        else
            warn "could not seed skill symlink ${target}"
        fi
    fi
done

log "Claude Code skills ready in ${DEST_DIR} (seeded=${seeded}, unchanged=${unchanged}, updated=${updated}, preserved=${preserved}, pruned=${pruned})"
