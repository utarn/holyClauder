#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — release verification gate self-test
#
# Exercises the always-run mechanics of scripts/release-verify.sh without
# building an image or starting a container:
#   - IMAGE_TAG resolution (default, HOLYCLAUDER_IMAGE, positional override)
#   - build decision (auto / force / reuse) and flag validation
#   - budget defaults, arithmetic, overrides, and the allow-over-budget warning
#   - --print-config and --dry-run never invoke Docker
#   - usage errors exit non-zero
#
# Run with the repository-wide 4-vCPU cap:
#   taskset -c 0-3 tests/release_verify_unit.sh
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GATE="$REPO_ROOT/scripts/release-verify.sh"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-rv-unit.XXXXXX")"
FAKEBIN="$TMP_ROOT/fakebin"
FAKE_MARKER="$TMP_ROOT/docker-was-called"

PASSES=0
FAILURES=0
STATUS=0
OUTPUT=""

# shellcheck disable=SC2329  # invoked through the EXIT trap
cleanup() {
    local status=$?
    trap - EXIT
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

mkdir -p "$FAKEBIN"
cat > "$FAKEBIN/docker" <<'FAKE'
#!/usr/bin/env bash
printf 'called\n' >> "${FAKE_DOCKER_MARKER:?}"
exit 99
FAKE
chmod +x "$FAKEBIN/docker"

[ -f "$GATE" ] || { printf 'missing gate: %s\n' "$GATE" >&2; exit 1; }

# The gate caps itself at four vCPUs, narrowing the mask on smaller hosts.
AVAILABLE_CPUS="$(nproc 2>/dev/null || printf '4')"
case "$AVAILABLE_CPUS" in
    ''|*[!0-9]*) AVAILABLE_CPUS=4 ;;
esac
if [ "$AVAILABLE_CPUS" -ge 4 ]; then
    EXPECTED_CPU_MASK="0-3"
else
    EXPECTED_CPU_MASK="0-$((AVAILABLE_CPUS - 1))"
fi

# Run with every gate-relevant variable cleared unless the caller sets it.
# shellcheck disable=SC2329  # invoked indirectly as run_script's command
clean_env() {
    env \
        -u HOLYCLAUDER_IMAGE \
        -u HOLYCLAUDER_FORCE_BUILD \
        -u HOLYCLAUDER_SKIP_BUILD \
        -u HOLYCLAUDER_MAX_IMAGE_BYTES \
        -u HOLYCLAUDER_MAX_BUILD_SECONDS \
        -u HOLYCLAUDER_ALLOW_OVER_BUDGET \
        -u HOLYCLAUDER_EVIDENCE_DIR \
        -u HOLYCLAUDER_CPU_MASK \
        -u HOLYCLAUDER_CPU_CAPPED \
        -u PUID \
        -u PGID \
        "$@"
}

run_script() {
    set +e
    OUTPUT="$("$@" 2>&1)"
    STATUS=$?
    set -e
}

pass() {
    PASSES=$((PASSES + 1))
    printf 'ok   %s\n' "$1"
}

fail() {
    FAILURES=$((FAILURES + 1))
    printf 'FAIL %s\n' "$1" >&2
    if [ -n "${OUTPUT:-}" ]; then
        printf '%s\n' "$OUTPUT" | sed 's/^/       /' >&2
    fi
}

assert_status() {
    local expected="$1"
    local label="$2"
    if [ "$STATUS" -eq "$expected" ]; then
        pass "$label (exit $STATUS)"
    else
        fail "$label: expected exit $expected, got $STATUS"
    fi
}

assert_line() {
    local expected="$1"
    local label="$2"
    # Feed grep from a here-string, not a pipeline: `grep -q` exits on the
    # first match, which sends SIGPIPE to a pipe writer under `pipefail` and
    # turns a genuine match into a spurious failure.
    if grep -Fxq -- "$expected" <<<"$OUTPUT"; then
        pass "$label ($expected)"
    else
        fail "$label: missing line '$expected'"
    fi
}

assert_contains() {
    local needle="$1"
    local label="$2"
    if grep -Fq -- "$needle" <<<"$OUTPUT"; then
        pass "$label"
    else
        fail "$label: output does not contain '$needle'"
    fi
}

assert_no_docker() {
    local label="$1"
    if [ -e "$FAKE_MARKER" ]; then
        fail "$label: gate invoked docker"
    else
        pass "$label: docker was not invoked"
    fi
}

