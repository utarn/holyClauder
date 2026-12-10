#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — bake the 29-plugin Claude Code catalog
#
# Installs every plugin in the HolyClauder catalog from three pinned,
# image-local marketplace checkouts, disables the sixteen off-list plugins, and
# stages the resulting plugin root for offline first-start seeding.
#
# Catalog: 13 LSP plugins + 14 other official plugins + utarn-skills + firebase.
# Enabled: 13. Disabled: 16 (including the four authoring-machine extras
# context7, brightdata-plugin, stripe, and figma).
#
# Layout produced:
#   /usr/local/share/holyclauder/plugins/               plugin root + manifest
#     known_marketplaces.json
#     installed_plugins.json
#     manifest.json              deterministic catalog/versions/commits record
#     marketplaces/<name>/       pinned marketplace trees (the canonical path
#                                referenced by settings.json and the registry)
#     cache/<marketplace>/<plugin>/<version>/
#   /usr/local/share/holyclauder/plugins-state/plugins/ copy used by the
#                                                       entrypoint first-start seed
#   /usr/local/share/holyclauder/settings-seed.json     token-free settings seed
#
# Marketplace archives are extracted into a temporary build directory and
# checked against the pinned commits; only the canonical copies under the plugin
# root are staged into the image. The official marketplace keeps its CLI-created
# git checkout (at the pinned commit) because Claude Code reserves that name for
# GitHub sources and expects a checkout at a `github` marketplace's install
# location.
#
# The build-time claude commands run as the non-root `dev` user with a
# throwaway HOME and CLAUDE_CONFIG_DIR, so no settings, token, credential, or
# user state is written to /home/dev/.claude.
#
# Usage:
#   install-claude-plugins.sh               build the catalog (root or dev)
#   install-claude-plugins.sh --print-catalog
#                                           print the expected catalog JSON
#                                           (no network, no filesystem changes)
#
# Environment overrides:
#   HOLYCLAUDER_PLUGIN_ROOT            default /usr/local/share/holyclauder/plugins
#   HOLYCLAUDER_PLUGIN_STATE_DIR       default /usr/local/share/holyclauder/plugins-state
#   HOLYCLAUDER_MARKETPLACE_DIR        temporary marketplace staging directory
#                                      (default: inside the build temp dir)
#   HOLYCLAUDER_SETTINGS_SEED          default /usr/local/share/holyclauder/settings-seed.json
#   HOLYCLAUDER_SETTINGS_TEMPLATE      default /usr/local/share/holyclauder/claude-settings.json
#   HOLYCLAUDER_CLAUDE_BIN             default /home/dev/.local/bin/claude
#   HOLYCLAUDER_DEV_USER               default dev
#   HOLYCLAUDER_DEV_HOME               default /home/dev
#   HOLYCLAUDER_DOWNLOAD_SCRIPT        default /usr/local/bin/download.sh
#   HOLYCLAUDER_DOWNLOAD_JOBS          default 4
#   PLUGIN_OFFICIAL_COMMIT / _SHA256, PLUGIN_UTARN_COMMIT / _SHA256,
#   PLUGIN_FIREBASE_COMMIT / _SHA256   pinned marketplace sources
# ==============================================================================
set -Eeuo pipefail

# --- Catalog ------------------------------------------------------------------
PLUGIN_CATALOG=(
  "clangd-lsp@claude-plugins-official"
  "csharp-lsp@claude-plugins-official"
  "gopls-lsp@claude-plugins-official"
  "jdtls-lsp@claude-plugins-official"
  "kotlin-lsp@claude-plugins-official"
  "liquid-lsp@claude-plugins-official"
  "lua-lsp@claude-plugins-official"
  "php-lsp@claude-plugins-official"
  "pyright-lsp@claude-plugins-official"
  "ruby-lsp@claude-plugins-official"
  "rust-analyzer-lsp@claude-plugins-official"
  "swift-lsp@claude-plugins-official"
  "typescript-lsp@claude-plugins-official"
  "claude-md-management@claude-plugins-official"
  "code-review@claude-plugins-official"
  "code-simplifier@claude-plugins-official"
  "feature-dev@claude-plugins-official"
  "frontend-design@claude-plugins-official"
  "github@claude-plugins-official"
  "playwright@claude-plugins-official"
  "security-guidance@claude-plugins-official"
  "skill-creator@claude-plugins-official"
  "superpowers@claude-plugins-official"
  "context7@claude-plugins-official"
  "brightdata-plugin@claude-plugins-official"
  "stripe@claude-plugins-official"
  "figma@claude-plugins-official"
  "firebase@firebase"
  "utarn-skills@utarn"
)

