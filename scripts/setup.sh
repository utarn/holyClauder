#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — automatic setup
#
# Locates (or shallow-clones) the repository, writes a .env with the default
# terminal password and a generated Postgres password, creates the bind-mount
# roots, pulls the published image (falling back to an already-present local
# image, then to a local build), and starts the Compose stack.
#
# Usage:
#   setup.sh [--dir DIR] [--ref REF] [--no-start] [--build] [--full] [--help]
#
# The same settings can be given as environment variables:
#   HOLYCLAUDER_SETUP_DIR, HOLYCLAUDER_SETUP_REF, HOLYCLAUDER_SETUP_START,
#   HOLYCLAUDER_SETUP_BUILD, HOLYCLAUDER_SETUP_COMPOSE,
#   HOLYCLAUDER_SETUP_RESET_KEY, HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN
#
# Typical one-liner:
#   curl -fsSL \
#     https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.sh \
#     | bash
# ==============================================================================
set -Eeuo pipefail

REPO_URL="https://github.com/utarn/holyclauder.git"
IMAGE_REPO="registry2.zarimpun.com/ddmt/holyclauder"

SETUP_DIR="${HOLYCLAUDER_SETUP_DIR:-./holyclauder}"
SETUP_REF="${HOLYCLAUDER_SETUP_REF:-main}"
SETUP_START="${HOLYCLAUDER_SETUP_START:-1}"
SETUP_BUILD="${HOLYCLAUDER_SETUP_BUILD:-0}"
SETUP_COMPOSE="${HOLYCLAUDER_SETUP_COMPOSE:-quick}"
SETUP_GIT="${HOLYCLAUDER_SETUP_GIT:-1}"
SETUP_RESET_KEY="${HOLYCLAUDER_SETUP_RESET_KEY:-0}"
AUTH_TOKEN="${HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN:-}"
GIT_NAME="${HOLYCLAUDER_GIT_NAME:-}"
GIT_EMAIL="${HOLYCLAUDER_GIT_EMAIL:-}"
GIT_DEFAULT_NAME='HolyClauder User'
GIT_DEFAULT_EMAIL='holyclauder@localhost'
GIT_IDENTITY_MISSING=0

info() { printf '[holyclauder-setup] %s\n' "$*"; }
warn() { printf '[holyclauder-setup] WARNING: %s\n' "$*" >&2; }
die() {
  printf '[holyclauder-setup] ERROR: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'USAGE'
usage: setup.sh [options]

  --dir DIR    Clone destination when not already in a checkout
               (default: ./holyclauder, env HOLYCLAUDER_SETUP_DIR)
  --ref REF    Branch or tag to clone (default: main,
               env HOLYCLAUDER_SETUP_REF)
  --no-start   Configure only; do not pull/build/start
               (env HOLYCLAUDER_SETUP_START=0)
  --build      Build locally instead of pulling the published image
               (env HOLYCLAUDER_SETUP_BUILD=1)
  --full       Deprecated: docker-compose.yml is the only Compose file
               (env HOLYCLAUDER_SETUP_COMPOSE=full)
  --skip-git-config  Do not configure the Git identity or copy the host config
               (env HOLYCLAUDER_SETUP_GIT=0)
  --reset-key  Re-prompt for the Claude API token and replace an existing one
               (env HOLYCLAUDER_SETUP_RESET_KEY=1)
  --help       Show this help
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dir)
      [ "$#" -ge 2 ] || die "--dir needs a value"
      SETUP_DIR="$2"
      shift 2
      ;;
    --ref)
      [ "$#" -ge 2 ] || die "--ref needs a value"
      SETUP_REF="$2"
      shift 2
      ;;
    --no-start)
      SETUP_START=0
      shift
      ;;
    --build)
      SETUP_BUILD=1
      shift
      ;;
    --full)
      SETUP_COMPOSE=full
      shift
      ;;
    --skip-git-config)
      SETUP_GIT=0
      shift
      ;;
    --reset-key)
      SETUP_RESET_KEY=1
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      die "unknown argument: $1 (try --help)"
      ;;
  esac
done

if [ "$SETUP_COMPOSE" = "full" ]; then
  warn "--full / HOLYCLAUDER_SETUP_COMPOSE=full is deprecated; docker-compose.yml is the only Compose file."
fi

if [ "$(id -u 2>/dev/null || echo 1)" = "0" ]; then
  if [ "${HOLYCLAUDER_SETUP_ALLOW_ROOT:-0}" != "1" ]; then
    die "Refusing to run as root. Run setup.sh as the user who will own the workspace, or set HOLYCLAUDER_SETUP_ALLOW_ROOT=1 if you accept root-owned files."
  fi
  warn "Running as root; bind-mount roots and .env may be root-owned."
