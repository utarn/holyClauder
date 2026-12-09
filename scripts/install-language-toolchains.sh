#!/usr/bin/env bash
# ==============================================================================
# HolyGravity — install pinned language and compiler toolchains
#
# Every downloaded archive is pinned by version and SHA-256. A checksum mismatch
# fails the build closed. Flutter's official Linux SDK is x86_64-only, so the
# Flutter/Dart step is gated on TARGETARCH=amd64 and clearly skipped elsewhere.
#
# The version ARGs are declared in the Dockerfile and available here as the
# build environment. This script is meant to run as root inside the runtime
# stage after the non-root `dev` user exists.
# ==============================================================================
set -Eeuo pipefail

: "${TARGETARCH:?TARGETARCH is required}"
: "${NODE_VERSION:?NODE_VERSION is required}"
: "${PYTHON_VERSION:?PYTHON_VERSION is required}"
: "${GO_VERSION:?GO_VERSION is required}"
: "${GO_SHA256_AMD64:?GO_SHA256_AMD64 is required}"
: "${GO_SHA256_ARM64:?GO_SHA256_ARM64 is required}"
: "${RUST_VERSION:?RUST_VERSION is required}"
: "${RUST_SHA256_AMD64:?RUST_SHA256_AMD64 is required}"
: "${RUST_SHA256_ARM64:?RUST_SHA256_ARM64 is required}"
: "${DOTNET_SDK_VERSION:?DOTNET_SDK_VERSION is required}"
: "${DOTNET_INSTALL_SHA256:?DOTNET_INSTALL_SHA256 is required}"
: "${FLUTTER_VERSION:?FLUTTER_VERSION is required}"
: "${FLUTTER_SHA256:?FLUTTER_SHA256 is required}"
: "${UV_VERSION:?UV_VERSION is required}"
: "${TYPESCRIPT_VERSION:?TYPESCRIPT_VERSION is required}"
: "${TSX_VERSION:?TSX_VERSION is required}"

DOWNLOAD_SCRIPT="${HOLYGRAVITY_DOWNLOAD_SCRIPT:-/usr/local/bin/download.sh}"
if [ ! -x "$DOWNLOAD_SCRIPT" ]; then
  DOWNLOAD_SCRIPT="$(command -v download.sh || true)"
fi
[ -n "$DOWNLOAD_SCRIPT" ] && [ -x "$DOWNLOAD_SCRIPT" ] || {
  echo "[toolchains] ERROR: download.sh not found; set HOLYGRAVITY_DOWNLOAD_SCRIPT" >&2
  exit 1
}

export DEBIAN_FRONTEND=noninteractive
export PATH="/usr/local/go/bin:/usr/local/cargo/bin:/opt/flutter/bin:${PATH}"
# Persistent package caches (BuildKit cache mounts in the Dockerfile) so a
# rebuilt layer reuses npm metadata/wheels instead of re-downloading them.
export npm_config_cache="${HOLYGRAVITY_NPM_CACHE:-${npm_config_cache:-/tmp/npm-cache}}"
export PIP_CACHE_DIR="${HOLYGRAVITY_PIP_CACHE:-${PIP_CACHE_DIR:-/tmp/pip-cache}}"

# Flutter/Dart is officially published for linux/amd64 only.
case "$TARGETARCH" in
  amd64)
    GO_ARCH=amd64
    GO_SHA256="$GO_SHA256_AMD64"
    RUST_TRIPLE=x86_64-unknown-linux-gnu
    RUST_SHA256="$RUST_SHA256_AMD64"
    FLUTTER_SUPPORTED=1
    ;;
  arm64)
    GO_ARCH=arm64
    GO_SHA256="$GO_SHA256_ARM64"
    RUST_TRIPLE=aarch64-unknown-linux-gnu
    RUST_SHA256="$RUST_SHA256_ARM64"
    FLUTTER_SUPPORTED=0
    ;;
  *)
    echo "[toolchains] ERROR: unsupported TARGETARCH=${TARGETARCH} (amd64/arm64 only)" >&2
    exit 1
    ;;