# Installed but off: 7 LSPs + 5 official authoring/security plugins + 4 extras.
DISABLED_PLUGINS=(
  "gopls-lsp@claude-plugins-official"
  "jdtls-lsp@claude-plugins-official"
  "kotlin-lsp@claude-plugins-official"
  "liquid-lsp@claude-plugins-official"
  "lua-lsp@claude-plugins-official"
  "ruby-lsp@claude-plugins-official"
  "swift-lsp@claude-plugins-official"
  "claude-md-management@claude-plugins-official"
  "code-simplifier@claude-plugins-official"
  "feature-dev@claude-plugins-official"
  "security-guidance@claude-plugins-official"
  "skill-creator@claude-plugins-official"
  "context7@claude-plugins-official"
  "brightdata-plugin@claude-plugins-official"
  "stripe@claude-plugins-official"
  "figma@claude-plugins-official"
)

# Pinned marketplace sources. The SHA-256 is of the GitHub archive tarball at
# the commit; download.sh verifies it before extraction.
OFFICIAL_COMMIT="${PLUGIN_OFFICIAL_COMMIT:-4f1a475e47fb7cc0cf237586d973cc3d14b2a9c2}"
OFFICIAL_SHA256="${PLUGIN_OFFICIAL_SHA256:-3e4f0c908f5c12ffa80750921db503e18eafd48d996f7055d25ed1da8ef26713}"
UTARN_COMMIT="${PLUGIN_UTARN_COMMIT:-5d4b54a5ad4dcf481b3981bcbb0123cfc99a21f3}"
UTARN_SHA256="${PLUGIN_UTARN_SHA256:-06bf10b76d8aaaf93139968e8323adfa0c3dca972662e977b384ddb70a9cc710}"
FIREBASE_COMMIT="${PLUGIN_FIREBASE_COMMIT:-c95b90106b8264b009bc7011eb5a407bd99c8d77}"
FIREBASE_SHA256="${PLUGIN_FIREBASE_SHA256:-ca0025a37e861b8a1135a6b011468b0f9fc38072feb97fafe307f275414d306e}"

MARKETPLACE_NAMES=("claude-plugins-official" "utarn" "firebase")

PLUGIN_ROOT="${HOLYCLAUDER_PLUGIN_ROOT:-/usr/local/share/holyclauder/plugins}"
PLUGIN_STATE_ROOT="${HOLYCLAUDER_PLUGIN_STATE_DIR:-/usr/local/share/holyclauder/plugins-state}"
MARKETPLACE_DIR="${HOLYCLAUDER_MARKETPLACE_DIR:-}"
SETTINGS_SEED="${HOLYCLAUDER_SETTINGS_SEED:-/usr/local/share/holyclauder/settings-seed.json}"
SETTINGS_TEMPLATE="${HOLYCLAUDER_SETTINGS_TEMPLATE:-/usr/local/share/holyclauder/claude-settings.json}"
DEV_HOME="${HOLYCLAUDER_DEV_HOME:-/home/dev}"
DEV_USER="${HOLYCLAUDER_DEV_USER:-dev}"
CLAUDE_BIN="${HOLYCLAUDER_CLAUDE_BIN:-$DEV_HOME/.local/bin/claude}"
DOWNLOAD_SCRIPT="${HOLYCLAUDER_DOWNLOAD_SCRIPT:-/usr/local/bin/download.sh}"
DOWNLOAD_JOBS="${HOLYCLAUDER_DOWNLOAD_JOBS:-4}"

# Claude Code requires every known_marketplaces.json entry to carry a
# lastUpdated ISO-8601 timestamp. The CLI writes one when a marketplace is
# added; that value is preserved below. This constant is only a deterministic
# fallback for an entry the CLI did not timestamp.
MARKETPLACE_LAST_UPDATED="${HOLYCLAUDER_MARKETPLACE_LAST_UPDATED:-2026-12-09T00:00:00.000Z}"

log() { printf '[claude-plugins] %s\n' "$*"; }
warn() { printf '[claude-plugins] WARNING: %s\n' "$*" >&2; }
die() {
  printf '[claude-plugins] ERROR: %s\n' "$*" >&2
  exit 1
}

is_root() { [ "$(id -u)" -eq 0 ]; }

