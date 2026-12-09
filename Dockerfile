# syntax=docker/dockerfile:1
# ==============================================================================
# HolyGravity — Antigravity-first coding container
#
# Standalone, amd64-only, Debian bookworm image. It vendors the pinned
# Antigravity CLI (`agy`), a password-protected ttyd-mobile browser terminal, and the
# pinned language/compiler toolchains. s6-overlay supervises the terminal.
#
# Build (agy is fetched from the upstream auto-updater manifest at build time;
# pass a fresh nonce to force a re-fetch instead of using the cached layer):
#   docker buildx build --platform linux/amd64 \
#     --build-arg AGY_FETCH_NONCE="$(date +%s)" -t holygravity:local .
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
ARG HOLYGRAVITY_DOWNLOAD_JOBS=4
ENV HOLYGRAVITY_DOWNLOAD_JOBS=${HOLYGRAVITY_DOWNLOAD_JOBS}

# Checksum-verified download cache shared by every build stage. The accompanying
# RUN mounts persist artifacts between builds even when a layer is invalidated.
ENV HOLYGRAVITY_DOWNLOAD_CACHE=/var/cache/holygravity/downloads
COPY --chmod=0755 scripts/download.sh /usr/local/bin/download.sh

# --- s6-overlay 3.2.3.2 (amd64) -----------------------------------------------
ARG S6_OVERLAY_VERSION=3.2.3.2
ARG S6_OVERLAY_NOARCH_SHA256=5379750ed30a84bbd2e2dd74847ba6b5bd29cd0b2e3ea2ec58049b57eb2eda12
ARG S6_OVERLAY_AMD64_SHA256=e6befcc96a437a3831386ecfc51808c5d3e939dc5fe3c02ae9284599e8aa2408

# --- Antigravity CLI (linux_amd64) ---------------------------------------------
# Deliberately not version-pinned: the upstream auto-updater manifest is fetched
# at build time and its latest advertised artifact is installed. The artifact is
# still verified against the manifest's SHA-512. AGY_FETCH_NONCE must be given a
# fresh value (for example `--build-arg AGY_FETCH_NONCE=$(date +%s)`) to force
# this layer to re-fetch the manifest instead of using the build cache; CI does
# this on every publish.
ARG AGY_MANIFEST_URL=https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json
ARG AGY_FETCH_NONCE=dev

# --- ttyd-mobile 1.7.9 (built from source) ------------------------------------
# The mobile-friendly ttyd fork only publishes a Windows release asset, so the
# tagged source archive is built in its own stage below. The tag archive and its
# SHA-256 are pinned; the frontend (src/html.h) is committed upstream, so no
# Node build is required.
ARG TTYD_MOBILE_VERSION=1.7.9
ARG TTYD_MOBILE_SHA256=8b2281a8c6c266ca29feee9b1d514fee1887b334d99efefff57f597a0318fb85
ARG TTYD_MOBILE_COMMIT=da9d60eb61094cbfab0849cea8bb68a3606bf18d

# Download order: s6-overlay (SHA-256), latest agy (manifest SHA-512).
RUN --mount=type=cache,target=/var/cache/holygravity,sharing=locked \
    set -eux; \
    echo "[artifacts] agy manifest fetch nonce: ${AGY_FETCH_NONCE}"; \
    mkdir -p /out/s6root /out/usr/local/bin /out/home/dev/.local/bin; \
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
    rm -f /tmp/s6-overlay-noarch.tar.xz /tmp/s6-overlay-x86_64.tar.xz; \
    curl --disable --retry 8 --retry-all-errors --retry-max-time 300 \
      --remove-on-error --connect-timeout 15 --max-time 300 -fsSL \
      -H 'Cache-Control: no-cache' -H 'Pragma: no-cache' \
      -o /tmp/agy-manifest.json "$AGY_MANIFEST_URL"; \
    manifest_version="$(jq -r '.version' /tmp/agy-manifest.json)"; \
    manifest_url="$(jq -r '.url' /tmp/agy-manifest.json)"; \
    manifest_sha512="$(jq -r '.sha512' /tmp/agy-manifest.json)"; \
    case "$manifest_version" in \
      '' | null | *[!0-9.]*) echo "[artifacts] ERROR: invalid agy manifest version: ${manifest_version}" >&2; exit 1 ;; \
    esac; \
    case "$manifest_sha512" in \
      '' | null) echo "[artifacts] ERROR: agy manifest has no SHA-512" >&2; exit 1 ;; \
    esac; \
    case "$manifest_url" in \
      https://storage.googleapis.com/antigravity-public/antigravity-cli/*) ;; \
      *) echo "[artifacts] ERROR: unexpected agy artifact URL: ${manifest_url}" >&2; exit 1 ;; \
    esac; \
    printf '%s\n' "$manifest_version" > /out/agy-version; \
    printf '[artifacts] fetching agy %s from the upstream manifest\n' "$manifest_version"; \
    download.sh --algo sha512 \
      "$manifest_url" "$manifest_sha512" /tmp/agy.tar.gz; \
    mkdir -p /tmp/agy-extract; \
    tar -xzf /tmp/agy.tar.gz -C /tmp/agy-extract antigravity; \
    install -m 0755 /tmp/agy-extract/antigravity /out/home/dev/.local/bin/agy; \
    ln -sfn agy /out/home/dev/.local/bin/antigravity; \
    rm -rf /tmp/agy-extract /tmp/agy.tar.gz /tmp/agy-manifest.json