fi

find_repo_root() {
  if [ -f docker-compose.yml ] && [ -f .env.example ]; then
    pwd
    return 0
  fi

  local source_path="${BASH_SOURCE[0]:-}"
  if [ -n "$source_path" ] && [ -f "$source_path" ]; then
    local candidate
    candidate="$(cd "$(dirname "$source_path")/.." 2>/dev/null && pwd)" || candidate=""
    if [ -n "$candidate" ] && [ -f "$candidate/docker-compose.yml" ] &&
      [ -f "$candidate/.env.example" ]; then
      printf '%s\n' "$candidate"
    fi
  fi
}

generate_hex_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 24
  else
    od -An -tx1 -N24 /dev/urandom | tr -d ' \n'
  fi
}

resolve_host_uid() {
  local uid
  uid="$(id -u 2>/dev/null || true)"
  case "$uid" in
    '' | *[!0-9]*) uid=1000 ;;
  esac
  if [ "$uid" -eq 0 ] || [ "$uid" -ge 65536 ]; then
    uid=1000
  fi
  printf '%s\n' "$uid"
}

resolve_host_gid() {
  local gid
  gid="$(id -g 2>/dev/null || true)"
  case "$gid" in
    '' | *[!0-9]*) gid=1000 ;;
  esac
  if [ "$gid" -eq 0 ] || [ "$gid" -ge 65536 ]; then
    gid=1000
  fi
  printf '%s\n' "$gid"
}

