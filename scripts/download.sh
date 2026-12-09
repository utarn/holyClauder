#!/usr/bin/env bash
# ==============================================================================
# HolyGravity — checksum-verified download cache
#
# Usage:
#   download.sh [--algo sha256|sha512] [--cache-dir DIR] URL EXPECTED_HASH DEST
#   download.sh [--jobs N] [--cache-dir DIR] --parallel < manifest
#
# Manifest lines (whitespace-separated, blank lines and # comments ignored):
#   URL EXPECTED_HASH DEST [ALGO]
#
# Behaviour (single download):
#   1. If DEST already exists and matches EXPECTED_HASH, nothing is downloaded.
#   2. Else if a cached copy of the same artifact exists and matches the hash,
#      it is copied to DEST without touching the network.
#   3. Else URL is downloaded, verified, cached atomically, then copied to DEST.
#
# --parallel starts up to N downloads at once (default 4, or
# $HOLYGRAVITY_DOWNLOAD_JOBS) and fails if any of them fails. Each download is
# an independent process, so different artifacts overlap on the network.
#
# The algorithm is inferred from the digest length (64 = sha256, 128 = sha512)
# unless --algo is given. A checksum mismatch always fails closed and never
# leaves a file at DEST or in the cache.
#
# Cache layout: ${CACHE_DIR}/<hash>.<filename>
# Default CACHE_DIR: $HOLYGRAVITY_DOWNLOAD_CACHE, else
#   ${XDG_CACHE_HOME:-$HOME/.cache}/holygravity/downloads.
# The Dockerfile mounts /var/cache/holygravity as a BuildKit cache, so the
# cache survives layer invalidation and repeated builds.
# ==============================================================================
set -Eeuo pipefail

log() { printf '[download] %s\n' "$*"; }
die() { printf '[download] ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat >&2 <<'USAGE'
usage: download.sh [--algo sha256|sha512] [--cache-dir DIR] URL EXPECTED_HASH DEST
       download.sh [--jobs N] [--cache-dir DIR] --parallel < manifest
USAGE
}

parallel=0
jobs="${HOLYGRAVITY_DOWNLOAD_JOBS:-4}"
algo=""
cache_dir="${HOLYGRAVITY_DOWNLOAD_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/holygravity/downloads}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --parallel)
      parallel=1
      shift
      ;;
    --jobs)
      [ "$#" -ge 2 ] || die "--jobs requires a value"
      jobs="$2"
      shift 2
      ;;
    --jobs=*)
      jobs="${1#*=}"
      shift
      ;;
    --algo)
      [ "$#" -ge 2 ] || die "--algo requires a value"
      algo="$2"
      shift 2
      ;;
    --algo=*)
      algo="${1#*=}"
      shift
      ;;
    --cache-dir)
      [ "$#" -ge 2 ] || die "--cache-dir requires a value"
      cache_dir="$2"
      shift 2
      ;;
    --cache-dir=*)
      cache_dir="${1#*=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      die "unknown option: $1"
      ;;
    *)
      break
      ;;
  esac
done

