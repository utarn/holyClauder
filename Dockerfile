# syntax=docker/dockerfile:1
# ==============================================================================
# HolyClauder — Claude Code-first coding container
#
# Standalone, amd64-only, Debian bookworm image. It installs the latest Claude
# Code CLI (`claude`) with Anthropic's native installer at build time, records
# the resolved version and binary SHA-256, and pins that version at runtime.
# A password-protected ttyd-mobile browser terminal and the pinned
# language/compiler toolchains are included; s6-overlay supervises the terminal.
#
# Build (latest Claude Code is resolved during the build; pass
# --build-arg CLAUDE_CHANNEL=<version> to pin a specific release):
#   docker buildx build --platform linux/amd64 -t holyclauder:local .
# ==============================================================================

# Prebuilt Debian build layer (apt build deps + tmux 3.8), published by
# scripts/publish-debian-dev.mjs and tagged with the Debian point release.
ARG DEBIAN_DEV_BASE=registry2.zarimpun.com/ddmt/debian-dev:12.15
# Version-pinned runtime bases. Verified Docker Hub manifest digests (2026-12-05):
#   node:26.14.0-bookworm-slim
#     sha256:c54438ba7af5c051f986abcbd084d07111a0c442343f3c27941806a4dddcb57c
#   python:3.14.10-slim-bookworm
#     sha256:e60ad028afdcdd14772a3d46decf0eaf616720f9102aeb4397a2045ff6718c3d
ARG NODE_BASE=node:26.14.0-bookworm-slim
ARG PYTHON_BASE=python:3.14.10-slim-bookworm

# ------------------------------------------------------------------------------
# Stage: artifacts — download and verify every third-party binary once so the
# runtime stage never needs network access.
# ------------------------------------------------------------------------------
FROM --platform=linux/amd64 ${DEBIAN_DEV_BASE} AS artifacts

ENV DEBIAN_FRONTEND=noninteractive

# Number of pinned archives fetched concurrently by download.sh --parallel.
ARG HOLYCLAUDER_DOWNLOAD_JOBS=4
ENV HOLYCLAUDER_DOWNLOAD_JOBS=${HOLYCLAUDER_DOWNLOAD_JOBS}

# Checksum-verified download cache shared by every build stage. The accompanying
# RUN mounts persist artifacts between builds even when a layer is invalidated.
ENV HOLYCLAUDER_DOWNLOAD_CACHE=/var/cache/holyclauder/downloads
COPY --chmod=0755 scripts/download.sh /usr/local/bin/download.sh

# --- s6-overlay 3.2.3.2 (amd64) -----------------------------------------------
ARG S6_OVERLAY_VERSION=3.2.3.2
ARG S6_OVERLAY_NOARCH_SHA256=5379750ed30a84bbd2e2dd74847ba6b5bd29cd0b2e3ea2ec58049b57eb2eda12
ARG S6_OVERLAY_AMD64_SHA256=e6befcc96a437a3831386ecfc51808c5d3e939dc5fe3c02ae9284599e8aa2408

# --- ttyd-mobile 1.7.9 (built from source) ------------------------------------
# The mobile-friendly ttyd fork only publishes a Windows release asset, so the
# tagged source archive is built in its own stage below. The tag archive and its
# SHA-256 are pinned; the frontend (src/html.h) is committed upstream, so no
# Node build is required.
ARG TTYD_MOBILE_VERSION=1.7.9
ARG TTYD_MOBILE_SHA256=8b2281a8c6c266ca29feee9b1d514fee1887b334d99efefff57f597a0318fb85
ARG TTYD_MOBILE_COMMIT=da9d60eb61094cbfab0849cea8bb68a3606bf18d

# Download order: s6-overlay (SHA-256). The Claude Code CLI is installed with
# the native installer in the runtime stage, as the non-root dev user.
RUN --mount=type=cache,target=/var/cache/holyclauder,sharing=locked \
    set -eux; \
    mkdir -p /out/s6root /out/usr/local/bin; \
    { \
      printf '%s %s %s\n' \
        "https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz" \
        "$S6_OVERLAY_NOARCH_SHA256" /tmp/s6-overlay-noarch.tar.xz; \
      printf '%s %s %s\n' \
        "https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-x86_64.tar.xz" \
        "$S6_OVERLAY_AMD64_SHA256" /tmp/s6-overlay-x86_64.tar.xz; \
    } | download.sh --parallel; \
    tar -C /out/s6root -Jxpf /tmp/s6-overlay-noarch.tar.xz; \
    tar -C /out/s6root -Jxpf /tmp/s6-overlay-x86_64.tar.xz; \
    rm -f /tmp/s6-overlay-noarch.tar.xz /tmp/s6-overlay-x86_64.tar.xz

# ------------------------------------------------------------------------------
# Stage: ttyd-mobile — build the mobile-friendly ttyd fork from its tagged
# source archive. The Debian build dependencies are installed explicitly here
# so the stage does not depend on a recently republished dev base.
# ------------------------------------------------------------------------------
FROM --platform=linux/amd64 ${DEBIAN_DEV_BASE} AS ttyd-mobile

ENV DEBIAN_FRONTEND=noninteractive

ARG HOLYCLAUDER_DOWNLOAD_JOBS=4
ARG TTYD_MOBILE_VERSION=1.7.9
ARG TTYD_MOBILE_SHA256=8b2281a8c6c266ca29feee9b1d514fee1887b334d99efefff57f597a0318fb85
ARG TTYD_MOBILE_COMMIT=da9d60eb61094cbfab0849cea8bb68a3606bf18d

COPY --chmod=0755 scripts/download.sh /usr/local/bin/download.sh