# ------------------------------------------------------------------------------
# Stage: ttyd-mobile — build the mobile-friendly ttyd fork from its tagged
# source archive. The Debian build dependencies are installed explicitly here
# so the stage does not depend on a recently republished dev base.
# ------------------------------------------------------------------------------
FROM --platform=linux/amd64 ${DEBIAN_DEV_BASE} AS ttyd-mobile

ENV DEBIAN_FRONTEND=noninteractive

ARG HOLYGRAVITY_DOWNLOAD_JOBS=4
ARG TTYD_MOBILE_VERSION=1.7.9
ARG TTYD_MOBILE_SHA256=8b2281a8c6c266ca29feee9b1d514fee1887b334d99efefff57f597a0318fb85
ARG TTYD_MOBILE_COMMIT=da9d60eb61094cbfab0849cea8bb68a3606bf18d

COPY --chmod=0755 scripts/download.sh /usr/local/bin/download.sh

RUN --mount=type=cache,target=/var/cache/holygravity,sharing=locked \
    --mount=type=cache,id=holygravity-apt-ttyd-mobile,target=/var/cache/apt,sharing=locked \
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
    cmake --build /tmp/ttyd-mobile-build -j"${HOLYGRAVITY_DOWNLOAD_JOBS}"; \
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
# Number of pinned archives fetched concurrently by download.sh --parallel.
ARG HOLYGRAVITY_DOWNLOAD_JOBS=4
RUN if [ "$TARGETARCH" != "amd64" ]; then \
      echo "HolyGravity is amd64-only; requested TARGETARCH=${TARGETARCH}" >&2; \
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

# --- Pinned developer CLI, browser, and package versions ----------------------
ARG CHROMIUM_DEBIAN_VERSION=156.0.8078.129-1~deb12u1
ARG CHROMIUM_PACKAGE_SHA256=8c973a18ae01920bc33dc20fdb73e27d027a7b1ad75eaa7227c615ea0718d535
ARG CHROMIUM_COMMON_PACKAGE_SHA256=37017e68fd4bff23ff07f014f9dc2823a326d39ee7473997e4f88c2f1a0d81c6
ARG CHROMIUM_SANDBOX_PACKAGE_SHA256=662a2ecf267adbe80d4f7c7fbe2eb9b0bae0325fd315fa8aac998d92142fefba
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
    AGY_CLI_DISABLE_AUTO_UPDATE=true \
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
    HOLYGRAVITY_DOWNLOAD_CACHE=/var/cache/holygravity/downloads \
    HOLYGRAVITY_DOWNLOAD_JOBS=${HOLYGRAVITY_DOWNLOAD_JOBS} \
    HOLYGRAVITY_NPM_CACHE=/var/cache/holygravity/npm \
    HOLYGRAVITY_PIP_CACHE=/var/cache/holygravity/pip \
    NODE_PATH=/usr/local/lib/node_modules \
    PATH="/home/dev/.local/bin:/usr/local/go/bin:/usr/local/cargo/bin:/opt/flutter/bin:${PATH}"

# Pinned Python 3.14.10 (including development headers) from the official image.
COPY --from=python-runtime /usr/local/ /usr/local/
RUN set -eux; \
    test "$(node --version)" = "v${NODE_VERSION}"; \
    test "$(python3 --version)" = "Python ${PYTHON_VERSION}"; \
    python3 -m pip --version >/dev/null