# Read KEY from an env file without executing it. Mirrors Compose's dotenv
# rules: trim unquoted whitespace, strip whitespace-preceded `#` comments,
# accept quoted values, and treat an empty value as unset (the default).
env_get() {
  local file="$1" key="$2" default="$3" line value
  line="$(grep -E "^[[:space:]]*${key}=" "$file" 2>/dev/null | tail -n 1 || true)"
  if [ -z "$line" ]; then
    printf '%s' "$default"
    return 0
  fi
  value="${line#*=}"
  value="${value%$'\r'}"
  value="${value#"${value%%[![:space:]]*}"}"
  case "$value" in
    \"*)
      value="${value#\"}"
      case "$value" in
        *\"*) value="${value%%\"*}" ;;
      esac
      ;;
    \'*)
      value="${value#\'}"
      case "$value" in
        *\'*) value="${value%%\'*}" ;;
      esac
      ;;
    *)
      if [ "${value#\#}" != "$value" ]; then
        value=""
      else
        value="${value%%[[:space:]]#*}"
        value="${value%"${value##*[![:space:]]}"}"
      fi
      ;;
  esac
  if [ -z "$value" ]; then
    value="$default"
  fi
  printf '%s' "$value"
}

# Set KEY=VALUE in an env file without executing it. Replaces the first
# matching line or appends, preserving the file's line endings.
env_set() {
  local file="$1" key="$2" value="$3" tmp cr
  tmp="$(mktemp "${TMPDIR:-/tmp}/holyclauder-env.XXXXXX")"
  cr=""
  if grep -q $'\r$' "$file" 2>/dev/null; then
    cr=$'\r'
  fi
  awk -v k="$key" -v v="$value" -v cr="$cr" '
    BEGIN { done = 0 }
    $0 ~ "^[[:space:]]*" k "=" && done == 0 {
      sub(/\r$/, "", $0)
      print k "=" v cr
      done = 1
      next
    }
    { print }
    END { if (!done) print k "=" v cr }
  ' "$file" >"$tmp"
  mv "$tmp" "$file"
}

ensure_dir() {
  local repo_root="$1" value="$2" mode="$3" target canonical resolved
  case "$value" in
    /*) target="$value" ;;
    *) target="$repo_root/${value#./}" ;;
  esac
  mkdir -p "$target"
  if [ "$mode" = "700" ]; then
    canonical="$(cd "$repo_root" 2>/dev/null && pwd -P)" || canonical=""
    resolved="$(cd "$target" 2>/dev/null && pwd -P)" || resolved=""
    if [ -n "$resolved" ] && [ "$resolved" = "$canonical" ]; then
      die "refusing to use the repository root as a credential mount ($value)"
    fi
    chmod 700 "$target"
    # `chmod 700` preserves a directory's setgid bit on Linux when the parent
    # directory is setgid. Clear it so the credential mount is exactly 0700.
    chmod g-s "$target" 2>/dev/null || true
  fi
  info "  $target"
}

git_config_get() {
  git config --global --get "$1" 2>/dev/null || true
}

explain_git_identity_required() {
  local name_missing="$1" email_missing="$2"
  if [ "$name_missing" = "1" ]; then
    warn 'Git user.name is unset.'
  fi
  if [ "$email_missing" = "1" ]; then
    warn 'Git user.email is unset.'
  fi
  info 'Git requires both user.name and user.email before it can create commits;'
  info 'without them, git commit fails with "Author identity unknown".'
  info 'Set them on the host, then re-run setup:'
  info '  git config --global user.name  "Your Name"'
  info '  git config --global user.email "you@example.com"'
  info "Setup copies ~/.gitconfig into HOLYCLAUDER_GIT_CONFIG_DIR (./data/git by default),"
  info 'which the container mounts at /home/dev/.config/git, so the identity also'
  info 'applies inside HolyClauder. Non-interactive: set HOLYCLAUDER_GIT_NAME and'
  info 'HOLYCLAUDER_GIT_EMAIL instead.'
}

resolve_git_identity() {
  local name email value name_missing=0 email_missing=0
  name="$(git_config_get user.name)"
  email="$(git_config_get user.email)"

  if [ -z "$name" ]; then
    value="$GIT_NAME"
    if [ -z "$value" ] && { : </dev/tty; } 2>/dev/null; then
      printf 'Git user.name [%s]: ' "$GIT_DEFAULT_NAME" >/dev/tty
      IFS= read -r value </dev/tty || value=""
      [ -n "$value" ] || value="$GIT_DEFAULT_NAME"
    fi
    if [ -n "$value" ]; then
      git config --global user.name "$value"
      info "Set Git user.name to $value"
    else
      name_missing=1
    fi
  fi

  if [ -z "$email" ]; then
    value="$GIT_EMAIL"
    if [ -z "$value" ] && { : </dev/tty; } 2>/dev/null; then
      printf 'Git user.email [%s]: ' "$GIT_DEFAULT_EMAIL" >/dev/tty
      IFS= read -r value </dev/tty || value=""
      [ -n "$value" ] || value="$GIT_DEFAULT_EMAIL"
    fi
    if [ -n "$value" ]; then
      git config --global user.email "$value"
      info "Set Git user.email to $value"
    else
      email_missing=1
    fi
  fi

  if [ "$name_missing" = "1" ] || [ "$email_missing" = "1" ]; then
    GIT_IDENTITY_MISSING=1
    explain_git_identity_required "$name_missing" "$email_missing"
  fi
}

copy_git_config() {
  local repo_root="$1" git_dir target source
  git_dir="$(env_get .env HOLYCLAUDER_GIT_CONFIG_DIR ./data/git)"
  case "$git_dir" in
    /*) target="$git_dir" ;;
    */*) target="$repo_root/${git_dir#./}" ;;
    *)
      warn "HOLYCLAUDER_GIT_CONFIG_DIR=$git_dir is not a host path; skipping the Git config copy."
      return 0
      ;;
  esac

  source=""
  if [ -f "${HOME:-}/.gitconfig" ]; then
    source="$HOME/.gitconfig"
  elif [ -n "${XDG_CONFIG_HOME:-}" ] && [ -f "$XDG_CONFIG_HOME/git/config" ]; then
    source="$XDG_CONFIG_HOME/git/config"
  elif [ -f "${HOME:-}/.config/git/config" ]; then
    source="$HOME/.config/git/config"
  fi

  if [ -z "$source" ]; then
    warn 'No host Git config was found to copy.'
    return 0
  fi

  mkdir -p "$target"
  cp "$source" "$target/config"
  info "Copied Git config to $target/config"
}

repo_root="$(find_repo_root)"

if [ -z "$repo_root" ]; then
  command -v git >/dev/null 2>&1 ||
    die "git is required to clone the repository. Install it, or run setup.sh from a checkout."

  target="$SETUP_DIR"
  if [ -e "$target/.git" ]; then
    origin="$(git -C "$target" remote get-url origin 2>/dev/null || true)"
    case "$origin" in
      *holyclauder*) ;;
      *) die "$target is a git checkout but not HolyClauder (origin: ${origin:-none}). Set HOLYCLAUDER_SETUP_DIR." ;;
    esac
    info "Using existing checkout: $target"
  elif [ -e "$target" ] && [ -n "$(ls -A "$target" 2>/dev/null || true)" ]; then
    die "$target exists and is not a HolyClauder checkout. Set HOLYCLAUDER_SETUP_DIR to an empty or new directory."
  else
    info "Cloning $REPO_URL ($SETUP_REF) into $target"
    git clone --depth 1 --branch "$SETUP_REF" "$REPO_URL" "$target" ||
      die "git clone failed"
  fi
  repo_root="$(cd "$target" && pwd)"