RUN --mount=type=cache,target=/var/cache/holyclauder,sharing=locked \
    --mount=type=cache,id=holyclauder-apt-ttyd-mobile,target=/var/cache/apt,sharing=locked \
    set -eux; \
    echo "[ttyd-mobile] building ttyd-mobile ${TTYD_MOBILE_VERSION} (${TTYD_MOBILE_COMMIT})"; \
    rm -f /etc/apt/apt.conf.d/docker-clean; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      -o APT::Keep-Downloaded-Packages=true \
      cmake libwebsockets-dev libuv1-dev libjson-c-dev zlib1g-dev libssl-dev; \
    rm -rf /var/lib/apt/lists/*; \
    download.sh \
      "https://codeload.github.com/revoconner/ttyd-mobile/tar.gz/refs/tags/${TTYD_MOBILE_VERSION}" \
      "$TTYD_MOBILE_SHA256" /tmp/ttyd-mobile.tar.gz; \
    mkdir -p /tmp/ttyd-mobile-src /out; \
    tar -xzf /tmp/ttyd-mobile.tar.gz -C /tmp/ttyd-mobile-src --strip-components=1; \
    cmake -S /tmp/ttyd-mobile-src -B /tmp/ttyd-mobile-build -DCMAKE_BUILD_TYPE=Release; \
    cmake --build /tmp/ttyd-mobile-build -j"${HOLYCLAUDER_DOWNLOAD_JOBS}"; \
    install -m 0755 /tmp/ttyd-mobile-build/ttyd /out/ttyd; \
    test "$(/out/ttyd --version)" = "ttyd version ${TTYD_MOBILE_VERSION}"; \
    rm -rf /tmp/ttyd-mobile-src /tmp/ttyd-mobile-build /tmp/ttyd-mobile.tar.gz

# ------------------------------------------------------------------------------
# Stage: python-runtime — the pinned Python 3.14.10 with development headers.
# Only /usr/local is copied forward, matching the v1.7.5 reference.
# ------------------------------------------------------------------------------
FROM --platform=linux/amd64 ${PYTHON_BASE} AS python-runtime

# ------------------------------------------------------------------------------
# Stage: runtime — assemble the amd64 runtime image.
# ------------------------------------------------------------------------------
FROM --platform=linux/amd64 ${NODE_BASE} AS runtime

ARG TARGETARCH
# Claude Code channel: `latest` resolves the newest release at build time. Pass a
# full version (for example --build-arg CLAUDE_CHANNEL=2.1.340) for a pinned build.
ARG CLAUDE_CHANNEL=latest
# Pinned marketplace commits and archive SHA-256 values for the baked plugin
# catalog (scripts/install-claude-plugins.sh). Override together, never singly.
ARG PLUGIN_OFFICIAL_COMMIT=4f1a475e47fb7cc0cf237586d973cc3d14b2a9c2
ARG PLUGIN_OFFICIAL_SHA256=3e4f0c908f5c12ffa80750921db503e18eafd48d996f7055d25ed1da8ef26713
ARG PLUGIN_UTARN_COMMIT=5d4b54a5ad4dcf481b3981bcbb0123cfc99a21f3
ARG PLUGIN_UTARN_SHA256=06bf10b76d8aaaf93139968e8323adfa0c3dca972662e977b384ddb70a9cc710
ARG PLUGIN_FIREBASE_COMMIT=c95b90106b8264b009bc7011eb5a407bd99c8d77
ARG PLUGIN_FIREBASE_SHA256=ca0025a37e861b8a1135a6b011468b0f9fc38072feb97fafe307f275414d306e
# Number of pinned archives fetched concurrently by download.sh --parallel.
ARG HOLYCLAUDER_DOWNLOAD_JOBS=4
RUN if [ "$TARGETARCH" != "amd64" ]; then \
      echo "HolyClauder is amd64-only; requested TARGETARCH=${TARGETARCH}" >&2; \
      exit 1; \
    fi

# --- Pinned language and compiler versions ------------------------------------
ARG NODE_VERSION=26.14.0
ARG PYTHON_VERSION=3.14.10
ARG GO_VERSION=1.27.4
ARG GO_SHA256_AMD64=7226736c2339719cda28fbf3a54d71aa63bcefe376e98cef00034268dab24840
ARG GO_SHA256_ARM64=3392582988a273a87ab5043ee1b2c9c17a2c3c00580bf9326c47a2e0aaaeac92
ARG RUST_VERSION=1.100.1
ARG RUST_SHA256_AMD64=cf0d1dc00dbccc0bc63ec0bdb3da8bafe3e969cb3fbfa36dc5e6205467a50fea
ARG RUST_SHA256_ARM64=480fe52727ce7372f0b2597c24e462bb3f25d1dc534a05c3e003cf7254e69153
ARG DOTNET_SDK_VERSION=10.0.404
ARG DOTNET_INSTALL_SHA256=082f7685e156738a1b2e2ed8381a621870d4ce8e8c59278034556f05c186eb2e
ARG TTYD_MOBILE_VERSION=1.7.9
ARG FLUTTER_VERSION=3.50.2
ARG FLUTTER_SHA256=7a625ddf6a3370342e36e9a8b81092150f02455457ba81a17286e1ad0fd71462
ARG UV_VERSION=0.13.13
ARG TYPESCRIPT_VERSION=7.0.2
ARG TSX_VERSION=4.23.15

# --- Pinned LSP server runtimes (scripts/install-lsp-servers.sh) -------------
# JDK 21 (Temurin) matches Eclipse JDT.LS 1.60.0, the newest release whose OSGi
# bundles require at most JavaSE-21. JDT.LS 1.62.0+ require JavaSE-25 (verified
# from org.eclipse.core.filesystem's Bundle-RequiredExecutionEnvironment).
# Debian 12 ships only OpenJDK 17, so the pinned, checksum-verified Temurin
# tarball is used.
ARG JDK_VERSION=21.0.13.1+2
ARG JDK_SHA256=bb8a93f9ae6e7a693b2b721e85dbeff26ae1a77447985a8d7afcdd9c7cf6222e
ARG JDTLS_VERSION=1.60.0
ARG JDTLS_TIMESTAMP=202606262232
ARG JDTLS_SHA256=e94c303d8198f977930803582738771fd18c52c5492878410bf222b1aa81ef1d
ARG KOTLIN_LSP_VERSION=271.3588.0
ARG KOTLIN_LSP_SHA256=0232cf959ff59e138c7ce2e8665018ca4622cad1088d63aa727e5b4f6ce73717
ARG LUALSP_VERSION=3.19.2
ARG LUALSP_SHA256=93ad326b10f6c00911dd8c450fa098332dbd8f9f45d1052f5636a2d54479b947
ARG SWIFT_VERSION=6.4.3
ARG SWIFT_SHA256=fba513decc40ea792a30716e09da5ca531343e4b29768d37cb33406efb5ee6fb
# csharp-ls 0.28.0 targets net10.0; 0.29.0 requires the .NET 11 SDK.
ARG CSHARP_LS_VERSION=0.28.0
ARG GOPLS_VERSION=v0.24.0
ARG INTELEPHENSE_VERSION=1.18.5
ARG PYRIGHT_VERSION=1.1.414
ARG RUBY_LSP_VERSION=0.26.11
ARG BUNDLER_VERSION=2.4.22
ARG TYPESCRIPT_LANGUAGE_SERVER_VERSION=6.1.0
# Legacy TypeScript only for tsserver: the global TypeScript 7.0.2 is the native
# compiler and does not ship lib/tsserver.js.
ARG TYPESCRIPT_LSP_VERSION=5.9.3
ARG SHOPIFY_CLI_VERSION=5.2.3

# --- Pinned developer CLI, browser, and package versions ----------------------
ARG CHROMIUM_DEBIAN_VERSION=156.0.8078.149-1~deb12u1
ARG CHROMIUM_PACKAGE_SHA256=b49e0a8e2a26e4e51db90801112265ae0b35efbc17d6518ff6ef3d5fd44df30b
ARG CHROMIUM_COMMON_PACKAGE_SHA256=105a7a651b6ca426b016f3368b97b793ed28feeaf01eee18fb2881b99351cb17
ARG CHROMIUM_SANDBOX_PACKAGE_SHA256=5e820335231ce5cc048958010a0d93847167c092aba76dba4cc9c8c3c0249ad3
ARG FZF_VERSION=0.75.0
ARG FZF_ARCHIVE_SHA256=0d6640f83582d991cf429754baad64b07e3a4e439a6019670f4b91da1314141c
ARG GITHUB_CLI_VERSION=2.106.1
ARG GITHUB_CLI_PACKAGE_SHA256=a59bff59fb9652db1047e4574d0cdfb8be907fbc46921edea60555b3a43abcf8
ARG GLAB_VERSION=1.135.0
ARG GLAB_SHA256=45d86ac243d76370c5c9e0bcd7766e4fe3096b842a871acf0736d94c8a9a6536
ARG BRIGHTDATA_CLI_VERSION=0.4.2
ARG NPM_VERSION=12.2.3
ARG PNPM_VERSION=12.16.1
# PostgreSQL apt archive signing key (ACCC4CF8), pinned by file SHA-256.
ARG PGDG_KEY_SHA256=0144068502a1eddd2a0280ede10ef607d1ec592ce819940991203941564e8e76
ARG PLAYWRIGHT_VERSION=1.65.2
ARG TMUX_VERSION=3.8
ARG DOCKER_CLI_VERSION=29.10.1
ARG DOCKER_CLI_SHA256=061642059fa7f2ed9b2f04a327a951cff4249585cf04b2661c2a6539197c9962
ARG DOCKER_COMPOSE_VERSION=5.8.1
ARG DOCKER_COMPOSE_SHA256=cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359
ARG DOCKER_BUILDX_VERSION=0.39.1
ARG DOCKER_BUILDX_SHA256=903090816da68f8bc1a2ff5346dd163a5adacfce4548d003c75df42cd47a9bf4

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DISABLE_AUTOUPDATER=1 \
    CARGO_HOME=/usr/local/cargo \
    DOTNET_ROOT=/usr/share/dotnet \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
    FLUTTER_SUPPRESS_ANALYTICS=true \
    DART_SUPPRESS_ANALYTICS=true \
    CHROMIUM_FLAGS="--no-sandbox --disable-gpu --disable-dev-shm-usage" \
    CHROME_PATH=/usr/bin/chromium \
    PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium \
    JAVA_HOME=/opt/java \
    HOLYCLAUDER_DOWNLOAD_CACHE=/var/cache/holyclauder/downloads \
    HOLYCLAUDER_DOWNLOAD_JOBS=${HOLYCLAUDER_DOWNLOAD_JOBS} \
    HOLYCLAUDER_NPM_CACHE=/var/cache/holyclauder/npm \
    HOLYCLAUDER_PIP_CACHE=/var/cache/holyclauder/pip \
    NODE_PATH=/usr/local/lib/node_modules \
    PATH="/home/dev/.local/bin:/usr/local/go/bin:/usr/local/cargo/bin:/opt/flutter/bin:${PATH}"

# Pinned Python 3.14.10 (including development headers) from the official image.
COPY --from=python-runtime /usr/local/ /usr/local/
RUN set -eux; \
    test "$(node --version)" = "v${NODE_VERSION}"; \
    test "$(python3 --version)" = "Python ${PYTHON_VERSION}"; \
    python3 -m pip --version >/dev/null

# Base runtime dependencies: bash login shell, libevent (for tmux 3.8), the
# shared libraries required by ttyd-mobile, claude, and s6-overlay.
# libwebsockets-evlib-uv is the libuv event-loop plugin that ttyd's statically
# linked libwebsockets dlopens at startup (LWS_SERVER_OPTION_LIBUV).
RUN --mount=type=cache,id=holyclauder-apt-runtime,target=/var/cache/apt,sharing=locked \
    rm -f /etc/apt/apt.conf.d/docker-clean \
    && apt-get update && apt-get install -y --no-install-recommends \
    -o APT::Keep-Downloaded-Packages=true \
    bash ca-certificates curl git jq less libevent-core-2.1-7 openssh-server passwd procps tzdata unzip xz-utils \
    libjson-c5 libuv1 libssl3 libcap2 zlib1g libwebsockets-evlib-uv \
    && rm -rf /var/lib/apt/lists/*

# Non-root runtime user. The official Node slim image already owns UID/GID
# 1000 as `node`; rename it to `dev` rather than creating a duplicate UID.
# The entrypoint remaps UID/GID from PUID/PGID at startup.
RUN usermod -l dev -d /home/dev -m node \
    && groupmod -n dev node \
    && mkdir -p /workspace \
    && chown dev:dev /workspace

# s6-overlay (/init, /command, /package, /etc/s6-overlay) and pinned binaries.
COPY --from=artifacts /out/s6root/ /
COPY --from=ttyd-mobile /out/ttyd /usr/local/bin/ttyd
COPY --from=artifacts /usr/local/bin/tmux /usr/local/bin/tmux
COPY --from=artifacts /usr/local/share/man/man1/tmux.1 /usr/local/share/man/man1/tmux.1

# Install Claude Code with Anthropic's native installer as the non-root `dev`
# user, resolving `latest` (or CLAUDE_CHANNEL) at build time. The installer
# verifies Anthropic's signed manifest, writes the versioned binary under
# ~/.local/share/claude/versions/<version>, and creates the ~/.local/bin/claude
# launcher. Record the resolved version and binary SHA-256, then assert that
# `claude --version` reports exactly that version. Installer-generated config is
# removed so no settings or user state is baked into the image; the runtime
# bind mount at /home/dev/.claude supplies it.
RUN set -eux; \
    runuser -u dev -- env HOME=/home/dev DISABLE_AUTOUPDATER=1 \
      bash -o pipefail -c "curl -fsSL https://claude.ai/install.sh | bash -s '${CLAUDE_CHANNEL}'"; \
    version_output="$(runuser -u dev -- env HOME=/home/dev /home/dev/.local/bin/claude --version)"; \
    case "$version_output" in \
      *" (Claude Code)") ;; \
      *) echo "[build] ERROR: unexpected claude --version: ${version_output}" >&2; exit 1 ;; \
    esac; \
    version="${version_output%% *}"; \
    expected="${version} (Claude Code)"; \
    [ "$version_output" = "$expected" ] \
      || { echo "[build] ERROR: claude --version '${version_output}' != '${expected}'" >&2; exit 1; }; \
    binary="$(readlink -f /home/dev/.local/bin/claude)"; \
    test -x "$binary"; \
    test "$(basename "$binary")" = "$version" \
      || { echo "[build] ERROR: launcher target '${binary}' does not match ${version}" >&2; exit 1; }; \
    sha256="$(sha256sum "$binary" | cut -d' ' -f1)"; \
    mkdir -p /usr/local/share/holyclauder; \
    jq -n --arg v "$version" --arg sha "$sha256" --arg path "$binary" \
      '{version:$v,sha256:$sha,path:$path}' \
      > /usr/local/share/holyclauder/claude-version.json; \
    printf '%s\n' "$version" > /usr/local/share/holyclauder/claude-version; \
    rm -rf /home/dev/.claude /home/dev/.claude.json /home/dev/.cache/claude /home/dev/.local/state/claude; \
    printf '[build] claude %s installed as dev (%s)\n' "$version" "$sha256"; \
    cat /usr/local/share/holyclauder/claude-version.json

# Login-shell aliases. `claudey` and `ccc` run claude with tool permission
# prompts auto-approved, matching the /claude session's launch flag;
# `checkpoint` and `undo` expose the Time Machine checkpoint CLI.
COPY --chmod=0644 scripts/profile.d-aliases.sh /etc/profile.d/holyclauder-aliases.sh
RUN runuser -u dev -- env HOME=/home/dev bash -lec 'alias claudey >/dev/null && alias ccc >/dev/null && alias checkpoint >/dev/null && alias undo >/dev/null'

# Pinned language/compiler toolchains (Go, Rust, .NET, Flutter/Dart, C/C++,
# TypeScript, uv) and the login-shell PATH. Every archive is SHA-256 verified.
COPY --chmod=0755 scripts/download.sh /usr/local/bin/download.sh
COPY scripts/install-language-toolchains.sh /tmp/install-language-toolchains.sh
COPY scripts/profile.d-toolchains.sh /etc/profile.d/holyclauder-toolchains.sh
RUN --mount=type=cache,target=/var/cache/holyclauder,sharing=locked \
    --mount=type=cache,id=holyclauder-apt-runtime,target=/var/cache/apt,sharing=locked \
    bash /tmp/install-language-toolchains.sh \
    && rm -f /tmp/install-language-toolchains.sh \
    && chmod 0644 /etc/profile.d/holyclauder-toolchains.sh

# Pinned developer CLI/package layer: search/filter/terminal tools, monitoring
# utilities, database clients, Chromium + Playwright, gh/glab/bdata, npm
# deployment/ORM globals, and the slim Python set. Media/document extras are
# intentionally absent. Every download is pinned and checksum-verified.
COPY scripts/install-developer-tools.sh /tmp/install-developer-tools.sh
COPY scripts/holyclauder-chromium /usr/local/bin/holyclauder-chromium
RUN --mount=type=cache,target=/var/cache/holyclauder,sharing=locked \
    --mount=type=cache,id=holyclauder-apt-runtime,target=/var/cache/apt,sharing=locked \
    bash /tmp/install-developer-tools.sh \
    && rm -f /tmp/install-developer-tools.sh

# LSP server runtimes (#15): every command declared by the 13 code-intelligence
# plugins in the baked catalog. The script installs clangd, Temurin JDK 21,
# Eclipse JDT.LS, Kotlin LSP, LuaLS, Swift 6 + SourceKit-LSP, csharp-ls 0.28.0,
# gopls, intelephense, pyright, ruby-lsp, and typescript-language-server, and
# records versions in /usr/local/share/holyclauder/lsp-servers.json. Every
# downloaded archive is pinned and SHA-256 verified; downloads run four at a time.
COPY scripts/install-lsp-servers.sh /tmp/install-lsp-servers.sh
RUN --mount=type=cache,target=/var/cache/holyclauder,sharing=locked \
    --mount=type=cache,id=holyclauder-apt-runtime,target=/var/cache/apt,sharing=locked \
    env \
      JDK_VERSION="${JDK_VERSION}" \
      JDK_SHA256="${JDK_SHA256}" \
      JDTLS_VERSION="${JDTLS_VERSION}" \
      JDTLS_TIMESTAMP="${JDTLS_TIMESTAMP}" \
      JDTLS_SHA256="${JDTLS_SHA256}" \
      KOTLIN_LSP_VERSION="${KOTLIN_LSP_VERSION}" \
      KOTLIN_LSP_SHA256="${KOTLIN_LSP_SHA256}" \
      LUALSP_VERSION="${LUALSP_VERSION}" \
      LUALSP_SHA256="${LUALSP_SHA256}" \
      SWIFT_VERSION="${SWIFT_VERSION}" \
      SWIFT_SHA256="${SWIFT_SHA256}" \
      CSHARP_LS_VERSION="${CSHARP_LS_VERSION}" \
      GOPLS_VERSION="${GOPLS_VERSION}" \
      INTELEPHENSE_VERSION="${INTELEPHENSE_VERSION}" \
      PYRIGHT_VERSION="${PYRIGHT_VERSION}" \
      RUBY_LSP_VERSION="${RUBY_LSP_VERSION}" \
      BUNDLER_VERSION="${BUNDLER_VERSION}" \
      TYPESCRIPT_LANGUAGE_SERVER_VERSION="${TYPESCRIPT_LANGUAGE_SERVER_VERSION}" \
      TYPESCRIPT_LSP_VERSION="${TYPESCRIPT_LSP_VERSION}" \
      SHOPIFY_CLI_VERSION="${SHOPIFY_CLI_VERSION}" \
      RUST_VERSION="${RUST_VERSION}" \
      HOLYCLAUDER_DOWNLOAD_JOBS="${HOLYCLAUDER_DOWNLOAD_JOBS}" \
    bash /tmp/install-lsp-servers.sh \
    && rm -f /tmp/install-lsp-servers.sh

# Assert every LSP server command resolves for the non-root dev user in both
# non-login (s6/`docker exec`) and login (ttyd `bash -l`) environments, that the
# pinned critical versions are in place, and that the version record exists.
RUN set -eux; \
    lsp_commands='clangd csharp-ls gopls jdtls kotlin-lsp lua-language-server intelephense pyright-langserver ruby-lsp rust-analyzer sourcekit-lsp typescript-language-server shopify'; \
    runuser -u dev -- env HOME=/home/dev bash -c "for cmd in ${lsp_commands}; do command -v \"\$cmd\" >/dev/null || { echo \"missing \$cmd (non-login)\" >&2; exit 1; }; done"; \
    runuser -u dev -- env HOME=/home/dev bash -lc "for cmd in ${lsp_commands}; do command -v \"\$cmd\" >/dev/null || { echo \"missing \$cmd (login)\" >&2; exit 1; }; done"; \
    jq -e '.server_count == 13 and (.servers | length) == 13' \
      /usr/local/share/holyclauder/lsp-servers.json >/dev/null; \
    jq -r '.servers | to_entries[] | "\(.key)\t\(.value.version)"' \
      /usr/local/share/holyclauder/lsp-servers.json; \
    csharp_version="$(DOTNET_CLI_HOME=/tmp/dotnet-cli-home csharp-ls --version 2>/dev/null || true)"; \
    case "${csharp_version}" in \
      *0.28.0*) ;; \
      *) echo "[build] ERROR: csharp-ls is '${csharp_version}', expected 0.28.0" >&2; exit 1 ;; \
    esac; \
    test "$(dotnet --version)" = "10.0.404"; \
    java_major="$(java -version 2>&1 | sed -n 's/.*version "\([0-9]*\).*/\1/p' | head -n 1)"; \
    test "${java_major}" = "21"; \
    swift --version | grep -F 'Swift version 6.4.3'; \
    rm -rf /tmp/dotnet-cli-home

