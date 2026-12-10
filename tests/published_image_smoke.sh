#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — published image verification
#
# Pulls a published image reference fresh from its registry and runs the full
# release gate against exactly that artifact.
#
#   tests/published_image_smoke.sh <image-ref>
#
# <image-ref> is either a tag or a digest:
#   registry2.zarimpun.com/ddmt/holyclauder:sha-<commit>
#   registry2.zarimpun.com/ddmt/holyclauder@sha256:<digest>
#
# What it does:
#   1. Removes any local copy of the reference so the next pull must contact
#      the registry.
#   2. `docker pull`s the reference.
#   3. Asserts platform linux/amd64.
#   4. For a tag, asserts the pulled digest equals the registry manifest digest
#      (resolved with `docker buildx imagetools inspect`, falling back to
#      `docker manifest inspect`). For a digest, asserts it matches the request.
#   5. Optionally asserts the OCI revision label when
#      HOLYCLAUDER_EXPECTED_REVISION is set.
#   6. Runs `scripts/release-verify.sh <ref>` with HOLYCLAUDER_SKIP_BUILD=1 so
#      every suite and image check executes against the pulled artifact, not a
#      local build. The gate starts the real image and exercises the router
#      (401/200), /claude, Dashboard, Files, Studio, Preview, and Database
#      surfaces, plus the Claude version/plugin/LSP/rules/residue/secrets
#      contract.
#
# The whole script re-execs under `taskset -c 0-3` (override with
# HOLYCLAUDER_CPU_MASK), so pulls and every gate child inherit the four-vCPU
# cap. The gate tears down its own containers, networks, and temp mounts.
# The throwaway TTYD password is generated in memory and never printed.
# No registry credentials are read, printed, or required.
#
# Exit status: 0 only when the pull, platform/digest checks, and the release
# gate all pass.
# ==============================================================================
set -Eeuo pipefail

SCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GATE="$REPO_ROOT/scripts/release-verify.sh"

CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"

# ------------------------------------------------------------------------------
# Four-vCPU cap: re-exec once under taskset so pulls and gate children inherit
# it. HOLYCLAUDER_CPU_CAPPED is passed through so release-verify.sh does not
# re-exec again.
# ------------------------------------------------------------------------------
if [ "${HOLYCLAUDER_CPU_CAPPED:-0}" != "1" ]; then
    if command -v taskset >/dev/null 2>&1; then
        exec taskset -c "$CPU_MASK" env HOLYCLAUDER_CPU_CAPPED=1 \
            bash "$SCRIPT_PATH" "$@"
    fi
    printf '[published-smoke] WARNING: taskset not found; cannot enforce the %s CPU mask\n' \
        "$CPU_MASK" >&2
fi

usage() {
    cat <<'EOF'
HolyClauder published image verification

Usage:
  tests/published_image_smoke.sh <image-ref>

<image-ref> is a tag or a digest reference, for example:
  registry2.zarimpun.com/ddmt/holyclauder:sha-0123456789ab
  registry2.zarimpun.com/ddmt/holyclauder@sha256:<64 hex>

The image is pulled fresh, its platform and digest are verified against the
registry, and the full release gate runs against it with
HOLYCLAUDER_SKIP_BUILD=1.

Environment:
  HOLYCLAUDER_CPU_MASK              taskset mask (default 0-3)
  HOLYCLAUDER_EXPECTED_REVISION    optional expected OCI revision label
  HOLYCLAUDER_EVIDENCE_DIR         gate evidence directory (default: repo)

Exit status is 0 only when every check and the release gate pass.
EOF
}

usage_error() {
    printf '[published-smoke] ERROR: %s\n' "$*" >&2
    printf '[published-smoke] Run with --help for usage.\n' >&2
    exit 2
}

fail() {
    printf '[published-smoke] FAIL: %s\n' "$*" >&2
    exit 1
}

