#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — render data/claude/settings.json from the supplied template.
#
# Usage:
#   render-claude-settings.sh [--dir DIR] [--reset-key] [--template PATH]
#
# The token is read from HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN, or prompted for
# (hidden) from stdin when it is a TTY, or from /dev/tty when the script's stdin
# is a pipe/EOF but a terminal is still attached (the `curl | bash` case). It is
# never written to argv, .env, stdout, or Git. An existing valid settings file
# is preserved unless --reset-key is given.
# ==============================================================================
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="${HOLYCLAUDER_CLAUDE_DIR:-./data/claude}"
TEMPLATE="${SCRIPT_DIR}/../templates/claude-settings.json"
RESET=0

usage() {
  cat <<'USAGE'
usage: render-claude-settings.sh [options]

  --dir DIR        Claude config directory (default: ./data/claude,
                   env HOLYCLAUDER_CLAUDE_DIR)
  --reset-key      Re-prompt and replace an existing token
  --template PATH  Settings template (default: ../templates/claude-settings.json)
  --help           Show this help

The token is read from HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN. Without it, the
script prompts (hidden) from stdin when it is a TTY, else from /dev/tty when a
terminal is attached, and fails clearly when there is no terminal.
USAGE
}

die() {
  printf '[holyclauder-settings] ERROR: %s\n' "$1" >&2
  exit "${2:-1}"
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dir)
      [ "$#" -ge 2 ] || die "--dir needs a value" 2
      CLAUDE_DIR="$2"
      shift 2
      ;;
    --reset-key)
      RESET=1
      shift
      ;;
    --template)
      [ "$#" -ge 2 ] || die "--template needs a value" 2
      TEMPLATE="$2"
      shift 2
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      die "unknown argument: $1 (try --help)" 2
      ;;
  esac
done

[ -f "$TEMPLATE" ] || die "template not found: $TEMPLATE"
command -v jq >/dev/null 2>&1 || die "jq is required"

TARGET="${CLAUDE_DIR}/settings.json"
TOKEN="${HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN:-}"

is_valid_token() {
  local value="$1"
  [ -n "$value" ] || return 1
  [ "$value" != "[PLACEHOLDER]" ] || return 1
  [ "${#value}" -ge 8 ] || return 1
  case "$value" in
    *[[:space:]]*) return 1 ;;
  esac
  return 0
}

if [ -e "$TARGET" ] && [ "$RESET" -ne 1 ]; then
  if ! jq empty "$TARGET" >/dev/null 2>&1; then
    die "existing settings file is not valid JSON: $TARGET (use --reset-key to replace)" 3
  fi
  existing="$(jq -r '.env.ANTHROPIC_AUTH_TOKEN // ""' "$TARGET" 2>/dev/null || true)"
  if ! is_valid_token "$existing"; then
    die "existing settings file has no usable ANTHROPIC_AUTH_TOKEN: $TARGET (use --reset-key to replace)" 3
  fi
  printf '[holyclauder-settings] preserving existing Claude settings: %s\n' "$TARGET"
  exit 0
fi

# Where the hidden prompt reads from. A piped `curl ... | bash` has stdin at
# EOF, but the invoking shell usually still owns a controlling terminal, so
# /dev/tty is the right source. `{ : </dev/tty; }` only succeeds when the
# terminal can actually be opened (a readable /dev/tty node is not enough).
prompt_source=none
if [ -t 0 ]; then
  prompt_source=stdin
elif { : </dev/tty; } 2>/dev/null; then
  prompt_source=tty
fi

if ! is_valid_token "$TOKEN" && [ "$prompt_source" != "none" ]; then
  attempts=0
  while ! is_valid_token "$TOKEN" && [ "$attempts" -lt 3 ]; do
    attempts=$((attempts + 1))
    if [ "$prompt_source" = "stdin" ]; then
      if ! read -r -s -p "Enter your Anthropic-compatible API token (hidden): " TOKEN; then
        TOKEN=""
      fi
      printf '\n' >&2
    else
      printf 'Enter your Anthropic-compatible API token (hidden): ' >/dev/tty
      if ! IFS= read -r -s TOKEN </dev/tty; then
        TOKEN=""
      fi
      printf '\n' >/dev/tty
    fi
  done
fi

if ! is_valid_token "$TOKEN"; then
  if [ "$prompt_source" = "none" ]; then
    die "no usable token and no terminal to prompt on. Set HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN (token must be non-empty, not [PLACEHOLDER], at least 8 characters, and contain no whitespace)." 2
  fi
  die "no usable token. Set HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN or run from a terminal (token must be non-empty, not [PLACEHOLDER], at least 8 characters, and contain no whitespace)." 2
fi

if ! mkdir -p "$CLAUDE_DIR" 2>/dev/null; then
  die "cannot create $CLAUDE_DIR" 1
fi
chmod 700 "$CLAUDE_DIR"
# Clear an inherited directory setgid bit so the credential directory is
# exactly 0700 even when the checkout lives under a setgid parent.
chmod g-s "$CLAUDE_DIR" 2>/dev/null || true

tmp="$(mktemp "${CLAUDE_DIR}/.settings.XXXXXX")"
cleanup() {
  [ -n "${tmp:-}" ] && rm -f "$tmp"
}
trap cleanup EXIT

# The token travels in jq's environment, never in its argv.
if ! HOLYCLAUDER_RENDER_TOKEN="$TOKEN" jq \
  '.env.ANTHROPIC_AUTH_TOKEN = env.HOLYCLAUDER_RENDER_TOKEN' "$TEMPLATE" >"$tmp"; then
  die "failed to render the settings template"
fi
jq empty "$tmp" >/dev/null 2>&1 || die "rendered settings are not valid JSON"
chmod 600 "$tmp"
mv "$tmp" "$TARGET"
trap - EXIT

printf '[holyclauder-settings] wrote %s (mode 0600). This file contains a secret; do not commit it.\n' "$TARGET"