# Assert the developer tooling is visible to the non-root dev user in both
# non-login (s6/`docker exec`) and login (ttyd `bash -l`) environments.
RUN set -eux; \
    runuser -u dev -- env HOME=/home/dev bash -ec 'for cmd in docker gh glab bdata brightdata rg fd bat fzf tmux psql redis-cli sqlite3 mysql node npm pnpm playwright chromium ssh sshd scp sftp htop btop iotop sar ncdu lsof strace iftop nethogs pstree lspci lsusb sensors smartctl nvme netstat ip ss ping dig nslookup mtr tcpdump perf Xvfb x11vnc websockify openbox xdotool pdftotext pdfinfo pdfimages pdfsig qpdf mutool gpg openssl catdoc xls2csv catppt docx2txt xlsx2csv odt2txt; do command -v "$cmd" >/dev/null; done'; \
    runuser -u dev -- env HOME=/home/dev bash -lec 'for cmd in docker gh glab bdata brightdata rg fd bat fzf tmux psql redis-cli sqlite3 mysql node npm pnpm playwright chromium ssh sshd scp sftp htop btop iotop sar ncdu lsof strace iftop nethogs pstree lspci lsusb sensors smartctl nvme netstat ip ss ping dig nslookup mtr tcpdump perf Xvfb x11vnc websockify openbox xdotool pdftotext pdfinfo pdfimages pdfsig qpdf mutool gpg openssl catdoc xls2csv catppt docx2txt xlsx2csv odt2txt; do command -v "$cmd" >/dev/null; done'; \
    runuser -u dev -- env HOME=/home/dev bash -lec 'docker --version; docker compose version; docker buildx version; gh --version; glab --version; bdata --version; brightdata --version; rg --version; fd --version; bat --version; fzf --version; tmux -V; psql --version; redis-cli --version; sqlite3 --version; mysql --version; node --version; npm --version; pnpm --version; playwright --version; chromium --version; Xvfb -help >/dev/null 2>&1 || true; x11vnc -version 2>&1 | head -n 1; websockify --help >/dev/null 2>&1 || true; openbox --version; xdotool --version; ssh -V 2>&1; sshd -V 2>&1'

