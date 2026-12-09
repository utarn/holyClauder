#!/bin/bash
# ==============================================================================
# HolyClauder — container entrypoint
#
# Runs as PID 1 before s6-overlay. It prepares UID/GID mapping, bind-mount
# directories, and terminal configuration, then hands off to /init.
#
# The entrypoint (and s6-supervise) may run as root because remapping the user
# requires it. Every user-facing process — both ttyd instances, the terminal
# router, tmux, claude, and login shells — is launched with s6-setuidgid dev. sshd
# runs as root because it authenticates users and binds the privileged port 22.
# ==============================================================================
set -Eeuo pipefail

# Files created by the entrypoint and inherited by services default to
# 0755/0644. The s6 service scripts set the same umask before exec'ing ttyd, so
# shells/tmux/claude started in the terminal create host-visible files as
# PUID:PGID with predictable modes.
umask 0022

DEV_USER="dev"
DEV_HOME="/home/dev"
WORKSPACE_DIR="/workspace"
TERMINAL_STATE_DIR="$DEV_HOME/.local/state"
AGENT_STATE_DIR="$DEV_HOME/.claude"
AGENT_CLI_DIR="$AGENT_STATE_DIR/claude-cli"
AGENT_CONFIG_DIR="$AGENT_STATE_DIR/config"
AGENT_SKILLS_DIR="$AGENT_CONFIG_DIR/skills"
AGENT_RULES_DIR="$AGENT_CONFIG_DIR/rules"
SKILLS_STAGE_DIR="${HOLYCLAUDER_SKILLS_STAGE_DIR:-/usr/local/share/holyclauder/skills}"
SEED_SKILLS_SCRIPT="/usr/local/bin/seed-claude-skills.sh"
SEED_DB_RULE_SCRIPT="/usr/local/bin/seed-claude-database-rule.sh"
SEED_PORTS_RULE_SCRIPT="/usr/local/bin/seed-claude-ports-rule.sh"
SEED_DEPLOY_RULE_SCRIPT="/usr/local/bin/seed-claude-deployment-rule.sh"
SEED_CHECKPOINT_RULE_SCRIPT="/usr/local/bin/seed-claude-checkpoint-rule.sh"
DOCKER_SOCKET="/var/run/docker.sock"
CLI_CONFIG_DIR="$DEV_HOME/.config"
GH_CONFIG_DIR="$CLI_CONFIG_DIR/gh"
GLAB_CONFIG_DIR="$CLI_CONFIG_DIR/glab-cli"
BRIGHTDATA_CONFIG_DIR="$CLI_CONFIG_DIR/brightdata-cli"
TMUX_CONF_SRC="/usr/local/share/holyclauder/tmux.conf"
TMUX_CONF_DST="$DEV_HOME/.tmux.conf"

log() { printf '[entrypoint] %s\n' "$*"; }
warn() { printf '[entrypoint] WARNING: %s\n' "$*" >&2; }

is_root() { [ "$(id -u)" -eq 0 ]; }

normalize_id() {
    # $1 = value, $2 = label, $3 = fallback
    # Rejects 0 (root) and malformed values. Docker Compose defaults PUID/PGID
    # to 1000, so a missing value is replaced silently; an explicit invalid
    # value is replaced with a warning so the container still starts as dev.
    local value="${1:-}"
    local label="$2"
    local fallback="$3"
    if ! [[ "$value" =~ ^[0-9]+$ ]] || [ "$value" -lt 1 ] || [ "$value" -gt 4294967294 ]; then
        warn "invalid ${label} '${value:-<unset>}' (must be 1..4294967294); using ${fallback}"
        printf '%s\n' "$fallback"
        return
    fi
    printf '%s\n' "$value"
}

writable_by_dev() {
    # Test writability as the runtime user, not as the (possibly root)
    # entrypoint. Returns 0 when the directory is writable by dev.
    local path="$1"
    if is_root; then
        runuser -u "$DEV_USER" -- test -w "$path" 2>/dev/null
    else
        test -w "$path"
    fi
}

