#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — release verification gate
#
# One command that black-box verifies a built linux/amd64 image and the Compose
# surface around it, then records the evidence and enforces size/build budgets.
#
#   scripts/release-verify.sh [IMAGE_TAG]
#
# Environment:
#   HOLYCLAUDER_IMAGE              default image tag (holyclauder:release-verify)
#   HOLYCLAUDER_FORCE_BUILD=1      build even when the image already exists
#   HOLYCLAUDER_SKIP_BUILD=1       reuse the image and refuse to build
#   HOLYCLAUDER_MAX_IMAGE_BYTES    image size budget (default 20 GiB)
#   HOLYCLAUDER_MAX_BUILD_SECONDS  build wall-clock budget (default 3600)
#   HOLYCLAUDER_ALLOW_OVER_BUDGET=1  downgrade over-budget failures to warnings
#   HOLYCLAUDER_EVIDENCE_DIR       report directory (default release-evidence/)
#   HOLYCLAUDER_CPU_MASK           taskset mask (default 0-3)
#   PUID / PGID                    host identity for bind-mount ownership
#
# Diagnostic modes (no image build, fast enough for unit tests):
#   --print-config                 print the resolved configuration and exit
#   --check-budget BYTES SECONDS   evaluate budgets ("-" means build skipped)
#   --dry-run                      print the plan and exit without touching Docker
#
# The gate re-execs itself under `taskset -c <mask>` so every child, including
# the six smoke suites, inherits the four-vCPU cap. Direct image builds also
# pass `--resource cpu-quota=400000 --resource cpu-period=100000`.
#
# Exit status is 0 only when every suite and extra check passes and both
# budgets are within limits (or HOLYCLAUDER_ALLOW_OVER_BUDGET=1 downgrades an
# over-budget result to a warning). Cleanup never runs `docker system prune`.
# ==============================================================================
set -Eeuo pipefail

SCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/docker-compose.yml"

DEFAULT_IMAGE="holyclauder:release-verify"
# 20 GiB (raised from 12 GiB in #15). The complete 13-server LSP runtime set
# (Swift 6 SourceKit-LSP, Temurin JDK 21 + JDT.LS, Kotlin LSP, LuaLS, Ruby,
# PHP, and the npm servers) does not fit the old 12 GiB gate. The catalog is
# kept complete rather than dropping an LSP; the measured image size is
# recorded in README.md (Toolstack → LSP server runtimes).
DEFAULT_MAX_IMAGE_BYTES=21474836480   # 20 GiB
DEFAULT_MAX_BUILD_SECONDS=3600
if [ -n "${HOLYCLAUDER_CPU_MASK:-}" ]; then
    CPU_MASK="$HOLYCLAUDER_CPU_MASK"
else
    available_cpus="$(nproc 2>/dev/null || printf '4')"
    case "$available_cpus" in
        ''|*[!0-9]*) available_cpus=4 ;;
    esac
    if [ "$available_cpus" -ge 4 ]; then
        CPU_MASK="0-3"
    else
        CPU_MASK="0-$((available_cpus - 1))"
    fi
fi

# ------------------------------------------------------------------------------
# Four-vCPU cap: re-exec once under taskset so every child inherits it.
# ------------------------------------------------------------------------------
if [ "${HOLYCLAUDER_CPU_CAPPED:-0}" != "1" ]; then
    if command -v taskset >/dev/null 2>&1; then
        exec taskset -c "$CPU_MASK" env HOLYCLAUDER_CPU_CAPPED=1 \
            bash "$SCRIPT_PATH" "$@"
    fi
    printf '[release-verify] WARNING: taskset not found; cannot enforce %s CPU mask\n' \
        "$CPU_MASK" >&2
fi

# ------------------------------------------------------------------------------
# Argument and environment resolution.
# ------------------------------------------------------------------------------
MODE="run"
ARG_IMAGE=""
BUDGET_BYTES=""
BUDGET_SECONDS=""

usage() {
    cat <<'EOF'
HolyClauder release verification gate

Usage:
  scripts/release-verify.sh [IMAGE_TAG]

Environment:
  HOLYCLAUDER_IMAGE                default image tag (holyclauder:release-verify)
  HOLYCLAUDER_FORCE_BUILD=1        build even when the image already exists
  HOLYCLAUDER_SKIP_BUILD=1         reuse the image and refuse to build
  HOLYCLAUDER_MAX_IMAGE_BYTES      image size budget (default 20 GiB)
  HOLYCLAUDER_MAX_BUILD_SECONDS    build wall-clock budget (default 3600)
  HOLYCLAUDER_ALLOW_OVER_BUDGET=1  downgrade over-budget failures to warnings
  HOLYCLAUDER_EVIDENCE_DIR         report directory (default release-evidence/)
  HOLYCLAUDER_CPU_MASK             taskset mask (default 0-3)
  PUID / PGID                      host identity for bind-mount ownership

Diagnostic modes (no build, safe for unit tests):
  --print-config                 print the resolved configuration and exit
  --check-budget BYTES SECONDS   evaluate budgets ("-" means build skipped)
  --dry-run                      print the plan and exit without touching Docker
  -h, --help                     show this help

Exit status is 0 only when every suite and extra check passes and both budgets
are within limits (or an over-budget result is explicitly allowed).
EOF
}

usage_error() {
    printf '[release-verify] ERROR: %s\n' "$*" >&2
    printf '[release-verify] Run with --help for usage.\n' >&2
    exit 2
}

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --print-config)
                MODE="print-config"
                shift
                ;;
            --dry-run)
                MODE="dry-run"
                shift
                ;;
            --check-budget)
                MODE="check-budget"
                [ "$#" -ge 3 ] \
                    || usage_error "--check-budget requires BYTES and SECONDS"
                BUDGET_BYTES="$2"
                BUDGET_SECONDS="$3"
                shift 3
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            --)
                shift
                while [ "$#" -gt 0 ]; do
                    [ -z "$ARG_IMAGE" ] || usage_error "only one IMAGE_TAG is allowed"
                    ARG_IMAGE="$1"
                    shift
                done
                ;;
            --*)
                usage_error "unknown option: $1"
                ;;
            *)
                [ -z "$ARG_IMAGE" ] || usage_error "only one IMAGE_TAG is allowed"
                ARG_IMAGE="$1"
                shift
                ;;
        esac
    done
}

is_uint() {
    [[ "$1" =~ ^[0-9]+$ ]]
}

is_bool() {
    [ "$1" = "0" ] || [ "$1" = "1" ]
}

parse_args "$@"

FORCE_BUILD="${HOLYCLAUDER_FORCE_BUILD:-0}"
SKIP_BUILD="${HOLYCLAUDER_SKIP_BUILD:-0}"
ALLOW_OVER_BUDGET="${HOLYCLAUDER_ALLOW_OVER_BUDGET:-0}"
IMAGE_TAG="${ARG_IMAGE:-${HOLYCLAUDER_IMAGE:-$DEFAULT_IMAGE}}"
MAX_IMAGE_BYTES="${HOLYCLAUDER_MAX_IMAGE_BYTES:-$DEFAULT_MAX_IMAGE_BYTES}"
MAX_BUILD_SECONDS="${HOLYCLAUDER_MAX_BUILD_SECONDS:-$DEFAULT_MAX_BUILD_SECONDS}"
EVIDENCE_DIR="${HOLYCLAUDER_EVIDENCE_DIR:-$REPO_ROOT/release-evidence}"

is_bool "$FORCE_BUILD" || usage_error "HOLYCLAUDER_FORCE_BUILD must be 0 or 1"
is_bool "$SKIP_BUILD" || usage_error "HOLYCLAUDER_SKIP_BUILD must be 0 or 1"
is_bool "$ALLOW_OVER_BUDGET" \
    || usage_error "HOLYCLAUDER_ALLOW_OVER_BUDGET must be 0 or 1"
is_uint "$MAX_IMAGE_BYTES" \
    || usage_error "HOLYCLAUDER_MAX_IMAGE_BYTES must be a non-negative integer"
is_uint "$MAX_BUILD_SECONDS" \
    || usage_error "HOLYCLAUDER_MAX_BUILD_SECONDS must be a non-negative integer"
[ "$FORCE_BUILD" = "1" ] && [ "$SKIP_BUILD" = "1" ] \
    && usage_error "HOLYCLAUDER_FORCE_BUILD and HOLYCLAUDER_SKIP_BUILD are mutually exclusive"

