import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));

// Import scripts/terminal-router.py with stand-ins for its third-party imports
// so this test runs on a host without aiohttp installed.
function runRouter(body) {
  const source = `
import importlib.util
import os
import sys
import types

os.environ["TTYD_PASSWORD"] = "secret"

aiohttp = types.ModuleType("aiohttp")


class Dummy:
    pass


aiohttp.ClientSession = Dummy
aiohttp.ClientTimeout = Dummy
aiohttp.WSMsgType = Dummy
aiohttp.web = types.SimpleNamespace(
    Request=Dummy,
    Application=Dummy,
    StreamResponse=Dummy,
    Response=Dummy,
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
${body}
`;
  const result = spawnSync('python3', ['-I', '-c', source], {
    cwd: repoRoot,
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

test('/database routes to the pgAdmin backend without stripping the prefix', () => {
  const out = runRouter(`
import json
print(json.dumps({
    "backend": router.PGADMIN_BACKEND,
    "bare": router.route("/database"),
    "trailing": router.route("/database/"),
    "nested": router.route("/database/login?next=/database/"),
    "shell": router.route("/shell"),
}))
`);
  const result = JSON.parse(out);
  assert.equal(result.backend, 'http://pgadmin:80');
  assert.deepEqual(result.bare, ['http://pgadmin:80', '/database/']);
  assert.deepEqual(result.trailing, ['http://pgadmin:80', '/database/']);
  assert.deepEqual(result.nested, [
    'http://pgadmin:80',
    '/database/login?next=/database/',
  ]);
  assert.equal(result.shell[0], 'http://127.0.0.1:7682');
});

test('pgAdmin requests set the subpath proxy headers and overwrite client values', () => {
  const out = runRouter(`
import json


class Request:
    scheme = "http"
    remote = "127.0.0.1"
    headers = {
        "Host": "127.0.0.1:7681",
        "X-Script-Name": "/evil",
        "X-Scheme": "https",
        "X-Forwarded-Proto": "https",
    }


headers = router.forward_request_headers(Request())
headers = router.pgadmin_headers(Request(), headers)
print(json.dumps(headers))
`);
  const headers = JSON.parse(out);
  assert.equal(headers['X-Script-Name'], '/database');
  assert.equal(headers['X-Scheme'], 'http');
  assert.equal(headers['X-Forwarded-Proto'], 'http');
  assert.equal(headers['X-Forwarded-For'], '127.0.0.1');
  assert.equal(headers['X-Forwarded-Port'], '7681');
  assert.equal(headers['Host'], '127.0.0.1:7681');
});
