#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — install the runtime for every bundled LSP server
#
# Installs the binaries, language runtimes, and launchers required by the 13
# code-intelligence plugins in the baked catalog (scripts/install-claude-plugins.sh):
#
#   clangd-lsp              clangd --background-index
#   csharp-lsp              csharp-ls
#   gopls-lsp               gopls
#   jdtls-lsp               jdtls                 (Eclipse JDT.LS + JDK 21)
#   kotlin-lsp              kotlin-lsp --stdio    (JetBrains standalone + JDK 21)
#   liquid-lsp              shopify theme language-server (external server)
#   lua-lsp                 lua-language-server
#   php-lsp                 intelephense --stdio
#   pyright-lsp             pyright-langserver --stdio
#   ruby-lsp                ruby-lsp
#   rust-analyzer-lsp       rust-analyzer         (already present, verified)
#   swift-lsp               sourcekit-lsp         (Swift 6.4.3 + runtime libs)
#   typescript-lsp          typescript-language-server --stdio
#
# Every downloaded archive is pinned by version and SHA-256 and fetched through
# scripts/download.sh, which fails closed on a mismatch. The JDK is Temurin 21.
# JDT.LS is pinned to 1.60.0: it is the newest release whose OSGi bundles
# require at most JavaSE-21 (1.62.0 and 1.63/1.64 require JavaSE-25, verified
# from org.eclipse.core.filesystem's Bundle-RequiredExecutionEnvironment).
# Debian 12 ships OpenJDK 17, so a pinned, checksummed Temurin 21 tarball is
# installed instead. csharp-ls is pinned to 0.28.0: 0.29.0 targets .NET 11 while
# the image ships .NET SDK 10.0.404, and 0.28.0 targets net10.0.
#
# The PRD's global TypeScript is 7.0.2, the native compiler, which does not ship
# tsserver.js. typescript-language-server therefore gets its own nested legacy
# TypeScript (5.9.3) for tsserver; the global `tsc` stays 7.0.2.
#
# The script runs as root in the runtime stage after the base toolchains
# (Go, Rust, .NET, Node, Python, C/C++) and developer tools. It records every
# server and prerequisite version in
# /usr/local/share/holyclauder/lsp-servers.json.
#
# The version ARGs are declared in the Dockerfile and passed as environment
# variables. CPU/download concurrency stays at HOLYCLAUDER_DOWNLOAD_JOBS (4).
# ==============================================================================
set -Eeuo pipefail

: "${TARGETARCH:?TARGETARCH is required}"
: "${JDK_VERSION:?JDK_VERSION is required}"
: "${JDK_SHA256:?JDK_SHA256 is required}"
: "${JDTLS_VERSION:?JDTLS_VERSION is required}"
: "${JDTLS_TIMESTAMP:?JDTLS_TIMESTAMP is required}"
: "${JDTLS_SHA256:?JDTLS_SHA256 is required}"
: "${KOTLIN_LSP_VERSION:?KOTLIN_LSP_VERSION is required}"
: "${KOTLIN_LSP_SHA256:?KOTLIN_LSP_SHA256 is required}"
: "${LUALSP_VERSION:?LUALSP_VERSION is required}"
: "${LUALSP_SHA256:?LUALSP_SHA256 is required}"
: "${SWIFT_VERSION:?SWIFT_VERSION is required}"
: "${SWIFT_SHA256:?SWIFT_SHA256 is required}"
: "${CSHARP_LS_VERSION:?CSHARP_LS_VERSION is required}"
: "${GOPLS_VERSION:?GOPLS_VERSION is required}"
: "${INTELEPHENSE_VERSION:?INTELEPHENSE_VERSION is required}"
: "${PYRIGHT_VERSION:?PYRIGHT_VERSION is required}"
: "${RUBY_LSP_VERSION:?RUBY_LSP_VERSION is required}"
: "${TYPESCRIPT_LANGUAGE_SERVER_VERSION:?TYPESCRIPT_LANGUAGE_SERVER_VERSION is required}"
: "${TYPESCRIPT_LSP_VERSION:?TYPESCRIPT_LSP_VERSION is required}"
: "${BUNDLER_VERSION:?BUNDLER_VERSION is required}"
: "${SHOPIFY_CLI_VERSION:?SHOPIFY_CLI_VERSION is required}"