# Host identity. Root cannot own bind-mounted files as `dev`; the entrypoint
# normalizes PUID/PGID 0 to 1000, so mirror that here for the suites.
HOST_UID="$(id -u)"
HOST_GID="$(id -g)"
PUID="${PUID:-$HOST_UID}"
PGID="${PGID:-$HOST_GID}"
if ! is_uint "$PUID" || [ "$PUID" -lt 1 ]; then
    printf '[release-verify] WARNING: invalid PUID %s; using 1000\n' "$PUID" >&2
    PUID=1000
fi
if ! is_uint "$PGID" || [ "$PGID" -lt 1 ]; then
    printf '[release-verify] WARNING: invalid PGID %s; using 1000\n' "$PGID" >&2
    PGID=1000
fi

build_decision() {
    if [ "$FORCE_BUILD" = "1" ]; then
        printf 'force\n'
    elif [ "$SKIP_BUILD" = "1" ]; then
        printf 'reuse\n'
    else
        printf 'auto\n'
    fi
}

human_bytes() {
    awk -v value="$1" 'BEGIN {
        if (value >= 1073741824) {
            printf "%.2f GiB", value / 1073741824
        } else if (value >= 1048576) {
            printf "%.2f MiB", value / 1048576
        } else {
            printf "%d B", value
        }
    }'
}

print_config() {
    printf 'MODE=%s\n' "$MODE"
    printf 'IMAGE_TAG=%s\n' "$IMAGE_TAG"
    printf 'BUILD_MODE=%s\n' "$(build_decision)"
    printf 'FORCE_BUILD=%s\n' "$FORCE_BUILD"
    printf 'SKIP_BUILD=%s\n' "$SKIP_BUILD"
    printf 'MAX_IMAGE_BYTES=%s\n' "$MAX_IMAGE_BYTES"
    printf 'MAX_IMAGE_HUMAN=%s\n' "$(human_bytes "$MAX_IMAGE_BYTES")"
    printf 'MAX_BUILD_SECONDS=%s\n' "$MAX_BUILD_SECONDS"
    printf 'ALLOW_OVER_BUDGET=%s\n' "$ALLOW_OVER_BUDGET"
    printf 'EVIDENCE_DIR=%s\n' "$EVIDENCE_DIR"
    printf 'CPU_MASK=%s\n' "$CPU_MASK"
    printf 'PUID=%s\n' "$PUID"
    printf 'PGID=%s\n' "$PGID"
    printf 'COMPOSE_FILE=%s\n' "$COMPOSE_FILE"
    printf 'SUITE_COUNT=6\n'
}

# ------------------------------------------------------------------------------
# Budget arithmetic. Sets IMAGE_BUDGET, BUILD_BUDGET, OVER_BUDGET, VERDICT and
# prints a human-readable summary; never exits so both modes can decide.
# ------------------------------------------------------------------------------
IMAGE_BUDGET="pass"
BUILD_BUDGET="pass"
OVER_BUDGET=0
VERDICT="pass"
BUDGET_MESSAGES=""

evaluate_budget() {
    local bytes="$1"
    local seconds="$2"

    IMAGE_BUDGET="pass"
    BUILD_BUDGET="pass"
    OVER_BUDGET=0
    BUDGET_MESSAGES=""

    if [ "$bytes" -gt "$MAX_IMAGE_BYTES" ]; then
        IMAGE_BUDGET="fail"
        OVER_BUDGET=1
        BUDGET_MESSAGES="${BUDGET_MESSAGES}image size $(human_bytes "$bytes") ($bytes bytes) exceeds budget $(human_bytes "$MAX_IMAGE_BYTES") ($MAX_IMAGE_BYTES bytes); "
    fi

    if [ "$seconds" = "-" ] || [ "$seconds" = "skipped" ]; then
        BUILD_BUDGET="skipped"
    elif [ "$seconds" -gt "$MAX_BUILD_SECONDS" ]; then
        BUILD_BUDGET="fail"
        OVER_BUDGET=1
        BUDGET_MESSAGES="${BUDGET_MESSAGES}build time ${seconds}s exceeds budget ${MAX_BUILD_SECONDS}s; "
    fi

    if [ "$OVER_BUDGET" -eq 1 ]; then
        if [ "$ALLOW_OVER_BUDGET" = "1" ]; then
            VERDICT="warn"
        else
            VERDICT="fail"
        fi
    else
        VERDICT="pass"
    fi

    printf 'MAX_IMAGE_BYTES=%s\n' "$MAX_IMAGE_BYTES"
    printf 'MAX_BUILD_SECONDS=%s\n' "$MAX_BUILD_SECONDS"
    printf 'ALLOW_OVER_BUDGET=%s\n' "$ALLOW_OVER_BUDGET"
    printf 'IMAGE_BYTES=%s\n' "$bytes"
    printf 'IMAGE_HUMAN=%s\n' "$(human_bytes "$bytes")"
    printf 'BUILD_SECONDS=%s\n' "$seconds"
    printf 'IMAGE_BUDGET=%s\n' "$IMAGE_BUDGET"
    printf 'BUILD_BUDGET=%s\n' "$BUILD_BUDGET"
    printf 'OVER_BUDGET=%s\n' "$OVER_BUDGET"
    printf 'VERDICT=%s\n' "$VERDICT"
    printf 'BUDGET_DETAIL=%s\n' "${BUDGET_MESSAGES:-within budget}"

    if [ "$VERDICT" = "fail" ]; then
        printf '[release-verify] BUDGET FAIL: %s\n' "${BUDGET_MESSAGES% }" >&2
        printf '[release-verify] Set HOLYCLAUDER_ALLOW_OVER_BUDGET=1 to downgrade this to a warning.\n' >&2
    elif [ "$VERDICT" = "warn" ]; then
        printf '[release-verify] BUDGET WARNING: %s\n' "${BUDGET_MESSAGES% }" >&2
    fi
}

check_budget_mode() {
    is_uint "$BUDGET_BYTES" \
        || usage_error "--check-budget BYTES must be a non-negative integer"
    if [ "$BUDGET_SECONDS" != "-" ] && [ "$BUDGET_SECONDS" != "skipped" ]; then
        is_uint "$BUDGET_SECONDS" \
            || usage_error "--check-budget SECONDS must be a non-negative integer, '-' or 'skipped'"
    fi
    printf 'MODE=check-budget\n'
    evaluate_budget "$BUDGET_BYTES" "$BUDGET_SECONDS"
    if [ "$VERDICT" = "fail" ]; then
        exit 1
    fi
    exit 0
}

dry_run() {
    printf 'mode: dry-run\n'
    printf 'image: %s\n' "$IMAGE_TAG"
    printf 'build-decision: %s\n' "$(build_decision)"
    printf 'cpu-mask: %s\n' "$CPU_MASK"
    printf 'puid: %s\n' "$PUID"
    printf 'pgid: %s\n' "$PGID"
    printf 'image-budget: %s bytes (%s)\n' \
        "$MAX_IMAGE_BYTES" "$(human_bytes "$MAX_IMAGE_BYTES")"
    printf 'build-budget: %s seconds\n' "$MAX_BUILD_SECONDS"
    printf 'over-budget-policy: %s\n' \
        "$([ "$ALLOW_OVER_BUDGET" = "1" ] && printf warn || printf fail)"
    printf 'evidence-dir: %s\n' "$EVIDENCE_DIR"
    printf 'suites (in order):\n'
    printf '  1. tests/docker_lifecycle_smoke.sh\n'
    printf '  2. tests/toolchains_smoke.sh\n'
    printf '  3. tests/developer_tools_smoke.sh\n'
    printf '  4. tests/claude_session_smoke.sh\n'
    printf '  5. tests/host_integration_smoke.sh\n'
    printf '  6. tests/compose_contract_smoke.sh\n'
    printf 'extra checks: image metadata, auth, security, persistence, lifecycle, budgets\n'
    printf 'no Docker commands were run\n'
}

case "$MODE" in
    print-config)
        print_config
        exit 0
        ;;
    check-budget)
        check_budget_mode
        ;;
    dry-run)
        dry_run
        exit 0
        ;;
esac