is_disabled() {
  local candidate="$1" id
  for id in "${DISABLED_PLUGINS[@]}"; do
    [ "$id" = "$candidate" ] && return 0
  done
  return 1
}

print_catalog() {
  PLUGIN_CATALOG_IDS="$(printf '%s\n' "${PLUGIN_CATALOG[@]}")" \
  DISABLED_IDS="$(printf '%s\n' "${DISABLED_PLUGINS[@]}")" \
  OFFICIAL_COMMIT="$OFFICIAL_COMMIT" OFFICIAL_SHA256="$OFFICIAL_SHA256" \
  UTARN_COMMIT="$UTARN_COMMIT" UTARN_SHA256="$UTARN_SHA256" \
  FIREBASE_COMMIT="$FIREBASE_COMMIT" FIREBASE_SHA256="$FIREBASE_SHA256" \
  python3 - <<'PY'
import json
import os

ids = [line.strip() for line in os.environ["PLUGIN_CATALOG_IDS"].splitlines() if line.strip()]
disabled = {line.strip() for line in os.environ["DISABLED_IDS"].splitlines() if line.strip()}
plugins = [
    {
        "id": plugin_id,
        "enabled": plugin_id not in disabled,
        "marketplace": plugin_id.split("@", 1)[1],
    }
    for plugin_id in sorted(ids)
]
marketplaces = [
    {
        "name": "claude-plugins-official",
        "repo": "https://github.com/anthropics/claude-plugins-official",
        "commit": os.environ["OFFICIAL_COMMIT"],
        "sha256": os.environ["OFFICIAL_SHA256"],
    },
    {
        "name": "utarn",
        "repo": "https://github.com/utarn/engineer-skills",
        "commit": os.environ["UTARN_COMMIT"],
        "sha256": os.environ["UTARN_SHA256"],
    },
    {
        "name": "firebase",
        "repo": "https://github.com/firebase/skills",
        "commit": os.environ["FIREBASE_COMMIT"],
        "sha256": os.environ["FIREBASE_SHA256"],
    },
]
print(
    json.dumps(
        {
            "marketplaces": marketplaces,
            "plugins": plugins,
            "enabled_count": sum(1 for p in plugins if p["enabled"]),
            "disabled_count": sum(1 for p in plugins if not p["enabled"]),
            "total": len(plugins),
        },
        indent=2,
        sort_keys=True,
    )
)
PY
}

if [ "${1:-}" = "--print-catalog" ]; then
  print_catalog
  exit 0
fi

[ "$#" -eq 0 ] || {
  printf 'usage: %s [--print-catalog]\n' "$0" >&2
  exit 2
}

# --- Preconditions ------------------------------------------------------------
command -v jq >/dev/null 2>&1 || die "jq is required"
command -v python3 >/dev/null 2>&1 || die "python3 is required"
command -v tar >/dev/null 2>&1 || die "tar is required"
[ -x "$CLAUDE_BIN" ] || die "claude binary not found at ${CLAUDE_BIN}"
if [ ! -x "$DOWNLOAD_SCRIPT" ]; then
  DOWNLOAD_SCRIPT="$(command -v download.sh || true)"
fi
[ -n "$DOWNLOAD_SCRIPT" ] && [ -x "$DOWNLOAD_SCRIPT" ] \
  || die "download.sh not found; set HOLYCLAUDER_DOWNLOAD_SCRIPT"

# Verify the catalog and disabled lists are internally consistent before doing
# any network or filesystem work.
python3 - "${PLUGIN_CATALOG[@]}" -- "${DISABLED_PLUGINS[@]}" <<'PY'
import sys

args = sys.argv[1:]
sep = args.index("--")
catalog = args[:sep]
disabled = args[sep + 1 :]
errors = []
if len(catalog) != 29:
    errors.append(f"catalog has {len(catalog)} plugins, expected 29")
if len(disabled) != 16:
    errors.append(f"disabled list has {len(disabled)} plugins, expected 16")
if len(set(catalog)) != len(catalog):
    errors.append("catalog contains duplicate plugin ids")
if len(set(disabled)) != len(disabled):
    errors.append("disabled list contains duplicate plugin ids")
missing = sorted(set(disabled) - set(catalog))
if missing:
    errors.append(f"disabled plugins absent from catalog: {missing}")
if len(set(catalog) - set(disabled)) != 13:
    errors.append(f"enabled set has {len(set(catalog) - set(disabled))} plugins, expected 13")
