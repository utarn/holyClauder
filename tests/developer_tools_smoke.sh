#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — developer CLI, Chromium/Playwright, and package smoke check
#
# Starts the already-built image via Compose (plus a throwaway TTYD_PASSWORD)
# and asserts, as the non-root `dev` user:
#   - every developer CLI is on PATH in non-login and login shells
#   - gh/glab/bdata, ripgrep/fd/bat/fzf/tmux report their versions
#   - psql/redis-cli/sqlite3/mysql load their version and help output
#   - Chromium launches headless and is driven by Node and Python Playwright
#   - Xvfb/x11vnc/noVNC/websockify/openbox/xdotool are installed for the
#     remote browser, with vnc.html served at the noVNC web root
#   - PDF/signature/MS Office tools and Python modules are present and usable
#   - media extras (pandoc/ffmpeg/libvips/marp/ImageMagick) remain absent
#
# Build the image first, then run with a 4-vCPU cap:
#   taskset -c 0-3 docker buildx build --platform linux/amd64 \
#     --resource cpu-quota=400000 --resource cpu-period=100000 \
#     --load -t holyclauder:local .
#   taskset -c 0-3 tests/developer_tools_smoke.sh
#
# Every container, network, and temporary directory created here is removed.
# ==============================================================================
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${HOLYCLAUDER_COMPOSE_FILE:-$REPO_ROOT/docker-compose.yml}"
PROJECT="${HOLYCLAUDER_SMOKE_PROJECT:-holyclauder-devtools-$$}"
PORT="${HOLYCLAUDER_SMOKE_PORT:-17683}"
PASSWORD="${HOLYCLAUDER_SMOKE_PASSWORD:-smoke-$(date +%s)-$$-$$}"
TIMEOUT="${HOLYCLAUDER_SMOKE_TIMEOUT:-300}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"
IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
SERVICE="holyclauder"
# CLI state (gh/glab/bdata) goes to a container-only home so the test never
# writes root/other-UID-owned files into the bind-mounted state directories.
DEVTOOLS_HOME="/tmp/hc-devtools-home"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-devtools.XXXXXX")"
WORKSPACE_DIR="$TMP_ROOT/workspace"
AGENT_DIR="$TMP_ROOT/agent"
TERMINAL_DIR="$TMP_ROOT/terminal"
GH_DIR="$TMP_ROOT/gh"
GLAB_DIR="$TMP_ROOT/glab"
BDATA_DIR="$TMP_ROOT/bdata"
BROWSER_DIR="$TMP_ROOT/browser"
CONTAINER_ID=""
mkdir -p "$WORKSPACE_DIR" "$AGENT_DIR" "$TERMINAL_DIR" \
    "$GH_DIR" "$GLAB_DIR" "$BDATA_DIR" "$BROWSER_DIR"

export TTYD_PASSWORD="$PASSWORD"
# Match the container's dev user to the host user so bind-mounted state written
# by the test is host-owned and cleans up without permission errors.
export PUID="${PUID:-$(id -u)}"
export PGID="${PGID:-$(id -g)}"
export HOLYCLAUDER_TERMINAL_PORT="$PORT"
export HOLYCLAUDER_WORKSPACE="$WORKSPACE_DIR"
export HOLYCLAUDER_CLAUDE_DIR="$AGENT_DIR"
export HOLYCLAUDER_TERMINAL_STATE="$TERMINAL_DIR"
export HOLYCLAUDER_GH_CONFIG_DIR="$GH_DIR"
export HOLYCLAUDER_GLAB_CONFIG_DIR="$GLAB_DIR"
export HOLYCLAUDER_BDATA_CONFIG_DIR="$BDATA_DIR"
export HOLYCLAUDER_BROWSER_PROFILE_DIR="$BROWSER_DIR"
# This suite only inspects installed binaries; do not spend CPU on Chromium.
export HOLYCLAUDER_BROWSER_ENABLED=0
export HOLYCLAUDER_BROWSER_PORT="${HOLYCLAUDER_SMOKE_BROWSER_PORT:-17696}"
export HOLYCLAUDER_CONTAINER_NAME="holyclauder-devtools-$$"
export HOLYCLAUDER_IMAGE="$IMAGE"
export COMPOSE_PROJECT_NAME="$PROJECT"

run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

compose() {
    run_capped docker compose -p "$PROJECT" -f "$COMPOSE_FILE" "$@"
}