# Print the body of a top-level shell function so tests can distinguish a
# definition from an actual call site. Stop at the next top-level function
# definition rather than the first line starting with `}`, because heredoc
# payloads inside a body may legitimately contain a column-0 `}`.
function_body() {
    local name="$1"
    awk -v fn="$name" '
        $0 ~ "^" fn "\\(\\) \\{" { inside = 1 }
        inside && $0 ~ "^[A-Za-z_][A-Za-z0-9_]*\\(\\) \\{" \
            && $0 !~ "^" fn "\\(\\) \\{" { exit }
        inside { print }
    ' "$GATE"
}

# ------------------------------------------------------------------------------
# 1. Defaults and environment/argument resolution.
# ------------------------------------------------------------------------------
run_script clean_env bash "$GATE" --print-config
assert_status 0 "print-config default"
assert_line "MODE=print-config" "print-config mode"
assert_line "IMAGE_TAG=holyclauder:release-verify" "default image tag"
assert_line "BUILD_MODE=auto" "default build decision"
assert_line "MAX_IMAGE_BYTES=21474836480" "default 20 GiB image budget"
assert_line "MAX_BUILD_SECONDS=3600" "default 3600 s build budget"
assert_line "ALLOW_OVER_BUDGET=0" "default over-budget policy"
assert_line "CPU_MASK=$EXPECTED_CPU_MASK" "auto CPU mask (at most four vCPUs)"
assert_line "SUITE_COUNT=7" "seven suites are registered"
assert_contains "EVIDENCE_DIR=" "evidence directory resolved"
assert_contains "release-evidence" "default evidence directory"

run_script clean_env HOLYCLAUDER_IMAGE=env/img:tag bash "$GATE" --print-config
assert_status 0 "print-config env image"
assert_line "IMAGE_TAG=env/img:tag" "HOLYCLAUDER_IMAGE is honored"

run_script clean_env HOLYCLAUDER_IMAGE=env/img:tag bash "$GATE" --print-config arg/img:tag
assert_status 0 "print-config positional image"
assert_line "IMAGE_TAG=arg/img:tag" "positional IMAGE_TAG overrides the environment"

run_script clean_env HOLYCLAUDER_FORCE_BUILD=1 bash "$GATE" --print-config
assert_status 0 "print-config force"
assert_line "BUILD_MODE=force" "FORCE_BUILD selects a build"

run_script clean_env HOLYCLAUDER_SKIP_BUILD=1 bash "$GATE" --print-config
assert_status 0 "print-config reuse"
assert_line "BUILD_MODE=reuse" "SKIP_BUILD selects reuse"

run_script clean_env HOLYCLAUDER_FORCE_BUILD=1 HOLYCLAUDER_SKIP_BUILD=1 \
    bash "$GATE" --print-config
assert_status 2 "force+skip is rejected"
assert_contains "mutually exclusive" "force+skip error is explained"

run_script clean_env \
    HOLYCLAUDER_MAX_IMAGE_BYTES=500 \
    HOLYCLAUDER_MAX_BUILD_SECONDS=7 \
    HOLYCLAUDER_ALLOW_OVER_BUDGET=1 \
    bash "$GATE" --print-config
assert_status 0 "print-config overrides"
assert_line "MAX_IMAGE_BYTES=500" "custom image budget"
assert_line "MAX_BUILD_SECONDS=7" "custom build budget"
assert_line "ALLOW_OVER_BUDGET=1" "custom over-budget policy"

# ------------------------------------------------------------------------------
# 2. Budget arithmetic.
# ------------------------------------------------------------------------------
run_script clean_env bash "$GATE" --check-budget 1000 10
assert_status 0 "budget within limits"
assert_line "MODE=check-budget" "check-budget mode"
assert_line "IMAGE_BUDGET=pass" "image budget passes"
assert_line "BUILD_BUDGET=pass" "build budget passes"
assert_line "OVER_BUDGET=0" "over-budget flag is clear"
assert_line "VERDICT=pass" "verdict passes"

run_script clean_env bash "$GATE" --check-budget 21474836481 10
assert_status 1 "image over budget fails"
assert_line "IMAGE_BUDGET=fail" "image budget fails"
assert_line "OVER_BUDGET=1" "over-budget flag is set"
assert_line "VERDICT=fail" "verdict fails"
assert_contains "BUDGET FAIL" "over-budget failure is reported"

run_script clean_env bash "$GATE" --check-budget 1000 3601
assert_status 1 "build over budget fails"
assert_line "BUILD_BUDGET=fail" "build budget fails"
assert_line "VERDICT=fail" "build verdict fails"