# Remote browser contract: Xvfb, x11vnc, noVNC/websockify, a minimal window
# manager, and xdotool must be present for the dev user, and the noVNC web root
# must serve vnc.html at /. The browser profile is a runtime bind mount; no
# Chromium profile, cookie, or credential state is baked into the image.
RUN set -eux; \
    test -x /usr/bin/Xvfb; \
    test -x /usr/bin/x11vnc; \
    test -x /usr/bin/websockify; \
    test -x /usr/bin/openbox; \
    test -x /usr/bin/xdotool; \
    test -f /usr/share/novnc/vnc.html; \
    test -f /usr/share/novnc/index.html; \
    grep -Fq 'vnc.html?autoconnect=1' /usr/share/novnc/index.html; \
    runuser -u dev -- test -r /usr/share/novnc/vnc.html; \
    runuser -u dev -- test -r /usr/share/novnc/index.html; \
    runuser -u dev -- test -x /usr/bin/websockify

# Negative assertion: media/imaging extras remain absent. PDF and MS Office
# tooling is installed (see install-developer-tools.sh) and asserted positive.
RUN set -eux; \
    for cmd in pandoc ffmpeg vips marp; do ! command -v "$cmd"; done; \
    for pkg in pandoc ffmpeg libvips42 libvips-dev imagemagick; do \
      if dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q 'install ok installed'; then \
        echo "excluded package is installed: $pkg" >&2; \
        exit 1; \
      fi; \
    done; \
    ! ldconfig -p | grep -q 'libvips'; \
    runuser -u dev -- env HOME=/home/dev python3 -c 'import importlib.util, sys; forbidden = ["reportlab", "weasyprint", "cairosvg", "fpdf", "fitz", "img2pdf", "matplotlib", "seaborn", "pptx"]; present = [name for name in forbidden if importlib.util.find_spec(name) is not None]; print("excluded python modules present:", present); sys.exit(1 if present else 0)'; \
    runuser -u dev -- env HOME=/home/dev python3 -c 'import importlib.util, sys; required = ["pypdf", "PyPDF2", "pdfminer", "openpyxl", "docx", "xlrd", "olefile", "xlsxwriter", "odf", "msoffcrypto"]; missing = [name for name in required if importlib.util.find_spec(name) is None]; print("required python modules missing:", missing); sys.exit(1 if missing else 0)'

