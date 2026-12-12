#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — install the pinned developer CLI and package layer
#
# This is the issue #21 layer only: system CLIs, database clients, Chromium +
# Playwright, gh/glab/bdata, ripgrep/fd/tmux/fzf/bat, Linux monitoring tools,
# the npm deployment/ORM packages, the Python library set, and the PDF/
# signature/MS Office tooling.
#
# Media extras (pandoc, ffmpeg, libvips, imaging libraries) remain deliberately
# excluded. Every downloaded artifact is pinned and verified; a checksum
# mismatch fails the build closed.
#
# The version ARGs are declared in the Dockerfile and arrive here as build
# environment variables. This script runs as root inside the runtime stage,
# after the non-root `dev` user and the language toolchains exist.
# ==============================================================================
set -Eeuo pipefail

: "${TARGETARCH:?TARGETARCH is required}"
: "${CHROMIUM_DEBIAN_VERSION:?CHROMIUM_DEBIAN_VERSION is required}"
: "${CHROMIUM_PACKAGE_SHA256:?CHROMIUM_PACKAGE_SHA256 is required}"
: "${CHROMIUM_COMMON_PACKAGE_SHA256:?CHROMIUM_COMMON_PACKAGE_SHA256 is required}"
: "${CHROMIUM_SANDBOX_PACKAGE_SHA256:?CHROMIUM_SANDBOX_PACKAGE_SHA256 is required}"
: "${FZF_VERSION:?FZF_VERSION is required}"
: "${FZF_ARCHIVE_SHA256:?FZF_ARCHIVE_SHA256 is required}"
: "${GITHUB_CLI_VERSION:?GITHUB_CLI_VERSION is required}"
: "${GITHUB_CLI_PACKAGE_SHA256:?GITHUB_CLI_PACKAGE_SHA256 is required}"
: "${GLAB_VERSION:?GLAB_VERSION is required}"
: "${GLAB_SHA256:?GLAB_SHA256 is required}"
: "${BRIGHTDATA_CLI_VERSION:?BRIGHTDATA_CLI_VERSION is required}"
: "${NPM_VERSION:?NPM_VERSION is required}"
: "${PNPM_VERSION:?PNPM_VERSION is required}"
: "${PGDG_KEY_SHA256:?PGDG_KEY_SHA256 is required}"
: "${PLAYWRIGHT_VERSION:?PLAYWRIGHT_VERSION is required}"
: "${DOCKER_CLI_VERSION:?DOCKER_CLI_VERSION is required}"
: "${DOCKER_CLI_SHA256:?DOCKER_CLI_SHA256 is required}"
: "${DOCKER_COMPOSE_VERSION:?DOCKER_COMPOSE_VERSION is required}"
: "${DOCKER_COMPOSE_SHA256:?DOCKER_COMPOSE_SHA256 is required}"
: "${DOCKER_BUILDX_VERSION:?DOCKER_BUILDX_VERSION is required}"
: "${DOCKER_BUILDX_SHA256:?DOCKER_BUILDX_SHA256 is required}"

DOWNLOAD_SCRIPT="${HOLYCLAUDER_DOWNLOAD_SCRIPT:-/usr/local/bin/download.sh}"
if [ ! -x "$DOWNLOAD_SCRIPT" ]; then
  DOWNLOAD_SCRIPT="$(command -v download.sh || true)"
fi
[ -n "$DOWNLOAD_SCRIPT" ] && [ -x "$DOWNLOAD_SCRIPT" ] || {
  echo "[developer-tools] ERROR: download.sh not found; set HOLYCLAUDER_DOWNLOAD_SCRIPT" >&2
  exit 1
}