dev_exec() {
    compose exec -T -u dev \
        -e HOME="$DEVTOOLS_HOME" \
        -e XDG_CONFIG_HOME="$DEVTOOLS_HOME/.config" \
        -e XDG_STATE_HOME="$DEVTOOLS_HOME/.local/state" \
        "$SERVICE" "$@"
}

fail() {
    printf '[devtools] FAIL: %s\n' "$*" >&2
    printf '[devtools] --- docker compose logs ---\n' >&2
    compose logs --no-color --tail 100 >&2 || true
    exit 1
}

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [ -n "$CONTAINER_ID" ]; then
        docker rm -f "$CONTAINER_ID" >/dev/null 2>&1 || true
    fi
    compose down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$TMP_ROOT"
    exit "$status"
}
trap cleanup EXIT

check_exact() {
    # $1 = label, $2 = expected, $3 = actual
    printf '[devtools] %-20s %s\n' "$1" "$3"
    [ "$3" = "$2" ] || fail "$1 expected '$2', got '$3'"
}

check_contains() {
    # $1 = label, $2 = expected substring, $3 = actual
    printf '[devtools] %-20s %s\n' "$1" "$3"
    case "$3" in
        *"$2"*) ;;
        *) fail "$1 expected to contain '$2', got '$3'" ;;
    esac
}

check_nonempty() {
    # $1 = label, $2 = actual
    printf '[devtools] %-20s %s\n' "$1" "$2"
    [ -n "$2" ] || fail "$1 returned nothing"
}

docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || fail "image '$IMAGE' not found; build it first (see tests/developer_tools_smoke.sh header)"

printf '[devtools] starting %s (project=%s port=%s)\n' "$IMAGE" "$PROJECT" "$PORT"
compose up -d --no-build

CONTAINER_ID="$(compose ps -q "$SERVICE")"
[ -n "$CONTAINER_ID" ] || fail "compose did not start a container"

URL="http://127.0.0.1:${PORT}/"
deadline=$((SECONDS + TIMEOUT))
while :; do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$URL" || true)"
    if [ "$code" = "401" ] || [ "$code" = "403" ]; then
        break
    fi
    running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER_ID" 2>/dev/null || echo false)"
    [ "$running" = "true" ] || fail "container exited before the terminal responded"
    [ "$SECONDS" -lt "$deadline" ] || fail "terminal did not respond within ${TIMEOUT}s (last HTTP ${code:-none})"
    sleep 2
done
printf '[devtools] terminal is up (HTTP %s unauthenticated)\n' "$code"

dev_exec mkdir -p "$DEVTOOLS_HOME/.config" "$DEVTOOLS_HOME/.local/state" \
    || fail "could not prepare the container-only CLI home"

# ---------- Identity and PATH ----------
who="$(dev_exec whoami | tr -d '\r')"
[ "$who" = "dev" ] || fail "whoami is '$who', expected 'dev'"
printf '[devtools] %-20s %s\n' "whoami" "$who"

PATHTools="docker gh glab bdata brightdata rg fd bat fzf tmux psql redis-cli sqlite3 mysql node npm pnpm playwright chromium ssh sshd scp sftp Xvfb x11vnc websockify openbox xdotool pdftotext pdfinfo pdfimages pdfsig qpdf mutool gpg openssl catdoc xls2csv catppt docx2txt xlsx2csv odt2txt"
MonitoringTools="htop btop iotop sar ncdu lsof strace iftop nethogs pstree lspci lsusb sensors smartctl nvme netstat ip ss ping dig nslookup mtr tcpdump perf"
# shellcheck disable=SC2016
dev_exec bash -c "for cmd in $PATHTools $MonitoringTools; do command -v \"\$cmd\" >/dev/null || { echo \"missing \$cmd\" >&2; exit 1; }; done" \
    || fail "one or more developer commands are missing from the non-login PATH"
# shellcheck disable=SC2016
dev_exec bash -lc "for cmd in $PATHTools $MonitoringTools; do command -v \"\$cmd\" >/dev/null || { echo \"missing \$cmd\" >&2; exit 1; }; done" \
    || fail "one or more developer commands are missing from the login PATH"

alias_line="$(dev_exec bash -lc 'alias claudey' | tr -d '\r')"
[ "$alias_line" = "alias claudey='claude --dangerously-skip-permissions'" ] \
    || fail "login shell claudey alias is '${alias_line}', expected claude --dangerously-skip-permissions"
printf '[devtools] %-20s %s\n' "claudey alias" "$alias_line"