# ------------------------------------------------------------------------------
# Runtime state (set up by main, torn down by cleanup).
# ------------------------------------------------------------------------------
TMP_ROOT=""
GATE_PROJECT=""
GATE_CONTAINER_NAME=""
GATE_PORT=""
GATE_WORKSPACE=""
GATE_AGENT=""
GATE_TERMINAL=""
GATE_GH=""
GATE_GLAB=""
GATE_BDATA=""
CONTAINER_ID=""
REPORT_FILE=""
LOG_DIR=""
REPORT_STAMP=""
OVERALL_RECORDED=0
FAIL_DETAIL=""
PROJECTS_TO_CLEAN=()
IMAGE_SIZE_BYTES=""
IMAGE_ID=""
IMAGE_DIGEST=""
BUILD_SECONDS="skipped"
BUILD_SOURCE="reused"
SUITE_INDEX=0
SMOKE_TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
HEALTH_TIMEOUT="${HOLYCLAUDER_HEALTH_TIMEOUT:-180}"
RESTART_TIMEOUT="${HOLYCLAUDER_RESTART_TIMEOUT:-90}"
TOKEN_PATH="/home/dev/.claude/claude-cli/claude-oauth-token"
TOKEN_CREATED=0
LAST_RESTART_COUNT=""
LAST_RUNNING=""
LAST_HEALTH=""

RUN_ID="rv-$(date -u +%s)-$$"
DEFAULT_PROJECT="${HOLYCLAUDER_DEFAULT_PROJECT:-holyclauder}"
TTYD_PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-${TTYD_PASSWORD:-rv-pass-${RUN_ID}}}"

# ------------------------------------------------------------------------------
# Small helpers.
# ------------------------------------------------------------------------------
run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

require_cmd() {
    command -v "$1" >/dev/null 2>&1 \
        || die "required command not found: $1"
}

die() {
    printf '[release-verify] ERROR: %s\n' "$*" >&2
    exit 1
}

record_line() {
    if [ -n "$REPORT_FILE" ]; then
        printf '%s\n' "$*" >> "$REPORT_FILE"
    fi
}

record_check() {
    local name="$1"
    local status="$2"
    local detail="${3:-}"
    if [ -n "$detail" ]; then
        record_line "check: ${name} = ${status} (${detail})"
    else
        record_line "check: ${name} = ${status}"
    fi
}

pass_check() {
    local name="$1"
    local detail="${2:-}"
    record_check "$name" "PASS" "$detail"
    printf '[release-verify] PASS %-34s %s\n' "$name" "$detail"
}

fail_check() {
    local name="$1"
    local detail="$2"
    record_check "$name" "FAIL" "$detail"
    printf '[release-verify] FAIL %-34s %s\n' "$name" "$detail" >&2
    FAIL_DETAIL="$detail"
    exit 1
}

# ------------------------------------------------------------------------------
# Report lifecycle.
# ------------------------------------------------------------------------------
init_report() {
    local sha dirty
    mkdir -p "$EVIDENCE_DIR" || die "cannot create evidence directory: $EVIDENCE_DIR"
    EVIDENCE_DIR="$(cd "$EVIDENCE_DIR" && pwd)"
    REPORT_STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
    REPORT_FILE="$EVIDENCE_DIR/release-verify-${REPORT_STAMP}.txt"
    if [ -e "$REPORT_FILE" ]; then
        REPORT_FILE="$EVIDENCE_DIR/release-verify-${REPORT_STAMP}-$$.txt"
    fi
    LOG_DIR="$EVIDENCE_DIR/logs-${REPORT_STAMP}-$$"
    mkdir -p "$LOG_DIR"

    sha="$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || printf 'unknown')"
    if [ -n "$(git -C "$REPO_ROOT" status --porcelain 2>/dev/null || true)" ]; then
        dirty="yes"
    else
        dirty="no"
    fi

    {
        printf 'HolyClauder release verification report\n'
        printf 'generated_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        printf 'git_sha=%s\n' "$sha"
        printf 'git_dirty=%s\n' "$dirty"
        printf 'host=%s\n' "$(uname -srm)"
        printf 'docker=%s\n' "$(docker version --format '{{.Server.Version}}' 2>/dev/null || printf 'unknown')"
        printf 'cpu_mask=%s\n' "$CPU_MASK"
        printf 'puid=%s\n' "$PUID"
        printf 'pgid=%s\n' "$PGID"
        printf 'image_tag=%s\n' "$IMAGE_TAG"
        printf 'build_mode=%s\n' "$(build_decision)"
        printf 'max_image_bytes=%s\n' "$MAX_IMAGE_BYTES"
        printf 'max_build_seconds=%s\n' "$MAX_BUILD_SECONDS"
        printf 'allow_over_budget=%s\n' "$ALLOW_OVER_BUDGET"
        printf '%s\n' '--- suites ---'
    } > "$REPORT_FILE"
}

finish_report() {
    local verdict="$1"
    local image_human="unknown"
    if [ -n "$IMAGE_SIZE_BYTES" ]; then
        image_human="$(human_bytes "$IMAGE_SIZE_BYTES")"
    fi
    record_line "--- budgets ---"
    record_line "image_bytes=${IMAGE_SIZE_BYTES:-unknown}"
    record_line "image_human=${image_human}"
    record_line "build_seconds=${BUILD_SECONDS}"
    record_line "image_budget=${IMAGE_BUDGET}"
    record_line "build_budget=${BUILD_BUDGET}"
    record_line "budget_verdict=${VERDICT}"
    record_line "budget_detail=${BUDGET_MESSAGES:-within budget}"
    record_line "overall=${verdict}"
    OVERALL_RECORDED=1
}

# shellcheck disable=SC2329  # invoked from cleanup
print_report_path() {
    if [ -n "$REPORT_FILE" ] && [ -f "$REPORT_FILE" ]; then
        printf '\n[release-verify] evidence report: %s\n' "$REPORT_FILE"
    fi
}

# ------------------------------------------------------------------------------
# Compose helpers.
# ------------------------------------------------------------------------------
compose_down_project() {
    local project="$1"
    local ids nets
    local -a down_args=(down --remove-orphans)
    # Remove temporary named volumes (such as postgres_data) for disposable gate
    # projects, but never wipe the user's default stack volume.
    if [ "$project" != "$DEFAULT_PROJECT" ]; then
        down_args=(down --volumes --remove-orphans)
    fi
    run_capped env \
        TTYD_PASSWORD="$TTYD_PASSWORD" \
        PUID="$PUID" \
        PGID="$PGID" \
        HOLYCLAUDER_IMAGE="$IMAGE_TAG" \
        docker compose -p "$project" --project-directory "$REPO_ROOT" \
        -f "$COMPOSE_FILE" "${down_args[@]}" >/dev/null 2>&1 || true
    ids="$(docker ps -aq \
        --filter "label=com.docker.compose.project=$project" 2>/dev/null || true)"
    if [ -n "$ids" ]; then
        printf '%s\n' "$ids" | xargs -r docker rm -f >/dev/null 2>&1 || true
    fi
    nets="$(docker network ls -q \
        --filter "label=com.docker.compose.project=$project" 2>/dev/null || true)"
    if [ -n "$nets" ]; then
        printf '%s\n' "$nets" | xargs -r docker network rm >/dev/null 2>&1 || true
    fi
}

down_default_stack() {
    compose_down_project "$DEFAULT_PROJECT"
}

image_exists() {
    docker image inspect "$IMAGE_TAG" >/dev/null 2>&1
}

# shellcheck disable=SC2329  # invoked through the EXIT/INT/TERM traps
cleanup() {
    local status=$?
    trap - EXIT INT TERM
    set +e
    local project
    if [ -n "$GATE_PROJECT" ]; then
        compose_down_project "$GATE_PROJECT"
    fi
    for project in "${PROJECTS_TO_CLEAN[@]}"; do
        [ -n "$project" ] || continue
        compose_down_project "$project"
    done
    down_default_stack
    if [ -n "$TMP_ROOT" ] && [ -d "$TMP_ROOT" ]; then
        rm -rf "$TMP_ROOT"
    fi
    if [ -n "$REPORT_FILE" ] && [ -f "$REPORT_FILE" ]; then
        if [ "$OVERALL_RECORDED" -ne 1 ]; then
            if [ "$status" -eq 0 ]; then
                status=1
            fi
            if [ -n "${FAIL_DETAIL:-}" ]; then
                record_line "overall=FAIL (${FAIL_DETAIL})"
            else
                record_line "overall=FAIL (unexpected exit ${status})"
            fi
        fi
    fi
    print_report_path
    exit "$status"
}

