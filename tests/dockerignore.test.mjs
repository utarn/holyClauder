import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const dockerignore = readFileSync(
  fileURLToPath(new URL('../.dockerignore', import.meta.url)),
  'utf8',
);

// Docker matches .dockerignore patterns against the build-context root. A bare
// `__pycache__/` only excludes the top level, so nested caches (for example
// scripts/holyclauder_router/__pycache__ created by a local test run) leak into
// the image. The `**/` prefix is required for every-depth exclusion.
const patterns = dockerignore
  .split('\n')
  .map((line) => line.trim())
  .filter((line) => line !== '' && !line.startsWith('#'));

test('nested Python bytecode caches are excluded at every depth', () => {
  assert.ok(patterns.includes('**/__pycache__/'), 'missing **/__pycache__/');
  assert.ok(patterns.includes('**/*.py[cod]'), 'missing **/*.py[cod]');
  assert.ok(patterns.includes('**/*.pyo'), 'missing **/*.pyo');
});

test('root-only Python cache patterns are not used', () => {
  assert.ok(!patterns.includes('__pycache__/'), 'bare __pycache__/ misses nested caches');
  assert.ok(!patterns.includes('*.py[cod]'), 'bare *.py[cod] misses nested bytecode');
});

test('runtime secrets and state stay out of the build context', () => {
  for (const pattern of ['.env', '.env.*', 'data/', 'workspace/', 'tests/']) {
    assert.ok(patterns.includes(pattern), `missing build-context exclusion '${pattern}'`);
  }
});
