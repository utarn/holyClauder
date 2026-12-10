# HolyClauder — language/compiler toolchain environment for login shells.
# shellcheck shell=sh
#
# The same PATH and environment are exported by the Dockerfile ENV so non-login
# s6 services and `docker exec` processes see them too. This file only exists so
# interactive login shells (including ttyd's `bash -l`) agree with the image ENV.
# Debian's /etc/profile resets PATH for non-root login shells and omits the
# sbin directories, which hold several monitoring utilities. Add them back
# explicitly so login (ttyd) and non-login (s6) environments agree.
export PATH="/home/dev/.local/bin:/usr/local/go/bin:/usr/local/cargo/bin:/opt/flutter/bin:/usr/local/sbin:/usr/sbin:/sbin:${PATH}"
export JAVA_HOME=/opt/java
export CARGO_HOME=/usr/local/cargo
export DOTNET_ROOT=/usr/share/dotnet
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1
export DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1
export FLUTTER_SUPPRESS_ANALYTICS=true
export DART_SUPPRESS_ANALYTICS=true
export CHROMIUM_FLAGS="--no-sandbox --disable-gpu --disable-dev-shm-usage"
export CHROME_PATH=/usr/bin/chromium
export PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium
export NODE_PATH=/usr/local/lib/node_modules
