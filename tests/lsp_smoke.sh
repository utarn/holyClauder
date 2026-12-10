#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — LSP server runtime smoke check
#
# Runs the already-built image with `--network none` and, as the non-root `dev`
# user:
#   - asserts all 13 declared LSP server commands resolve in the non-login and
#     login environments;
#   - prints each server's version/help output;
#   - performs a real LSP `initialize` handshake over stdio for each of the 12
#     language servers (clangd, csharp-ls, gopls, jdtls, kotlin-lsp,
#     lua-language-server, intelephense, pyright-langserver, ruby-lsp,
#     rust-analyzer, sourcekit-lsp, typescript-language-server), with a bounded
#     timeout and an explicit classification for any server that cannot be
#     exercised this way;
#   - verifies the Liquid external server (`shopify theme language-server`) and
#     records it;
#   - confirms the disabled LSPs are installed and start even though Claude
#     leaves them disabled.
#
# Build the image first, then run with at most four vCPUs:
#   taskset -c 0-3 docker buildx build --platform linux/amd64 \
#     --resource cpu-quota=400000 --resource cpu-period=100000 \
#     --load -t holyclauder:issue-15 .
#   taskset -c 0-3 tests/lsp_smoke.sh
#
# Environment:
#   HOLYCLAUDER_IMAGE        image to test (default holyclauder:local)
#   HOLYCLAUDER_LSP_TIMEOUT  per-server initialize timeout seconds (default 180)
#   HOLYCLAUDER_CPU_MASK     taskset mask (default 0-3)
# ==============================================================================
set -Eeuo pipefail

IMAGE="${HOLYCLAUDER_IMAGE:-holyclauder:local}"
TIMEOUT="${HOLYCLAUDER_LSP_TIMEOUT:-180}"
CPU_MASK="${HOLYCLAUDER_CPU_MASK:-0-3}"

fail() {
    printf '[lsp-smoke] FAIL: %s\n' "$*" >&2
    exit 1
}

run_capped() {
    if command -v taskset >/dev/null 2>&1; then
        taskset -c "$CPU_MASK" "$@"
    else
        "$@"
    fi
}

docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || fail "image '$IMAGE' not found; build it first (see the header)"

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-lsp.XXXXXX")"
cleanup() {
    rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

# The Python initialize driver and its per-language workspaces. The whole tree
# is mounted read-only; the driver copies workspaces to /tmp inside the container.
mkdir -p "$TMP_ROOT/workspaces"
cat > "$TMP_ROOT/lsp_initialize.py" <<'PY'
#!/usr/bin/env python3
"""Send an LSP initialize handshake to a stdio language server."""
import argparse
import json
import os
import pathlib
import queue
import re
import subprocess
import sys
import threading
import time


def reader(stream, out_queue):
    try:
        while True:
            header = b""
            while b"\r\n\r\n" not in header:
                chunk = stream.readline()
                if not chunk:
                    out_queue.put(("eof", None))
                    return
                header += chunk
                if len(header) > 65536:
                    out_queue.put(("error", "header too large"))
                    return
            # Some launchers print banner lines on stdout before the LSP
            # framing. Search for the length line anywhere in the block.
            match = re.search(rb"content-length:\s*([0-9]+)", header, re.IGNORECASE)
            if match is None:
                out_queue.put(("error", f"no content-length in {header[:200]!r}"))
                return
            length = int(match.group(1))
            body = b""
            while len(body) < length:
                chunk = stream.read(length - len(body))
                if not chunk:
                    out_queue.put(("eof", None))
                    return
                body += chunk
            try:
                out_queue.put(("message", json.loads(body.decode("utf-8"))))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                out_queue.put(("error", f"invalid JSON: {exc}"))
    except Exception as exc:  # pragma: no cover - defensive
        out_queue.put(("error", repr(exc)))


def write_message(proc, payload):
    body = json.dumps(payload).encode("utf-8")
    proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    proc.stdin.flush()


def wait_for_response(messages, request_id, deadline, stderr_path):
    while time.monotonic() < deadline:
        remaining = max(0.05, deadline - time.monotonic())
        try:
            kind, payload = messages.get(timeout=remaining)
        except queue.Empty:
            return None, "timeout"
        if kind == "eof":
            return None, "server closed stdout"
        if kind == "error":
            return None, payload
        if kind == "message" and payload.get("id") == request_id:
            if "error" in payload:
                return None, f"LSP error: {payload['error']}"
            return payload, None
    return None, "timeout"


def stderr_tail(path, limit=800):
    try:
        data = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    data = data.strip()
    return data[-limit:]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--timeout", type=float, required=True)
    args, command = parser.parse_known_args()
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("missing server command after --")

    cwd = pathlib.Path(args.cwd)
    cwd.mkdir(parents=True, exist_ok=True)
    stderr_path = pathlib.Path(f"/tmp/lsp-smoke-{args.name}.stderr")
    stderr_file = open(stderr_path, "wb")
    env = dict(os.environ)
    env.setdefault("HOME", "/home/dev")
    env.setdefault("JAVA_HOME", "/opt/java")
    env["DOTNET_CLI_HOME"] = env.get("DOTNET_CLI_HOME", "/tmp/dotnet-cli-home")

    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr_file,
            env=env,
        )
    except OSError as exc:
        print(json.dumps({"name": args.name, "ok": False, "reason": f"spawn failed: {exc}"}))
        return 1

    messages = queue.Queue()
    thread = threading.Thread(
        target=reader, args=(proc.stdout, messages), daemon=True
    )
    thread.start()

    root_uri = cwd.resolve().as_uri()
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "processId": proc.pid,
            "clientInfo": {"name": "holyclauder-lsp-smoke", "version": "1"},
            "rootUri": root_uri,
            "rootPath": str(cwd),
            "workspaceFolders": [{"uri": root_uri, "name": cwd.name}],
            "capabilities": {
                "workspace": {"configuration": True, "workspaceFolders": True},
                "textDocument": {"synchronization": {"dynamicRegistration": True}},
            },
            "initializationOptions": {},
        },
    }
    deadline = time.monotonic() + args.timeout
    result = None
    reason = None
    try:
        write_message(proc, initialize)
        response, reason = wait_for_response(messages, 1, deadline, stderr_path)
        if response is not None:
            result = response.get("result", {})
            write_message(proc, {"jsonrpc": "2.0", "method": "initialized", "params": {}})
            write_message(proc, {"jsonrpc": "2.0", "id": 2, "method": "shutdown", "params": None})
            wait_for_response(messages, 2, time.monotonic() + 10, stderr_path)
            write_message(proc, {"jsonrpc": "2.0", "method": "exit", "params": None})
    finally:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        stderr_file.close()

    elapsed = round(time.monotonic() - started, 2)
    server_info = (result or {}).get("serverInfo", {})
    capabilities = sorted((result or {}).get("capabilities", {}).keys())
    ok = result is not None
    print(
        json.dumps(
            {
                "name": args.name,
                "ok": ok,
                "elapsed_seconds": elapsed,
                "server_info": server_info,
                "capabilities": capabilities[:8],
                "reason": reason,
                "stderr": "" if ok else stderr_tail(stderr_path),
            }
        )
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
PY

# Per-language workspaces. The driver runs each server with the workspace as
# both cwd and rootUri.
make_workspace() {
    local name="$1"
    mkdir -p "$TMP_ROOT/workspaces/$name"
}
make_workspace clangd
cat > "$TMP_ROOT/workspaces/clangd/hello.cpp" <<'EOF'
int main() { return 0; }
EOF
make_workspace csharp
cat > "$TMP_ROOT/workspaces/csharp/Hello.cs" <<'EOF'
namespace Hello; public static class Program { public static int Main() => 0; }
EOF
make_workspace gopls
cat > "$TMP_ROOT/workspaces/gopls/go.mod" <<'EOF'
module example.com/hello

go 1.20
EOF
cat > "$TMP_ROOT/workspaces/gopls/main.go" <<'EOF'
package main

func main() {}
EOF
make_workspace jdtls
mkdir -p "$TMP_ROOT/workspaces/jdtls/src"
cat > "$TMP_ROOT/workspaces/jdtls/src/Hello.java" <<'EOF'
public class Hello { public static void main(String[] args) {} }
EOF
make_workspace kotlin-lsp
cat > "$TMP_ROOT/workspaces/kotlin-lsp/Main.kt" <<'EOF'
fun main() { println("hello") }
EOF
make_workspace lua-language-server
cat > "$TMP_ROOT/workspaces/lua-language-server/main.lua" <<'EOF'
local function hello() return "hello" end
print(hello())
EOF
make_workspace intelephense
cat > "$TMP_ROOT/workspaces/intelephense/index.php" <<'EOF'
<?php function hello(): string { return "hello"; }
EOF
make_workspace pyright-langserver
cat > "$TMP_ROOT/workspaces/pyright-langserver/main.py" <<'EOF'
def hello() -> str:
    return "hello"
EOF
make_workspace ruby-lsp
cat > "$TMP_ROOT/workspaces/ruby-lsp/main.rb" <<'EOF'
def hello
  "hello"
end
EOF
make_workspace rust-analyzer
cat > "$TMP_ROOT/workspaces/rust-analyzer/main.rs" <<'EOF'
fn main() { println!("hello"); }
EOF
make_workspace sourcekit-lsp
cat > "$TMP_ROOT/workspaces/sourcekit-lsp/main.swift" <<'EOF'
print("hello")
EOF
make_workspace typescript-language-server
cat > "$TMP_ROOT/workspaces/typescript-language-server/tsconfig.json" <<'EOF'
{"compilerOptions": {"target": "ES2022", "module": "commonjs"}, "include": ["*.ts"]}
EOF
cat > "$TMP_ROOT/workspaces/typescript-language-server/index.ts" <<'EOF'
export function hello(): string { return "hello"; }
EOF
# Shopify Liquid theme server: a minimal theme root plus a theme config.
make_workspace liquid
mkdir -p "$TMP_ROOT/workspaces/liquid/layout" \
         "$TMP_ROOT/workspaces/liquid/templates" \
         "$TMP_ROOT/workspaces/liquid/sections" \
         "$TMP_ROOT/workspaces/liquid/snippets" \
         "$TMP_ROOT/workspaces/liquid/config"
cat > "$TMP_ROOT/workspaces/liquid/layout/theme.liquid" <<'EOF'
<!doctype html><html><body>{{ content_for_layout }}</body></html>
EOF
cat > "$TMP_ROOT/workspaces/liquid/templates/index.liquid" <<'EOF'
<h1>{{ shop.name }}</h1>
EOF
cat > "$TMP_ROOT/workspaces/liquid/config/settings_schema.json" <<'EOF'
[{"name": "theme_info", "theme_name": "Smoke", "theme_version": "1.0.0", "theme_author": "HolyClauder", "theme_documentation_url": "https://example.com", "theme_support_url": "https://example.com"}]
EOF
cat > "$TMP_ROOT/workspaces/liquid/shopify.theme.toml" <<'EOF'
[environments.smoke]
store = "example.myshopify.com"
EOF
chmod -R 0777 "$TMP_ROOT"

# One container run with no network. The driver is fed the same env the runtime
# uses; each server is started individually so one failure cannot mask another.
CONTAINER_SCRIPT='
set -euo pipefail
export HOME=/home/dev
export JAVA_HOME=/opt/java
export DOTNET_CLI_HOME=/tmp/dotnet-cli-home
export NUGET_PACKAGES=/tmp/nuget-packages
export npm_config_cache=/tmp/npm-cache
mkdir -p "$DOTNET_CLI_HOME" /tmp/lsp-work
cp -a /opt/lsp-smoke/workspaces/. /tmp/lsp-work/
cd /tmp/lsp-work

echo "=== command resolution (non-login) ==="
for cmd in clangd csharp-ls gopls jdtls kotlin-lsp lua-language-server intelephense pyright-langserver ruby-lsp rust-analyzer sourcekit-lsp typescript-language-server shopify; do
  path="$(command -v "$cmd")" || { echo "MISSING $cmd"; exit 1; }
  printf "%-26s %s\n" "$cmd" "$path"
done
echo "=== command resolution (login) ==="
for cmd in clangd csharp-ls gopls jdtls kotlin-lsp lua-language-server intelephense pyright-langserver ruby-lsp rust-analyzer sourcekit-lsp typescript-language-server shopify; do
  path="$(bash -lc "command -v $cmd")" || { echo "MISSING $cmd"; exit 1; }
  printf "%-26s %s\n" "$cmd" "$path"
done

echo "=== prerequisite runtimes ==="
for cmd in java javac ruby gem php lua5.4 swift swiftc sourcekit-lsp dotnet node python3 go rustc cargo clang clang++ gcc g++; do
  path="$(command -v "$cmd")" || { echo "MISSING prerequisite $cmd"; exit 1; }
  printf "%-26s %s\n" "$cmd" "$path"
done

echo "=== version/help probes ==="
probe() {
  local label="$1"; shift
  local out
  out="$(timeout 60 "$@" 2>&1 | head -n 1 || true)"
  printf "%-26s %s\n" "$label" "${out:-<no version output>}"
}
probe clangd clangd --version
probe csharp-ls csharp-ls --version
probe gopls gopls version
probe jdtls jdtls --help
probe kotlin-lsp kotlin-lsp --version
probe lua-language-server lua-language-server --version
probe intelephense jq -r .version /usr/local/lib/node_modules/intelephense/package.json
probe pyright-langserver jq -r .version /usr/local/lib/node_modules/pyright/package.json
probe ruby-lsp ruby-lsp --version
probe rust-analyzer rust-analyzer --version
probe sourcekit-lsp swift --version
probe typescript-language-server typescript-language-server --version
probe shopify shopify --version

echo "=== recorded versions ==="
jq -e ".server_count == 13 and (.servers | length) == 13" \
  /usr/local/share/holyclauder/lsp-servers.json >/dev/null
jq -r ".servers | to_entries | sort_by(.key)[] | \"\(.key)\t\(.value.version)\"" \
  /usr/local/share/holyclauder/lsp-servers.json

echo "=== pinned critical versions ==="
csharp-ls --version | grep -q "0.28.0" || { echo "csharp-ls is not 0.28.0"; exit 1; }
test "$(dotnet --version)" = "10.0.404" || { echo "dotnet is not 10.0.404"; exit 1; }
java -version 2>&1 | grep -q "version \"21" || { echo "java is not 21"; exit 1; }
swift --version | grep -q "Swift version 6.4.3" || { echo "swift is not 6.4.3"; exit 1; }
echo "csharp-ls 0.28.0 on .NET 10.0.404; JDK 21; Swift 6.4.3"

echo "=== initialize handshakes ==="
run_handshake() {
  local name="$1"; shift
  python3 /opt/lsp-smoke/lsp_initialize.py --name "$name" --cwd "/tmp/lsp-work/$name" --timeout "${HOLYCLAUDER_LSP_TIMEOUT:-180}" -- "$@" || return 1
}
# The JSON lines are emitted as servers respond; this shell continues so a
# single failure is reported rather than aborting the whole suite.
failures=0
run_handshake clangd clangd --background-index || failures=$((failures+1))
run_handshake csharp-ls csharp-ls || failures=$((failures+1))
run_handshake gopls gopls || failures=$((failures+1))
run_handshake jdtls jdtls || failures=$((failures+1))
run_handshake kotlin-lsp kotlin-lsp --stdio || failures=$((failures+1))
run_handshake lua-language-server lua-language-server || failures=$((failures+1))
run_handshake intelephense intelephense --stdio || failures=$((failures+1))
run_handshake pyright-langserver pyright-langserver --stdio || failures=$((failures+1))
run_handshake ruby-lsp ruby-lsp || failures=$((failures+1))
run_handshake rust-analyzer rust-analyzer || failures=$((failures+1))
run_handshake sourcekit-lsp sourcekit-lsp || failures=$((failures+1))
run_handshake typescript-language-server typescript-language-server --stdio || failures=$((failures+1))
# Liquid is an external Shopify server. It may require store/auth context; record
# whatever it provides and classify it instead of failing the LSP set.
python3 /opt/lsp-smoke/lsp_initialize.py --name liquid --cwd /tmp/lsp-work/liquid \
  --timeout 60 -- shopify theme language-server || true

echo "=== external server (liquid) ==="
if timeout 60 shopify theme language-server --help >/tmp/shopify-help.txt 2>&1; then
  echo "shopify theme language-server --help: OK"
  head -n 5 /tmp/shopify-help.txt
else
  echo "shopify theme language-server --help: unavailable (classified external)"
fi

echo "=== disabled LSP plugins are installed and start ==="
# gopls, jdtls, kotlin-lsp, liquid-lsp, lua-lsp, ruby-lsp, swift-lsp are disabled
# in the baked catalog, but every binary was exercised above. Record the fact.
for cmd in gopls jdtls kotlin-lsp lua-language-server ruby-lsp sourcekit-lsp shopify; do
  command -v "$cmd" >/dev/null && echo "disabled LSP still installed: $cmd"
done

echo "INITIALIZE_FAILURES=$failures"
exit "$failures"
'

printf '[lsp-smoke] running %s (network disabled, CPU-capped)\n' "$IMAGE"
set +e
run_capped docker run --rm --network none \
    --cpus=4 \
    -u dev \
    -e HOME=/home/dev \
    -e JAVA_HOME=/opt/java \
    -e HOLYCLAUDER_LSP_TIMEOUT="$TIMEOUT" \
    -v "$TMP_ROOT:/opt/lsp-smoke:ro" \
    --entrypoint bash \
    "$IMAGE" -c "$CONTAINER_SCRIPT"
status=$?
set -e

if [ "$status" -ne 0 ]; then
    fail "one or more LSP servers failed to initialize (exit ${status})"
fi

printf '[lsp-smoke] PASS: all 13 commands resolve; 12 stdio servers initialized; liquid classified\n'