if [ "$TARGETARCH" != "amd64" ]; then
  echo "[lsp] ERROR: HolyClauder LSP runtimes are amd64-only (TARGETARCH=${TARGETARCH})" >&2
  exit 1
fi

DOWNLOAD_SCRIPT="${HOLYCLAUDER_DOWNLOAD_SCRIPT:-/usr/local/bin/download.sh}"
if [ ! -x "$DOWNLOAD_SCRIPT" ]; then
  DOWNLOAD_SCRIPT="$(command -v download.sh || true)"
fi
[ -n "$DOWNLOAD_SCRIPT" ] && [ -x "$DOWNLOAD_SCRIPT" ] || {
  echo "[lsp] ERROR: download.sh not found; set HOLYCLAUDER_DOWNLOAD_SCRIPT" >&2
  exit 1
}

DOWNLOAD_JOBS="${HOLYCLAUDER_DOWNLOAD_JOBS:-4}"
case "$DOWNLOAD_JOBS" in
  ''|*[!0-9]*) DOWNLOAD_JOBS=4 ;;
esac
[ "$DOWNLOAD_JOBS" -ge 1 ] || DOWNLOAD_JOBS=4

# The image PATH is inherited from the Dockerfile ENV. Keep /usr/local/bin and
# the system paths ahead of /opt/swift/usr/bin so the Swift toolchain's own
# clang/clangd never shadow the pinned LLVM 14 tools.
export PATH="/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/go/bin:/usr/local/cargo/bin"

export DEBIAN_FRONTEND=noninteractive
export npm_config_cache="${HOLYCLAUDER_NPM_CACHE:-/tmp/npm-cache}"

log() { printf '[lsp] %s\n' "$*"; }
die() {
  printf '[lsp] ERROR: %s\n' "$*" >&2
  exit 1
}

# --- 1. System prerequisites --------------------------------------------------
# clangd is a separate Debian package from clang/llvm and must match LLVM 14.
# ruby-full provides Ruby 3.1 (ruby-lsp requires >= 3.0); php-cli provides the
# PHP runtime the PRD requires; lua5.4 is a prerequisite for a usable Lua
# environment; the shared libraries satisfy Swift's SourceKit-LSP runtime.
APT_PACKAGES="
  clangd ruby-full php-cli lua5.4
  libz3-4 libedit2 libncurses6 libsqlite3-0 libxml2 libcurl4
"

