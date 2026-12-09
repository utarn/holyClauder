import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));
const dockerfile = readFileSync(
  fileURLToPath(new URL('../Dockerfile', import.meta.url)),
  'utf8',
);

test('Dockerfile installs holyclauder_router alongside terminal-router.py and verifies non-root import', () => {
  assert.match(
    dockerfile,
    /COPY scripts\/holyclauder_router\/ \/usr\/local\/bin\/holyclauder_router\//,
    'Dockerfile must copy scripts/holyclauder_router/ into /usr/local/bin/holyclauder_router/',
  );
  assert.match(
    dockerfile,
    /find \/usr\/local\/bin\/holyclauder_router -type d -exec chmod 0755/,
    'Dockerfile must make holyclauder_router package directories traversable by non-root dev',
  );
  assert.match(
    dockerfile,
    /find \/usr\/local\/bin\/holyclauder_router -type f -exec chmod 0644/,
    'Dockerfile must make holyclauder_router module files readable by non-root dev',
  );
  assert.match(
    dockerfile,
    /runuser -u dev -- .*import holyclauder_router, holyclauder_router\.security/,
    'Dockerfile must verify non-root dev can import holyclauder_router at build time',
  );
});

test('terminal-router.py entrypoint authenticates, serves Dashboard at /, and preserves /shell, /claude, and /database routes', () => {
  const source = `
import asyncio
import base64
import importlib.util
import json
import os
import sys
import types

os.environ["TTYD_PASSWORD"] = "test-secret"

aiohttp = types.ModuleType("aiohttp")
class Dummy:
    pass
class DummyResponse:
    def __init__(self, status=200, text=None, body=None, content_type=None, charset=None, headers=None):
        self.status = status
        self.text = text
        self.body = body
        self.content_type = content_type
        self.charset = charset
        self.headers = headers or {}
aiohttp.ClientSession = Dummy
aiohttp.ClientTimeout = Dummy
aiohttp.WSMsgType = Dummy
aiohttp.web = types.SimpleNamespace(
    Request=Dummy,
    Application=Dummy,
    StreamResponse=Dummy,
    Response=DummyResponse,
    WebSocketResponse=Dummy,
    run_app=lambda *args, **kwargs: None,
)
sys.modules["aiohttp"] = aiohttp

multi = types.ModuleType("multidict")
multi.CIMultiDict = dict
sys.modules["multidict"] = multi

html = types.ModuleType("terminal_router_html")
html.is_terminal_index = lambda method, target: False
html.rewrite_response = lambda *args: (args[2], False)
sys.modules["terminal_router_html"] = html

spec = importlib.util.spec_from_file_location("router", "scripts/terminal-router.py")
router = importlib.util.module_from_spec(spec)
spec.loader.exec_module(router)

token = base64.b64encode(b":test-secret").decode("ascii")
ok_req = types.SimpleNamespace(
    method="GET",
    raw_path="/",
    headers={"Authorization": f"Basic {token}"},
    app={},
)
bad_req = types.SimpleNamespace(
    method="GET",
    raw_path="/",
    headers={"Authorization": "Basic d3Jvbmc="},
    app={},
)

unauth_resp = asyncio.run(router.handle(bad_req))
auth_resp = asyncio.run(router.handle(ok_req))

print(json.dumps({
    "auth_ok": router.is_authenticated(ok_req),
    "auth_bad": router.is_authenticated(bad_req),
    "root_proxy": router.route("/"),
    "root_unauth_status": unauth_resp.status,
    "root_unauth_challenge": unauth_resp.headers.get("WWW-Authenticate"),
    "root_auth_status": auth_resp.status,
    "root_auth_type": auth_resp.content_type,
    "root_has_dashboard": "hc-dashboard" in (auth_resp.text or ""),
    "root_has_bar": "hc-mc-bar" in (auth_resp.text or ""),
    "shell": router.route("/shell"),
    "shell_ws": router.route("/shell/ws"),
    "shell_token": router.route("/shell/token"),
    "claude": router.route("/claude"),
    "database": router.route("/database"),
    "unknown": router.route("/does-not-exist"),
}))
`;
  const result = spawnSync('python3', ['-I', '-c', source], {
    cwd: repoRoot,
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  const parsed = JSON.parse(result.stdout);
  assert.equal(parsed.auth_ok, true);
  assert.equal(parsed.auth_bad, false);
  assert.equal(parsed.root_proxy, null);
  assert.equal(parsed.root_unauth_status, 401);
  assert.equal(parsed.root_unauth_challenge, 'Basic realm="holyclauder"');
  assert.equal(parsed.root_auth_status, 200);
  assert.equal(parsed.root_auth_type, 'text/html');
  assert.equal(parsed.root_has_dashboard, true);
  assert.equal(parsed.root_has_bar, true);
  assert.deepEqual(parsed.shell, ['http://127.0.0.1:7682', '/shell/']);
  assert.deepEqual(parsed.shell_ws, ['http://127.0.0.1:7682', '/shell/ws']);
  assert.deepEqual(parsed.shell_token, ['http://127.0.0.1:7682', '/shell/token']);
  assert.deepEqual(parsed.claude, ['http://127.0.0.1:7683', '/claude/']);
  assert.deepEqual(parsed.database, ['http://pgadmin:80', '/database/']);
  assert.equal(parsed.unknown, null);
});

test('Python security contract and package test suite passes', () => {
  const result = spawnSync(
    'python3',
    ['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_terminal_router_security.py', '-v'],
    {
      cwd: repoRoot,
      encoding: 'utf8',
    },
  );
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
});