if errors:
    for error in errors:
        print(f"[claude-plugins] ERROR: {error}", file=sys.stderr)
    sys.exit(1)
PY

DEV_UID="$(id -u "$DEV_USER" 2>/dev/null || true)"
DEV_GID="$(id -g "$DEV_USER" 2>/dev/null || true)"
if is_root; then
  [ -n "$DEV_UID" ] || die "dev user ${DEV_USER} does not exist"
fi

CLAUDE_PATH="$DEV_HOME/.local/bin:/usr/local/go/bin:/usr/local/cargo/bin:/opt/flutter/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-plugins.XXXXXX")"
# The marketplace staging tree is build-only; keep it inside the temp dir so no
# duplicate marketplace copy is baked into the image.
[ -n "$MARKETPLACE_DIR" ] || MARKETPLACE_DIR="$TMP_DIR/marketplaces"
TMP_HOME="$TMP_DIR/home"
TMP_CFG="$TMP_DIR/cfg"
mkdir -p "$TMP_HOME" "$TMP_CFG" "$TMP_DIR/archives" "$TMP_DIR/extract"
# shellcheck disable=SC2329  # invoked via EXIT trap
cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

if is_root; then
  chown -R "$DEV_UID:$DEV_GID" "$TMP_DIR"
fi

as_dev() {
  # Run a command as the runtime user with the throwaway HOME.
  if is_root; then
    runuser -u "$DEV_USER" -- env HOME="$TMP_HOME" PATH="$CLAUDE_PATH" "$@"
  else
    env HOME="$TMP_HOME" PATH="$CLAUDE_PATH" "$@"
  fi
}

claude_cli() {
  # All claude commands share the throwaway config and the final plugin root so
  # installed_plugins.json records a stable, image-local installPath.
  as_dev env \
    CLAUDE_CONFIG_DIR="$TMP_CFG" \
    CLAUDE_CODE_PLUGIN_CACHE_DIR="$PLUGIN_ROOT" \
    CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    "$CLAUDE_BIN" "$@"
}

# --- Fresh staging roots ------------------------------------------------------
log "staging plugin root at ${PLUGIN_ROOT}"
rm -rf "$PLUGIN_ROOT" "$PLUGIN_STATE_ROOT" "$MARKETPLACE_DIR"
mkdir -p "$PLUGIN_ROOT" "$PLUGIN_STATE_ROOT" "$MARKETPLACE_DIR"
if is_root; then
  chown "$DEV_UID:$DEV_GID" "$PLUGIN_ROOT"
fi

# --- Pinned marketplace archives ---------------------------------------------
log "fetching pinned marketplace archives (${DOWNLOAD_JOBS} at a time)"
{
  printf '%s %s %s\n' \
    "https://github.com/anthropics/claude-plugins-official/archive/${OFFICIAL_COMMIT}.tar.gz" \
    "$OFFICIAL_SHA256" "$TMP_DIR/archives/claude-plugins-official.tar.gz"
  printf '%s %s %s\n' \
    "https://github.com/utarn/engineer-skills/archive/${UTARN_COMMIT}.tar.gz" \
    "$UTARN_SHA256" "$TMP_DIR/archives/utarn.tar.gz"
  printf '%s %s %s\n' \
    "https://github.com/firebase/skills/archive/${FIREBASE_COMMIT}.tar.gz" \
    "$FIREBASE_SHA256" "$TMP_DIR/archives/firebase.tar.gz"
} | "$DOWNLOAD_SCRIPT" --jobs "$DOWNLOAD_JOBS" --parallel

for name in "${MARKETPLACE_NAMES[@]}"; do
  case "$name" in
    claude-plugins-official) archive="$TMP_DIR/archives/claude-plugins-official.tar.gz" ;;
    utarn) archive="$TMP_DIR/archives/utarn.tar.gz" ;;
    firebase) archive="$TMP_DIR/archives/firebase.tar.gz" ;;
    *) die "unknown marketplace ${name}" ;;
  esac
  mkdir -p "$TMP_DIR/extract/$name" "$MARKETPLACE_DIR/$name"
  tar -xzf "$archive" -C "$TMP_DIR/extract/$name" --strip-components=1
  [ -f "$TMP_DIR/extract/$name/.claude-plugin/marketplace.json" ] \
    || die "marketplace catalog missing after extracting ${name}"
  cp -a "$TMP_DIR/extract/$name/." "$MARKETPLACE_DIR/$name/"
done
log "extracted marketplaces at ${MARKETPLACE_DIR}"

