import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const workflow = readFileSync(
  fileURLToPath(new URL('../.github/workflows/publish-debian-dev.yml', import.meta.url)),
  'utf8',
);

test('runs daily and by manual dispatch with a force input', () => {
  assert.match(workflow, /^ {2}schedule:$/m);
  assert.match(workflow, /^ {4}- cron: "/m);
  assert.match(workflow, /^ {2}workflow_dispatch:$/m);
  assert.match(workflow, /^ {6}force:$/m);
  assert.match(workflow, /^ {8}type: boolean$/m);
});

test('targets the dedicated runner and is serialized', () => {
  assert.match(workflow, /^ {4}runs-on: holyclauder-linux$/m);
  assert.match(workflow, /^ {2}group: holyclauder-debian-dev-publish$/m);
  assert.match(workflow, /^ {2}cancel-in-progress: false$/m);
});

test('publishes registry2.zarimpun.com/ddmt/debian-dev', () => {
  assert.match(workflow, /^ {2}REGISTRY: registry2\.zarimpun\.com$/m);
  assert.match(workflow, /^ {2}IMAGE_NAME: registry2\.zarimpun\.com\/ddmt\/debian-dev$/m);
});

test('logs in with secrets via stdin', () => {
  assert.match(workflow, /secrets\.REGISTRY_USERNAME/);
  assert.match(workflow, /secrets\.REGISTRY_PASSWORD/);
  assert.match(workflow, /--password-stdin/);
  assert.doesNotMatch(workflow, /echo[^\n]*REGISTRY_(USERNAME|PASSWORD)/);
});

test('runs the publisher and wires the force input', () => {
  assert.match(workflow, /node scripts\/publish-debian-dev\.mjs --image "\$IMAGE_NAME"/);
  assert.match(workflow, /--force/);
  assert.match(workflow, /inputs\.force/);
});

test('persists the buildx state and verifies the native host', () => {
  assert.match(workflow, /^ {10}name: holyclauder-linux$/m);
  assert.match(workflow, /^ {10}keep-state: true$/m);
  assert.match(workflow, /run: test "\$\(uname -m\)" = x86_64/);
});