run_script clean_env HOLYCLAUDER_ALLOW_OVER_BUDGET=1 \
    bash "$GATE" --check-budget 21474836481 10
assert_status 0 "allowed over budget exits zero"
assert_line "VERDICT=warn" "allowed over budget downgrades to warn"
assert_line "OVER_BUDGET=1" "allowed over budget still reports the overage"
assert_contains "BUDGET WARNING" "allowed over budget warns"

run_script clean_env bash "$GATE" --check-budget 1000 -
assert_status 0 "skipped build time passes"
assert_line "BUILD_SECONDS=-" "skipped build time is reported"
assert_line "BUILD_BUDGET=skipped" "skipped build budget"
assert_line "VERDICT=pass" "skipped build verdict passes"

run_script clean_env HOLYCLAUDER_MAX_IMAGE_BYTES=500 \
    bash "$GATE" --check-budget 501 0
assert_status 1 "custom image threshold is enforced"
assert_line "IMAGE_BUDGET=fail" "custom image threshold fails"

run_script clean_env HOLYCLAUDER_MAX_BUILD_SECONDS=5 \
    bash "$GATE" --check-budget 1000 6
assert_status 1 "custom build threshold is enforced"
assert_line "BUILD_BUDGET=fail" "custom build threshold fails"

run_script clean_env bash "$GATE" --check-budget not-a-number 10
assert_status 2 "non-numeric bytes rejected"
assert_contains "non-negative integer" "non-numeric budget error is explained"

run_script clean_env bash "$GATE" --check-budget 1000 nope
assert_status 2 "non-numeric seconds rejected"

# ------------------------------------------------------------------------------
# 3. Diagnostic modes never invoke Docker.
# ------------------------------------------------------------------------------
rm -f "$FAKE_MARKER"
run_script clean_env PATH="$FAKEBIN:$PATH" FAKE_DOCKER_MARKER="$FAKE_MARKER" \
    bash "$GATE" --print-config
assert_status 0 "print-config with a poisoned docker on PATH"
assert_no_docker "print-config"

rm -f "$FAKE_MARKER"
run_script clean_env PATH="$FAKEBIN:$PATH" FAKE_DOCKER_MARKER="$FAKE_MARKER" \
    bash "$GATE" --dry-run
assert_status 0 "dry-run"
assert_contains "mode: dry-run" "dry-run mode is reported"
assert_contains "no Docker commands were run" "dry-run states Docker is untouched"
assert_contains "tests/compose_contract_smoke.sh" "dry-run lists every suite"
assert_contains "tests/browser_smoke.sh" "dry-run lists the browser smoke suite"
assert_no_docker "dry-run"

# ------------------------------------------------------------------------------
# 4. Usage.
# ------------------------------------------------------------------------------
run_script clean_env bash "$GATE" --help
assert_status 0 "help exits zero"
assert_contains "Usage:" "help prints usage"

run_script clean_env bash "$GATE" --bogus
assert_status 2 "unknown option rejected"
assert_contains "unknown option" "unknown option error is explained"

run_script clean_env bash "$GATE" one:tag two:tag
assert_status 2 "multiple image tags rejected"

run_script clean_env bash "$GATE" --check-budget 1000
assert_status 2 "check-budget requires two values"

run_script clean_env HOLYCLAUDER_FORCE_BUILD=maybe bash "$GATE" --print-config
assert_status 2 "invalid boolean rejected"

# ------------------------------------------------------------------------------
# 5. Every suite that starts the Compose stack overrides all bind-mount roots.
#    A missing override makes Compose fall back to ./data/* inside the repo;
#    the Docker engine creates the parent ./data as root, and on a persistent
#    self-hosted runner that root-owned directory then breaks actions/checkout's
#    `git clean -ffdx` (see the publish run failure on 2026-12-05).
# ------------------------------------------------------------------------------
compose_suites=(
    docker_lifecycle_smoke.sh
    toolchains_smoke.sh
    developer_tools_smoke.sh
    claude_session_smoke.sh
    host_integration_smoke.sh
    compose_contract_smoke.sh
)
mount_vars=(
    HOLYCLAUDER_WORKSPACE
    HOLYCLAUDER_CLAUDE_DIR
    HOLYCLAUDER_TERMINAL_STATE
    HOLYCLAUDER_GH_CONFIG_DIR
    HOLYCLAUDER_GLAB_CONFIG_DIR
    HOLYCLAUDER_BDATA_CONFIG_DIR
    HOLYCLAUDER_BROWSER_PROFILE_DIR
)
for suite in "${compose_suites[@]}"; do
    suite_path="$REPO_ROOT/tests/$suite"
    if [ ! -f "$suite_path" ]; then
        OUTPUT="missing suite: $suite_path"
        fail "compose suite exists: $suite"
        continue
    fi
    missing=()
    for var in "${mount_vars[@]}"; do
        grep -Fq "$var" "$suite_path" || missing+=("$var")
    done
    if [ "${#missing[@]}" -eq 0 ]; then
        pass "compose suite overrides every bind-mount root: $suite"
    else
        OUTPUT="missing in $suite: ${missing[*]}"
        fail "compose suite overrides every bind-mount root: $suite"
    fi