# --- Register marketplaces and pin the official checkout ----------------------
# The official marketplace name is reserved for GitHub sources from the
# anthropics organization, so it must be added through GitHub (network is
# available in this build layer). The utarn and firebase names accept local
# directory sources directly.
log "registering marketplaces"
claude_cli plugin marketplace add anthropics/claude-plugins-official --scope user </dev/null
claude_cli plugin marketplace add "$MARKETPLACE_DIR/utarn" --scope user </dev/null
claude_cli plugin marketplace add "$MARKETPLACE_DIR/firebase" --scope user </dev/null

OFFICIAL_CLONE="$PLUGIN_ROOT/marketplaces/claude-plugins-official"
[ -d "$OFFICIAL_CLONE" ] || die "official marketplace clone was not created"
as_dev git -C "$OFFICIAL_CLONE" fetch --quiet origin "$OFFICIAL_COMMIT"
as_dev git -C "$OFFICIAL_CLONE" checkout --quiet --detach "$OFFICIAL_COMMIT"
official_head="$(as_dev git -C "$OFFICIAL_CLONE" rev-parse HEAD)"
[ "$official_head" = "$OFFICIAL_COMMIT" ] \
  || die "official marketplace is at ${official_head}, expected ${OFFICIAL_COMMIT}"
log "pinned official marketplace at ${OFFICIAL_COMMIT}"

# --- Install every plugin, then disable the off-list set ---------------------
# `plugin install` writes enabledPlugins[<id>] = true even when it was false, so
# the disable pass must come after every install.
log "installing ${#PLUGIN_CATALOG[@]} plugins"
for id in "${PLUGIN_CATALOG[@]}"; do
  result="$(claude_cli plugin install "$id" --scope user -y --json </dev/null)" \
    || die "failed to install ${id}: ${result}"
  printf '%s' "$result" | jq -e '.outcome == "ok"' >/dev/null \
    || die "install did not report outcome=ok for ${id}: ${result}"
  log "installed ${id}"
done

log "disabling ${#DISABLED_PLUGINS[@]} plugins"
for id in "${DISABLED_PLUGINS[@]}"; do
  claude_cli plugin disable "$id" --scope user </dev/null >/dev/null \
    || die "failed to disable ${id}"
done

# Verify the enabled/disabled split in the throwaway user settings before
# staging it into the manifest.
PLUGIN_CATALOG_IDS="$(printf '%s\n' "${PLUGIN_CATALOG[@]}")" \
DISABLED_IDS="$(printf '%s\n' "${DISABLED_PLUGINS[@]}")" \
python3 - "$TMP_CFG/settings.json" <<'PY'
import json
import os
import sys

settings = json.load(open(sys.argv[1], encoding="utf-8"))
enabled_map = settings.get("enabledPlugins", {})
catalog = [line.strip() for line in os.environ["PLUGIN_CATALOG_IDS"].splitlines() if line.strip()]
disabled = {line.strip() for line in os.environ["DISABLED_IDS"].splitlines() if line.strip()}
errors = []
for plugin_id in catalog:
    expected = plugin_id not in disabled
    actual = enabled_map.get(plugin_id)
    if actual is not expected:
        errors.append(f"{plugin_id}: expected enabled={expected}, got {actual}")
true_count = sum(1 for plugin_id in catalog if enabled_map.get(plugin_id) is True)
false_count = sum(1 for plugin_id in catalog if enabled_map.get(plugin_id) is False)
if true_count != 13 or false_count != 16:
    errors.append(f"enabled/disabled split is {true_count}/{false_count}, expected 13/16")
if errors:
    for error in errors:
        print(f"[claude-plugins] ERROR: {error}", file=sys.stderr)
    sys.exit(1)
print(f"[claude-plugins] verified {true_count} enabled / {false_count} disabled")
PY

# --- Stage image-local marketplaces inside the plugin root -------------------
# The seed loader reads marketplaces/<name>/ from the plugins root. utarn and
# firebase are plain directory marketplaces, so stage their pinned archive
# copies. The official marketplace keeps the CLI-created git checkout at the
# pinned commit: its registry source is `github`, and a GitHub marketplace
# installLocation is expected to be a checkout. Verify the checkout content
# matches the independent SHA-256-verified archive before retaining it.
for name in "${MARKETPLACE_NAMES[@]}"; do
  if [ "$name" = "claude-plugins-official" ]; then
    diff -r --exclude=.git "$MARKETPLACE_DIR/$name" "$PLUGIN_ROOT/marketplaces/$name" >/dev/null \
      || die "official marketplace checkout does not match the pinned archive"
    continue
  fi
  rm -rf "$PLUGIN_ROOT/marketplaces/$name"
  mkdir -p "$PLUGIN_ROOT/marketplaces/$name"
  cp -a "$MARKETPLACE_DIR/$name/." "$PLUGIN_ROOT/marketplaces/$name/"
  rm -rf "$PLUGIN_ROOT/marketplaces/$name/.git"