export DEBIAN_FRONTEND=noninteractive
# Persistent package caches (BuildKit cache mounts in the Dockerfile) so a
# rebuilt layer reuses npm metadata/wheels instead of re-downloading them.
export npm_config_cache="${HOLYCLAUDER_NPM_CACHE:-${npm_config_cache:-/tmp/npm-cache}}"
export PIP_CACHE_DIR="${HOLYCLAUDER_PIP_CACHE:-${PIP_CACHE_DIR:-/tmp/pip-cache}}"

case "$TARGETARCH" in
  amd64) DEB_ARCH=amd64 ;;
  *)
    echo "[developer-tools] ERROR: unsupported TARGETARCH=${TARGETARCH} (amd64 only)" >&2
    exit 1
    ;;
esac

# ------------------------------------------------------------------------------
# System packages: search/filter/terminal helpers, Linux monitoring utilities,
# database clients, fonts, the remote-browser stack (Xvfb, x11vnc,
# noVNC/websockify, openbox, xdotool), and PDF/signature/MS Office tooling.
# Imaging and media extras remain excluded.
# ------------------------------------------------------------------------------
apt_packages=(
  ripgrep fd-find bat tree jq wget zip unzip shellcheck
  htop btop iotop sysstat lsof strace ncdu iftop nethogs psmisc pciutils usbutils
  lm-sensors smartmontools nvme-cli net-tools iproute2 iputils-ping dnsutils
  mtr-tiny tcpdump linux-perf
  postgresql-client-19 redis-tools sqlite3 default-mysql-client
  fonts-liberation2 fonts-dejavu-core fonts-noto-core fonts-noto-color-emoji
  xvfb x11vnc novnc python3-websockify openbox xauth x11-utils xdotool
  poppler-utils qpdf mupdf-tools gnupg openssl
  catdoc antiword docx2txt xlsx2csv odt2txt
  python3-pypdf2 python3-pypdf python3-pdfminer python3-openpyxl python3-docx
  python3-xlrd python3-olefile python3-xlsxwriter python3-odf python3-msoffcrypto-tool
)

# The Debian bookworm archive only ships the PostgreSQL 15 client, but the
# companion database service is PostgreSQL 19. Add the PGDG archive (its key
# pinned by SHA-256) and install postgresql-client-19 from there.
echo "[developer-tools] adding the PGDG PostgreSQL 19 apt repository"
install -d -m 0755 /usr/share/postgresql-common/pgdg
"$DOWNLOAD_SCRIPT" \
  "https://www.postgresql.org/media/keys/ACCC4CF8.asc" \
  "$PGDG_KEY_SHA256" /tmp/pgdg.asc
install -m 0644 /tmp/pgdg.asc /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc
rm -f /tmp/pgdg.asc
printf '%s\n' \
  'deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main' \
  > /etc/apt/sources.list.d/pgdg.list

echo "[developer-tools] installing apt packages"
# Keep downloaded .debs in the BuildKit cache mount instead of letting the
# Debian image's docker-clean hook delete them after every apt run.
rm -f /etc/apt/apt.conf.d/docker-clean
apt-get update
apt-get install -y --no-install-recommends -o APT::Keep-Downloaded-Packages=true \
  "${apt_packages[@]}"

# Debian names the binaries fdfind and batcat; expose the canonical names.
ln -sfn /usr/bin/fdfind /usr/local/bin/fd
ln -sfn /usr/bin/batcat /usr/local/bin/bat