# Base runtime dependencies: bash login shell, libevent (for tmux 3.8), the
# shared libraries required by ttyd-mobile, agy, and s6-overlay.
# libwebsockets-evlib-uv is the libuv event-loop plugin that ttyd's statically
# linked libwebsockets dlopens at startup (LWS_SERVER_OPTION_LIBUV).
RUN --mount=type=cache,id=holygravity-apt-runtime,target=/var/cache/apt,sharing=locked \
    rm -f /etc/apt/apt.conf.d/docker-clean \
    && apt-get update && apt-get install -y --no-install-recommends \
    -o APT::Keep-Downloaded-Packages=true \
    bash ca-certificates curl git less libevent-core-2.1-7 openssh-server passwd procps tzdata unzip xz-utils \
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
COPY --from=artifacts /out/home/dev/.local/bin/agy /home/dev/.local/bin/agy
COPY --from=artifacts /out/agy-version /usr/local/share/holygravity/agy-version
COPY --from=artifacts /usr/local/bin/tmux /usr/local/bin/tmux
COPY --from=artifacts /usr/local/share/man/man1/tmux.1 /usr/local/share/man/man1/tmux.1

RUN ln -sfn agy /home/dev/.local/bin/antigravity \
    && chown -R dev:dev /home/dev/.local

# Login-shell aliases. `agyy` runs agy with tool permission prompts
# auto-approved, matching the /agy session's launch flag; `checkpoint` and
# `undo` expose the Time Machine checkpoint CLI.
COPY --chmod=0644 scripts/profile.d-aliases.sh /etc/profile.d/holygravity-aliases.sh
RUN runuser -u dev -- env HOME=/home/dev bash -lec 'alias agyy >/dev/null && alias checkpoint >/dev/null && alias undo >/dev/null'

# Pinned language/compiler toolchains (Go, Rust, .NET, Flutter/Dart, C/C++,
# TypeScript, uv) and the login-shell PATH. Every archive is SHA-256 verified.
COPY --chmod=0755 scripts/download.sh /usr/local/bin/download.sh
COPY scripts/install-language-toolchains.sh /tmp/install-language-toolchains.sh
COPY scripts/profile.d-toolchains.sh /etc/profile.d/holygravity-toolchains.sh
RUN --mount=type=cache,target=/var/cache/holygravity,sharing=locked \
    --mount=type=cache,id=holygravity-apt-runtime,target=/var/cache/apt,sharing=locked \
    bash /tmp/install-language-toolchains.sh \
    && rm -f /tmp/install-language-toolchains.sh \
    && chmod 0644 /etc/profile.d/holygravity-toolchains.sh

# Pinned developer CLI/package layer: search/filter/terminal tools, monitoring
# utilities, database clients, Chromium + Playwright, gh/glab/bdata, npm
# deployment/ORM globals, and the slim Python set. Media/document extras are
# intentionally absent. Every download is pinned and checksum-verified.
COPY scripts/install-developer-tools.sh /tmp/install-developer-tools.sh
COPY scripts/holygravity-chromium /usr/local/bin/holygravity-chromium
RUN --mount=type=cache,target=/var/cache/holygravity,sharing=locked \
    --mount=type=cache,id=holygravity-apt-runtime,target=/var/cache/apt,sharing=locked \
    bash /tmp/install-developer-tools.sh \
    && rm -f /tmp/install-developer-tools.sh

# Assert the developer tooling is visible to the non-root dev user in both
# non-login (s6/`docker exec`) and login (ttyd `bash -l`) environments.
RUN set -eux; \
    runuser -u dev -- env HOME=/home/dev bash -ec 'for cmd in docker gh glab bdata brightdata rg fd bat fzf tmux psql redis-cli sqlite3 mysql node npm pnpm playwright chromium ssh sshd scp sftp htop btop iotop sar ncdu lsof strace iftop nethogs pstree lspci lsusb sensors smartctl nvme netstat ip ss ping dig nslookup mtr tcpdump perf pdftotext pdfinfo pdfimages pdfsig qpdf mutool gpg openssl catdoc xls2csv catppt docx2txt xlsx2csv odt2txt; do command -v "$cmd" >/dev/null; done'; \
    runuser -u dev -- env HOME=/home/dev bash -lec 'for cmd in docker gh glab bdata brightdata rg fd bat fzf tmux psql redis-cli sqlite3 mysql node npm pnpm playwright chromium ssh sshd scp sftp htop btop iotop sar ncdu lsof strace iftop nethogs pstree lspci lsusb sensors smartctl nvme netstat ip ss ping dig nslookup mtr tcpdump perf pdftotext pdfinfo pdfimages pdfsig qpdf mutool gpg openssl catdoc xls2csv catppt docx2txt xlsx2csv odt2txt; do command -v "$cmd" >/dev/null; done'; \
    runuser -u dev -- env HOME=/home/dev bash -lec 'docker --version; docker compose version; docker buildx version; gh --version; glab --version; bdata --version; brightdata --version; rg --version; fd --version; bat --version; fzf --version; tmux -V; psql --version; redis-cli --version; sqlite3 --version; mysql --version; node --version; npm --version; pnpm --version; playwright --version; chromium --version; ssh -V 2>&1; sshd -V 2>&1'