# ---------- Versions ----------
check_contains "docker --version" "29.10.1" "$(dev_exec docker --version | head -n 1 | tr -d '\r')"
check_contains "docker compose" "5.8.1" "$(dev_exec docker compose version | head -n 1 | tr -d '\r')"
check_contains "docker buildx" "0.39.1" "$(dev_exec docker buildx version | head -n 1 | tr -d '\r')"
check_contains "gh --version" "2.106.1" "$(dev_exec gh --version | head -n 1 | tr -d '\r')"
check_contains "glab --version" "1.135.0" "$(dev_exec glab --version | head -n 1 | tr -d '\r')"
check_nonempty "bdata --version" "$(dev_exec bdata --version | tr -d '\r')"
check_nonempty "brightdata --version" "$(dev_exec brightdata --version | tr -d '\r')"
check_contains "rg --version" "ripgrep" "$(dev_exec rg --version | head -n 1 | tr -d '\r')"
check_contains "fd --version" "fd" "$(dev_exec fd --version | tr -d '\r')"
check_contains "bat --version" "bat" "$(dev_exec bat --version | head -n 1 | tr -d '\r')"
check_contains "fzf --version" "0.75.0" "$(dev_exec fzf --version | tr -d '\r')"
check_contains "tmux -V" "tmux" "$(dev_exec tmux -V | tr -d '\r')"
check_exact "node --version" "v26.14.0" "$(dev_exec node --version | tr -d '\r')"
check_contains "playwright --version" "1.65.2" "$(dev_exec playwright --version | tr -d '\r')"
# pnpm 12 installs a shebang-less shim that the kernel rejects with ENOEXEC
# unless a shell retries it; the runtime always reaches it through bash -l.
check_contains "pnpm --version" "12.16.1" "$(dev_exec bash -lc 'pnpm --version' | tr -d '\r')"
check_contains "ssh -V" "OpenSSH" "$(dev_exec ssh -V 2>&1 | head -n 1 | tr -d '\r')"
check_contains "sshd -V" "OpenSSH" "$(dev_exec sshd -V 2>&1 | head -n 1 | tr -d '\r')"
check_contains "pdfinfo -v" "pdfinfo version" "$(dev_exec pdfinfo -v 2>&1 | head -n 1 | tr -d '\r')"
check_contains "qpdf --version" "qpdf version" "$(dev_exec qpdf --version | head -n 1 | tr -d '\r')"
check_contains "mutool -v" "mutool version" "$(dev_exec mutool -v 2>&1 | head -n 1 | tr -d '\r')"
check_contains "gpg --version" "GnuPG" "$(dev_exec gpg --version | head -n 1 | tr -d '\r')"
check_contains "openssl version" "OpenSSL" "$(dev_exec openssl version | head -n 1 | tr -d '\r')"

# ---------- SSH server ----------
ssh_listen="$(dev_exec sh -c 'ss -ltn 2>/dev/null | grep -E ":22[[:space:]]" || true' | tr -d '\r')"
[ -n "$ssh_listen" ] || fail "sshd is not listening on container port 22"
printf '[devtools] %-20s %s\n' "sshd listen" "$ssh_listen"
# Compose publishes SSH on loopback; the host port defaults to 2222 but is
# overridable so release verification can use a temporary port.
ssh_host_port="${HOLYCLAUDER_SSH_PORT:-2222}"
ssh_mapping="$(docker port "$CONTAINER_ID" 22/tcp 2>/dev/null || true)"
if [ "$ssh_mapping" != "127.0.0.1:${ssh_host_port}" ]; then
    fail "SSH must be published on 127.0.0.1:${ssh_host_port}, got ${ssh_mapping:-none}"
fi
printf '[devtools] %-20s %s\n' "sshd host mapping" "$ssh_mapping"

# ---------- Database clients ----------
check_contains "psql --version" "(PostgreSQL) 19." "$(dev_exec psql --version | tr -d '\r')"
check_contains "redis-cli --version" "redis-cli" "$(dev_exec redis-cli --version | tr -d '\r')"
check_nonempty "sqlite3 --version" "$(dev_exec sqlite3 --version | tr -d '\r')"
check_nonempty "mysql --version" "$(dev_exec mysql --version | tr -d '\r')"

# The clients must load their help output, not just report a version.
dev_exec psql --help >/dev/null || fail "psql --help failed"
dev_exec redis-cli --help >/dev/null || fail "redis-cli --help failed"
dev_exec sqlite3 :memory: '.help' >/dev/null || fail "sqlite3 .help failed"
dev_exec mysql --help >/dev/null || fail "mysql --help failed"
printf '[devtools] %-20s %s\n' "database help" "psql/redis-cli/sqlite3/mysql OK"