log "installing apt packages: ${APT_PACKAGES//$'\n'/ }"
rm -f /etc/apt/apt.conf.d/docker-clean
apt-get update
# shellcheck disable=SC2086
apt-get install -y --no-install-recommends -o APT::Keep-Downloaded-Packages=true $APT_PACKAGES
rm -rf /var/lib/apt/lists/*

command -v clangd >/dev/null || die "clangd was not installed"
# Make the Debian LLVM 14 clangd deterministic even if another clangd appears
# later on PATH (the Swift toolchain ships one under /opt/swift).
ln -sfn /usr/bin/clangd /usr/local/bin/clangd
/usr/local/bin/clangd --version 2>&1 | grep -q 'clangd version 14' \
  || die "clangd is not the pinned LLVM 14 build: $(/usr/local/bin/clangd --version 2>&1 | head -n 1)"
command -v ruby >/dev/null || die "ruby was not installed"
command -v gem >/dev/null || die "gem was not installed"
command -v php >/dev/null || die "php was not installed"
command -v lua5.4 >/dev/null || die "lua5.4 was not installed"

# --- 2. Fetch every pinned archive in parallel -------------------------------
JDK_ARCHIVE=/tmp/lsp-jdk.tar.gz
JDTLS_ARCHIVE=/tmp/lsp-jdtls.tar.gz
KOTLIN_ARCHIVE=/tmp/lsp-kotlin.tar.gz
LUALSP_ARCHIVE=/tmp/lsp-lua-language-server.tar.gz
SWIFT_ARCHIVE=/tmp/lsp-swift.tar.gz

log "fetching pinned LSP archives (${DOWNLOAD_JOBS} at a time)"
{
  printf '%s %s %s\n' \
    "https://download.eclipse.org/jdtls/milestones/${JDTLS_VERSION}/jdt-language-server-${JDTLS_VERSION}-${JDTLS_TIMESTAMP}.tar.gz" \
    "$JDTLS_SHA256" "$JDTLS_ARCHIVE"
  printf '%s %s %s\n' \
    "https://download.jetbrains.com/language-server/kotlin-server/${KOTLIN_LSP_VERSION}/kotlin-server-${KOTLIN_LSP_VERSION}.tar.gz" \
    "$KOTLIN_LSP_SHA256" "$KOTLIN_ARCHIVE"
  printf '%s %s %s\n' \
    "https://github.com/LuaLS/lua-language-server/releases/download/${LUALSP_VERSION}/lua-language-server-${LUALSP_VERSION}-linux-x64.tar.gz" \
    "$LUALSP_SHA256" "$LUALSP_ARCHIVE"
  printf '%s %s %s\n' \
    "https://download.swift.org/swift-${SWIFT_VERSION}-release/debian12/swift-${SWIFT_VERSION}-RELEASE/swift-${SWIFT_VERSION}-RELEASE-debian12.tar.gz" \
    "$SWIFT_SHA256" "$SWIFT_ARCHIVE"
} | "$DOWNLOAD_SCRIPT" --jobs "$DOWNLOAD_JOBS" --parallel

# Temurin archives are encoded with a `+` in the release tag; %2B keeps it in
# the URL path. Downloaded separately because the version contains a `+`.
log "fetching Temurin JDK ${JDK_VERSION}"
"$DOWNLOAD_SCRIPT" \
  "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-${JDK_VERSION//+/%2B}/OpenJDK21U-jdk_x64_linux_hotspot_${JDK_VERSION//+/_}.tar.gz" \
  "$JDK_SHA256" "$JDK_ARCHIVE"

# --- 3. JDK 21 (Temurin) ------------------------------------------------------
log "installing Temurin JDK ${JDK_VERSION} at /opt/java"
rm -rf /opt/java
mkdir -p /opt/java
tar -C /opt/java --strip-components=1 -xzf "$JDK_ARCHIVE"
rm -f "$JDK_ARCHIVE"
export JAVA_HOME=/opt/java
test -x /opt/java/bin/java || die "java executable missing after JDK extraction"
test -x /opt/java/bin/javac || die "javac executable missing after JDK extraction"
for cmd in java javac jar jlink; do
  if [ -x "/opt/java/bin/$cmd" ]; then
    ln -sfn "/opt/java/bin/$cmd" "/usr/local/bin/$cmd"
  fi
done
/opt/java/bin/java -version 2>&1 | head -n 1
/opt/java/bin/javac -version 2>&1 | head -n 1

# --- 4. Eclipse JDT.LS --------------------------------------------------------
log "installing Eclipse JDT.LS ${JDTLS_VERSION}"
rm -rf /opt/jdtls
mkdir -p /opt/jdtls
tar -C /opt/jdtls -xzf "$JDTLS_ARCHIVE"
rm -f "$JDTLS_ARCHIVE"
test -f /opt/jdtls/config_linux/config.ini || die "JDT.LS config_linux missing"
test -f /opt/jdtls/bin/jdtls || die "JDT.LS launcher missing"
chmod 0755 /opt/jdtls/bin/jdtls /opt/jdtls/bin/jdtls.py
ln -sfn /opt/jdtls/bin/jdtls /usr/local/bin/jdtls

# --- 5. Kotlin LSP (JetBrains standalone) ------------------------------------
log "installing Kotlin LSP ${KOTLIN_LSP_VERSION}"
rm -rf /opt/kotlin-lsp
mkdir -p /opt/kotlin-lsp
tar -C /opt/kotlin-lsp --strip-components=1 -xzf "$KOTLIN_ARCHIVE"
rm -f "$KOTLIN_ARCHIVE"
test -x /opt/kotlin-lsp/bin/intellij-server || die "Kotlin LSP launcher missing"
chmod 0755 /opt/kotlin-lsp/bin/intellij-server /opt/kotlin-lsp/kotlin-lsp.sh 2>/dev/null || true
ln -sfn /opt/kotlin-lsp/bin/intellij-server /usr/local/bin/kotlin-lsp

# --- 6. LuaLS ----------------------------------------------------------------
log "installing LuaLS ${LUALSP_VERSION}"
rm -rf /opt/lua-language-server
mkdir -p /opt/lua-language-server
tar -C /opt/lua-language-server -xzf "$LUALSP_ARCHIVE"
rm -f "$LUALSP_ARCHIVE"
test -x /opt/lua-language-server/bin/lua-language-server || die "LuaLS binary missing"
ln -sfn /opt/lua-language-server/bin/lua-language-server /usr/local/bin/lua-language-server
# LuaLS writes its log and cache next to the install directory
# (/opt/lua-language-server/log/cache/<uid>). The runtime user is remapped to
# PUID:PGID, so make the tree writable by any runtime UID. This is the one
# server that needs write access; the catalog keeps the complete set.
chmod -R a+rwX /opt/lua-language-server

# --- 7. Swift 6 (SourceKit-LSP + runtime) ------------------------------------
log "installing Swift ${SWIFT_VERSION} at /opt/swift"
rm -rf /opt/swift
mkdir -p /opt/swift
tar -C /opt/swift --strip-components=1 -xzf "$SWIFT_ARCHIVE"
rm -f "$SWIFT_ARCHIVE"
test -x /opt/swift/usr/bin/swift || die "swift executable missing after extraction"
test -x /opt/swift/usr/bin/sourcekit-lsp || die "sourcekit-lsp missing after extraction"
# SourceKit-LSP and the Swift driver locate their runtime libraries with
# `$ORIGIN/../lib/swift/linux`. Use exec wrappers instead of symlinks so the
# real binary path (and therefore $ORIGIN) is always /opt/swift/usr/bin.
write_swift_wrapper() {
  local cmd="$1"
  printf '#!/usr/bin/env bash\nexec /opt/swift/usr/bin/%s "$@"\n' "$cmd" \
    > "/usr/local/bin/$cmd"
  chmod 0755 "/usr/local/bin/$cmd"
}
for cmd in swift swiftc sourcekit-lsp; do
  write_swift_wrapper "$cmd"
done
# Swift's driver resolves its resource directory from the real path, so the
# wrapper does not break the toolchain. /opt/swift is deliberately NOT added to
# PATH: its bundled clang/clangd must not shadow the LLVM 14 tools.
/usr/local/bin/swift --version 2>&1 | head -n 1

# --- 8. .NET, Go, npm, and Ruby language servers -----------------------------
log "installing csharp-ls ${CSHARP_LS_VERSION} (dotnet tool, net10.0)"
rm -rf /tmp/dotnet-cli-home /tmp/nuget-packages
DOTNET_CLI_HOME=/tmp/dotnet-cli-home \
NUGET_PACKAGES=/tmp/nuget-packages \
DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
  /usr/local/bin/dotnet tool install --tool-path /usr/local/bin \
    csharp-ls --version "$CSHARP_LS_VERSION"
rm -rf /tmp/dotnet-cli-home /tmp/nuget-packages
test -x /usr/local/bin/csharp-ls || die "csharp-ls was not installed"

log "installing gopls ${GOPLS_VERSION}"
rm -rf /tmp/gopath /tmp/gocache
GOPATH=/tmp/gopath GOBIN=/usr/local/bin \
GOMODCACHE=/tmp/gopath/pkg/mod GOCACHE=/tmp/gocache \
  /usr/local/go/bin/go install "golang.org/x/tools/gopls@${GOPLS_VERSION}"
rm -rf /tmp/gopath /tmp/gocache
test -x /usr/local/bin/gopls || die "gopls was not installed"

log "installing npm LSP servers (intelephense ${INTELEPHENSE_VERSION}, pyright ${PYRIGHT_VERSION}, typescript-language-server ${TYPESCRIPT_LANGUAGE_SERVER_VERSION}, @shopify/cli ${SHOPIFY_CLI_VERSION})"
npm install -g --no-audit --no-fund \
  "intelephense@${INTELEPHENSE_VERSION}" \
  "pyright@${PYRIGHT_VERSION}" \
  "typescript-language-server@${TYPESCRIPT_LANGUAGE_SERVER_VERSION}" \
  "@shopify/cli@${SHOPIFY_CLI_VERSION}"
for cmd in intelephense pyright-langserver typescript-language-server shopify; do
  command -v "$cmd" >/dev/null || die "$cmd was not installed"
done

# The PRD pins the global TypeScript to 7.0.2 (the native compiler), which does
# not ship lib/tsserver.js. typescript-language-server resolves `typescript`
# from its own module and needs tsserver.js, so install a nested legacy
# TypeScript for it. The global `tsc` remains 7.0.2.
log "installing TypeScript ${TYPESCRIPT_LSP_VERSION} for typescript-language-server tsserver"
rm -rf /tmp/tsls-typescript
npm install --prefix /tmp/tsls-typescript --no-save --no-audit --no-fund \
  "typescript@${TYPESCRIPT_LSP_VERSION}"
TSLS_MODULES=/usr/local/lib/node_modules/typescript-language-server/node_modules
mkdir -p "$TSLS_MODULES"
rm -rf "$TSLS_MODULES/typescript"
cp -a /tmp/tsls-typescript/node_modules/typescript "$TSLS_MODULES/typescript"
rm -rf /tmp/tsls-typescript
test -f "$TSLS_MODULES/typescript/lib/tsserver.js" \
  || die "nested tsserver.js for typescript-language-server is missing"

log "installing ruby-lsp ${RUBY_LSP_VERSION} (Ruby $(ruby --version | awk '{print $2}'))"
gem install ruby-lsp -v "$RUBY_LSP_VERSION" --no-document
command -v ruby-lsp >/dev/null || die "ruby-lsp was not installed"

# ruby-lsp normally composes a bundle and runs `bundle install` on first use,
# which needs network. Install Bundler so projects with a Gemfile work, and add
# a wrapper that uses a packaged fallback Gemfile when the workspace has no
# Gemfile (nothing to compose), so the server still starts on a cold offline run.
log "installing Bundler ${BUNDLER_VERSION}"
gem install bundler -v "$BUNDLER_VERSION" --no-document
command -v bundle >/dev/null || die "bundler was not installed"
mkdir -p /usr/local/share/holyclauder/ruby-lsp
cat > /usr/local/share/holyclauder/ruby-lsp/Gemfile <<EOF
source "https://rubygems.org"

gem "ruby-lsp", "${RUBY_LSP_VERSION}"
EOF
chmod 0644 /usr/local/share/holyclauder/ruby-lsp/Gemfile
mv /usr/local/bin/ruby-lsp /usr/local/bin/ruby-lsp-real
cat > /usr/local/bin/ruby-lsp <<'WRAPPER'
#!/usr/bin/env bash
# HolyClauder: when the workspace has no Gemfile there is no project bundle to
# compose, so point ruby-lsp at the packaged fallback Gemfile instead of running
# `bundle install` (which would need network). Projects with a Gemfile keep the
# normal composed-bundle behavior.
if [ -z "${BUNDLE_GEMFILE:-}" ] && [ ! -f "${PWD}/Gemfile" ]; then
  export BUNDLE_GEMFILE=/usr/local/share/holyclauder/ruby-lsp/Gemfile
fi
exec /usr/local/bin/ruby-lsp-real "$@"
WRAPPER
chmod 0755 /usr/local/bin/ruby-lsp /usr/local/bin/ruby-lsp-real

# --- 9. Clean caches and make image-owned paths readable/executable ----------
log "cleaning caches"
rm -rf /tmp/npm-cache /var/tmp/npm-* /root/.npm /root/.cache /root/.config /root/.dotnet /root/.nuget /tmp/gem-home
find /usr/local/lib/ruby/gems -type f -name '*.gem' -delete 2>/dev/null || true
rm -rf /usr/local/lib/ruby/gems/*/cache 2>/dev/null || true