# ------------------------------------------------------------------------------
# Build or reuse the image.
# ------------------------------------------------------------------------------
build_or_reuse() {
    local start end app_version=""
    local -a version_args=()
    require_cmd docker
    if [ "$(build_decision)" = "reuse" ] && ! image_exists; then
        die "image '$IMAGE_TAG' not found and HOLYCLAUDER_SKIP_BUILD=1; refusing to build"
    fi
    if [ -f "$REPO_ROOT/VERSION" ]; then
        app_version="$(tr -d '[:space:]' < "$REPO_ROOT/VERSION")"
        if [ -n "$app_version" ]; then
            version_args=(--build-arg "HOLYCLAUDER_VERSION=${app_version}")
        fi
    fi
    if [ "$(build_decision)" = "force" ] || ! image_exists; then
        printf '[release-verify] building %s for linux/amd64 (4-vCPU capped)\n' "$IMAGE_TAG"
        start="$(date +%s)"
        if docker buildx version >/dev/null 2>&1; then
            run_capped docker buildx build \
                --platform linux/amd64 \
                "${version_args[@]}" \
                --resource cpu-quota=400000 \
                --resource cpu-period=100000 \
                --load \
                -t "$IMAGE_TAG" \
                "$REPO_ROOT" \
                || die "docker buildx build failed for $IMAGE_TAG"
        else
            run_capped docker build \
                --platform linux/amd64 \
                "${version_args[@]}" \
                -t "$IMAGE_TAG" \
                "$REPO_ROOT" \
                || die "docker build failed for $IMAGE_TAG"
        fi
        end="$(date +%s)"
        BUILD_SECONDS=$((end - start))
        BUILD_SOURCE="gate-build"
        pass_check "image.build" "${BUILD_SECONDS}s (gate build)"
    else
        BUILD_SECONDS="skipped"
        BUILD_SOURCE="reused"
        pass_check "image.reuse" "existing image '$IMAGE_TAG' (build skipped)"
    fi
}

# ------------------------------------------------------------------------------
# Run the six existing black-box suites.
# ------------------------------------------------------------------------------
run_suite() {
    local name="$1"
    local script="$2"
    local project="$3"
    local log status
    SUITE_INDEX=$((SUITE_INDEX + 1))
    log="$LOG_DIR/${SUITE_INDEX}-${name}.log"

    printf '\n[release-verify] suite %s: %s (project=%s)\n' \
        "$SUITE_INDEX" "$name" "$project"
    down_default_stack
    compose_down_project "$project"
    compose_down_project "${project}-invalid"
    compose_down_project "${project}-reach"

    set +e
    run_capped env \
        HOLYCLAUDER_IMAGE="$IMAGE_TAG" \
        HOLYCLAUDER_COMPOSE_FILE="$COMPOSE_FILE" \
        PUID="$PUID" \
        PGID="$PGID" \
        TTYD_PASSWORD="$TTYD_PASSWORD" \
        HOLYCLAUDER_SMOKE_PASSWORD="$TTYD_PASSWORD" \
        HOLYCLAUDER_CPU_MASK="$CPU_MASK" \
        HOLYCLAUDER_SMOKE_TIMEOUT="$SMOKE_TIMEOUT" \
        HOLYCLAUDER_SMOKE_PROJECT="$project" \
        HOLYCLAUDER_INVALID_PROJECT="${project}-invalid" \
        HOLYCLAUDER_REACH_PROJECT="${project}-reach" \
        bash "$script" 2>&1 | tee "$log"
    status=${PIPESTATUS[0]}
    set -e

    down_default_stack
    compose_down_project "$project"
    compose_down_project "${project}-invalid"
    compose_down_project "${project}-reach"

    if [ "$status" -ne 0 ]; then
        fail_check "suite.${name}" "exit ${status} (log: ${log})"
    fi
    pass_check "suite.${name}" "exit 0 (log: ${log})"
}

run_all_suites() {
    PROJECTS_TO_CLEAN=()
    local suites=(
        "docker_lifecycle_smoke.sh"
        "toolchains_smoke.sh"
        "developer_tools_smoke.sh"
        "agy_session_smoke.sh"
        "host_integration_smoke.sh"
        "compose_contract_smoke.sh"
    )
    local script name project
    for script in "${suites[@]}"; do
        [ -f "$REPO_ROOT/tests/$script" ] || die "missing suite: tests/$script"
        name="${script%.sh}"
        project="holyclauder-rv${SUITE_INDEX}-$$-${name}"
        PROJECTS_TO_CLEAN+=("$project")
        run_suite "$name" "$REPO_ROOT/tests/$script" "$project"
    done
    record_line "suites_completed=${#suites[@]}"
}

# ------------------------------------------------------------------------------
# Extra black-box checks against a fresh stack with temporary bind mounts.
# ------------------------------------------------------------------------------
gate_compose() {
    run_capped env \
        TTYD_PASSWORD="$TTYD_PASSWORD" \
        PUID="$PUID" \
        PGID="$PGID" \
        HOLYCLAUDER_IMAGE="$IMAGE_TAG" \
        HOLYCLAUDER_TERMINAL_PORT="$GATE_PORT" \
        HOLYCLAUDER_WORKSPACE="$GATE_WORKSPACE" \
        HOLYCLAUDER_CLAUDE_DIR="$GATE_AGENT" \
        HOLYCLAUDER_TERMINAL_STATE="$GATE_TERMINAL" \
        HOLYCLAUDER_GH_CONFIG_DIR="$GATE_GH" \
        HOLYCLAUDER_GLAB_CONFIG_DIR="$GATE_GLAB" \
        HOLYCLAUDER_BDATA_CONFIG_DIR="$GATE_BDATA" \
        HOLYCLAUDER_CONTAINER_NAME="$GATE_CONTAINER_NAME" \
        docker compose -p "$GATE_PROJECT" --project-directory "$REPO_ROOT" \
        -f "$COMPOSE_FILE" "$@"
}

gate_exec() {
    # -i is required so heredoc-fed checks (notably the plugin registry
    # validation) actually reach the process inside the container. Without it
    # docker drops stdin and the check passes on an empty script.
    run_capped docker exec -i -u dev -e HOME=/home/dev "$CONTAINER_ID" "$@"
}

tc_capture() {
    gate_exec bash -lc "$1" 2>&1 | tr -d '\r' || true
}

find_free_port() {
    python3 - <<'PY'
import socket

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.bind(("127.0.0.1", 0))
print(sock.getsockname()[1])
sock.close()
PY
}

wait_for_router() {
    local deadline=$((SECONDS + SMOKE_TIMEOUT))
    local code running
    while :; do
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
            "http://127.0.0.1:${GATE_PORT}/" || true)"
        if [ "$code" = "401" ]; then
            return 0
        fi
        running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_ID" 2>/dev/null || printf 'false')"
        [ "$running" = "true" ] \
            || fail_check "stack.router" "container exited before the router responded"
        [ "$SECONDS" -lt "$deadline" ] \
            || fail_check "stack.router" "router did not respond within ${SMOKE_TIMEOUT}s (last HTTP ${code:-none})"
        sleep 2
    done
}

wait_for_exec() {
    local deadline=$((SECONDS + SMOKE_TIMEOUT))
    while ! docker exec "$CONTAINER_ID" true >/dev/null 2>&1; do
        [ "$SECONDS" -lt "$deadline" ] \
            || fail_check "stack.exec" "container did not accept exec within ${SMOKE_TIMEOUT}s"
        sleep 1
    done
}

wait_for_healthy() {
    local deadline=$((SECONDS + HEALTH_TIMEOUT))
    local status
    while :; do
        status="$(docker inspect -f \
            '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
            "$CONTAINER_ID" 2>/dev/null || printf 'missing')"
        case "$status" in
            healthy)
                return 0
                ;;
            none)
                fail_check "stack.health" "image has no HEALTHCHECK"
                ;;
            missing)
                fail_check "stack.health" "container disappeared while waiting for healthy"
                ;;
        esac
        [ "$SECONDS" -lt "$deadline" ] \
            || fail_check "stack.health" "container did not become healthy within ${HEALTH_TIMEOUT}s (last status: $status)"
        sleep 2
    done
}