# ---------- Chromium ----------
check_contains "chromium --version" "Chromium 156.0.8078.149" "$(dev_exec chromium --version | tr -d '\r')"
dev_exec test -r /usr/lib/chromium/chromium || fail "dev cannot read /usr/lib/chromium/chromium"
dev_exec test -x /usr/lib/chromium/chromium || fail "dev cannot execute /usr/lib/chromium/chromium"
printf '[devtools] %-20s %s\n' "in-container env" \
    "$(dev_exec printenv CHROME_PATH NODE_PATH | tr '\n' ' ' | tr -d '\r')"
[ "$(dev_exec printenv CHROME_PATH | tr -d '\r')" = "/usr/bin/chromium" ] \
    || fail "CHROME_PATH is not /usr/bin/chromium"

# ---------- Remote browser stack (noVNC/Xvfb/x11vnc/openbox) ----------
for cmd in Xvfb x11vnc websockify openbox xdotool; do
    dev_exec bash -c "command -v $cmd >/dev/null 2>&1" \
        || fail "remote-browser command '$cmd' is missing"
done
printf '[devtools] %-20s %s\n' "browser stack" "Xvfb/x11vnc/websockify/openbox/xdotool on PATH"
check_contains "x11vnc -version" "x11vnc" "$(dev_exec x11vnc -version 2>&1 | head -n 1 | tr -d '\r')"
check_contains "openbox --version" "Openbox" "$(dev_exec openbox --version | head -n 1 | tr -d '\r')"
check_contains "xdotool --version" "xdotool version" "$(dev_exec xdotool --version | tr -d '\r')"
dev_exec test -f /usr/share/novnc/vnc.html || fail "noVNC vnc.html is missing"
dev_exec test -f /usr/share/novnc/index.html || fail "noVNC index.html is missing"
dev_exec grep -Fq 'vnc.html?autoconnect=1' /usr/share/novnc/index.html \
    || fail "noVNC index.html does not auto-connect to vnc.html"
printf '[devtools] %-20s %s\n' "noVNC web root" "auto-connecting vnc.html at /"
[ "$(dev_exec printenv NODE_PATH | tr -d '\r')" = "/usr/local/lib/node_modules" ] \
    || fail "NODE_PATH is not /usr/local/lib/node_modules"