# The runtime user is remapped to PUID:PGID, so every image-owned path must be
# world-readable and traversable.
chmod -R a+rX /opt/java /opt/jdtls /opt/kotlin-lsp /opt/lua-language-server /opt/swift
chmod -R a+rX /usr/local/bin/csharp-ls /usr/local/bin/.store 2>/dev/null || true
chmod -R a+rX /usr/local/lib/node_modules 2>/dev/null || true
chmod -R a+rX /usr/local/lib/ruby/gems /var/lib/gems 2>/dev/null || true
chmod 0755 /usr/local/bin/jdtls /usr/local/bin/kotlin-lsp /usr/local/bin/lua-language-server \
  /usr/local/bin/sourcekit-lsp /usr/local/bin/swift /usr/local/bin/swiftc 2>/dev/null || true

# --- 10. Record versions ------------------------------------------------------
# Best-effort live version probe with a bounded timeout; fall back to the pin
# for servers that have no version flag.
probe() {
  # probe <fallback> <command...>
  local fallback="$1"
  shift
  local out
  out="$(timeout 60 "$@" 2>&1 | head -n 1 || true)"
  out="${out//$'\r'/}"
  if [ -n "$out" ]; then printf '%s' "$out"; else printf '%s' "$fallback"; fi
}

clangd_version="$(probe "clangd ${CLANGD_APT_VERSION:-14.0.6}" clangd --version)"
mkdir -p /tmp/dotnet-cli-home
csharp_version="$(DOTNET_CLI_HOME=/tmp/dotnet-cli-home timeout 60 csharp-ls --version 2>&1 | head -n 1 | tr -d '\r' || true)"
[ -n "$csharp_version" ] || csharp_version="${CSHARP_LS_VERSION}"
gopls_version="$(probe "${GOPLS_VERSION}" gopls version)"
jdtls_version="${JDTLS_VERSION}"
kotlin_version="$(probe "${KOTLIN_LSP_VERSION}" kotlin-lsp --version)"
lua_version="$(probe "${LUALSP_VERSION}" lua-language-server --version)"
# intelephense and pyright-langserver have no working --version flag; read the
# installed npm package metadata instead.
intelephense_version="$(jq -r .version /usr/local/lib/node_modules/intelephense/package.json 2>/dev/null || true)"
[ -n "$intelephense_version" ] && [ "$intelephense_version" != "null" ] \
  || intelephense_version="${INTELEPHENSE_VERSION}"