start_gate_stack() {
    GATE_PORT="$(find_free_port)" || die "could not allocate a host port"
    mkdir -p "$GATE_WORKSPACE" "$GATE_AGENT" "$GATE_TERMINAL" \
        "$GATE_GH" "$GATE_GLAB" "$GATE_BDATA" \
        || die "could not create temporary bind-mount directories"
    if [ "$HOST_UID" -eq 0 ]; then
        chown -R "$PUID:$PGID" "$TMP_ROOT" >/dev/null 2>&1 || true
    fi
    printf '[release-verify] extra stack: project=%s port=%s\n' \
        "$GATE_PROJECT" "$GATE_PORT"
    gate_compose up -d --no-build \
        || fail_check "stack.up" "compose up failed"
    CONTAINER_ID="$(gate_compose ps -q holyclauder)"
    [ -n "$CONTAINER_ID" ] \
        || fail_check "stack.up" "compose did not start a container"
    wait_for_exec
    wait_for_router
    pass_check "stack.up" "project=$GATE_PROJECT port=$GATE_PORT"
}

check_image_metadata() {
    local arch os human
    arch="$(docker image inspect -f '{{.Architecture}}' "$IMAGE_TAG")"
    os="$(docker image inspect -f '{{.Os}}' "$IMAGE_TAG")"
    check_exact "image.architecture" "amd64" "$arch"
    check_exact "image.os" "linux" "$os"

    IMAGE_SIZE_BYTES="$(docker image inspect -f '{{.Size}}' "$IMAGE_TAG" | tr -d '\r')"
    is_uint "$IMAGE_SIZE_BYTES" \
        || fail_check "image.size" "unexpected image size value: '$IMAGE_SIZE_BYTES'"
    IMAGE_ID="$(docker image inspect -f '{{.Id}}' "$IMAGE_TAG")"
    IMAGE_DIGEST="$(docker image inspect -f \
        '{{if .RepoDigests}}{{index .RepoDigests 0}}{{else}}none (local build){{end}}' \
        "$IMAGE_TAG")"
    human="$(human_bytes "$IMAGE_SIZE_BYTES")"
    record_line "image_id=${IMAGE_ID}"
    record_line "image_digest=${IMAGE_DIGEST}"
    record_line "image_architecture=${arch}"
    record_line "image_os=${os}"
    record_line "image_size_bytes=${IMAGE_SIZE_BYTES}"
    record_line "image_size_human=${human}"
    record_line "build_source=${BUILD_SOURCE}"
    record_line "build_seconds=${BUILD_SECONDS}"
    pass_check "image.size" "${IMAGE_SIZE_BYTES} bytes (${human})"
}

check_exact() {
    local name="$1"
    local expected="$2"
    local actual="$3"
    if [ "$actual" = "$expected" ]; then
        pass_check "$name" "$actual"
    else
        fail_check "$name" "expected '$expected', got '$actual'"
    fi
}

check_contains() {
    local name="$1"
    local needle="$2"
    local actual="$3"
    case "$actual" in
        *"$needle"*)
            pass_check "$name" "$actual"
            ;;
        *)
            fail_check "$name" "expected to contain '$needle', got '$actual'"
            ;;
    esac
}

check_nonempty() {
    local name="$1"
    local actual="$2"
    if [ -n "$actual" ]; then
        pass_check "$name" "$actual"
    else
        fail_check "$name" "command returned no output"
    fi
}

check_auth() {
    local base="http://127.0.0.1:${GATE_PORT}"
    local path unauth wrong auth
    for path in / /shell /claude; do
        unauth="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
            "${base}${path}" || true)"
        [ "$unauth" = "401" ] \
            || fail_check "auth.unauth${path}" "returned ${unauth}, expected 401"
        wrong="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
            -u ":wrong-${RUN_ID}" "${base}${path}" || true)"
        [ "$wrong" = "401" ] \
            || fail_check "auth.wrong${path}" "returned ${wrong}, expected 401"
        auth="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
            -u ":${TTYD_PASSWORD}" "${base}${path}" || true)"
        [ "$auth" = "200" ] \
            || fail_check "auth.ok${path}" "returned ${auth}, expected 200"
    done
    pass_check "auth.endpoints" "/,/shell,/claude: unauth=401 wrong=401 auth=200"
}

check_internal_ports() {
    local port mapping
    for port in 7682 7683; do
        if ! gate_exec python3 -c \
            "import socket,sys; s=socket.socket(); s.settimeout(2); sys.exit(0 if s.connect_ex(('127.0.0.1',${port}))==0 else 1)"; then
            fail_check "ports.internal" "ttyd port ${port} is not listening inside the container"
        fi
        if curl -s --max-time 2 -o /dev/null "http://127.0.0.1:${port}/"; then
            fail_check "ports.host${port}" "port ${port} is reachable from the host"
        fi
    done
    mapping="$(docker port "$CONTAINER_ID" 2>/dev/null || true)"
    case "$mapping" in
        *"7682/tcp"*|*"7683/tcp"*)
            fail_check "ports.published" "internal ttyd port leaked into host mappings: $mapping"
            ;;
    esac
    pass_check "ports.internal" "7682/7683 loopback-internal only; only 7681 published"
}

check_health() {
    local status
    wait_for_healthy
    status="$(docker inspect -f \
        '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
        "$CONTAINER_ID")"
    [ "$status" = "healthy" ] \
        || fail_check "healthcheck" "status is '$status', expected healthy"
    pass_check "healthcheck" "healthy"
}

check_toolchains() {
    local binaries="claude node npm python3 pip go rustc cargo dotnet flutter dart clang cmake ninja gdb make tsc uv gh glab bdata brightdata rg fd bat fzf tmux psql redis-cli sqlite3 mysql chromium playwright"
    local missing
    missing="$(gate_exec sh -c "for cmd in ${binaries}; do command -v \"\$cmd\" >/dev/null || printf 'missing:%s\n' \"\$cmd\"; done" | tr -d '\r' || true)"
    if [ -n "$missing" ]; then
        fail_check "toolchain.path" "missing binaries: $(printf '%s' "$missing" | tr '\n' ' ')"
    fi
    pass_check "toolchain.path" "all ${binaries// / } present in the dev PATH"

    agy_expected="$(tc_capture 'cat /usr/local/share/holyclauder/claude-version')"
    if [ -z "$agy_expected" ]; then
        fail_check "toolchain.claude-version" "missing /usr/local/share/holyclauder/claude-version"
    fi
    check_contains "toolchain.claude" "$agy_expected" "$(tc_capture 'claude --version')"
    check_exact "toolchain.node" "v26.14.0" "$(tc_capture 'node --version')"
    check_exact "toolchain.npm" "12.2.3" "$(tc_capture 'npm --version')"
    check_exact "toolchain.python3" "Python 3.14.10" "$(tc_capture 'python3 --version')"
    check_contains "toolchain.pip" "pip" "$(tc_capture 'pip --version')"
    check_contains "toolchain.go" "go1.27.4" "$(tc_capture 'go version')"
    check_contains "toolchain.rustc" "rustc 1.100.1" "$(tc_capture 'rustc --version')"
    check_contains "toolchain.cargo" "cargo 1.100.1" "$(tc_capture 'cargo --version')"
    check_exact "toolchain.dotnet" "10.0.404" "$(tc_capture 'dotnet --version')"
    check_contains "toolchain.flutter" "Flutter 3.50.2" "$(tc_capture 'flutter --version')"
    check_contains "toolchain.dart" "Dart SDK version" "$(tc_capture 'dart --version')"
    check_contains "toolchain.clang" "clang version" "$(tc_capture 'clang --version')"
    check_contains "toolchain.cmake" "cmake version" "$(tc_capture 'cmake --version')"
    check_nonempty "toolchain.ninja" "$(tc_capture 'ninja --version')"
    check_contains "toolchain.gdb" "GNU gdb" "$(tc_capture 'gdb --version')"
    check_contains "toolchain.make" "GNU Make" "$(tc_capture 'make --version')"
    check_contains "toolchain.tsc" "Version 7.0.2" "$(tc_capture 'tsc --version')"
    check_contains "toolchain.uv" "uv 0.13.13" "$(tc_capture 'uv --version')"
    check_contains "toolchain.docker" "29.10.1" "$(tc_capture 'docker --version')"
    check_contains "toolchain.docker-compose" "5.8.1" "$(tc_capture 'docker compose version')"
    check_contains "toolchain.docker-buildx" "0.39.1" "$(tc_capture 'docker buildx version')"
    check_contains "toolchain.gh" "2.106.1" "$(tc_capture 'gh --version')"
    check_contains "toolchain.glab" "1.135.0" "$(tc_capture 'glab --version')"
    check_exact "toolchain.bdata" "0.4.2" "$(tc_capture 'bdata --version')"
    check_exact "toolchain.brightdata" "0.4.2" "$(tc_capture 'brightdata --version')"
    check_contains "toolchain.rg" "ripgrep" "$(tc_capture 'rg --version')"
    check_contains "toolchain.fd" "fd" "$(tc_capture 'fd --version')"
    check_contains "toolchain.bat" "bat" "$(tc_capture 'bat --version')"
    check_contains "toolchain.fzf" "0.75.0" "$(tc_capture 'fzf --version')"
    check_contains "toolchain.tmux" "tmux 3.8" "$(tc_capture 'tmux -V')"
    check_contains "toolchain.psql" "(PostgreSQL) 19." "$(tc_capture 'psql --version')"
    check_contains "toolchain.redis-cli" "redis-cli" "$(tc_capture 'redis-cli --version')"
    check_nonempty "toolchain.sqlite3" "$(tc_capture 'sqlite3 --version')"
    check_contains "toolchain.mysql" "Distrib" "$(tc_capture 'mysql --version')"
    check_contains "toolchain.chromium" "Chromium 156.0.8078.129" \
        "$(tc_capture 'chromium --version')"
    check_contains "toolchain.playwright" "1.65.2" "$(tc_capture 'playwright --version')"

    gate_exec node -e 'require("playwright")' >/dev/null 2>&1 \
        || fail_check "toolchain.playwright-node" "require('playwright') failed"
    pass_check "toolchain.playwright-node" "importable from Node"
    gate_exec python3 -c 'import playwright' >/dev/null 2>&1 \
        || fail_check "toolchain.playwright-python" "import playwright failed"
    pass_check "toolchain.playwright-python" "importable from Python"
}