done

# Rewrite the CLI-generated registry into the canonical image-local paths while
# preserving the schema the CLI accepts:
#   {source, installLocation, lastUpdated, autoUpdate}
# The official marketplace MUST keep a `github` source: Claude Code reserves the
# `claude-plugins-official` name for GitHub sources from the anthropics
# organization, and a `directory` source there makes every official plugin fail
# with marketplace-not-found. utarn/firebase keep `directory` sources.
python3 - "$PLUGIN_ROOT" "$MARKETPLACE_LAST_UPDATED" "${MARKETPLACE_NAMES[@]}" <<'PY'
import json
import sys
from datetime import datetime
from pathlib import Path

root = Path(sys.argv[1])
fallback_last_updated = sys.argv[2]
names = sys.argv[3:]
path = root / "known_marketplaces.json"
registry = json.loads(path.read_text(encoding="utf-8"))

official_repo = "anthropics/claude-plugins-official"
updated = {}
for name in names:
    entry = registry.get(name) or {}
    location = str(root / "marketplaces" / name)
    if name == "claude-plugins-official":
        source = entry.get("source") or {}
        if source.get("source") != "github" or source.get("repo") != official_repo:
            raise SystemExit(
                "[claude-plugins] ERROR: official marketplace must be registered as "
                f"github:{official_repo}, got {source!r}"
            )
    else:
        source = {"source": "directory", "path": location}
    last_updated = entry.get("lastUpdated")
    if not isinstance(last_updated, str):
        last_updated = fallback_last_updated
    else:
        try:
            datetime.fromisoformat(last_updated.replace("Z", "+00:00"))
        except ValueError:
            last_updated = fallback_last_updated
    updated[name] = {
        "source": source,
        "installLocation": location,
        "lastUpdated": last_updated,
        "autoUpdate": False,
    }