pyright_version="$(jq -r .version /usr/local/lib/node_modules/pyright/package.json 2>/dev/null || true)"
[ -n "$pyright_version" ] && [ "$pyright_version" != "null" ] \
  || pyright_version="${PYRIGHT_VERSION}"
ruby_lsp_version="$(probe "${RUBY_LSP_VERSION}" ruby-lsp --version)"
rust_analyzer_version="$(probe "${RUST_VERSION:-1.100.1}" rust-analyzer --version)"
sourcekit_version="$(probe "${SWIFT_VERSION}" /usr/local/bin/swift --version)"
tsls_version="$(probe "${TYPESCRIPT_LANGUAGE_SERVER_VERSION}" typescript-language-server --version)"
shopify_version="$(probe "${SHOPIFY_CLI_VERSION}" shopify --version)"
rm -rf /tmp/dotnet-cli-home

# The root-run version probes above may have created
# /opt/lua-language-server/log with root ownership. Remove it so the runtime
# user creates its own writable log/cache tree; LuaLS needs write access to it.
rm -rf /opt/lua-language-server/log
chmod -R a+rwX /opt/lua-language-server

apt_version() { dpkg-query -W -f='${Version}' "$1" 2>/dev/null || true; }

log "recording versions at /usr/local/share/holyclauder/lsp-servers.json"
mkdir -p /usr/local/share/holyclauder
CLANGD_VERSION="$clangd_version" \
CSHARP_VERSION="$csharp_version" GOPLS_VERSION_ACTUAL="$gopls_version" \
JDTLS_VERSION_ACTUAL="$jdtls_version" KOTLIN_VERSION="$kotlin_version" \
LUA_VERSION="$lua_version" INTELEPHENSE_VERSION_ACTUAL="$intelephense_version" \
PYRIGHT_VERSION_ACTUAL="$pyright_version" RUBY_LSP_VERSION_ACTUAL="$ruby_lsp_version" \
RUST_ANALYZER_VERSION="$rust_analyzer_version" SOURCEKIT_VERSION="$sourcekit_version" \
TSLS_VERSION="$tsls_version" SHOPIFY_VERSION="$shopify_version" \
JDK_VERSION_PIN="$JDK_VERSION" JDTLS_VERSION_PIN="$JDTLS_VERSION" \
KOTLIN_VERSION_PIN="$KOTLIN_LSP_VERSION" LUALSP_VERSION_PIN="$LUALSP_VERSION" \
SWIFT_VERSION_PIN="$SWIFT_VERSION" CSHARP_VERSION_PIN="$CSHARP_LS_VERSION" \
GOPLS_VERSION_PIN="$GOPLS_VERSION" INTELEPHENSE_VERSION_PIN="$INTELEPHENSE_VERSION" \
PYRIGHT_VERSION_PIN="$PYRIGHT_VERSION" RUBY_LSP_VERSION_PIN="$RUBY_LSP_VERSION" \
TSLS_VERSION_PIN="$TYPESCRIPT_LANGUAGE_SERVER_VERSION" SHOPIFY_VERSION_PIN="$SHOPIFY_CLI_VERSION" \
TYPESCRIPT_LSP_VERSION_PIN="$TYPESCRIPT_LSP_VERSION" \
CLANGD_APT="$(apt_version clangd)" RUBY_APT="$(apt_version ruby-full)" \
PHP_APT="$(apt_version php-cli)" LUA_APT="$(apt_version lua5.4)" \
BUNDLER_ACTUAL="$(bundle --version 2>&1 | head -n 1 || true)" \
JDK_ACTUAL="$(/opt/java/bin/java -version 2>&1 | head -n 1)" \
SWIFT_ACTUAL="$(/usr/local/bin/swift --version 2>&1 | head -n 1)" \
DOTNET_ACTUAL="$(DOTNET_ROOT=/usr/share/dotnet dotnet --version 2>/dev/null || true)" \
NODE_ACTUAL="$(node --version)" PYTHON_ACTUAL="$(python3 --version)" \
GO_ACTUAL="$(/usr/local/go/bin/go version)" RUST_ACTUAL="$(rustc --version 2>/dev/null || true)" \
CC_ACTUAL="$(clang --version 2>/dev/null | head -n 1 || true)" \
python3 - <<'PY'
import json
import os