check_claude_plugins() {
    local summary
    # The release gate bypasses the interactive setup renderer, so derive the
    # enabled map from the baked manifest before asking the CLI.
    gate_exec bash -ec '
        jq "{enabledPlugins: (.plugins | map({(.id): .enabled}) | add)}" \
            /usr/local/share/holyclauder/plugins/manifest.json > "$HOME/.claude/settings.json"
        chmod 600 "$HOME/.claude/settings.json"
    ' || fail_check "claude.plugins" "could not render enabledPlugins from the manifest"
    summary="$(gate_exec python3 - <<'PY' 2>&1
import json
import subprocess
from pathlib import Path

root = Path("/usr/local/share/holyclauder/plugins")
state = Path("/usr/local/share/holyclauder/plugins-state/plugins")
dest = Path("/home/dev/.claude/plugins")
manifest_path = root / "manifest.json"


def run_claude(*args):
    result = subprocess.run(
        ["claude", *args],
        capture_output=True,
        text=True,
        timeout=180,
    )
    return result


def fail(message):
    raise SystemExit(message)


if not manifest_path.is_file():
    fail("missing /usr/local/share/holyclauder/plugins/manifest.json")
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
plugins = manifest.get("plugins") or []
if manifest.get("total") != 29 or len(plugins) != 29:
    fail(f"manifest plugin count mismatch: {manifest.get('total')} / {len(plugins)}")
enabled = [plugin for plugin in plugins if plugin.get("enabled") is True]
disabled = [plugin for plugin in plugins if plugin.get("enabled") is False]
if len(enabled) != 13 or len(disabled) != 16:
    fail(f"manifest enabled/disabled split is {len(enabled)}/{len(disabled)}, expected 13/16")
for plugin in plugins:
    if not plugin.get("id") or not plugin.get("version"):
        fail(f"manifest plugin missing id/version: {plugin}")

marketplaces = {item["name"]: item for item in manifest.get("marketplaces") or []}
expected_marketplaces = {
    "claude-plugins-official": "4f1a475e47fb7cc0cf237586d973cc3d14b2a9c2",
    "utarn": "5d4b54a5ad4dcf481b3981bcbb0123cfc99a21f3",
    "firebase": "c95b90106b8264b009bc7011eb5a407bd99c8d77",
}
for name, commit in expected_marketplaces.items():
    item = marketplaces.get(name)
    if not item:
        fail(f"manifest missing marketplace: {name}")
    if item.get("commit") != commit:
        fail(f"marketplace {name} commit is {item.get('commit')}, expected {commit}")
    if len(item.get("sha256", "")) != 64:
        fail(f"marketplace {name} archive sha256 is invalid")
    if not (root / "marketplaces" / name).is_dir():
        fail(f"image-local marketplace missing: {name}")

# The registry must carry the full schema Claude Code validates, including a
# lastUpdated string. The official marketplace must use a github source.
registry_path = dest / "known_marketplaces.json"
baked_registry_path = root / "known_marketplaces.json"
for path in (baked_registry_path, registry_path):
    if not path.is_file():
        fail(f"missing marketplace registry: {path}")
    registry = json.loads(path.read_text(encoding="utf-8"))
    for name in expected_marketplaces:
        entry = registry.get(name)
        if not entry:
            fail(f"{path}: missing marketplace entry: {name}")
        if not isinstance(entry.get("lastUpdated"), str):
            fail(f"{path}: {name}.lastUpdated must be a string")
        if entry.get("autoUpdate") is not False:
            fail(f"{path}: {name}.autoUpdate must be false")
        if not entry.get("installLocation"):
            fail(f"{path}: {name}.installLocation is missing")
    official_source = (registry.get("claude-plugins-official") or {}).get("source") or {}
    if official_source.get("source") != "github" or official_source.get("repo") != "anthropics/claude-plugins-official":
        fail(f"{path}: official marketplace must use a github source, got {official_source!r}")

if not (state / "installed_plugins.json").is_file():
    fail("missing baked first-start seed at plugins-state/plugins")
if not (dest / "installed_plugins.json").is_file():
    fail("first-start seed did not populate ~/.claude/plugins")

installed = json.loads((dest / "installed_plugins.json").read_text(encoding="utf-8"))
if len(installed.get("plugins") or {}) != 29:
    fail(
        f"seeded installed_plugins.json has {len(installed.get('plugins') or {})} plugins, expected 29"
    )

marketplace_list = run_claude("plugin", "marketplace", "list")
marketplace_output = (marketplace_list.stdout or "") + (marketplace_list.stderr or "")
if marketplace_list.returncode != 0:
    fail(f"claude plugin marketplace list failed: {marketplace_output.strip()}")
if "corrupt" in marketplace_output.lower():
    fail(f"claude plugin marketplace list reports corruption: {marketplace_output.strip()}")

listed_result = run_claude("plugin", "list", "--json")
if listed_result.returncode != 0:
    fail(f"claude plugin list failed: {(listed_result.stderr or listed_result.stdout).strip()}")
listed = json.loads(listed_result.stdout)
catalog = [plugin for plugin in listed if not plugin.get("id", "").endswith("@builtin")]
listed_enabled = [plugin for plugin in catalog if plugin.get("enabled") is True]
if len(catalog) != 29:
    fail(f"claude plugin list shows {len(catalog)} catalog plugins, expected 29")
if len(listed_enabled) != 13:
    fail(f"claude plugin list shows {len(listed_enabled)} enabled, expected 13")
if len(catalog) - len(listed_enabled) != 16:
    fail(f"claude plugin list shows {len(catalog) - len(listed_enabled)} disabled, expected 16")

# The list command reports load failures in an errors array; a non-empty array
# means the registry is broken even when the entry counts look right.
broken = [(plugin.get("id"), plugin.get("errors")) for plugin in catalog if plugin.get("errors")]
if broken:
    fail(f"claude plugin list reports errors for {len(broken)} plugins: {broken[:5]}")

# Details must resolve through the real CLI for every enabled plugin. Disabled
# plugins may not need details, but they must not report a broken registry.
for plugin in catalog:
    plugin_id = plugin["id"]
    details = run_claude("plugin", "details", plugin_id)
    output = (details.stdout or "") + (details.stderr or "")
    lowered = output.lower()
    if "corrupt" in lowered:
        fail(f"claude plugin details {plugin_id} reports registry corruption: {output.strip()}")
    if "not found" in lowered:
        fail(f"claude plugin details {plugin_id} could not find the plugin or marketplace: {output.strip()}")
    if plugin.get("enabled") is True and details.returncode != 0:
        fail(f"claude plugin details {plugin_id} failed: {output.strip()}")

print(
    f"plugins={len(catalog)} enabled={len(listed_enabled)} "
    f"disabled={len(catalog) - len(listed_enabled)} marketplaces={len(marketplaces)} "
    "errors=0 details=ok"
)
PY
)" || fail_check "claude.plugins" "$summary"
    if [ -z "$summary" ]; then
        fail_check "claude.plugins" "plugin registry check produced no output"
    fi
    pass_check "claude.plugins" "$summary"
}