resolve_self() {
  local self="${BASH_SOURCE[0]}"
  if [[ "$self" != */* ]]; then
    self="$(command -v -- "$self" || true)"
  fi
  [ -n "$self" ] || die "cannot resolve the download.sh path for --parallel"
  printf '%s/%s\n' "$(cd "$(dirname "$self")" && pwd)" "$(basename "$self")"
}

run_manifest() {
  local batch="$1" line url expected dest line_algo pid
  local -a pids=()
  local failures=0

  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|'#'*) continue ;;
    esac
    url=""
    expected=""
    dest=""
    line_algo=""
    read -r url expected dest line_algo _extra <<< "$line"
    if [ -z "$url" ] || [ -z "$expected" ] || [ -z "$dest" ]; then
      printf '[download] ERROR: malformed manifest line: %s\n' "$line" >&2
      failures=1
      continue
    fi
    if [ -n "$line_algo" ]; then
      "$SELF" --cache-dir "$cache_dir" --algo "$line_algo" \
        "$url" "$expected" "$dest" </dev/null &
    else
      "$SELF" --cache-dir "$cache_dir" \
        "$url" "$expected" "$dest" </dev/null &
    fi
    pids+=("$!")
    if [ "${#pids[@]}" -ge "$batch" ]; then
      for pid in "${pids[@]}"; do
        wait "$pid" || failures=1
      done
      pids=()
    fi
  done

  for pid in "${pids[@]}"; do
    wait "$pid" || failures=1
  done
  return "$failures"
}

if [ "$parallel" -eq 1 ]; then
  [ "$#" -eq 0 ] || {
    usage
    exit 2
  }
  case "$jobs" in
    ''|*[!0-9]*) die "--jobs requires a positive integer" ;;
  esac
  [ "$jobs" -ge 1 ] || die "--jobs must be at least 1"
  SELF="$(resolve_self)"
  if ! run_manifest "$jobs"; then
    die "one or more parallel downloads failed"
  fi
  exit 0
fi

[ "$#" -eq 3 ] || {
  usage
  exit 2
}
url="$1"
expected="$2"
dest="$3"

command -v curl >/dev/null 2>&1 || die "curl is required"

expected="$(printf '%s' "$expected" | tr '[:upper:]' '[:lower:]')"
case "$expected" in
  *[!0-9a-f]*) die "expected hash is not hexadecimal: $expected" ;;
esac

if [ -z "$algo" ]; then
  case "${#expected}" in
    64) algo=sha256 ;;
    128) algo=sha512 ;;
    *) die "cannot infer hash algorithm from a ${#expected}-character digest; pass --algo" ;;
  esac
fi

case "$algo" in
  sha256)
    [ "${#expected}" -eq 64 ] || die "$algo expects a 64-character digest"
    hash_cmd=sha256sum
    ;;
  sha512)
    [ "${#expected}" -eq 128 ] || die "$algo expects a 128-character digest"
    hash_cmd=sha512sum
    ;;
  *)
    die "unsupported hash algorithm: $algo"
    ;;
esac

command -v "$hash_cmd" >/dev/null 2>&1 || die "$hash_cmd is required"

verify() {
  local file="$1" actual
  [ -f "$file" ] || return 1
  actual="$("$hash_cmd" "$file" | awk '{print $1}')"
  [ "$actual" = "$expected" ]
}

materialize() {
  local src="$1" target="$2"
  mkdir -p "$(dirname "$target")"
  # Reflink when the filesystem supports it, otherwise a normal copy.
  if cp -f --reflink=auto "$src" "$target" 2>/dev/null; then
    return 0
  fi
  cp -f "$src" "$target"
}

curl_fetch() {
  local out="$1"
  # The caller's EXIT trap removes partial output on failure; --remove-on-error
  # is avoided so older curl builds (e.g. on macOS hosts) can run this too.
  curl --disable --retry 8 --retry-all-errors --retry-max-time 1800 \
    --connect-timeout 15 --max-time 1800 -fsSL \
    -o "$out" "$url"
}

download_to() {
  local out="$1" tmp
  mkdir -p "$(dirname "$out")"
  tmp="$(mktemp "${out}.partial.XXXXXX")"
  trap 'rm -f "${tmp:-}"' EXIT
  curl_fetch "$tmp" || die "download failed: $url"
  verify "$tmp" || die "checksum mismatch for $url (expected $algo $expected)"
  mv -f "$tmp" "$out"
  trap - EXIT
}

# 1. The destination is already correct.
if verify "$dest"; then
  log "up-to-date: $dest"
  exit 0
fi

# 2. Cache-aware path. Fall back to a plain verified download when the cache
#    directory cannot be created or written (e.g. an unprivileged local run).
if ! mkdir -p "$cache_dir" 2>/dev/null || [ ! -w "$cache_dir" ]; then
  log "cache directory not writable ($cache_dir); downloading directly"
  download_to "$dest"
  log "verified: $dest"
  exit 0
fi

url_path="${url%%[?#]*}"
filename="${url_path##*/}"
case "$filename" in
  ''|.|..) filename="download" ;;
esac
cache_entry="${cache_dir}/${expected}.${filename}"

# Serialize concurrent builds that want the same artifact.
if command -v flock >/dev/null 2>&1; then
  exec 9>"${cache_dir}/.${expected}.lock"
  flock 9
else
  log "flock unavailable; continuing without a cache lock"
fi

if verify "$cache_entry"; then
  log "cache hit: $filename"
  materialize "$cache_entry" "$dest"
  exit 0
fi

log "fetching: $url"
tmp="$(mktemp "${cache_dir}/.partial.${expected}.XXXXXX")"
trap 'rm -f "${tmp:-}"' EXIT
curl_fetch "$tmp" || die "download failed: $url"
verify "$tmp" || die "checksum mismatch for $url (expected $algo $expected)"
mv -f "$tmp" "$cache_entry"
trap - EXIT

materialize "$cache_entry" "$dest"
log "cached: $filename"