servers = {
    "clangd": {
        "plugin": "clangd-lsp@claude-plugins-official",
        "command": "clangd",
        "args": ["--background-index"],
        "version": os.environ["CLANGD_VERSION"],
        "pin": os.environ["CLANGD_APT"],
        "runtime": "clangd (Debian LLVM 14)",
    },
    "csharp-ls": {
        "plugin": "csharp-lsp@claude-plugins-official",
        "command": "csharp-ls",
        "args": [],
        "version": os.environ["CSHARP_VERSION"],
        "pin": os.environ["CSHARP_VERSION_PIN"],
        "runtime": ".NET 10.0.404",
    },
    "gopls": {
        "plugin": "gopls-lsp@claude-plugins-official",
        "command": "gopls",
        "args": [],
        "version": os.environ["GOPLS_VERSION_ACTUAL"],
        "pin": os.environ["GOPLS_VERSION_PIN"],
        "runtime": "Go 1.27.4",
    },
    "jdtls": {
        "plugin": "jdtls-lsp@claude-plugins-official",
        "command": "jdtls",
        "args": [],
        "version": os.environ["JDTLS_VERSION_ACTUAL"],
        "pin": os.environ["JDTLS_VERSION_PIN"],
        "runtime": "Temurin JDK 21.0.13.1+2 (newest JDT.LS requiring at most JavaSE-21)",
        "startup_timeout_ms": 120000,
    },
    "kotlin-lsp": {
        "plugin": "kotlin-lsp@claude-plugins-official",
        "command": "kotlin-lsp",
        "args": ["--stdio"],
        "version": os.environ["KOTLIN_VERSION"],
        "pin": os.environ["KOTLIN_VERSION_PIN"],
        "runtime": "JetBrains kotlin-server (bundled JBR + JDK 21)",
        "startup_timeout_ms": 120000,
    },
    "lua-language-server": {
        "plugin": "lua-lsp@claude-plugins-official",
        "command": "lua-language-server",
        "args": [],
        "version": os.environ["LUA_VERSION"],
        "pin": os.environ["LUALSP_VERSION_PIN"],
        "runtime": "LuaLS standalone (lua5.4 present)",
    },
    "intelephense": {
        "plugin": "php-lsp@claude-plugins-official",
        "command": "intelephense",
        "args": ["--stdio"],
        "version": os.environ["INTELEPHENSE_VERSION_ACTUAL"],
        "pin": os.environ["INTELEPHENSE_VERSION_PIN"],
        "runtime": "Node 26.14.0 + PHP 8.2",
    },
    "pyright-langserver": {
        "plugin": "pyright-lsp@claude-plugins-official",
        "command": "pyright-langserver",
        "args": ["--stdio"],
        "version": os.environ["PYRIGHT_VERSION_ACTUAL"],
        "pin": os.environ["PYRIGHT_VERSION_PIN"],
        "runtime": "Node 26.14.0 + Python 3.14.10",
    },
    "ruby-lsp": {
        "plugin": "ruby-lsp@claude-plugins-official",
        "command": "ruby-lsp",
        "args": [],
        "version": os.environ["RUBY_LSP_VERSION_ACTUAL"],
        "pin": os.environ["RUBY_LSP_VERSION_PIN"],
        "runtime": "Ruby 3.1 (ruby-full)",
    },
    "rust-analyzer": {
        "plugin": "rust-analyzer-lsp@claude-plugins-official",
        "command": "rust-analyzer",
        "args": [],
        "version": os.environ["RUST_ANALYZER_VERSION"],
        "pin": "Rust 1.100.1 toolchain",
        "runtime": "Rust 1.100.1",
    },
    "sourcekit-lsp": {
        "plugin": "swift-lsp@claude-plugins-official",
        "command": "sourcekit-lsp",
        "args": [],
        "version": os.environ["SOURCEKIT_VERSION"],
        "pin": os.environ["SWIFT_VERSION_PIN"],
        "runtime": "Swift 6.4.3",
    },
    "typescript-language-server": {
        "plugin": "typescript-lsp@claude-plugins-official",
        "command": "typescript-language-server",
        "args": ["--stdio"],
        "version": os.environ["TSLS_VERSION"],
        "pin": os.environ["TSLS_VERSION_PIN"],
        "runtime": "Node 26.14.0 + TypeScript " + os.environ["TYPESCRIPT_LSP_VERSION_PIN"] + " tsserver (global tsc 7.0.2)",
    },
    "shopify": {
        "plugin": "liquid-lsp@claude-plugins-official",
        "command": "shopify",
        "args": ["theme", "language-server"],
        "version": os.environ["SHOPIFY_VERSION"],
        "pin": os.environ["SHOPIFY_VERSION_PIN"],
        "runtime": "Node 26.14.0 (@shopify/cli)",
        "external": True,
    },
}