# ---------- Node Playwright headless ----------
compose exec -T -u dev -e HOME="$DEVTOOLS_HOME" "$SERVICE" tee /tmp/hc-playwright-node.cjs >/dev/null <<'NODE'
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({
    executablePath: '/usr/bin/chromium',
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
  const page = await browser.newPage();
  await page.setContent('<html><body><h1>HolyClauder</h1></body></html>');
  const text = await page.textContent('h1');
  await browser.close();
  if (text !== 'HolyClauder') {
    throw new Error(`unexpected text: ${text}`);
  }
  console.log(`node-playwright-ok:${text}`);
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
NODE

node_playwright_out="$(
    compose exec -T -u dev -e HOME="$DEVTOOLS_HOME" \
        -e NODE_PATH=/usr/local/lib/node_modules \
        "$SERVICE" node /tmp/hc-playwright-node.cjs 2>&1 | tr -d '\r'
)"
printf '[devtools] %-20s %s\n' "node playwright" "$node_playwright_out"
printf '%s\n' "$node_playwright_out" | grep -q 'node-playwright-ok:HolyClauder' \
    || fail "Node Playwright headless test failed"

# ---------- Python Playwright headless ----------
compose exec -T -u dev -e HOME="$DEVTOOLS_HOME" "$SERVICE" tee /tmp/hc-playwright-python.py >/dev/null <<'PY'
from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        executable_path="/usr/bin/chromium",
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    page = browser.new_page()
    page.set_content("<html><body><h1>HolyClauder</h1></body></html>")
    text = page.text_content("h1")
    browser.close()

assert text == "HolyClauder", text
print(f"python-playwright-ok:{text}")
PY

python_playwright_out="$(dev_exec python3 /tmp/hc-playwright-python.py 2>&1 | tr -d '\r')"
printf '[devtools] %-20s %s\n' "python playwright" "$python_playwright_out"
printf '%s\n' "$python_playwright_out" | grep -q 'python-playwright-ok:HolyClauder' \
    || fail "Python Playwright headless test failed"

dev_exec rm -f /tmp/hc-playwright-node.cjs /tmp/hc-playwright-python.py || true

# ---------- Document tooling: PDF, signatures, Office readers ----------
for cmd in pdftotext pdfinfo pdfimages pdfsig qpdf mutool gpg openssl \
           catdoc xls2csv catppt docx2txt xlsx2csv odt2txt; do
    dev_exec bash -c "command -v $cmd >/dev/null 2>&1" \
        || fail "document command '$cmd' is missing"
done
printf '[devtools] %-20s %s\n' "document commands" "pdf/office tools on PATH"

python_modules_out="$(dev_exec python3 -c 'import pypdf, PyPDF2, pdfminer, openpyxl, docx, xlrd, olefile, xlsxwriter, odf, msoffcrypto; print("document-python:ok")' 2>&1 | tr -d '\r')"
printf '[devtools] %-20s %s\n' "document python" "$python_modules_out"
printf '%s\n' "$python_modules_out" | grep -q 'document-python:ok' \
    || fail "a required PDF/Office Python module is not importable"

dev_exec python3 - <<'PY'
from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter

document = Document()
document.add_paragraph("HolyClauder docx")
document.save("/tmp/hc-devtools.docx")

workbook = Workbook()
workbook.active["A1"] = "HolyClauder xlsx"
workbook.save("/tmp/hc-devtools.xlsx")

writer = PdfWriter()
writer.add_blank_page(width=200, height=200)
with open("/tmp/hc-devtools.pdf", "wb") as handle:
    writer.write(handle)
PY

check_contains "docx2txt" "HolyClauder docx" "$(dev_exec docx2txt /tmp/hc-devtools.docx - | tr -d '\r')"
check_contains "xlsx2csv" "HolyClauder xlsx" "$(dev_exec xlsx2csv /tmp/hc-devtools.xlsx | tr -d '\r')"
check_contains "qpdf --check" "No syntax or stream encoding errors found" \
    "$(dev_exec qpdf --check /tmp/hc-devtools.pdf 2>&1 | tr -d '\r')"
check_contains "mutool info" "Pages: 1" \
    "$(dev_exec mutool info /tmp/hc-devtools.pdf 2>&1 | tr -d '\r')"
check_contains "pdfsig" "does not contain any signatures" \
    "$(dev_exec pdfsig /tmp/hc-devtools.pdf 2>&1 | tr -d '\r')"
dev_exec pdftotext /tmp/hc-devtools.pdf - >/dev/null || fail "pdftotext failed"
dev_exec rm -f /tmp/hc-devtools.docx /tmp/hc-devtools.xlsx /tmp/hc-devtools.pdf || true
printf '[devtools] %-20s %s\n' "document round-trip" "docx/xlsx/PDF readers OK"

# ---------- Negative checks: no media/imaging extras ----------
for cmd in pandoc ffmpeg vips marp; do
    if dev_exec bash -c "command -v $cmd >/dev/null 2>&1"; then
        fail "excluded command '$cmd' is present"
    fi
done
for pkg in pandoc ffmpeg libvips42 libvips-dev imagemagick; do
    if dev_exec bash -c "dpkg-query -W -f='\${Status}' $pkg 2>/dev/null | grep -q 'install ok installed'"; then
        fail "excluded package '$pkg' is installed"
    fi
done
if dev_exec bash -c 'ldconfig -p | grep -q libvips'; then
    fail "libvips is present in the shared library cache"
fi

excluded_python_out="$(dev_exec python3 -c 'import importlib.util; forbidden = ["reportlab", "weasyprint", "cairosvg", "fpdf", "fitz", "img2pdf", "matplotlib", "seaborn", "pptx"]; present = [name for name in forbidden if importlib.util.find_spec(name) is not None]; print("excluded-python:" + (",".join(present) if present else "none")); raise SystemExit(1 if present else 0)' 2>&1 | tr -d '\r')"
printf '[devtools] %-20s %s\n' "excluded python" "$excluded_python_out"
printf '%s\n' "$excluded_python_out" | grep -q 'excluded-python:none' \
    || fail "an excluded Python module is importable"
printf '[devtools] %-20s %s\n' "excluded commands" "pandoc/ffmpeg/vips/marp absent"

printf '[devtools] PASS: gh=2.106.1 glab=1.135.0 chromium=156.0.8078.149 playwright=1.65.2 (node+python)\n'