prepare_dir() {
    # Prepare a runtime state directory with the mapped ownership when root.
    # Only the mount/directory root is chowned: user project trees and agent
    # state contents are never recursively rewritten.
    local path="$1"
    if ! mkdir -p "$path" 2>/dev/null; then
        if [ ! -d "$path" ]; then
            warn "cannot create ${path} (PUID=${PUID} PGID=${PGID}); mount it or create it on the host"
            return 0
        fi
    fi
    if is_root; then
        chown "$PUID:$PGID" "$path" 2>/dev/null \
            || warn "could not chown ${path} to ${PUID}:${PGID}"
    fi
    if ! writable_by_dev "$path"; then
        warn "${path} is not writable by ${DEV_USER} (PUID=${PUID} PGID=${PGID}); fix host ownership/permissions (e.g. chown ${PUID}:${PGID} on the host bind-mount root) or set PUID/PGID in .env to match the host owner"
    fi
    return 0
}

prepare_docker_socket() {
    # When the host Docker socket is bind-mounted (docker-compose.yml),
    # add the runtime `dev` user to the socket's GID group so `docker`,
    # `docker compose`, and `docker buildx` work without running as root or
    # modifying permissions on the host socket.
    #
    # Docker Desktop (Windows/macOS) presents the bind-mounted socket as
    # root:root (gid 0) with mode 0660, so the only group that can reach it is
    # the container's root group; dev is added there. Mounting the socket
    # already grants host-root-equivalent control, so this does not widen the
    # threat model of the full Compose file.
    [ -S "$DOCKER_SOCKET" ] || return 0

    if is_root; then
        local sock_gid sock_group
        sock_gid="$(stat -c '%g' "$DOCKER_SOCKET" 2>/dev/null || true)"
        if [[ "$sock_gid" =~ ^[0-9]+$ ]]; then
            if ! id -G "$DEV_USER" | tr ' ' '\n' | grep -qx "$sock_gid"; then
                sock_group="$(getent group "$sock_gid" | cut -d: -f1 | head -n1 || true)"
                if [ -z "$sock_group" ]; then
                    sock_group="docker"
                    if getent group "$sock_group" >/dev/null 2>&1; then
                        groupmod -o -g "$sock_gid" "$sock_group" 2>/dev/null \
                            || warn "could not update ${sock_group} group to GID ${sock_gid}"
                    else
                        groupadd -o -g "$sock_gid" "$sock_group" 2>/dev/null \
                            || warn "could not create ${sock_group} group with GID ${sock_gid}"
                    fi
                fi
                if usermod -aG "$sock_group" "$DEV_USER" 2>/dev/null; then
                    if [ "$sock_gid" -eq 0 ]; then
                        log "Socket is root:root (gid=0, Docker Desktop); added ${DEV_USER} to group ${sock_group} for ${DOCKER_SOCKET}"
                    else
                        log "Added ${DEV_USER} to group ${sock_group} (gid=${sock_gid}) for ${DOCKER_SOCKET}"
                    fi
                else
                    warn "could not add ${DEV_USER} to group ${sock_group} (gid=${sock_gid}) for ${DOCKER_SOCKET}"
                fi
            fi
        fi
        if ! (runuser -u "$DEV_USER" -- test -r "$DOCKER_SOCKET" 2>/dev/null \
            && runuser -u "$DEV_USER" -- test -w "$DOCKER_SOCKET" 2>/dev/null); then
            warn "${DOCKER_SOCKET} is mounted (gid=${sock_gid:-unknown}) but not accessible to ${DEV_USER}; Docker commands may fail"
        fi
    else
        if [ ! -r "$DOCKER_SOCKET" ] || [ ! -w "$DOCKER_SOCKET" ]; then
            warn "${DOCKER_SOCKET} is mounted but not accessible to $(id -un); Docker commands may fail"
        fi
    fi
    return 0
}

if [ -z "${TTYD_PASSWORD:-}" ]; then
    log "ERROR: TTYD_PASSWORD is empty; Compose defaults it to mdmt."
    log "Set TTYD_PASSWORD in the environment (see .env.example) and restart."
    exit 1
fi

if [ ! -x "$DEV_HOME/.local/bin/claude" ]; then
    log "ERROR: claude is missing or not executable at $DEV_HOME/.local/bin/claude."
    exit 1