# Assert the toolchains are visible to the non-root dev user in both non-login
# (s6/`docker exec`) and login (ttyd `bash -l`) environments.
RUN set -eux; \
    runuser -u dev -- env HOME=/home/dev bash -c 'for cmd in node npm python3 pip gcc g++ clang clang++ llvm-config-14 ld.lld cmake ninja gdb make go rustc cargo dotnet flutter dart tsc uv; do command -v "$cmd" >/dev/null; done'; \
    runuser -u dev -- env HOME=/home/dev bash -lc 'for cmd in node npm python3 pip gcc g++ clang clang++ llvm-config-14 ld.lld cmake ninja gdb make go rustc cargo dotnet flutter dart tsc uv; do command -v "$cmd" >/dev/null; done'; \
    runuser -u dev -- env HOME=/home/dev bash -lc 'node --version; python3 --version; go version; rustc --version; dotnet --version; tsc --version; uv --version; llvm-config-14 --version; ld.lld --version'

# Build-time assertion: claude still reports the version and SHA-256 recorded at
# installation, tmux matches its pinned version, and ttyd is the mobile fork.
RUN set -eux; \
    claude_version="$(runuser -u dev -- env HOME=/home/dev /home/dev/.local/bin/claude --version)"; \
    recorded_version="$(jq -r .version /usr/local/share/holyclauder/claude-version.json)"; \
    recorded_sha="$(jq -r .sha256 /usr/local/share/holyclauder/claude-version.json)"; \
    printf '[build] claude --version: %s (recorded: %s)\n' "$claude_version" "$recorded_version"; \
    test "$claude_version" = "${recorded_version} (Claude Code)"; \
    actual_sha="$(sha256sum "$(readlink -f /home/dev/.local/bin/claude)" | cut -d' ' -f1)"; \
    test "$actual_sha" = "$recorded_sha"; \
    tmux_version="$(/usr/local/bin/tmux -V 2>&1)"; \
    printf '[build] tmux -V: %s\n' "$tmux_version"; \
    test "$tmux_version" = "tmux ${TMUX_VERSION}"; \
    ttyd_version="$(/usr/local/bin/ttyd --version 2>&1)"; \
    printf '[build] ttyd --version: %s\n' "$ttyd_version"; \
    test "$ttyd_version" = "ttyd version ${TTYD_MOBILE_VERSION}"; \
    timeout 3 /usr/local/bin/ttyd -p 7681 -i 127.0.0.1 -- /bin/true >/tmp/ttyd-check.log 2>&1 || true; \
    if grep -Fq 'unable to load evlib plugin' /tmp/ttyd-check.log; then \
        cat /tmp/ttyd-check.log >&2; \
        echo '[build] ERROR: ttyd cannot load the libwebsockets evlib_uv plugin' >&2; \
        echo '[build] Install libwebsockets-evlib-uv in the runtime image.' >&2; \
        exit 1; \
    fi; \
    rm -f /tmp/ttyd-check.log

