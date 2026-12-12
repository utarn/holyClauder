// Executes the exact address-bar normalizer embedded in the picker page.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import vm from 'node:vm';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));

function getNormalizerSource() {
  const result = spawnSync(
    'python3',
    [
      '-I',
      '-c',
      [
        'import json, sys',
        'sys.path.insert(0, "scripts")',
        'from holyclauder_router.browser_picker import PICKER_ADDRESS_NORMALIZER_JS',
        'json.dump({"source": PICKER_ADDRESS_NORMALIZER_JS}, sys.stdout)',
      ].join('\n'),
    ],
    { cwd: repoRoot, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout).source;
}

const context = vm.createContext({ URL });
vm.runInContext(
  `${getNormalizerSource()}\nglobalThis.normalizePickerAddress = normalizePickerAddress;`,
  context,
);
const normalize = context.normalizePickerAddress;

test('accepts host:port, bare hosts, and full http(s) URLs', () => {
  assert.equal(normalize('localhost:5173'), 'http://localhost:5173/');
  assert.equal(normalize('web:3000'), 'http://web:3000/');
  assert.equal(normalize('example.com'), 'http://example.com/');
  assert.equal(normalize('example.com:8080/path'), 'http://example.com:8080/path');
  assert.equal(normalize('[::1]:5173'), 'http://[::1]:5173/');
  assert.equal(normalize('127.0.0.1:8080'), 'http://127.0.0.1:8080/');
  assert.equal(normalize('//example.com'), 'http://example.com/');
  assert.equal(normalize('https://x/y'), 'https://x/y');
  assert.equal(normalize('HTTP://Example.COM/p'), 'http://example.com/p');
});

test('rejects empty input and unsafe or malformed schemes', () => {
  assert.equal(normalize(''), null);
  assert.equal(normalize('   '), null);
  assert.equal(normalize(null), null);
  assert.equal(normalize('javascript:alert(1)'), null);
  assert.equal(normalize('data:text/html,<h1>x</h1>'), null);
  assert.equal(normalize('mailto:user@example.com'), null);
  assert.equal(normalize('localhost:abc'), null);
});