fi

PUID="$(normalize_id "${PUID:-1000}" PUID 1000)"
PGID="$(normalize_id "${PGID:-1000}" PGID 1000)"

# ---------- Foundational UID/GID remapping ----------
if is_root; then
    current_uid="$(id -u "$DEV_USER")"
    current_gid="$(id -g "$DEV_USER")"
    if [ "$PGID" != "$current_gid" ]; then
        log "Changing ${DEV_USER} GID from ${current_gid} to ${PGID}"
        groupmod -o -g "$PGID" "$DEV_USER"
    fi
    if [ "$PUID" != "$current_uid" ]; then
        log "Changing ${DEV_USER} UID from ${current_uid} to ${PUID}"
        usermod -o -u "$PUID" "$DEV_USER"
    fi
    # Home directory root only; never recurse into user data.
    chown "$PUID:$PGID" "$DEV_HOME" 2>/dev/null \
        || warn "could not chown ${DEV_HOME} to ${PUID}:${PGID}"
else
    log "Non-root startup as $(id -un) (uid=$(id -u), gid=$(id -g)); skipping UID/GID remapping and verifying writability"
fi

# ---------- Optional host Docker socket ----------
prepare_docker_socket

# ---------- SSH server ----------
# sshd listens on container port 22; Compose publishes it on loopback host
# port 2222 (127.0.0.1:2222:22).
# Host keys are generated per container instead of being baked into the image,
# and the dev account password mirrors TTYD_PASSWORD so SSH is usable without a
# second credential store. Runs as root only; a non-root container cannot bind
# port 22 or write /etc/ssh.
if is_root; then
    ssh-keygen -A >/dev/null 2>&1 \
        || warn "could not generate SSH host keys; sshd will not start"
    if printf '%s:%s\n' "$DEV_USER" "$TTYD_PASSWORD" | chpasswd 2>/dev/null; then
        log "Configured ${DEV_USER} SSH password from TTYD_PASSWORD"
    else
        warn "could not set ${DEV_USER} password for sshd"
    fi
fi

# ---------- Directories ----------
# Bind-mount roots are chowned (root only), never their contents.
prepare_dir "$WORKSPACE_DIR"
prepare_dir "$AGENT_STATE_DIR"
prepare_dir "$AGENT_CLI_DIR"
prepare_dir "$AGENT_CONFIG_DIR"
prepare_dir "$AGENT_SKILLS_DIR"
prepare_dir "$AGENT_RULES_DIR"
prepare_dir "$CLI_CONFIG_DIR"
prepare_dir "$GH_CONFIG_DIR"
prepare_dir "$GLAB_CONFIG_DIR"
prepare_dir "$BRIGHTDATA_CONFIG_DIR"
prepare_dir "$DEV_HOME/.local"
prepare_dir "$DEV_HOME/.local/bin"
prepare_dir "$TERMINAL_STATE_DIR"

# Agent state includes the OAuth token; keep the directories traversable and
# deterministically owned. The token itself is created by claude (mode 0600) and
# is never created or rewritten here. Directory mode 0755 matches claude's own
# default and keeps host bind mounts usable by the mapped PUID/PGID.
for state_dir in "$AGENT_STATE_DIR" "$AGENT_CLI_DIR" "$AGENT_CONFIG_DIR" "$AGENT_SKILLS_DIR" "$AGENT_RULES_DIR" "$TERMINAL_STATE_DIR"; do
    chmod 0755 "$state_dir" 2>/dev/null || true
done

# ---------- Claude Code CLI skills ----------
# Seed image-staged skills (utarn/engineer-skills + obra/superpowers) into
# ~/.claude/config/skills so claude discovers them whether or not ~/.claude is
# bind-mounted. Existing user skills and OAuth tokens are never overwritten.
if [ -x "$SEED_SKILLS_SCRIPT" ]; then
    seed_args=(
        --stage-dir "$SKILLS_STAGE_DIR"
        --dest-dir "$AGENT_SKILLS_DIR"
        --log-prefix "entrypoint"
    )
    if is_root; then
        seed_args+=(--owner "${PUID}:${PGID}" --check-user "$DEV_USER")
    fi
    "$SEED_SKILLS_SCRIPT" "${seed_args[@]}" \
        || warn "Claude Code skill seeding encountered an error; continuing startup"