# Baked Claude Code plugin catalog (#14): 29 plugins from three pinned,
# image-local marketplace checkouts, with exactly 13 enabled and 16 installed
# but disabled. The script runs claude as `dev` with a throwaway HOME and
# CLAUDE_CONFIG_DIR, so no settings, token, credential, or user state is baked
# into /home/dev/.claude. It stages a read-only plugin root, a first-start seed,
# and a deterministic manifest recording plugin versions and marketplace
# commits. Network is available in this layer only because the build downloads
# the pinned marketplace archives.
COPY scripts/install-claude-plugins.sh /tmp/install-claude-plugins.sh
COPY templates/claude-settings.json /tmp/claude-settings.json
RUN --mount=type=cache,target=/var/cache/holyclauder,sharing=locked \
    env \
      PLUGIN_OFFICIAL_COMMIT="${PLUGIN_OFFICIAL_COMMIT}" \
      PLUGIN_OFFICIAL_SHA256="${PLUGIN_OFFICIAL_SHA256}" \
      PLUGIN_UTARN_COMMIT="${PLUGIN_UTARN_COMMIT}" \
      PLUGIN_UTARN_SHA256="${PLUGIN_UTARN_SHA256}" \
      PLUGIN_FIREBASE_COMMIT="${PLUGIN_FIREBASE_COMMIT}" \
      PLUGIN_FIREBASE_SHA256="${PLUGIN_FIREBASE_SHA256}" \
      HOLYCLAUDER_SETTINGS_TEMPLATE=/tmp/claude-settings.json \
      HOLYCLAUDER_DOWNLOAD_JOBS="${HOLYCLAUDER_DOWNLOAD_JOBS}" \
    bash /tmp/install-claude-plugins.sh \
    && rm -f /tmp/install-claude-plugins.sh /tmp/claude-settings.json