# Negative assertion: media/imaging extras remain absent. PDF and MS Office
# tooling is installed (see install-developer-tools.sh) and asserted positive.
RUN set -eux; \
    for cmd in pandoc ffmpeg vips marp; do ! command -v "$cmd"; done; \
    for pkg in pandoc ffmpeg libvips42 libvips-dev imagemagick xvfb; do \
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

# Build-time assertion: agy reports the manifest version recorded at download,
# tmux matches its pinned version, and ttyd is the mobile-friendly fork.
RUN set -eux; \
    agy_version="$(HOME=/tmp /home/dev/.local/bin/agy --version 2>&1)"; \
    expected_agy_version="$(cat /usr/local/share/holygravity/agy-version)"; \
    printf '[build] agy --version: %s (manifest: %s)\n' "$agy_version" "$expected_agy_version"; \
    printf '%s\n' "$agy_version" | grep -Fq "$expected_agy_version"; \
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

# Runtime-UID-independent toolchain writability (#23). The runtime dev user is
# remapped to PUID:PGID, so its UID normally differs from this build's 1000.
# Flutter rewrites bin/cache (engine.stamp/engine.realm) on every invocation and
# Cargo writes its registry into CARGO_HOME. Keep those image-owned paths
# writable by any runtime UID once, instead of recursively chowning multi-GB
# trees on every container start. The system safe.directory exception lets git
# use the Flutter SDK checkout after the ownership change.
RUN git config --system --add safe.directory /opt/flutter \
    && chmod -R a+rwX /opt/flutter/bin/cache /usr/local/cargo

# Pinned Antigravity CLI skills: utarn/engineer-skills and obra/superpowers.
# Downloaded and SHA-256 verified at build time, staged into
# /usr/local/share/holygravity/skills, validated for SKILL.md frontmatter, and
# pre-seeded into /home/dev/.gemini/config/skills (the entrypoint also seeds
# them into bind-mounted /home/dev/.gemini at container startup).
ARG ENGINEER_SKILLS_VERSION=1.8.4
ARG ENGINEER_SKILLS_COMMIT=5d4b54a5ad4dcf481b3981bcbb0123cfc99a21f3
ARG ENGINEER_SKILLS_SHA256=06bf10b76d8aaaf93139968e8323adfa0c3dca972662e977b384ddb70a9cc710
ARG SUPERPOWERS_VERSION=7.0.2
ARG SUPERPOWERS_COMMIT=22f0b463e7a5e579904dd6211a520321035526f7
ARG SUPERPOWERS_SHA256=5f15e6bfa1b628ebabc84f88508b9652f5c7b8cb4529731e266006ba8f798976

COPY scripts/seed-agy-skills.sh /usr/local/bin/seed-agy-skills.sh
COPY scripts/seed-agy-database-rule.sh /usr/local/bin/seed-agy-database-rule.sh
COPY scripts/seed-agy-ports-rule.sh /usr/local/bin/seed-agy-ports-rule.sh
COPY scripts/seed-agy-deployment-rule.sh /usr/local/bin/seed-agy-deployment-rule.sh
COPY scripts/seed-agy-checkpoint-rule.sh /usr/local/bin/seed-agy-checkpoint-rule.sh
COPY templates/run.sh /usr/local/share/holygravity/templates/run.sh
COPY templates/run.ps1 /usr/local/share/holygravity/templates/run.ps1
COPY scripts/install-agy-skills.sh /tmp/install-agy-skills.sh
RUN --mount=type=cache,target=/var/cache/holygravity,sharing=locked \
    chmod 0755 /usr/local/bin/seed-agy-skills.sh \
               /usr/local/bin/seed-agy-database-rule.sh \
               /usr/local/bin/seed-agy-ports-rule.sh \
               /usr/local/bin/seed-agy-deployment-rule.sh \
               /usr/local/bin/seed-agy-checkpoint-rule.sh \
               /usr/local/share/holygravity/templates/run.sh \
    && chmod 0644 /usr/local/share/holygravity/templates/run.ps1 \
    && bash /tmp/install-agy-skills.sh \
    && rm -f /tmp/install-agy-skills.sh