check_security_compose() {
    local compose_json="$TMP_ROOT/compose.json"
    : > "$TMP_ROOT/empty.env"
    run_capped env \
        TTYD_PASSWORD="$TTYD_PASSWORD" \
        PUID="$PUID" \
        PGID="$PGID" \
        HOLYCLAUDER_IMAGE="$IMAGE_TAG" \
        docker compose --project-directory "$REPO_ROOT" \
        --env-file "$TMP_ROOT/empty.env" -f "$COMPOSE_FILE" config --format json \
        > "$compose_json" \
        || fail_check "security.compose" "could not resolve docker-compose.yml"
    python3 - "$compose_json" <<'PY' \
        || fail_check "security.compose" "resolved Compose config violates the security stance"
import json
import sys

errors = []
for path in (sys.argv[1],):
    label = "compose"
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
    services = doc.get("services") or {}
    networks = doc.get("networks") or {}
    hg_net = networks.get("holyclauder") or {}
    if hg_net.get("driver") != "bridge":
        errors.append(f"{label}: expected bridge network 'holyclauder', got {hg_net}")
    for svc_name in ("holyclauder", "pgadmin", "postgres"):
        service = services.get(svc_name)
        if not service:
            errors.append(f"{label}: missing required service '{svc_name}'")
            continue
        ports = service.get("ports") or []
        if svc_name == "holyclauder" and not ports:
            errors.append(f"{label}.{svc_name}: no published ports")
        for port in ports:
            if port.get("host_ip") != "127.0.0.1":
                errors.append(f"{label}.{svc_name}: non-loopback published port: {port}")
        if service.get("network_mode") == "host":
            errors.append(f"{label}.{svc_name}: host networking is forbidden")
        if service.get("cap_add"):
            errors.append(f"{label}.{svc_name}: cap_add is forbidden: {service.get('cap_add')}")
        if service.get("security_opt"):
            errors.append(f"{label}.{svc_name}: security_opt is forbidden: {service.get('security_opt')}")
        if service.get("privileged"):
            errors.append(f"{label}.{svc_name}: privileged is forbidden")
        raw = json.dumps(service)
        for forbidden in ("SYS_ADMIN", "SYS_PTRACE", "seccomp=unconfined"):
            if forbidden in raw:
                errors.append(f"{label}.{svc_name}: forbidden security setting present: {forbidden}")
    pg = services.get("postgres") or {}
    pg_targets = {v.get("target") for v in (pg.get("volumes") or [])}
    if "/var/lib/postgresql" not in pg_targets:
        errors.append(f"{label}.postgres: missing persistent volume mount at /var/lib/postgresql")

if errors:
    for message in errors:
        print(f"[release-verify] security error: {message}", file=sys.stderr)
    sys.exit(1)
print("[release-verify] security.compose: loopback-only, bridge network, postgres persistent volume, no caps/seccomp overrides")
PY
    pass_check "security.compose" "loopback-only, bridge network, postgres volume, no SYS_ADMIN/SYS_PTRACE/seccomp=unconfined"
}

check_security_runtime() {
    local inspect_json
    inspect_json="$(docker inspect "$CONTAINER_ID")"
    python3 - "$inspect_json" <<'PY' \
        || fail_check "security.runtime" "container HostConfig violates the security stance"
import json
import sys

host = json.loads(sys.argv[1])[0]["HostConfig"]
errors = []

if host.get("NetworkMode") == "host":
    errors.append("host networking is active")
if host.get("CapAdd"):
    errors.append(f"CapAdd is not empty: {host.get('CapAdd')}")
if host.get("SecurityOpt"):
    errors.append(f"SecurityOpt is not empty: {host.get('SecurityOpt')}")
if host.get("Privileged"):
    errors.append("container is privileged")
raw = json.dumps(host)
for forbidden in ("SYS_ADMIN", "SYS_PTRACE", "seccomp=unconfined"):
    if forbidden in raw:
        errors.append(f"forbidden security setting present: {forbidden}")

bindings = host.get("PortBindings") or {}
published = []
for container_port, entries in bindings.items():
    published.append(container_port)
    for entry in entries or []:
        if entry.get("HostIp") != "127.0.0.1":
            errors.append(f"{container_port} binds {entry.get('HostIp')!r}, expected 127.0.0.1")
if "7681/tcp" not in published:
    errors.append(f"terminal port 7681/tcp is not published: {published}")
for internal in ("7682/tcp", "7683/tcp"):
    if internal in published:
        errors.append(f"internal ttyd port {internal} is published")

if errors:
    for message in errors:
        print(f"[release-verify] security error: {message}", file=sys.stderr)
    sys.exit(1)
print("[release-verify] security.runtime: no caps/seccomp overrides, bridge network, loopback-only 7681")
PY
    pass_check "security.runtime" "CapAdd/SecurityOpt empty, bridge, only 127.0.0.1:7681 published"
}

snapshot_file() {
    local path="$1"
    local digest mode
    digest="$(gate_exec sha256sum "$path" 2>/dev/null | tr -d '\r' | cut -d' ' -f1)"
    mode="$(gate_exec stat -c '%a' "$path" 2>/dev/null | tr -d '\r')"
    [ -n "$digest" ] && [ -n "$mode" ] || return 1
    printf '%s %s\n' "$digest" "$mode"
}

write_persistence_sentinels() {
    # shellcheck disable=SC2016  # $1 is expanded by the container shell, not here
    gate_exec sh -c '
        set -e
        umask 022
        printf "%s\n" "$1" > /workspace/release-verify-workspace.txt
        printf "%s\n" "$1" > /home/dev/.claude/release-verify-agent.txt
        printf "%s\n" "$1" > /home/dev/.local/state/release-verify-terminal.txt
    ' sh "$RUN_ID" || fail_check "persistence.write" "could not write sentinel files"

    local token_present
    token_present="$(gate_exec sh -c "test -e '$TOKEN_PATH' && printf yes || printf no" | tr -d '\r')"
    if [ "$token_present" = "no" ]; then
        gate_exec sh -c "
            set -e
            umask 077
            mkdir -p \"\$(dirname '$TOKEN_PATH')\"
            printf '%s\n' 'dummy-oauth-token-for-release-verify' > '$TOKEN_PATH'
            chmod 0600 '$TOKEN_PATH'
        " || fail_check "persistence.token" "could not write the dummy OAuth token"
        TOKEN_CREATED=1
    fi
    local token_mode
    token_mode="$(gate_exec stat -c '%a' "$TOKEN_PATH" | tr -d '\r')"
    [ "$token_mode" = "600" ] \
        || fail_check "persistence.token" "token mode is ${token_mode}, expected 600"
    pass_check "persistence.token" "mode 0600 (dummy-created=${TOKEN_CREATED})"
}

capture_persistence_snapshot() {
    PERSIST_WORKSPACE="$(snapshot_file /workspace/release-verify-workspace.txt)" \
        || fail_check "persistence.snapshot" "workspace sentinel unreadable"
    PERSIST_AGENT="$(snapshot_file /home/dev/.claude/release-verify-agent.txt)" \
        || fail_check "persistence.snapshot" "agent sentinel unreadable"
    PERSIST_TERMINAL="$(snapshot_file /home/dev/.local/state/release-verify-terminal.txt)" \
        || fail_check "persistence.snapshot" "terminal sentinel unreadable"
    PERSIST_TOKEN="$(snapshot_file "$TOKEN_PATH")" \
        || fail_check "persistence.snapshot" "agent token unreadable"
}