# Runtime-UID-independent toolchain writability (#23). The runtime dev user is
# remapped to PUID:PGID, so its UID normally differs from this build's 1000.
# Flutter rewrites bin/cache (engine.stamp/engine.realm) on every invocation and
# Cargo writes its registry into CARGO_HOME. Keep those image-owned paths
# writable by any runtime UID once, instead of recursively chowning multi-GB
# trees on every container start. The system safe.directory exception lets git
# use the Flutter SDK checkout after the ownership change.
RUN git config --system --add safe.directory /opt/flutter \
    && chmod -R a+rwX /opt/flutter/bin/cache /usr/local/cargo

# Organization-wide managed Claude instructions. Skills and plugins are
# delivered through the baked plugin catalog, not flat seeders. The four
# operating rules are installed at the system-wide managed path with the
# managed-by marker.
RUN install -d -m 0755 /etc/claude-code && chmod 0755 /etc/claude-code
COPY --chmod=0644 templates/claude-global-CLAUDE.md /etc/claude-code/CLAUDE.md
RUN set -eux; \
    test "$(stat -c '%a' /etc/claude-code/CLAUDE.md)" = "644"; \
    grep -Fq 'managed-by: holyclauder' /etc/claude-code/CLAUDE.md; \
    for heading in '## Companion PostgreSQL' '## Published dev-server ports' '## Deployment' '## Checkpoints'; do \
      grep -Fq "$heading" /etc/claude-code/CLAUDE.md; \
    done

# Reference launchers for apps created in /workspace.
COPY templates/run.sh /usr/local/share/holyclauder/templates/run.sh
COPY templates/run.ps1 /usr/local/share/holyclauder/templates/run.ps1
RUN chmod 0755 /usr/local/share/holyclauder/templates/run.sh \
    && chmod 0644 /usr/local/share/holyclauder/templates/run.ps1

# Service definitions and entrypoint. Five long-running services:
#   terminal-shell   — ttyd on loopback 7682 serving bash at /shell
#   terminal-claude  — ttyd on loopback 7683 serving tmux+claude at /claude
#   terminal-browser — Xvfb + openbox + Chromium + x11vnc + noVNC as dev
#   terminal-router  — aiohttp basic-auth router on the public port 7681 plus
#                      the authenticated browser surface on container 7684
#   sshd             — OpenSSH on container port 22 (container network only,
#                      never published to the Docker host)
COPY s6-overlay/s6-rc.d/terminal-shell/type /etc/s6-overlay/s6-rc.d/terminal-shell/type
COPY s6-overlay/s6-rc.d/terminal-shell/run /etc/s6-overlay/s6-rc.d/terminal-shell/run
COPY s6-overlay/s6-rc.d/terminal-claude/type /etc/s6-overlay/s6-rc.d/terminal-claude/type
COPY s6-overlay/s6-rc.d/terminal-claude/run /etc/s6-overlay/s6-rc.d/terminal-claude/run
COPY s6-overlay/s6-rc.d/terminal-browser/type /etc/s6-overlay/s6-rc.d/terminal-browser/type
COPY s6-overlay/s6-rc.d/terminal-browser/run /etc/s6-overlay/s6-rc.d/terminal-browser/run
COPY s6-overlay/s6-rc.d/terminal-router/type /etc/s6-overlay/s6-rc.d/terminal-router/type
COPY s6-overlay/s6-rc.d/terminal-router/run /etc/s6-overlay/s6-rc.d/terminal-router/run
COPY s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-shell /etc/s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-shell
COPY s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-claude /etc/s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-claude
# sshd on container port 22. It listens on every interface inside the container
# network but is never published to the Docker host (no Compose ports mapping).
COPY s6-overlay/s6-rc.d/sshd/type /etc/s6-overlay/s6-rc.d/sshd/type
COPY s6-overlay/s6-rc.d/sshd/run /etc/s6-overlay/s6-rc.d/sshd/run
COPY config/sshd.conf /etc/ssh/sshd_config.d/holyclauder.conf
COPY scripts/terminal-router.py /usr/local/bin/terminal-router.py
COPY scripts/terminal_router_html.py /usr/local/bin/terminal_router_html.py
COPY scripts/hc-checkpoint /usr/local/bin/hc-checkpoint
COPY scripts/holyclauder-claude /usr/local/bin/holyclauder-claude
COPY scripts/browser-stack.sh /usr/local/bin/holyclauder-browser-stack
COPY scripts/holyclauder_router/ /usr/local/bin/holyclauder_router/
COPY scripts/entrypoint.sh /usr/local/bin/entrypoint.sh
COPY config/tmux.conf /usr/local/share/holyclauder/tmux.conf