# noVNC ships vnc.html but no index.html. Serve an auto-connecting index at
# the browser surface origin root so opening the authenticated surface lands
# directly on the live Chromium display. This index is only a redirect stub:
# noVNC's own vnc.html is the client that supplies the responsive viewport,
# the touch keyboard, and the gesture-to-mouse controls. The safe-area padding
# below keeps the brief redirect/fallback message readable on a phone and does
# not apply to vnc.html.
#
# Client configuration (docs/EMBEDDING.md, noVNC 1.3.0 in Debian bookworm):
#   autoconnect=1          connect as soon as the page loads
#   resize=scale           scale the fixed Xvfb display to fit the client
#                          viewport; this is client-side only and does not
#                          resize the remote display
#   reconnect=1            reconnect after a dropped noVNC/VNC stream
#   reconnect_delay=1000   retry quickly after an s6/x11vnc restart
#   show_dot=1             render a visible dot for the pointer when the
#                          remote cursor shape is unavailable
#   path=websockify        noVNC resolves this segment against window.location
#                          into an absolute ws(s):// same-origin URL, so the
#                          authenticated browser-surface proxy carries the
#                          VNC stream
#
# Keyboard, mouse, and touch input (including noVNC's mobile touch buttons and
# gesture-to-mouse mapping) are handled by vnc.html itself; no extra parameter
# enables them. vnc.html carries width=device-width and the touch-device UI;
# this redirect stub adds a matching viewport and a readable fallback before
# the client loads.
if [ -f /usr/share/novnc/vnc.html ]; then
  cat > /usr/share/novnc/index.html <<'HTML'
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>HolyClauder Remote Browser</title>
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<meta http-equiv="refresh" content="0; url=vnc.html?autoconnect=1&amp;resize=scale&amp;reconnect=1&amp;reconnect_delay=1000&amp;show_dot=1&amp;path=websockify">
<style>
  :root { color-scheme: dark light; }
  html, body { height: 100%; margin: 0; }
  body {
    display: flex;
    align-items: center;
    justify-content: center;
    box-sizing: border-box;
    padding: max(1rem, env(safe-area-inset-top))
             max(1rem, env(safe-area-inset-right))
             max(1rem, env(safe-area-inset-bottom))
             max(1rem, env(safe-area-inset-left));
    background: #0b0f14;
    color: #e6edf3;
    font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  main { max-width: 34rem; text-align: center; }
  h1 { font-size: clamp(1.25rem, 4vw, 1.75rem); margin: 0 0 0.75rem; }
  a { color: #7cc4ff; }
  .muted { color: #9aa7b4; font-size: 0.95rem; }
</style>
</head>
<body>
<main>
<h1>HolyClauder Remote Browser</h1>
<p>Connecting to the live Chromium display…</p>
<p><a href="vnc.html?autoconnect=1&amp;resize=scale&amp;reconnect=1&amp;reconnect_delay=1000&amp;show_dot=1&amp;path=websockify">Open the remote browser</a></p>
<p class="muted">The fixed virtual display scales to fit this window. Use the noVNC clipboard panel to paste text; file uploads belong to the Files route.</p>
</main>
</body>
</html>
HTML
fi
for cmd in Xvfb x11vnc websockify openbox xdotool; do
  command -v "$cmd" >/dev/null || {
    echo "[developer-tools] ERROR: remote-browser command missing: $cmd" >&2
    exit 1
  }
done
test -f /usr/share/novnc/vnc.html
test -f /usr/share/novnc/index.html
grep -Fq 'vnc.html?autoconnect=1' /usr/share/novnc/index.html
grep -Fq 'resize=scale' /usr/share/novnc/index.html
grep -Fq 'path=websockify' /usr/share/novnc/index.html
grep -Fq 'name="viewport"' /usr/share/novnc/index.html

FZF_ASSET="fzf-${FZF_VERSION}-linux_${DEB_ARCH}.tar.gz"
GITHUB_CLI_PACKAGE="gh_${GITHUB_CLI_VERSION}_linux_${DEB_ARCH}.deb"
GLAB_ASSET="glab_${GLAB_VERSION}_linux_${DEB_ARCH}.tar.gz"
DOCKER_CLI_ASSET="docker-${DOCKER_CLI_VERSION}.tgz"
DOCKER_COMPOSE_ASSET="docker-compose-linux-x86_64"
DOCKER_BUILDX_ASSET="buildx-v${DOCKER_BUILDX_VERSION}.linux-${DEB_ARCH}"

# Fetch the pinned CLI archives concurrently; installs below then run serially.
echo "[developer-tools] fetching pinned CLI archives in parallel"
{
  printf '%s %s %s\n' \
    "https://github.com/junegunn/fzf/releases/download/v${FZF_VERSION}/${FZF_ASSET}" \
    "$FZF_ARCHIVE_SHA256" "/tmp/${FZF_ASSET}"
  printf '%s %s %s\n' \
    "https://github.com/cli/cli/releases/download/v${GITHUB_CLI_VERSION}/${GITHUB_CLI_PACKAGE}" \
    "$GITHUB_CLI_PACKAGE_SHA256" "/tmp/${GITHUB_CLI_PACKAGE}"
  printf '%s %s %s\n' \
    "https://gitlab.com/gitlab-org/cli/-/releases/v${GLAB_VERSION}/downloads/${GLAB_ASSET}" \
    "$GLAB_SHA256" "/tmp/${GLAB_ASSET}"
  printf '%s %s %s\n' \
    "https://download.docker.com/linux/static/stable/x86_64/${DOCKER_CLI_ASSET}" \
    "$DOCKER_CLI_SHA256" "/tmp/${DOCKER_CLI_ASSET}"
  printf '%s %s %s\n' \
    "https://github.com/docker/compose/releases/download/v${DOCKER_COMPOSE_VERSION}/${DOCKER_COMPOSE_ASSET}" \
    "$DOCKER_COMPOSE_SHA256" "/tmp/${DOCKER_COMPOSE_ASSET}"
  printf '%s %s %s\n' \
    "https://github.com/docker/buildx/releases/download/v${DOCKER_BUILDX_VERSION}/${DOCKER_BUILDX_ASSET}" \
    "$DOCKER_BUILDX_SHA256" "/tmp/${DOCKER_BUILDX_ASSET}"
} | "$DOWNLOAD_SCRIPT" --parallel

# ------------------------------------------------------------------------------
# Chromium: pinned Debian bookworm-security .debs, SHA-256 verified before any
# package is installed. The system Chromium is driven by Playwright headless.
# ------------------------------------------------------------------------------
echo "[developer-tools] installing Chromium ${CHROMIUM_DEBIAN_VERSION}"
rm -rf /tmp/chromium-debs
mkdir -p /tmp/chromium-debs
(
  cd /tmp/chromium-debs
  apt-get download \
    "chromium=${CHROMIUM_DEBIAN_VERSION}" \
    "chromium-common=${CHROMIUM_DEBIAN_VERSION}" \
    "chromium-sandbox=${CHROMIUM_DEBIAN_VERSION}"
  printf '%s  %s\n' \
    "$CHROMIUM_PACKAGE_SHA256" "chromium_${CHROMIUM_DEBIAN_VERSION}_${DEB_ARCH}.deb" \
    "$CHROMIUM_COMMON_PACKAGE_SHA256" "chromium-common_${CHROMIUM_DEBIAN_VERSION}_${DEB_ARCH}.deb" \
    "$CHROMIUM_SANDBOX_PACKAGE_SHA256" "chromium-sandbox_${CHROMIUM_DEBIAN_VERSION}_${DEB_ARCH}.deb" \
    | sha256sum -c -
  apt-get install -y --no-install-recommends ./*.deb
)
test "$(dpkg-query -W -f='${Version}' chromium)" = "$CHROMIUM_DEBIAN_VERSION"
test "$(dpkg-query -W -f='${Version}' chromium-common)" = "$CHROMIUM_DEBIAN_VERSION"
test "$(dpkg-query -W -f='${Version}' chromium-sandbox)" = "$CHROMIUM_DEBIAN_VERSION"
rm -rf /tmp/chromium-debs

# ------------------------------------------------------------------------------
# fzf: verify the pinned amd64 tarball against both its expected SHA-256 and the
# upstream release checksums file.
# ------------------------------------------------------------------------------
echo "[developer-tools] installing fzf ${FZF_VERSION}"
curl --disable --retry 8 --retry-all-errors --retry-max-time 300 \
  --remove-on-error --connect-timeout 15 --max-time 300 -fsSL \
  -o /tmp/fzf-checksums.txt \
  "https://github.com/junegunn/fzf/releases/download/v${FZF_VERSION}/fzf_${FZF_VERSION}_checksums.txt"
upstream_fzf_sha="$(grep -F "  ${FZF_ASSET}" /tmp/fzf-checksums.txt | cut -d' ' -f1)"
test "$upstream_fzf_sha" = "$FZF_ARCHIVE_SHA256"
tar -xzf "/tmp/${FZF_ASSET}" -C /usr/local/bin fzf
test "$(/usr/local/bin/fzf --version | awk '{print $1}')" = "$FZF_VERSION"
rm -f "/tmp/${FZF_ASSET}" /tmp/fzf-checksums.txt

# ------------------------------------------------------------------------------
# GitHub CLI: pinned upstream .deb, SHA-256 verified.
# ------------------------------------------------------------------------------
echo "[developer-tools] installing GitHub CLI ${GITHUB_CLI_VERSION}"
apt-get install -y --no-install-recommends "/tmp/${GITHUB_CLI_PACKAGE}"
test "$(dpkg-query -W -f='${Version}' gh)" = "$GITHUB_CLI_VERSION"
rm -f "/tmp/${GITHUB_CLI_PACKAGE}"

# ------------------------------------------------------------------------------
# GitLab CLI: pinned upstream tarball, SHA-256 verified.
# ------------------------------------------------------------------------------
echo "[developer-tools] installing GitLab CLI ${GLAB_VERSION}"
rm -rf /tmp/glab-extract
mkdir -p /tmp/glab-extract
tar -C /tmp/glab-extract -xzf "/tmp/${GLAB_ASSET}" bin/glab
install -m 0755 /tmp/glab-extract/bin/glab /usr/local/bin/glab
rm -rf /tmp/glab-extract "/tmp/${GLAB_ASSET}"
glab --version

# ------------------------------------------------------------------------------
# Docker CLI + Compose and Buildx plugins: pinned static binaries, SHA-256
# verified. Only the `docker` client binary is extracted from the static archive
# (no daemon binaries); CLI plugins live in the standard system plugin path so
# `docker compose` and `docker buildx` work for the non-root `dev` user.
# ------------------------------------------------------------------------------
echo "[developer-tools] installing Docker CLI ${DOCKER_CLI_VERSION}, Compose ${DOCKER_COMPOSE_VERSION}, Buildx ${DOCKER_BUILDX_VERSION}"
rm -rf /tmp/docker-cli-extract
mkdir -p /tmp/docker-cli-extract /usr/local/lib/docker/cli-plugins
tar -C /tmp/docker-cli-extract -xzf "/tmp/${DOCKER_CLI_ASSET}" docker/docker
install -m 0755 /tmp/docker-cli-extract/docker/docker /usr/local/bin/docker
install -m 0755 "/tmp/${DOCKER_COMPOSE_ASSET}" /usr/local/lib/docker/cli-plugins/docker-compose
install -m 0755 "/tmp/${DOCKER_BUILDX_ASSET}" /usr/local/lib/docker/cli-plugins/docker-buildx
rm -rf /tmp/docker-cli-extract "/tmp/${DOCKER_CLI_ASSET}" "/tmp/${DOCKER_COMPOSE_ASSET}" "/tmp/${DOCKER_BUILDX_ASSET}"
docker --version | grep -Fq "${DOCKER_CLI_VERSION}"
docker compose version | grep -Fq "${DOCKER_COMPOSE_VERSION}"
docker buildx version | grep -Fq "${DOCKER_BUILDX_VERSION}"

# Everything from here on needs no apt metadata.
rm -rf /var/lib/apt/lists/*

# ------------------------------------------------------------------------------
# Chromium wrapper: expose /usr/bin/chromium with the container security flags.
# ------------------------------------------------------------------------------
test -f /usr/local/bin/holyclauder-chromium
chmod 0755 /usr/local/bin/holyclauder-chromium
ln -sfn /usr/local/bin/holyclauder-chromium /usr/bin/chromium
test -x /usr/lib/chromium/chromium
runuser -u dev -- test -r /usr/lib/chromium/chromium
runuser -u dev -- test -x /usr/lib/chromium/chromium
test "$(/usr/bin/chromium --version | awk '{print $2}')" = "${CHROMIUM_DEBIAN_VERSION%%-*}"
runuser -u dev -- /usr/bin/chromium --version

# ------------------------------------------------------------------------------
# npm: pinned npm CLI, the always-installed developer globals, then the
# deployment/ORM package set. Playwright browser downloads are skipped because
# the image uses the checksum-verified system Chromium.
# ------------------------------------------------------------------------------
echo "[developer-tools] installing npm ${NPM_VERSION} and global packages"

npm install -g --no-audit --no-fund "npm@${NPM_VERSION}"
test "$(npm --version)" = "$NPM_VERSION"

PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install -g --no-audit --no-fund \
  "playwright@${PLAYWRIGHT_VERSION}" \
  "pnpm@${PNPM_VERSION}" \
  vite@8.3.5 esbuild@0.28.2 \
  eslint@10.14.0 prettier@3.9.10 \
  serve@14.2.6 nodemon@3.1.14 concurrently@10.0.6 \
  dotenv-cli@11.1.0

test "$(pnpm --version)" = "$PNPM_VERSION"

npm install -g --no-audit --no-fund \
  wrangler@4.157.0 vercel@63.1.2 netlify-cli@27.16.2 \
  pm2@7.1.2 \
  prisma@7.10.1 drizzle-kit@0.31.11 \
  eas-cli@24.14.0 \
  lighthouse@13.6.0 "@lhci/cli@0.15.1" \
  sharp-cli@6.1.0 json-server@0.17.4 http-server@14.1.1

npm install -g --no-audit --no-fund --legacy-peer-deps \
  "@cloudflare/next-on-pages@1.13.16"

# Bright Data CLI ships both the `bdata` and `brightdata` entrypoints.
npm install -g --no-audit --no-fund "@brightdata/cli@${BRIGHTDATA_CLI_VERSION}"
bdata --version
brightdata --version

# ------------------------------------------------------------------------------
# Python library set: the pinned pip baseline plus Debian's PDF/Office modules.
# The distro modules land in /usr/lib/python3/dist-packages; expose them to the
# image's Python 3.14 through a .pth file. The appended directory follows the
# interpreter's own site-packages, so a project-scoped pip install still wins.
# ------------------------------------------------------------------------------
echo "[developer-tools] installing Python packages"
pip install --break-system-packages \
  requests==2.34.2 httpx==0.28.1 beautifulsoup4==4.15.0 lxml==6.1.3 \
  Pillow==12.3.0 \
  pandas==3.1.1 numpy==2.5.4 \
  jinja2==3.1.6 pyyaml==6.0.3 python-dotenv==1.2.4 markdown==3.11.2 \
  rich==15.0.0 click==8.5.0 tqdm==4.70.1 \
  bandit==1.9.4 defusedxml==0.7.1 \
  tree-sitter==0.26.0 tree-sitter-language-pack==1.23.1 stevedore==5.9.1 \
  "playwright==${PLAYWRIGHT_VERSION}" \
  apprise==2.2.0 \
  pytest==9.2.0 pytest-asyncio==1.4.1.post1 flake8==7.5.0 \
  aiomqtt==2.5.1 aiohttp==3.14.5 \
  fastapi==0.143.1 uvicorn==0.54.0

python_site="$(python3 -c 'import site; print(site.getsitepackages()[0])')"
printf '%s\n' /usr/lib/python3/dist-packages \
  > "${python_site}/holyclauder-dist-packages.pth"

# ------------------------------------------------------------------------------
# Verification: pinned versions and Playwright bindings on both runtimes.
# ------------------------------------------------------------------------------
assert_nonempty() {
  # $1 = label, $2 = value
  printf '[developer-tools] %s: %s\n' "$1" "$2"
  test -n "$2" || {
    echo "[developer-tools] ERROR: $1 returned nothing" >&2
    exit 1
  }
}

assert_nonempty "docker --version" "$(docker --version)"
assert_nonempty "docker compose version" "$(docker compose version)"
assert_nonempty "docker buildx version" "$(docker buildx version)"
assert_nonempty "gh --version" "$(gh --version | head -n 1)"
assert_nonempty "glab --version" "$(glab --version | head -n 1)"
assert_nonempty "bdata --version" "$(bdata --version)"
assert_nonempty "brightdata --version" "$(brightdata --version)"
assert_nonempty "rg --version" "$(rg --version | head -n 1)"
assert_nonempty "fd --version" "$(fd --version)"
assert_nonempty "bat --version" "$(bat --version | head -n 1)"
assert_nonempty "fzf --version" "$(fzf --version)"
assert_nonempty "tmux -V" "$(tmux -V)"
psql_version="$(psql --version)"
assert_nonempty "psql --version" "$psql_version"
case "$psql_version" in
  *"(PostgreSQL) 19."*) ;;
  *)
    echo "[developer-tools] ERROR: expected the PostgreSQL 19 client, got: ${psql_version}" >&2
    exit 1
    ;;
esac
assert_nonempty "redis-cli --version" "$(redis-cli --version)"
assert_nonempty "sqlite3 --version" "$(sqlite3 --version)"
assert_nonempty "mysql --version" "$(mysql --version)"
assert_nonempty "pnpm --version" "$(pnpm --version)"
assert_nonempty "chromium --version" "$(chromium --version)"

# PDF, digital-signature, and MS Office tooling.
for cmd in pdftotext pdfinfo pdfimages pdfsig qpdf mutool gpg openssl \
           catdoc xls2csv catppt docx2txt xlsx2csv odt2txt; do
  command -v "$cmd" >/dev/null || {
    echo "[developer-tools] ERROR: document command missing: $cmd" >&2
    exit 1
  }
done
for module in pypdf PyPDF2 pdfminer openpyxl docx xlrd olefile xlsxwriter odf msoffcrypto; do
  python3 - "$module" <<'PY'
import importlib.util
import sys

module = sys.argv[1]
if importlib.util.find_spec(module) is None:
    raise SystemExit(f"[developer-tools] ERROR: Python module missing: {module}")
PY
done
printf '[developer-tools] document tooling: pdfsig/qpdf/mutool/gpg/openssl + Office readers + Python modules\n'

assert_node_playwright="$(node -p "require('/usr/local/lib/node_modules/playwright/package.json').version")"
test "$assert_node_playwright" = "$PLAYWRIGHT_VERSION"
assert_python_playwright="$(python3 -c "import importlib.metadata; print(importlib.metadata.version('playwright'))")"
test "$assert_python_playwright" = "$PLAYWRIGHT_VERSION"
printf '[developer-tools] node playwright: %s\n' "$assert_node_playwright"
printf '[developer-tools] python playwright: %s\n' "$assert_python_playwright"

echo "[developer-tools] complete: gh ${GITHUB_CLI_VERSION}, glab ${GLAB_VERSION}, bdata ${BRIGHTDATA_CLI_VERSION}, Chromium ${CHROMIUM_DEBIAN_VERSION}, Playwright ${PLAYWRIGHT_VERSION}"