fi

# ---------- Claude Code CLI PostgreSQL rule ----------
# Write a global rule describing the companion PostgreSQL database so claude knows
# to prefer it. The seeder reads PG*/DATABASE_URL at runtime, never writes
# secrets, and warns instead of aborting when the destination is unusable.
if [ -x "$SEED_DB_RULE_SCRIPT" ]; then
    rule_args=(
        --dest-dir "$AGENT_RULES_DIR"
        --log-prefix "entrypoint"
    )
    if is_root; then
        rule_args+=(--owner "${PUID}:${PGID}" --check-user "$DEV_USER")
    fi
    "$SEED_DB_RULE_SCRIPT" "${rule_args[@]}" \
        || warn "PostgreSQL rule seeding encountered an error; continuing startup"
fi

# ---------- Claude Code CLI published-ports rule ----------
# Write a global rule listing the published application ports from
# HOLYCLAUDER_PUBLISHED_PORTS so claude prefers running apps on host-reachable
# ports. Clearing HOLYCLAUDER_PUBLISHED_PORTS removes only a managed rule.
if [ -x "$SEED_PORTS_RULE_SCRIPT" ]; then
    ports_rule_args=(
        --dest-dir "$AGENT_RULES_DIR"
        --log-prefix "entrypoint"
    )
    if is_root; then
        ports_rule_args+=(--owner "${PUID}:${PGID}" --check-user "$DEV_USER")
    fi
    "$SEED_PORTS_RULE_SCRIPT" "${ports_rule_args[@]}" \
        || warn "Published-ports rule seeding encountered an error; continuing startup"
fi

# ---------- Claude Code CLI app-deployment rule ----------
# Write a global rule requiring every app to deploy with Docker Compose, ship
# run.sh/run.ps1, and persist with PostgreSQL. The reference scripts are
# installed in the image at /usr/local/share/holyclauder/templates.
if [ -x "$SEED_DEPLOY_RULE_SCRIPT" ]; then
    deploy_rule_args=(
        --dest-dir "$AGENT_RULES_DIR"
        --log-prefix "entrypoint"
    )
    if is_root; then
        deploy_rule_args+=(--owner "${PUID}:${PGID}" --check-user "$DEV_USER")
    fi
    "$SEED_DEPLOY_RULE_SCRIPT" "${deploy_rule_args[@]}" \
        || warn "App-deployment rule seeding encountered an error; continuing startup"
fi

# ---------- Claude Code CLI checkpoint rule ----------
# Write a global rule teaching claude to initialize new projects with safe
# .gitignore defaults and save named checkpoints before risky edits.
if [ -x "$SEED_CHECKPOINT_RULE_SCRIPT" ]; then
    checkpoint_rule_args=(
        --dest-dir "$AGENT_RULES_DIR"
        --log-prefix "entrypoint"
    )
    if is_root; then
        checkpoint_rule_args+=(--owner "${PUID}:${PGID}" --check-user "$DEV_USER")
    fi
    "$SEED_CHECKPOINT_RULE_SCRIPT" "${checkpoint_rule_args[@]}" \
        || warn "Checkpoint rule seeding encountered an error; continuing startup"
fi

# ---------- Terminal configuration ----------
if [ ! -e "$TMUX_CONF_DST" ]; then
    if install -m 0644 "$TMUX_CONF_SRC" "$TMUX_CONF_DST"; then
        if is_root; then
            chown "$PUID:$PGID" "$TMUX_CONF_DST"
        fi
        log "Seeded tmux configuration at $TMUX_CONF_DST"
    else
        warn "could not seed ${TMUX_CONF_DST}; tmux will use its built-in defaults"
    fi
fi

log "Runtime user ${DEV_USER} is uid=$(id -u "$DEV_USER") gid=$(id -g "$DEV_USER") (PUID=${PUID} PGID=${PGID})"
log "Starting s6-overlay..."
exec /init "$@"