# Service definitions and entrypoint. Four long-running services:
#   terminal-shell  — ttyd on loopback 7682 serving bash at /shell
#   terminal-agy    — ttyd on loopback 7683 serving tmux+agy at /agy
#   terminal-router — aiohttp basic-auth router on the public port 7681
#   sshd            — OpenSSH on container port 22 (container network only,
#                     never published to the Docker host)
COPY s6-overlay/s6-rc.d/terminal-shell/type /etc/s6-overlay/s6-rc.d/terminal-shell/type
COPY s6-overlay/s6-rc.d/terminal-shell/run /etc/s6-overlay/s6-rc.d/terminal-shell/run
COPY s6-overlay/s6-rc.d/terminal-agy/type /etc/s6-overlay/s6-rc.d/terminal-agy/type
COPY s6-overlay/s6-rc.d/terminal-agy/run /etc/s6-overlay/s6-rc.d/terminal-agy/run
COPY s6-overlay/s6-rc.d/terminal-router/type /etc/s6-overlay/s6-rc.d/terminal-router/type
COPY s6-overlay/s6-rc.d/terminal-router/run /etc/s6-overlay/s6-rc.d/terminal-router/run
COPY s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-shell /etc/s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-shell
COPY s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-agy /etc/s6-overlay/s6-rc.d/terminal-router/dependencies.d/terminal-agy
# sshd on container port 22. It listens on every interface inside the container
# network but is never published to the Docker host (no Compose ports mapping).
COPY s6-overlay/s6-rc.d/sshd/type /etc/s6-overlay/s6-rc.d/sshd/type
COPY s6-overlay/s6-rc.d/sshd/run /etc/s6-overlay/s6-rc.d/sshd/run
COPY config/sshd.conf /etc/ssh/sshd_config.d/holygravity.conf
COPY scripts/terminal-router.py /usr/local/bin/terminal-router.py
COPY scripts/terminal_router_html.py /usr/local/bin/terminal_router_html.py
COPY scripts/hg-checkpoint /usr/local/bin/hg-checkpoint
COPY scripts/holygravity_router/ /usr/local/bin/holygravity_router/
COPY scripts/entrypoint.sh /usr/local/bin/entrypoint.sh
COPY config/tmux.conf /usr/local/share/holygravity/tmux.conf

RUN chmod 0755 /etc/s6-overlay/s6-rc.d/terminal-shell/run \
      /etc/s6-overlay/s6-rc.d/terminal-agy/run \
      /etc/s6-overlay/s6-rc.d/terminal-router/run \
      /etc/s6-overlay/s6-rc.d/sshd/run \
      /usr/local/bin/terminal-router.py \
      /usr/local/bin/hg-checkpoint \
      /usr/local/bin/entrypoint.sh \
    && chmod 0644 /etc/ssh/sshd_config.d/holygravity.conf \
      /usr/local/bin/terminal_router_html.py \
    && find /usr/local/bin/holygravity_router -type d -exec chmod 0755 {} + \
    && find /usr/local/bin/holygravity_router -type f -exec chmod 0644 {} + \
    && runuser -u dev -- env HOME=/home/dev python3 -B -c 'import sys; sys.path.insert(0, "/usr/local/bin"); import holygravity_router, holygravity_router.security, holygravity_router.checkpoints, holygravity_router.apps, holygravity_router.preview, holygravity_router.studio' \
    && runuser -u dev -- env HOME=/home/dev /usr/local/bin/hg-checkpoint --help >/dev/null \
    && touch /etc/s6-overlay/user-bundles.d/user/contents.d/terminal-shell \
             /etc/s6-overlay/user-bundles.d/user/contents.d/terminal-agy \
             /etc/s6-overlay/user-bundles.d/user/contents.d/terminal-router \
             /etc/s6-overlay/user-bundles.d/user/contents.d/sshd

# The web terminal is published on 7681. SSH (22) is intentionally internal to
# the container network and is never published to the Docker host.
EXPOSE 7681 22

WORKDIR /workspace

# Unauthenticated requests must be rejected with HTTP 401, so a 401 is healthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7681/ | grep -q '^401$' || exit 1

# s6-overlay runs as PID 1; the entrypoint prepares the filesystem first.
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

ARG HOLYGRAVITY_VERSION=1.3.1
COPY VERSION /usr/local/share/holygravity/VERSION
ENV HOLYGRAVITY_VERSION=${HOLYGRAVITY_VERSION}
LABEL org.opencontainers.image.title="HolyGravity" \
      org.opencontainers.image.description="Antigravity-first coding container" \
      org.opencontainers.image.version=${HOLYGRAVITY_VERSION} \
      org.opencontainers.image.platform="linux/amd64"