done

# ------------------------------------------------------------------------------
# 6. The image contract fails closed on the managed rules file's mode *and*
#    owner. A root-owned COPY at mode 0644 is the intended state; a drifted
#    owner would let the runtime user rewrite the managed policy.
# ------------------------------------------------------------------------------
if grep -Fq "stat -c '%a' /etc/claude-code/CLAUDE.md" "$GATE" \
    && grep -Fq "stat -c '%U:%G' /etc/claude-code/CLAUDE.md" "$GATE" \
    && grep -Fq '"root:root"' "$GATE"; then
    pass "managed rules check asserts root:root mode 0644"
else
    OUTPUT="release-verify.sh does not assert /etc/claude-code/CLAUDE.md ownership"
    fail "managed rules check asserts root:root mode 0644"
fi

# ------------------------------------------------------------------------------
# 7. The browser surface is part of the gate contract: the built-image smoke
#    suite runs in order, and the extra checks assert auth + WebSocket + CDP
#    loopback, not merely that a port is bound.
# ------------------------------------------------------------------------------
if grep -Fq "browser_smoke.sh" "$GATE" \
    && grep -Fq "check_browser_surface" "$GATE" \
    && grep -Fq "browser.websocket" "$GATE" \
    && grep -Fq "browser.cdp" "$GATE"; then
    pass "release gate wires browser smoke + auth/WebSocket/CDP checks"
else
    OUTPUT="release-verify.sh is missing the browser surface gate contract"
    fail "release gate wires browser smoke + auth/WebSocket/CDP checks"
fi

# The browser surface must stay reachable through the router, so the gate
# asserts a 401 unauthenticated and a 200 authenticated noVNC response.
if grep -Fq "unauth=401 auth=200" "$GATE" \
    && grep -Fq "9222" "$GATE"; then
    pass "browser gate asserts 401/200 auth and CDP 9222 loopback"
else
    OUTPUT="release-verify.sh browser gate does not assert 401/200 and CDP 9222"
    fail "browser gate asserts 401/200 auth and CDP 9222 loopback"
fi

# Client-side scaling and the text clipboard panel are documented product
# contracts, so the gate asserts both on the served noVNC client.
if grep -Fq "browser.scaling" "$GATE" \
    && grep -Fq "resize=scale" "$GATE" \
    && grep -Fq "browser.clipboard" "$GATE" \
    && grep -Fq "noVNC_clipboard_text" "$GATE"; then
    pass "release gate asserts client-side scaling and the text clipboard panel"
else
    OUTPUT="release-verify.sh is missing the scaling/clipboard gate contract"
    fail "release gate asserts client-side scaling and the text clipboard panel"
fi

# The browser profile and workspace downloads are part of the gate contract:
# the profile mount root stays 0700, and Chromium's Preferences are asserted to
# default downloads into the workspace path the Files route serves.
if grep -Fq "check_browser_profile_and_downloads" "$GATE" \
    && grep -Fq "browser.profile-mode" "$GATE" \
    && grep -Fq "browser.downloads" "$GATE" \
    && grep -Fq "download.default_directory" "$GATE" \
    && grep -Fq "/workspace/.downloads" "$GATE"; then
    pass "release gate asserts 0700 profile mount and workspace downloads"
else
    OUTPUT="release-verify.sh is missing the persistent-profile/download contract"
    fail "release gate asserts 0700 profile mount and workspace downloads"
fi