# ------------------------------------------------------------------------------
# Argument parsing.
# ------------------------------------------------------------------------------
REF=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --)
            shift
            while [ "$#" -gt 0 ]; do
                [ -z "$REF" ] || usage_error "exactly one image reference is required"
                REF="$1"
                shift
            done
            ;;
        -*)
            usage_error "unknown option: $1"
            ;;
        *)
            [ -z "$REF" ] || usage_error "exactly one image reference is required"
            REF="$1"
            shift
            ;;
    esac
done

[ -n "$REF" ] || usage_error "an image reference (tag or digest) is required"

# Split the reference into repository + tag or digest form.
case "$REF" in
    *@sha256:*)
        FORM="digest"
        REPO="${REF%@*}"
        REQUESTED_DIGEST="${REF#*@}"
        ;;
    *:*)
        FORM="tag"
        REPO="${REF%:*}"
        # A bare "host:port" with no path is not a pullable tag reference.
        case "${REF##*:}" in
            */*) usage_error "could not parse a tag from '$REF'" ;;
        esac
        ;;
    *)
        usage_error "'$REF' is neither a tag nor a @sha256: digest reference"
        ;;
esac
[ -n "$REPO" ] || usage_error "could not parse a repository from '$REF'"

command -v docker >/dev/null 2>&1 || fail "docker is required"
[ -f "$GATE" ] || fail "missing release gate: $GATE"

# ------------------------------------------------------------------------------
# Helpers.
# ------------------------------------------------------------------------------
# Remove local references to the target repository so `docker pull` is a fresh
# registry operation. Other repositories sharing the same image ID (for example
# a local build tag) are left untouched.
remove_local_refs() {
    local ref="$1" repo="$2" image_id tag digest
    if ! docker image inspect "$ref" >/dev/null 2>&1; then
        return 0
    fi
    image_id="$(docker image inspect --format '{{.Id}}' "$ref" 2>/dev/null || true)"
    docker image rm --force "$ref" >/dev/null 2>&1 || true
    [ -n "$image_id" ] || return 0
    docker image inspect "$image_id" >/dev/null 2>&1 || return 0

    while IFS= read -r tag; do
        [ -n "$tag" ] || continue
        case "$tag" in
            "$repo":*) docker image rm --force "$tag" >/dev/null 2>&1 || true ;;
        esac
    done < <(docker image inspect \
        --format '{{range .RepoTags}}{{println .}}{{end}}' "$image_id" 2>/dev/null || true)

    while IFS= read -r digest; do
        [ -n "$digest" ] || continue
        case "$digest" in
            "$repo"@*) docker image rm --force "$digest" >/dev/null 2>&1 || true ;;
        esac
    done < <(docker image inspect \
        --format '{{range .RepoDigests}}{{println .}}{{end}}' "$image_id" 2>/dev/null || true)
}

# Print the local repo digest (sha256:...) recorded for the pulled reference.
local_repo_digest() {
    local ref="$1" repo="$2" entry
    while IFS= read -r entry; do
        [ -n "$entry" ] || continue
        case "$entry" in
            "$repo"@sha256:*)
                printf '%s\n' "${entry#*@}"
                return 0
                ;;
        esac
    done < <(docker image inspect \
        --format '{{range .RepoDigests}}{{println .}}{{end}}' "$ref" 2>/dev/null || true)
    return 1
}

# Resolve the registry manifest digest for a tag reference.
registry_manifest_digest() {
    local ref="$1" digest=""
    if docker buildx version >/dev/null 2>&1; then
        digest="$(docker buildx imagetools inspect \
            --format '{{.Manifest.Digest}}' "$ref" 2>/dev/null || true)"
        case "$digest" in
            sha256:*) ;;
            *) digest="" ;;
        esac
        if [ -z "$digest" ]; then
            digest="$(docker buildx imagetools inspect --raw "$ref" 2>/dev/null \
                | python3 -c 'import hashlib,sys; data=sys.stdin.buffer.read(); print("sha256:"+hashlib.sha256(data).hexdigest())' \
                2>/dev/null || true)"
        fi
    fi
    if [ -z "$digest" ] && docker manifest inspect --help >/dev/null 2>&1; then
        digest="$(docker manifest inspect -v "$ref" 2>/dev/null \
            | python3 -c 'import json,sys
try:
    data = json.load(sys.stdin)
except Exception:
    raise SystemExit(0)
if isinstance(data, list):
    data = data[0] if data else {}
print(data.get("Descriptor", {}).get("digest", ""))' 2>/dev/null || true)"
    fi
    case "$digest" in
        sha256:*) printf '%s' "$digest" ;;
        *) printf '' ;;
    esac
}

revision_label() {
    docker image inspect \
        --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' \
        "$1" 2>/dev/null || true
}

# ------------------------------------------------------------------------------
# Pull and verify the artifact.
# ------------------------------------------------------------------------------
printf '[published-smoke] reference: %s (%s)\n' "$REF" "$FORM"
printf '[published-smoke] removing any local copy to force a fresh pull\n'
remove_local_refs "$REF" "$REPO"
if docker image inspect "$REF" >/dev/null 2>&1; then
    fail "local image '$REF' is still present after cleanup; refusing to report a cached result"
fi

printf '[published-smoke] pulling %s\n' "$REF"
docker pull "$REF" || fail "docker pull failed for $REF"

platform="$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$REF" 2>/dev/null || true)"
printf '[published-smoke] platform: %s\n' "${platform:-unknown}"
[ "$platform" = "linux/amd64" ] || fail "expected platform linux/amd64, got '${platform:-unknown}'"

local_digest="$(local_repo_digest "$REF" "$REPO" || true)"
[ -n "$local_digest" ] || fail "could not read the pulled digest for $REF"

if [ "$FORM" = "tag" ]; then
    registry_digest="$(registry_manifest_digest "$REF")"
    [ -n "$registry_digest" ] \
        || fail "could not resolve the registry manifest digest for $REF"
    [ "$local_digest" = "$registry_digest" ] \
        || fail "pulled digest $local_digest does not match registry manifest digest $registry_digest"
    printf '[published-smoke] digest matches registry manifest: %s\n' "$registry_digest"
else
    [ "$local_digest" = "$REQUESTED_DIGEST" ] \
        || fail "pulled digest $local_digest does not match requested digest $REQUESTED_DIGEST"
    printf '[published-smoke] digest matches requested digest: %s\n' "$REQUESTED_DIGEST"
fi

revision="$(revision_label "$REF")"
printf '[published-smoke] revision label: %s\n' "${revision:-<none>}"
if [ -n "${HOLYCLAUDER_EXPECTED_REVISION:-}" ]; then
    [ "$revision" = "$HOLYCLAUDER_EXPECTED_REVISION" ] \
        || fail "revision label '$revision' does not match expected '$HOLYCLAUDER_EXPECTED_REVISION'"
    printf '[published-smoke] revision label matches expected commit\n'
fi

# ------------------------------------------------------------------------------
# Run the full release gate against the pulled artifact.
# ------------------------------------------------------------------------------
throwaway_password="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
[ -n "$throwaway_password" ] || fail "could not generate a throwaway password"

printf '[published-smoke] running the release gate against %s (build skipped)\n' "$REF"
set +e
TTYD_PASSWORD="$throwaway_password" \
    PUID="$(id -u)" \
    PGID="$(id -g)" \
    HOLYCLAUDER_SKIP_BUILD=1 \
    HOLYCLAUDER_CPU_MASK="$CPU_MASK" \
    bash "$GATE" "$REF"
gate_status=$?
set -e

if [ "$gate_status" -ne 0 ]; then
    fail "release gate failed for $REF (exit $gate_status)"
fi

printf '[published-smoke] PASS: %s (digest %s, revision %s)\n' \
    "$REF" "$local_digest" "${revision:-<none>}"