path.write_text(json.dumps(updated, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY

# Drop transient caches and locks so the baked root is deterministic.
find "$PLUGIN_ROOT" -maxdepth 1 -type f \
  ! -name known_marketplaces.json ! -name installed_plugins.json -delete

# --- Deterministic manifest ---------------------------------------------------
# Sorted keys, sorted plugin ids, and no timestamps: identical catalog inputs
# produce an identical manifest, so the entrypoint can hash it for idempotence.
PLUGIN_CATALOG_IDS="$(printf '%s\n' "${PLUGIN_CATALOG[@]}")" \
DISABLED_IDS="$(printf '%s\n' "${DISABLED_PLUGINS[@]}")" \
OFFICIAL_COMMIT="$OFFICIAL_COMMIT" OFFICIAL_SHA256="$OFFICIAL_SHA256" \
UTARN_COMMIT="$UTARN_COMMIT" UTARN_SHA256="$UTARN_SHA256" \
FIREBASE_COMMIT="$FIREBASE_COMMIT" FIREBASE_SHA256="$FIREBASE_SHA256" \
python3 - "$PLUGIN_ROOT" "$TMP_CFG/settings.json" <<'PY'
import json
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
settings = json.load(open(sys.argv[2], encoding="utf-8"))
enabled_map = settings.get("enabledPlugins", {})
catalog = [line.strip() for line in os.environ["PLUGIN_CATALOG_IDS"].splitlines() if line.strip()]
disabled = {line.strip() for line in os.environ["DISABLED_IDS"].splitlines() if line.strip()}

installed = json.loads((root / "installed_plugins.json").read_text(encoding="utf-8"))
records = installed.get("plugins", {})

marketplaces = [
    {
        "name": "claude-plugins-official",
        "repo": "https://github.com/anthropics/claude-plugins-official",
        "commit": os.environ["OFFICIAL_COMMIT"],
        "sha256": os.environ["OFFICIAL_SHA256"],
    },
    {
        "name": "utarn",
        "repo": "https://github.com/utarn/engineer-skills",
        "commit": os.environ["UTARN_COMMIT"],
        "sha256": os.environ["UTARN_SHA256"],
    },
    {
        "name": "firebase",
        "repo": "https://github.com/firebase/skills",
        "commit": os.environ["FIREBASE_COMMIT"],
        "sha256": os.environ["FIREBASE_SHA256"],
    },
]

plugins = []
errors = []
for plugin_id in sorted(catalog):
    plugin_records = records.get(plugin_id)
    if not plugin_records:
        errors.append(f"no install record for {plugin_id}")
        continue
    version = plugin_records[0].get("version")
    if not version:
        errors.append(f"no version recorded for {plugin_id}")
        continue
    enabled = enabled_map.get(plugin_id)
    if not isinstance(enabled, bool):
        errors.append(f"no enabled flag for {plugin_id}")
        continue
    plugins.append(
        {
            "id": plugin_id,
            "version": version,
            "enabled": enabled,
            "marketplace": plugin_id.split("@", 1)[1],
        }
    )

if errors:
    for error in errors:
        print(f"[claude-plugins] ERROR: {error}", file=sys.stderr)
    sys.exit(1)

enabled_count = sum(1 for plugin in plugins if plugin["enabled"])
disabled_count = len(plugins) - enabled_count
if len(plugins) != 29 or enabled_count != 13 or disabled_count != 16:
    print(
        f"[claude-plugins] ERROR: manifest has {len(plugins)} plugins "
        f"({enabled_count} enabled / {disabled_count} disabled), expected 29 (13/16)",
        file=sys.stderr,
    )
    sys.exit(1)

manifest = {
    "schema_version": 1,
    "marketplaces": marketplaces,
    "plugins": plugins,
    "enabled_count": enabled_count,
    "disabled_count": disabled_count,
    "total": len(plugins),
}
(root / "manifest.json").write_text(
    json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
print(
    f"[claude-plugins] wrote manifest: {len(plugins)} plugins "
    f"({enabled_count} enabled / {disabled_count} disabled)"
)
PY

# --- Verify the installed catalog through the CLI ----------------------------
list_json="$(claude_cli plugin list --json </dev/null)" \
  || die "claude plugin list failed"
PLUGIN_CATALOG_IDS="$(printf '%s\n' "${PLUGIN_CATALOG[@]}")" \
DISABLED_IDS="$(printf '%s\n' "${DISABLED_PLUGINS[@]}")" \
python3 - "$list_json" <<'PY'
import json
import os
import sys

plugins = [
    plugin
    for plugin in json.loads(sys.argv[1])
    if not plugin.get("id", "").endswith("@builtin")
]
by_id = {plugin["id"]: plugin for plugin in plugins}
catalog = [line.strip() for line in os.environ["PLUGIN_CATALOG_IDS"].splitlines() if line.strip()]
disabled = {line.strip() for line in os.environ["DISABLED_IDS"].splitlines() if line.strip()}
errors = []
missing = [plugin_id for plugin_id in catalog if plugin_id not in by_id]
if missing:
    errors.append(f"missing from claude plugin list: {missing}")
if len(plugins) != 29:
    errors.append(f"claude plugin list shows {len(plugins)} catalog plugins, expected 29")
for plugin_id in catalog:
    plugin = by_id.get(plugin_id)
    if not plugin:
        continue
    expected = plugin_id not in disabled
    if plugin.get("enabled") is not expected:
        errors.append(
            f"{plugin_id}: expected enabled={expected}, got {plugin.get('enabled')}"
        )
    if plugin.get("errors"):
        errors.append(f"{plugin_id}: registry errors: {plugin['errors']}")
enabled_count = sum(1 for plugin in plugins if plugin.get("enabled"))
if enabled_count != 13:
    errors.append(f"claude plugin list shows {enabled_count} enabled, expected 13")
if errors:
    for error in errors:
        print(f"[claude-plugins] ERROR: {error}", file=sys.stderr)
    sys.exit(1)
print(f"[claude-plugins] claude plugin list: {len(plugins)} plugins, {enabled_count} enabled")
PY

# --- Token-free settings seed -------------------------------------------------
# A bare image starts with an empty Claude config directory. Seed a settings
# file containing only the catalog enabled map and image-local marketplace
# sources so `claude plugin list` reflects the intended 13/16 split without a
# user-supplied token. The setup script renders the real settings (with the
# token) before start; this seed never contains a token, credential, or user
# state.
log "writing token-free settings seed at ${SETTINGS_SEED}"
PLUGIN_CATALOG_IDS="$(printf '%s\n' "${PLUGIN_CATALOG[@]}")" \
DISABLED_IDS="$(printf '%s\n' "${DISABLED_PLUGINS[@]}")" \
PLUGIN_ROOT="$PLUGIN_ROOT" \
SETTINGS_TEMPLATE="$SETTINGS_TEMPLATE" \
SETTINGS_SEED="$SETTINGS_SEED" \
python3 - <<'PY'
import json
import os
from pathlib import Path

template_path = Path(os.environ["SETTINGS_TEMPLATE"])
seed_path = Path(os.environ["SETTINGS_SEED"])
root = Path(os.environ["PLUGIN_ROOT"])
if not template_path.is_file():
    raise SystemExit(f"[claude-plugins] ERROR: settings template not found: {template_path}")

settings = json.loads(template_path.read_text(encoding="utf-8"))
settings.pop("env", None)  # the only secret-bearing block in the template
enabled_map = settings.get("enabledPlugins") or {}
catalog = [line.strip() for line in os.environ["PLUGIN_CATALOG_IDS"].splitlines() if line.strip()]
disabled = {line.strip() for line in os.environ["DISABLED_IDS"].splitlines() if line.strip()}
errors = []
if sorted(enabled_map) != sorted(catalog):
    errors.append("settings template enabledPlugins does not match the catalog")
true_count = sum(1 for plugin_id in catalog if enabled_map.get(plugin_id) is True)
false_count = sum(1 for plugin_id in catalog if enabled_map.get(plugin_id) is False)
if true_count != 13 or false_count != 16:
    errors.append(f"settings template split is {true_count}/{false_count}, expected 13/16")
for plugin_id in catalog:
    expected = plugin_id not in disabled
    if enabled_map.get(plugin_id) is not expected:
        errors.append(f"{plugin_id}: expected enabled={expected}, got {enabled_map.get(plugin_id)}")
settings["extraKnownMarketplaces"] = {
    # The official name is reserved for GitHub sources from the anthropics
    # organization; a directory source here makes the marketplace invalid.
    "claude-plugins-official": {
        "source": {
            "source": "github",
            "repo": "anthropics/claude-plugins-official",
        },
        "autoUpdate": False,
    },
    "utarn": {
        "source": {"source": "directory", "path": str(root / "marketplaces" / "utarn")},
        "autoUpdate": False,
    },
    "firebase": {
        "source": {"source": "directory", "path": str(root / "marketplaces" / "firebase")},
        "autoUpdate": False,
    },
}
text = json.dumps(settings, indent=2, sort_keys=True) + "\n"
for forbidden in ("ANTHROPIC_AUTH_TOKEN", "[PLACEHOLDER]", "credentials"):
    if forbidden in text:
        errors.append(f"settings seed must not contain {forbidden!r}")
if errors:
    for error in errors:
        print(f"[claude-plugins] ERROR: {error}", file=sys.stderr)
    raise SystemExit(1)
seed_path.parent.mkdir(parents=True, exist_ok=True)
seed_path.write_text(text, encoding="utf-8")
print(
    f"[claude-plugins] settings seed: {true_count} enabled / {false_count} disabled, "
    f"marketplaces={sorted(settings['extraKnownMarketplaces'])}"
)
PY
chmod 0644 "$SETTINGS_SEED"

# --- Copy the installed state for the entrypoint seed -----------------------
log "staging first-start seed at ${PLUGIN_STATE_ROOT}/plugins"
mkdir -p "$PLUGIN_STATE_ROOT/plugins"
cp -a "$PLUGIN_ROOT/." "$PLUGIN_STATE_ROOT/plugins/"

# --- Read-only, runtime-UID-independent permissions --------------------------
if is_root; then
  chown -R 0:0 "$PLUGIN_ROOT" "$PLUGIN_STATE_ROOT"
fi
chmod -R a+rX "$PLUGIN_ROOT" "$PLUGIN_STATE_ROOT"

# --- Assert no user state was baked -----------------------------------------
for path in \
  "$DEV_HOME/.claude/settings.json" \
  "$DEV_HOME/.claude/.credentials.json" \
  "$DEV_HOME/.claude/plugins" \
  "$DEV_HOME/.claude.json"; do
  [ ! -e "$path" ] \
    || die "build-time plugin install wrote user state: ${path}"
done

log "complete: ${#PLUGIN_CATALOG[@]} plugins (13 enabled / 16 disabled)"