prerequisites = {
    "java": os.environ["JDK_ACTUAL"],
    "jdk": "Temurin " + os.environ["JDK_VERSION_PIN"],
    "ruby": os.environ["RUBY_APT"] and ("ruby-full " + os.environ["RUBY_APT"]),
    "bundler": os.environ["BUNDLER_ACTUAL"],
    "php": os.environ["PHP_APT"] and ("php-cli " + os.environ["PHP_APT"]),
    "lua": os.environ["LUA_APT"] and ("lua5.4 " + os.environ["LUA_APT"]),
    "swift": os.environ["SWIFT_ACTUAL"],
    "dotnet": os.environ["DOTNET_ACTUAL"],
    "node": os.environ["NODE_ACTUAL"],
    "typescript_tsserver": os.environ["TYPESCRIPT_LSP_VERSION_PIN"],
    "python": os.environ["PYTHON_ACTUAL"],
    "go": os.environ["GO_ACTUAL"],
    "rust": os.environ["RUST_ACTUAL"],
    "cc": os.environ["CC_ACTUAL"],
}

document = {
    "schema_version": 1,
    "image_arch": "linux/amd64",
    "server_count": len(servers),
    "servers": servers,
    "prerequisites": prerequisites,
}
path = "/usr/local/share/holyclauder/lsp-servers.json"
with open(path, "w", encoding="utf-8") as handle:
    json.dump(document, handle, indent=2, sort_keys=True)
    handle.write("\n")
if len(servers) != 13:
    raise SystemExit(f"[lsp] ERROR: recorded {len(servers)} servers, expected 13")
print(f"[lsp] recorded {len(servers)} LSP servers at {path}")
PY
chmod 0644 /usr/local/share/holyclauder/lsp-servers.json

# --- 11. Verify every declared command resolves ------------------------------
for cmd in clangd csharp-ls gopls jdtls kotlin-lsp lua-language-server \
           intelephense pyright-langserver ruby-lsp rust-analyzer \
           sourcekit-lsp typescript-language-server shopify; do
  resolved="$(command -v "$cmd" || true)"
  [ -n "$resolved" ] || die "LSP command missing from PATH: ${cmd}"
  printf '[lsp] %-26s %s\n' "$cmd" "$resolved"
done

log "complete: 13 LSP server commands installed and recorded"