fi

if [ -d "$repo_root/.git" ] && command -v git >/dev/null 2>&1; then
  info "Refreshing the checkout with git pull --ff-only"
  if ! git -C "$repo_root" pull --ff-only; then
    warn "git pull --ff-only failed; using the current checkout"
  fi
fi

cd "$repo_root"
info "Repository root: $repo_root"

if [ "$SETUP_START" = "1" ]; then
  command -v docker >/dev/null 2>&1 ||
    die "Docker is not installed. Install Docker Engine or Docker Desktop: https://docs.docker.com/engine/install/"
  docker compose version >/dev/null 2>&1 ||
    die "Docker Compose v2 is required. Install it: https://docs.docker.com/compose/install/"
  docker info >/dev/null 2>&1 ||
    die "The Docker daemon is not reachable. Start Docker Desktop or the docker service."
fi

version="$(tr -d '[:space:]' <VERSION)"
[ -n "$version" ] || die "VERSION is empty"
image="$IMAGE_REPO:1.1.1"

# True when the exact image reference already exists locally. Used when the
# registry pull fails (offline host or registry outage): an image that was
# built or pulled earlier must be reused instead of triggering a full rebuild.
# The reference passed in is the effective image Compose resolved, which may be
# a process-environment override rather than the .env value.
local_image_present() {
  docker image inspect "$1" >/dev/null 2>&1
}

# The image Compose will actually start, honoring process-environment
# precedence over .env. `docker compose config` applies Compose's own
# interpolation rules, so this is exactly the reference pull/up use. Fall back
# to the published tag when Compose or jq cannot answer.
resolve_effective_image() {
  local compose_file="$1" fallback="$2" resolved=""
  if command -v jq >/dev/null 2>&1; then
    resolved="$(
      docker compose -f "$compose_file" config --format json 2>/dev/null |
        jq -r '.services.holyclauder.image // empty' 2>/dev/null || true
    )"
  fi
  case "$resolved" in
    '' | null) resolved="$fallback" ;;
  esac
  printf '%s\n' "$resolved"
}

created_env=0
if [ ! -f .env ]; then
  cp .env.example .env
  created_env=1
fi

if [ "$created_env" = "1" ]; then
  postgres_password="$(generate_hex_secret)"
  # Keep the documented default terminal password instead of generating one.
  # Users who expose the terminal should replace it in .env.
  env_set .env TTYD_PASSWORD "mdmt"
  env_set .env POSTGRES_PASSWORD "$postgres_password"
  env_set .env PUID "$(resolve_host_uid)"
  env_set .env PGID "$(resolve_host_gid)"
  env_set .env HOLYCLAUDER_IMAGE "$image"
  info "Wrote .env with the default TTYD_PASSWORD=mdmt and a generated POSTGRES_PASSWORD"
else
  existing_password="$(env_get .env TTYD_PASSWORD mdmt)"
  case "$existing_password" in
    '' | mdmt)
      warn "Existing .env uses the public default TTYD_PASSWORD. Change it before exposing the terminal."
      ;;
  esac
  # The key must exist so Compose does not silently fall back to its
  # `holyclauder:local` default. An absent *or* empty key is repaired; a
  # different value is updated to the published tag.
  if ! grep -qE "^[[:space:]]*HOLYCLAUDER_IMAGE=" .env 2>/dev/null; then
    env_set .env HOLYCLAUDER_IMAGE "$image"
    info "Added HOLYCLAUDER_IMAGE=$image to .env"
  else
    existing_image="$(env_get .env HOLYCLAUDER_IMAGE "")"
    if [ "$existing_image" != "$image" ]; then
      env_set .env HOLYCLAUDER_IMAGE "$image"
      info "Updated HOLYCLAUDER_IMAGE to $image"
    fi
  fi
  info "Using existing .env (other values left unchanged)"
fi