esac
# The runtime stage refuses arm64, but the gate keeps this script honest if the
# contract ever widens: Flutter/Dart is installed on amd64 and skipped on arm64.
if [ "$FLUTTER_SUPPORTED" = "1" ] && [ "$GO_ARCH" != "amd64" ]; then
  echo "[toolchains] ERROR: Flutter gate enabled for non-amd64" >&2
  exit 1
fi

# The C/C++ toolchain plus the development libraries needed by Python and
# Flutter/GTK. Monitoring tools are intentionally out of scope for this issue.
APT_PACKAGES="
  build-essential clang lld llvm cmake ninja-build gdb pkg-config autoconf automake libtool
  libssl-dev zlib1g-dev libffi-dev libsqlite3-dev libpq-dev libicu-dev liblzma-dev libbz2-dev
  libreadline-dev libncurses-dev libyaml-dev libxml2-dev libxslt1-dev libunwind8
  libgtk-3-dev libglu1-mesa-dev libgl1-mesa-dev libegl1-mesa-dev libgles2-mesa-dev
  libx11-dev libxext-dev libxrender-dev libxi-dev libxtst-dev libxcursor-dev
  libxinerama-dev libxrandr-dev libjpeg-dev libpng-dev libtiff-dev libwebp-dev
  libfreetype6-dev libfontconfig1-dev
  zip unzip xz-utils git curl wget ca-certificates file tar
"