# The image contract asserts the browser packages/binaries, the bundled noVNC
# client, and the s6 terminal-browser service (type/run, runs as dev, bundled).
if grep -Fq "check_browser_image_contract" "$GATE" \
    && grep -Fq "browser.image" "$GATE" \
    && grep -Fq "terminal-browser" "$GATE" \
    && grep -Fq "s6-setuidgid dev" "$GATE" \
    && grep -Fq "xdpyinfo" "$GATE" \
    && grep -Fq "no baked profile state" "$GATE"; then
    pass "release gate asserts browser binaries, noVNC, and the s6 service"
else
    OUTPUT="release-verify.sh is missing the browser image/s6 contract"
    fail "release gate asserts browser binaries, noVNC, and the s6 service"
fi

# ------------------------------------------------------------------------------
# 8. Every hardened check is actually wired into a gate entrypoint. Defined but
#    never called checks would pass this file without protecting a release.
# ------------------------------------------------------------------------------
image_checks_body="$(function_body run_image_checks)"
extra_checks_body="$(function_body run_extra_checks)"
main_body="$(function_body main)"
secrets_body="$(function_body check_secrets)"
residue_body="$(function_body check_residue)"
image_contract_body="$(function_body check_browser_image_contract)"
uncalled=()
grep -Fq "run_image_checks" <<<"$main_body" \
    || uncalled+=("run_image_checks (main)")
grep -Fq "run_extra_checks" <<<"$main_body" \
    || uncalled+=("run_extra_checks (main)")
grep -Fq "check_secrets" <<<"$image_checks_body" \
    || uncalled+=("check_secrets (run_image_checks)")
grep -Fq "check_browser_image_contract" <<<"$image_checks_body" \
    || uncalled+=("check_browser_image_contract (run_image_checks)")
grep -Fq "check_internal_ports" <<<"$extra_checks_body" \
    || uncalled+=("check_internal_ports (run_extra_checks)")
grep -Fq "check_browser_surface" <<<"$extra_checks_body" \
    || uncalled+=("check_browser_surface (run_extra_checks)")
if [ "${#uncalled[@]}" -eq 0 ]; then
    pass "gate entrypoints invoke every hardened check"
else
    OUTPUT="uncalled gate checks: ${uncalled[*]}"
    fail "gate entrypoints invoke every hardened check"
fi

if grep -Fq "[release-verify] PASS: all suites and extra checks passed" "$GATE"; then
    pass "gate prints the final PASS summary"
else
    OUTPUT="release-verify.sh has no final PASS summary line"
    fail "gate prints the final PASS summary"
fi

# ------------------------------------------------------------------------------
# 9. Regression guards for the audit fixes: 5900/6080 loopback, the OCI version
#    label, and a privileged /root probe that is not vacuous under `-u dev`.
# ------------------------------------------------------------------------------
if grep -Fq "for loopback_port in 5900 6080; do" "$GATE" \
    && grep -Fq "browser.loopback" "$GATE" \
    && grep -Fq '127\\.0\\.0\\.1:${loopback_port}' "$GATE" \
    && grep -Fq '\\[::\\]):${loopback_port}' "$GATE"; then
    pass "release gate asserts 5900/6080 loopback-only"
else
    OUTPUT="release-verify.sh is missing the 5900/6080 loopback assertion"
    fail "release gate asserts 5900/6080 loopback-only"
fi

if grep -Fq "org.opencontainers.image.version" "$GATE" \
    && grep -Fq "browser.image.version" "$GATE" \
    && grep -Fq 'tr -d' "$GATE"; then
    pass "release gate asserts the OCI version label against VERSION"
else
    OUTPUT="release-verify.sh does not assert org.opencontainers.image.version"
    fail "release gate asserts the OCI version label against VERSION"
fi

if grep -Fq "image_exec_root" <<<"$secrets_body" \
    && grep -Fq "image_exec_root" <<<"$residue_body" \
    && grep -Fq "image_exec_root" <<<"$image_contract_body" \
    && grep -Fq -- "-u 0 -e HOME=/root" "$GATE" \
    && grep -Fq "/root/.config" <<<"$secrets_body" \
    && grep -Fq "/root/.gemini" <<<"$residue_body" \
    && grep -Fq "/root/.config" <<<"$image_contract_body"; then
    pass "release gate inspects /root as root instead of vacuously as dev"
else
    OUTPUT="release-verify.sh still checks /root with the unreadable dev user"
    fail "release gate inspects /root as root instead of vacuously as dev"
fi

# ------------------------------------------------------------------------------
# Summary.
# ------------------------------------------------------------------------------
printf '\n[release-verify-unit] %s passed, %s failed\n' "$PASSES" "$FAILURES"
[ "$FAILURES" -eq 0 ] || exit 1
exit 0