verify_persistence_snapshot() {
    local phase="$1"
    local actual
    actual="$(snapshot_file /workspace/release-verify-workspace.txt)" || actual="unreadable"
    [ "$actual" = "$PERSIST_WORKSPACE" ] \
        || fail_check "persistence.${phase}" "workspace file changed: '$PERSIST_WORKSPACE' -> '$actual'"
    actual="$(snapshot_file /home/dev/.claude/release-verify-agent.txt)" || actual="unreadable"
    [ "$actual" = "$PERSIST_AGENT" ] \
        || fail_check "persistence.${phase}" "agent file changed: '$PERSIST_AGENT' -> '$actual'"
    actual="$(snapshot_file /home/dev/.local/state/release-verify-terminal.txt)" || actual="unreadable"
    [ "$actual" = "$PERSIST_TERMINAL" ] \
        || fail_check "persistence.${phase}" "terminal file changed: '$PERSIST_TERMINAL' -> '$actual'"
    actual="$(snapshot_file "$TOKEN_PATH")" || actual="unreadable"
    [ "$actual" = "$PERSIST_TOKEN" ] \
        || fail_check "persistence.${phase}" "agent token changed: '$PERSIST_TOKEN' -> '$actual'"
    pass_check "persistence.${phase}" "4 files identical (content+mode, token 0600)"
}

check_persistence() {
    write_persistence_sentinels
    capture_persistence_snapshot

    gate_compose down --remove-orphans >/dev/null 2>&1 \
        || fail_check "persistence.down-up" "compose down failed"
    CONTAINER_ID=""
    gate_compose up -d --no-build \
        || fail_check "persistence.down-up" "compose up failed"
    CONTAINER_ID="$(gate_compose ps -q holyclauder)"
    [ -n "$CONTAINER_ID" ] \
        || fail_check "persistence.down-up" "no container after down/up"
    wait_for_exec
    verify_persistence_snapshot "down-up"

    gate_compose up -d --no-build --force-recreate \
        || fail_check "persistence.force-recreate" "compose force-recreate failed"
    CONTAINER_ID="$(gate_compose ps -q holyclauder)"
    [ -n "$CONTAINER_ID" ] \
        || fail_check "persistence.force-recreate" "no container after force-recreate"
    wait_for_exec
    wait_for_healthy
    verify_persistence_snapshot "force-recreate"
}

wait_for_auto_restart() {
    local restart_before="$1"
    local deadline=$((SECONDS + RESTART_TIMEOUT))
    while :; do
        LAST_RUNNING="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_ID" 2>/dev/null || printf 'false')"
        LAST_RESTART_COUNT="$(docker inspect -f '{{.RestartCount}}' "$CONTAINER_ID" 2>/dev/null || printf '0')"
        LAST_HEALTH="$(docker inspect -f \
            '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
            "$CONTAINER_ID" 2>/dev/null || printf 'missing')"
        if [ "$LAST_RUNNING" = "true" ] \
            && [ "$LAST_RESTART_COUNT" -gt "$restart_before" ] \
            && [ "$LAST_HEALTH" = "healthy" ]; then
            return 0
        fi
        [ "$SECONDS" -lt "$deadline" ] || return 1
        sleep 2
    done
}

check_lifecycle() {
    local exit_code oom restart_before

    if ! run_capped docker stop --time 20 "$CONTAINER_ID" >/dev/null 2>&1; then
        fail_check "lifecycle.stop" "docker stop returned non-zero"
    fi
    exit_code="$(docker inspect -f '{{.State.ExitCode}}' "$CONTAINER_ID")"
    oom="$(docker inspect -f '{{.State.OOMKilled}}' "$CONTAINER_ID")"
    [ "$exit_code" = "0" ] \
        || fail_check "lifecycle.stop" "graceful stop exit code ${exit_code}, expected 0"
    [ "$oom" = "false" ] \
        || fail_check "lifecycle.stop" "container was OOM-killed"
    pass_check "lifecycle.stop" "docker stop --time 20 exit 0, container ExitCode 0"

    if ! run_capped docker start "$CONTAINER_ID" >/dev/null 2>&1; then
        fail_check "lifecycle.start" "docker start returned non-zero"
    fi
    wait_for_healthy
    pass_check "lifecycle.start" "container restarted and reached healthy"

    restart_before="$(docker inspect -f '{{.RestartCount}}' "$CONTAINER_ID")"
    if ! run_capped docker kill "$CONTAINER_ID" >/dev/null 2>&1; then
        fail_check "lifecycle.kill" "docker kill returned non-zero"
    fi
    if wait_for_auto_restart "$restart_before"; then
        pass_check "lifecycle.kill" \
            "docker kill auto-restarted under unless-stopped (restart ${restart_before}->${LAST_RESTART_COUNT}, healthy)"
        return 0
    fi

    # Some engines treat `docker kill` as a manual stop, which suppresses the
    # restart policy even though the container is not user-stopped. Recreate a
    # fresh container (clearing that flag) and prove the policy with a real
    # crash: SIGTERM to s6-svscan as PID 1, which s6 handles by exiting.
    printf '[release-verify] NOTE: docker kill did not auto-restart (engine treats it as a manual stop); recreating and simulating an in-container crash\n'
    gate_compose up -d --no-build --force-recreate \
        || fail_check "lifecycle.kill" "compose force-recreate before the crash simulation failed"
    CONTAINER_ID="$(gate_compose ps -q holyclauder)"
    [ -n "$CONTAINER_ID" ] \
        || fail_check "lifecycle.kill" "no container after the crash-simulation recreate"
    wait_for_exec
    wait_for_healthy
    restart_before="$(docker inspect -f '{{.RestartCount}}' "$CONTAINER_ID")"
    run_capped docker exec -u 0 "$CONTAINER_ID" sh -c 'kill -TERM 1' \
        >/dev/null 2>&1 || true
    if wait_for_auto_restart "$restart_before"; then
        pass_check "lifecycle.kill" \
            "in-container crash auto-restarted under unless-stopped (restart ${restart_before}->${LAST_RESTART_COUNT}, healthy; docker kill is a manual stop on this engine)"
    else
        fail_check "lifecycle.kill" \
            "container did not auto-restart healthy within ${RESTART_TIMEOUT}s (running=${LAST_RUNNING} restart=${restart_before}->${LAST_RESTART_COUNT:-?} health=${LAST_HEALTH})"
    fi
}

run_extra_checks() {
    check_image_metadata
    check_security_compose
    start_gate_stack
    check_auth
    check_internal_ports
    check_health
    check_toolchains
    check_claude_plugins
    check_security_runtime
    check_persistence
    check_lifecycle
}

# ------------------------------------------------------------------------------
# Main.
# ------------------------------------------------------------------------------
main() {
    require_cmd docker
    require_cmd curl
    require_cmd python3
    require_cmd git

    if [ "$(build_decision)" = "reuse" ] && ! image_exists; then
        die "image '$IMAGE_TAG' not found and HOLYCLAUDER_SKIP_BUILD=1; refusing to build"
    fi
    docker info >/dev/null 2>&1 || die "cannot talk to the Docker daemon"

    TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-release.XXXXXX")"
    GATE_PROJECT="holyclauder-release-verify-$$"
    GATE_CONTAINER_NAME="holyclauder-release-verify-$$"
    GATE_WORKSPACE="$TMP_ROOT/workspace"
    GATE_AGENT="$TMP_ROOT/agent"
    GATE_TERMINAL="$TMP_ROOT/terminal"
    GATE_GH="$TMP_ROOT/gh"
    GATE_GLAB="$TMP_ROOT/glab"
    GATE_BDATA="$TMP_ROOT/bdata"
    PROJECTS_TO_CLEAN=()
    trap cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM

    init_report

    printf '[release-verify] image=%s mode=%s evidence=%s\n' \
        "$IMAGE_TAG" "$(build_decision)" "$EVIDENCE_DIR"
    down_default_stack
    build_or_reuse
    run_all_suites
    down_default_stack
    run_extra_checks

    evaluate_budget "$IMAGE_SIZE_BYTES" "$BUILD_SECONDS"

    printf '\n[release-verify] budgets: image %s (%s bytes) / max %s (%s bytes); build %s / max %ss; verdict=%s\n' \
        "$(human_bytes "$IMAGE_SIZE_BYTES")" "$IMAGE_SIZE_BYTES" \
        "$(human_bytes "$MAX_IMAGE_BYTES")" "$MAX_IMAGE_BYTES" \
        "$BUILD_SECONDS" "$MAX_BUILD_SECONDS" "$VERDICT"

    if [ "$VERDICT" = "fail" ]; then
        finish_report "FAIL (over budget)"
        exit 1
    fi

    finish_report "PASS"
    printf '[release-verify] PASS: all suites and extra checks passed\n'
    exit 0
}

main