info "Creating bind-mount roots:"
ensure_dir "$repo_root" "$(env_get .env HOLYCLAUDER_WORKSPACE ./workspace)" 755
# Claude Code config is a host bind mount so the rendered settings.json and all
# user state survive container recreation. Keep it private.
claude_dir="$(env_get .env HOLYCLAUDER_CLAUDE_DIR ./data/claude)"
ensure_dir "$repo_root" "$claude_dir" 700
ensure_dir "$repo_root" "$(env_get .env HOLYCLAUDER_TERMINAL_STATE ./data/terminal)" 755
ensure_dir "$repo_root" "$(env_get .env HOLYCLAUDER_GH_CONFIG_DIR ./data/gh)" 700
ensure_dir "$repo_root" "$(env_get .env HOLYCLAUDER_GLAB_CONFIG_DIR ./data/glab)" 700
ensure_dir "$repo_root" "$(env_get .env HOLYCLAUDER_BDATA_CONFIG_DIR ./data/bdata)" 700
# Chromium profile for the remote browser; keep cookies/storage private.
ensure_dir "$repo_root" "$(env_get .env HOLYCLAUDER_BROWSER_PROFILE_DIR ./data/browser)" 700

git_config_dir="$(env_get .env HOLYCLAUDER_GIT_CONFIG_DIR ./data/git)"
case "$git_config_dir" in
  */*)
    ensure_dir "$repo_root" "$git_config_dir" 755
    ;;
  *)
    warn "HOLYCLAUDER_GIT_CONFIG_DIR=$git_config_dir is not a host path; the container can use a named volume, but setup cannot copy the config into it."
    ;;
esac

if [ "$SETUP_GIT" = "1" ]; then
  if command -v git >/dev/null 2>&1; then
    resolve_git_identity
    copy_git_config "$repo_root"
  else
    warn 'git is not installed; skipping Git identity setup.'
  fi
fi

# Render the Claude settings before starting. The renderer prompts (hidden,
# from the terminal even when this script itself arrived on a pipe) when no
# token is supplied and preserves an existing valid file otherwise. Resolve the
# renderer through the repository root: under `curl ... | bash` or
# `cat scripts/setup.sh | bash`, BASH_SOURCE points at stdin, not a directory.
claude_dir="$(env_get .env HOLYCLAUDER_CLAUDE_DIR ./data/claude)"
case "$claude_dir" in
  /*) claude_dir_abs="$claude_dir" ;;
  *) claude_dir_abs="$repo_root/$claude_dir" ;;
esac
renderer="$repo_root/scripts/render-claude-settings.sh"
[ -f "$renderer" ] || die "renderer not found: $renderer"
render_args=(--dir "$claude_dir_abs")
[ "$SETUP_RESET_KEY" = "1" ] && render_args+=(--reset-key)
if [ -n "$AUTH_TOKEN" ]; then
  HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN="$AUTH_TOKEN" \
    "$renderer" "${render_args[@]}" ||
    die "Could not render ${claude_dir_abs}/settings.json"
else
  "$renderer" "${render_args[@]}" ||
    die "Could not render ${claude_dir_abs}/settings.json (the API token is required)"
fi

compose_file="docker-compose.yml"

if [ "$SETUP_START" = "1" ]; then
  effective_image="$(resolve_effective_image "$compose_file" "$image")"
  if [ "$SETUP_BUILD" = "1" ]; then
    info "Building the image locally"
    docker compose -f "$compose_file" up -d --build
  else
    info "Pulling $effective_image"
    if docker compose -f "$compose_file" pull holyclauder; then
      docker compose -f "$compose_file" up -d
    elif local_image_present "$effective_image"; then
      warn "Pull failed; using the existing local $effective_image image (no rebuild)."
      docker compose -f "$compose_file" up -d --no-build
    else
      warn "Pull failed and $effective_image is not present locally; building the image locally instead."
      docker compose -f "$compose_file" up -d --build
    fi
  fi
  docker compose -f "$compose_file" ps || true
fi

port="$(env_get .env HOLYCLAUDER_TERMINAL_PORT 7681)"
browser_port="$(env_get .env HOLYCLAUDER_BROWSER_PORT 27683)"
password="$(env_get .env TTYD_PASSWORD mdmt)"

printf '\n[holyclauder-setup] HolyClauder is ready.\n'
printf '  URL:      http://127.0.0.1:%s\n' "$port"
printf '  Browser:  http://127.0.0.1:%s (remote Chromium/noVNC, same password)\n' "$browser_port"
printf '  Password: %s\n' "$password"
printf '\nNext: open http://127.0.0.1:%s/claude. The setup script has already stored\n' "$port"
printf 'your API token in data/claude/settings.json.\n'

if [ "$GIT_IDENTITY_MISSING" = "1" ]; then
  printf '\n[holyclauder-setup] Git identity is incomplete: commits will fail until\n'
  printf 'user.name and user.email are set.\n'
  printf '  git config --global user.name  "Your Name"\n'
  printf '  git config --global user.email "you@example.com"\n'
  printf 'Then re-run setup so the config is copied into the container.\n'
fi