RUN chmod 0755 /etc/s6-overlay/s6-rc.d/terminal-shell/run \
      /etc/s6-overlay/s6-rc.d/terminal-claude/run \
      /etc/s6-overlay/s6-rc.d/terminal-browser/run \
      /etc/s6-overlay/s6-rc.d/terminal-router/run \
      /etc/s6-overlay/s6-rc.d/sshd/run \
      /usr/local/bin/terminal-router.py \
      /usr/local/bin/hc-checkpoint \
      /usr/local/bin/holyclauder-claude \
      /usr/local/bin/holyclauder-browser-stack \
      /usr/local/bin/entrypoint.sh \
    && chmod 0644 /etc/ssh/sshd_config.d/holyclauder.conf \
      /usr/local/bin/terminal_router_html.py \
    && find /usr/local/bin/holyclauder_router -type d -exec chmod 0755 {} + \
    && find /usr/local/bin/holyclauder_router -type f -exec chmod 0644 {} + \
    && runuser -u dev -- env HOME=/home/dev python3 -B -c 'import sys; sys.path.insert(0, "/usr/local/bin"); import holyclauder_router, holyclauder_router.security, holyclauder_router.checkpoints, holyclauder_router.apps, holyclauder_router.preview, holyclauder_router.studio, holyclauder_router.browser, holyclauder_router.browser_picker' \
    && runuser -u dev -- env HOME=/home/dev /usr/local/bin/hc-checkpoint --help >/dev/null \
    && runuser -u dev -- env HOME=/home/dev bash -n /usr/local/bin/holyclauder-browser-stack \
    && test -x /usr/local/bin/holyclauder-claude \
    && /bin/sh -n /usr/local/bin/holyclauder-claude \
    && [ "$(runuser -u dev -- env HOME=/home/dev HOLYCLAUDER_CLAUDE_SELF_TEST=1 /usr/local/bin/holyclauder-claude)" = "$(printf 'dir=/workspace\nsession=claude')" ] \
    && [ "$(runuser -u dev -- env HOME=/home/dev HOLYCLAUDER_CLAUDE_SELF_TEST=1 /usr/local/bin/holyclauder-claude /tmp | grep -c '^dir=/workspace$')" = "1" ] \
    && mkdir -p /workspace/.holyclauder-launcher-check \
    && [ "$(runuser -u dev -- env HOME=/home/dev HOLYCLAUDER_CLAUDE_SELF_TEST=1 /usr/local/bin/holyclauder-claude /workspace/.holyclauder-launcher-check | grep -Ec '^(dir=/workspace/\.holyclauder-launcher-check|session=claude-[0-9a-f]{12})$')" = "2" ] \
    && rmdir /workspace/.holyclauder-launcher-check \
    && touch /etc/s6-overlay/user-bundles.d/user/contents.d/terminal-shell \
             /etc/s6-overlay/user-bundles.d/user/contents.d/terminal-claude \
             /etc/s6-overlay/user-bundles.d/user/contents.d/terminal-browser \
             /etc/s6-overlay/user-bundles.d/user/contents.d/terminal-router \
             /etc/s6-overlay/user-bundles.d/user/contents.d/sshd

# Purge build-time user state before the runtime entrypoint takes over (#19).
# Every layer above validated tools by running them as `dev`; that leaves state
# (npm logs, telemetry tokens, CLI configs, gh/glab state, caches) behind. The
# image must ship binaries only: the Compose bind mounts supply /home/dev/.claude,
# /home/dev/.config/{gh,glab-cli,brightdata-cli,git}, and /home/dev/.local/state
# at runtime, and the release gate fails closed if any of it is baked in.
# Also fail closed on Antigravity/Gemini/ADC residue from the pre-Claude design.
RUN set -eux; \
    rm -rf \
      /home/dev/.claude /home/dev/.claude.json \
      /home/dev/.config /home/dev/.cache /home/dev/.npm \
      /home/dev/.local/state \
      /home/dev/.netrc /home/dev/.git-credentials /home/dev/.aws /home/dev/.docker \
      /home/dev/.env /workspace/.env \
      /root/.claude /root/.claude.json /root/.config /root/.cache /root/.npm \
      /root/.local/state /root/.netrc /root/.git-credentials; \
    install -d -o dev -g dev -m 0755 /home/dev/.config; \
    test -x /home/dev/.local/bin/claude; \
    test -x "$(readlink -f /home/dev/.local/bin/claude)"; \
    test -d /home/dev/.local/share/claude; \
    test ! -e /home/dev/.claude; \
    test ! -e /home/dev/.claude.json; \
    test ! -e /home/dev/.npm; \
    test ! -e /home/dev/.cache; \
    test ! -e /home/dev/.local/state; \
    test ! -e /home/dev/.config/go; \
    test ! -e /home/dev/.env; \
    test ! -e /workspace/.env; \
    test ! -e /root/.claude; \
    test ! -e /root/.claude.json; \
    test ! -e /agy; \
    test ! -e /home/dev/.gemini; \
    test ! -e /root/.gemini; \
    test ! -e /usr/local/bin/seed-agy; \
    test ! -e /usr/local/bin/seed-claude; \
    test ! -e /usr/local/share/holyclauder/seed-agy; \
    ! env | grep -Eq '^(CLAUDE_ADC_AUTH|GOOGLE_APPLICATION_CREDENTIALS)='; \
    for name in application_default_credentials.json credentials.db hosts.yml; do \
      ! find /home/dev /root -name "$name" -print -quit 2>/dev/null | grep -q .; \
    done; \
    ! find /home/dev /workspace -maxdepth 4 \( -name '.env' -o -name '*.env' \) -print -quit 2>/dev/null | grep -q .

# The web terminal is published on 7681. SSH (22) is intentionally internal to
# the container network and is never published to the Docker host.
# DISABLE_AUTOUPDATER (set above) stops background checks; DISABLE_UPDATES is
# set only now, after the build-time installer and assertions, so it blocks
# every runtime install/update path without breaking the build.
ENV DISABLE_UPDATES=1

EXPOSE 7681 22

WORKDIR /workspace

# Unauthenticated requests must be rejected with HTTP 401, so a 401 is healthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7681/ | grep -q '^401$' || exit 1

# s6-overlay runs as PID 1; the entrypoint prepares the filesystem first.
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

ARG HOLYCLAUDER_VERSION=1.1.1
COPY VERSION /usr/local/share/holyclauder/VERSION
ENV HOLYCLAUDER_VERSION=${HOLYCLAUDER_VERSION}
LABEL org.opencontainers.image.title="HolyClauder" \
      org.opencontainers.image.description="Claude Code-first coding container" \
      org.opencontainers.image.version=${HOLYCLAUDER_VERSION} \
      org.opencontainers.image.platform="linux/amd64"