echo "[toolchains] installing apt packages"
# Keep downloaded .debs in the BuildKit cache mount instead of letting the
# Debian image's docker-clean hook delete them after every apt run.
rm -f /etc/apt/apt.conf.d/docker-clean
apt-get update
# shellcheck disable=SC2086
apt-get install -y --no-install-recommends -o APT::Keep-Downloaded-Packages=true $APT_PACKAGES
rm -rf /var/lib/apt/lists/*

GO_ARCHIVE=/tmp/go.tar.gz
RUST_ARCHIVE=/tmp/rust.tar.xz
DOTNET_INSTALLER=/tmp/dotnet-install.sh
FLUTTER_ARCHIVE=/tmp/flutter.tar.xz

# Fetch every pinned archive concurrently; installs below then run serially.
echo "[toolchains] fetching pinned archives in parallel"
{
  printf '%s %s %s\n' \
    "https://go.dev/dl/go${GO_VERSION}.linux-${GO_ARCH}.tar.gz" \
    "$GO_SHA256" "$GO_ARCHIVE"
  printf '%s %s %s\n' \
    "https://static.rust-lang.org/dist/rust-${RUST_VERSION}-${RUST_TRIPLE}.tar.xz" \
    "$RUST_SHA256" "$RUST_ARCHIVE"
  printf '%s %s %s\n' \
    "https://dot.net/v1/dotnet-install.sh" \
    "$DOTNET_INSTALL_SHA256" "$DOTNET_INSTALLER"
  if [ "$FLUTTER_SUPPORTED" = "1" ]; then
    printf '%s %s %s\n' \
      "https://storage.googleapis.com/flutter_infra_release/releases/stable/linux/flutter_linux_${FLUTTER_VERSION}-stable.tar.xz" \
      "$FLUTTER_SHA256" "$FLUTTER_ARCHIVE"
  fi
} | "$DOWNLOAD_SCRIPT" --parallel

echo "[toolchains] installing Go ${GO_VERSION} (${GO_ARCH})"
rm -rf /usr/local/go
tar -C /usr/local -xzf "$GO_ARCHIVE"
rm -f "$GO_ARCHIVE"
/usr/local/go/bin/go version

echo "[toolchains] installing Rust ${RUST_VERSION} (${RUST_TRIPLE})"
rm -rf /tmp/rust-install
mkdir -p /tmp/rust-install
tar -C /tmp/rust-install -xJf "$RUST_ARCHIVE"
(
  cd "/tmp/rust-install/rust-${RUST_VERSION}-${RUST_TRIPLE}"
  ./install.sh --prefix=/usr/local --without=rust-docs
)
rm -rf /tmp/rust-install "$RUST_ARCHIVE"
mkdir -p /usr/local/cargo/bin
chown -R dev:dev /usr/local/cargo
rustc --version
cargo --version

echo "[toolchains] installing .NET SDK ${DOTNET_SDK_VERSION}"
bash "$DOTNET_INSTALLER" \
  --version "$DOTNET_SDK_VERSION" \
  --install-dir /usr/share/dotnet \
  --no-path
ln -sfn /usr/share/dotnet/dotnet /usr/local/bin/dotnet
DOTNET_ROOT=/usr/share/dotnet DOTNET_CLI_HOME=/tmp/dotnet-cli-home \
  DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 \
  /usr/local/bin/dotnet --version
rm -rf "$DOTNET_INSTALLER" /tmp/dotnet-cli-home

if [ "$FLUTTER_SUPPORTED" = "1" ]; then
  echo "[toolchains] installing Flutter ${FLUTTER_VERSION} (linux x64)"
  rm -rf /opt/flutter
  tar -C /opt -xJf "$FLUTTER_ARCHIVE"
  rm -f "$FLUTTER_ARCHIVE"
  chown -R dev:dev /opt/flutter
  # Suppress analytics and version checks; the SDK is pinned in the image.
  runuser -u dev -- env \
    HOME=/home/dev \
    PATH="/opt/flutter/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    CI=true FLUTTER_SUPPRESS_ANALYTICS=true DART_SUPPRESS_ANALYTICS=true \
    /opt/flutter/bin/flutter --version
  runuser -u dev -- env \
    HOME=/home/dev \
    PATH="/opt/flutter/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    CI=true FLUTTER_SUPPRESS_ANALYTICS=true DART_SUPPRESS_ANALYTICS=true \
    /opt/flutter/bin/dart --version
else
  echo "[toolchains] Flutter/Dart has no official linux/${TARGETARCH} SDK; skipping Flutter/Dart on ${TARGETARCH}"
fi

echo "[toolchains] installing uv ${UV_VERSION}"
python3 -m pip install --break-system-packages "uv==${UV_VERSION}"
uv --version

echo "[toolchains] installing TypeScript ${TYPESCRIPT_VERSION} and tsx ${TSX_VERSION}"
npm install -g --no-audit --no-fund \
  "typescript@${TYPESCRIPT_VERSION}" "tsx@${TSX_VERSION}"
tsc --version
tsx --version

# ------------------------------------------------------------------------------
# Verification: every runtime/compiler must report its pinned version, and the
# Python development headers must compile a real C extension.
# ------------------------------------------------------------------------------
assert_exact() {
  # $1 = label, $2 = expected, $3 = actual
  printf '[toolchains] %s: %s\n' "$1" "$3"
  if [ "$3" != "$2" ]; then
    echo "[toolchains] ERROR: $1 expected '$2', got '$3'" >&2
    exit 1
  fi
}

assert_contains() {
  # $1 = label, $2 = expected substring, $3 = actual
  printf '[toolchains] %s: %s\n' "$1" "$3"
  case "$3" in
    *"$2"*) ;;
    *)
      echo "[toolchains] ERROR: $1 expected to contain '$2', got '$3'" >&2
      exit 1
      ;;
  esac
}

assert_exact "node --version" "v${NODE_VERSION}" "$(node --version)"
npm_version="$(npm --version)"
printf '[toolchains] npm --version: %s\n' "$npm_version"
test -n "$npm_version" || {
  echo "[toolchains] ERROR: npm --version returned nothing" >&2
  exit 1
}
assert_exact "python3 --version" "Python ${PYTHON_VERSION}" "$(python3 --version)"
pip_version="$(pip --version)"
printf '[toolchains] pip --version: %s\n' "$pip_version"
test -n "$pip_version" || {
  echo "[toolchains] ERROR: pip --version returned nothing" >&2
  exit 1
}
assert_contains "go version" "go${GO_VERSION}" "$(go version)"
assert_contains "rustc --version" "rustc ${RUST_VERSION}" "$(rustc --version)"
assert_contains "cargo --version" "cargo ${RUST_VERSION}" "$(cargo --version)"
assert_exact "dotnet --version" "${DOTNET_SDK_VERSION}" \
  "$(DOTNET_ROOT=/usr/share/dotnet DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 dotnet --version)"
if [ "$FLUTTER_SUPPORTED" = "1" ]; then
  flutter_version="$(runuser -u dev -- env \
    HOME=/home/dev \
    PATH="/opt/flutter/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    CI=true FLUTTER_SUPPRESS_ANALYTICS=true DART_SUPPRESS_ANALYTICS=true \
    /opt/flutter/bin/flutter --version | head -n 1)"
  assert_contains "flutter --version" "Flutter ${FLUTTER_VERSION}" "$flutter_version"
  dart_version="$(runuser -u dev -- env \
    HOME=/home/dev \
    PATH="/opt/flutter/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    CI=true DART_SUPPRESS_ANALYTICS=true \
    /opt/flutter/bin/dart --version 2>&1)"
  printf '[toolchains] dart --version: %s\n' "$dart_version"
  test -n "$dart_version" || {
    echo "[toolchains] ERROR: dart --version returned nothing" >&2
    exit 1
  }
fi
assert_contains "clang --version" "clang version" "$(clang --version | head -n 1)"
assert_contains "cmake --version" "cmake version" "$(cmake --version | head -n 1)"
ninja_version="$(ninja --version)"
printf '[toolchains] ninja --version: %s\n' "$ninja_version"
test -n "$ninja_version" || {
  echo "[toolchains] ERROR: ninja --version returned nothing" >&2
  exit 1
}
assert_contains "gdb --version" "GNU gdb" "$(gdb --version | head -n 1)"
assert_contains "make --version" "GNU Make" "$(make --version | head -n 1)"
assert_contains "gcc --version" "gcc" "$(gcc --version | head -n 1)"
assert_contains "g++ --version" "g++" "$(g++ --version | head -n 1)"
assert_contains "tsc --version" "Version ${TYPESCRIPT_VERSION}" "$(tsc --version)"
assert_contains "tsx --version" "${TSX_VERSION}" "$(tsx --version)"
assert_contains "uv --version" "uv ${UV_VERSION}" "$(uv --version)"

echo "[toolchains] verifying PostgreSQL libpq development headers"
pkg-config --exists libpq
libpq_version="$(pkg-config --modversion libpq)"
printf '[toolchains] libpq (pkg-config): %s\n' "$libpq_version"
test -n "$libpq_version" || {
  echo "[toolchains] ERROR: pkg-config --modversion libpq returned nothing" >&2
  exit 1
}
test -f /usr/include/postgresql/libpq-fe.h || {
  echo "[toolchains] ERROR: /usr/include/postgresql/libpq-fe.h is missing" >&2
  exit 1
}

echo "[toolchains] verifying Python ${PYTHON_VERSION} development headers"
python3-config --includes >/dev/null
python_extension_dir="$(mktemp -d /tmp/holygravity-python-ext.XXXXXX)"
trap 'rm -rf "$python_extension_dir"' EXIT
cat > "$python_extension_dir/hg_pyext.c" <<'CEXT'
#include <Python.h>
static struct PyModuleDef hg_pyext_module = {
    PyModuleDef_HEAD_INIT, "hg_pyext", NULL, -1, NULL
};
PyMODINIT_FUNC PyInit_hg_pyext(void) {
    return PyModule_Create(&hg_pyext_module);
}
CEXT
read -r -a python_includes <<< "$(python3-config --includes)"
read -r -a python_ldflags <<< "$(python3-config --ldflags)"
gcc -shared -fPIC "${python_includes[@]}" "$python_extension_dir/hg_pyext.c" \
  -o "$python_extension_dir/hg_pyext.so" "${python_ldflags[@]}"
test -f "$python_extension_dir/hg_pyext.so"
python_libdir="$(python3 -c 'import sysconfig; print(sysconfig.get_config_var("LIBDIR"))')"
test -f "${python_libdir}/libpython3.14.so"
rm -rf "$python_extension_dir"
trap - EXIT

summary="Go ${GO_VERSION}, Rust ${RUST_VERSION}, .NET ${DOTNET_SDK_VERSION}, uv ${UV_VERSION}, TypeScript ${TYPESCRIPT_VERSION}"
if [ "$FLUTTER_SUPPORTED" = "1" ]; then
  summary="Flutter ${FLUTTER_VERSION}, ${summary}"
else
  summary="Flutter/Dart skipped (no official linux/${TARGETARCH} SDK), ${summary}"
fi
echo "[toolchains] complete: ${summary}"
