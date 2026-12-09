import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const entrypointScript = fileURLToPath(
  new URL('../scripts/entrypoint.sh', import.meta.url),
);

function seedFunction() {
  const text = readFileSync(entrypointScript, 'utf8');
  const match = text.match(/^seed_baked_plugins\(\) \{[\s\S]*?^\}$/m);
  assert.ok(match, 'entrypoint.sh should define seed_baked_plugins');
  return match[0];
}

function writeJson(path, value) {
  writeFileSync(path, `${JSON.stringify(value, null, 2)}\n`);
}

function readJson(path) {
  return JSON.parse(readFileSync(path, 'utf8'));
}

function sha256(path) {
  return createHash('sha256').update(readFileSync(path)).digest('hex');
}

function makeSeed(root, { instance = 1 } = {}) {
  const seedRoot = join(root, 'seed');
  const pluginRoot = join(seedRoot, 'plugins');
  const versions = instance === 1 ? { a: '1.0.0', b: '2.0.0' } : { a: '1.0.0', b: '2.0.0', c: '3.0.0' };
  const marketplacePath = join(pluginRoot, 'marketplaces', 'x');
  mkdirSync(marketplacePath, { recursive: true });
  writeFileSync(join(marketplacePath, 'marketplace.json'), '{"name":"x"}\n');

  const plugins = {
    'a@x': [
      {
        scope: 'user',
        installPath: join(pluginRoot, 'cache', 'x', 'a', versions.a),
        version: versions.a,
      },
    ],
    'b@y': [
      {
        scope: 'user',
        installPath: join(pluginRoot, 'cache', 'y', 'b', versions.b),
        version: versions.b,
      },
    ],
  };
  if (instance !== 1) {
    plugins['c@z'] = [
      {
        scope: 'user',
        installPath: join(pluginRoot, 'cache', 'z', 'c', versions.c),
        version: versions.c,
      },
    ];
  }
  writeJson(join(pluginRoot, 'installed_plugins.json'), {
    version: 2,
    plugins,
  });
  writeJson(join(pluginRoot, 'known_marketplaces.json'), {
    x: {
      source: { source: 'directory', path: marketplacePath },
      installLocation: marketplacePath,
    },
    y: {
      source: { source: 'directory', path: join(pluginRoot, 'marketplaces', 'y') },
      installLocation: join(pluginRoot, 'marketplaces', 'y'),
    },
  });

  for (const [id, version] of Object.entries(versions)) {
    const marketplace = id === 'a' ? 'x' : id === 'b' ? 'y' : 'z';
    const cacheDir = join(pluginRoot, 'cache', marketplace, id, version);
    mkdirSync(cacheDir, { recursive: true });
    writeFileSync(join(cacheDir, 'plugin.json'), `{"name":"${id}"}\n`);
  }

  writeJson(join(seedRoot, 'manifest.json'), {
    schema_version: 1,
    instance,
    plugins: [
      { id: 'a@x', version: versions.a, enabled: true },
      { id: 'b@y', version: versions.b, enabled: false },
      ...(instance === 1 ? [] : [{ id: 'c@z', version: versions.c, enabled: true }]),
    ],
  });
  return { seedRoot, pluginRoot };
}

function lockTree(path) {
  for (const entry of readdirSync(path, { withFileTypes: true })) {
    const full = join(path, entry.name);
    if (entry.isDirectory()) {
      lockTree(full);
      chmodSync(full, 0o555);
    } else {
      chmodSync(full, 0o444);
    }
  }
  chmodSync(path, 0o555);
}

function unlockTree(path) {
  chmodSync(path, 0o755);
  for (const entry of readdirSync(path, { withFileTypes: true })) {
    const full = join(path, entry.name);
    if (entry.isDirectory()) {
      unlockTree(full);
    } else {
      chmodSync(full, 0o644);
    }
  }
}

function runSeed({ seedRoot, pluginRoot }, stateRoot, configDir) {
  const harness = join(stateRoot, 'harness.sh');
  const fn = seedFunction();
  writeFileSync(
    harness,
    `#!/usr/bin/env bash
set -euo pipefail
CLAUDE_STATE_DIR="$1"
CLAUDE_PLUGIN_STATE_DIR="$2"
CLAUDE_PLUGIN_SEED_DIR="$3"
CLAUDE_SEED_MARKER="$CLAUDE_STATE_DIR/.holyclauder-seed-version"
DEV_USER=dev
PUID=1000
PGID=1000
is_root() { return 1; }
log() { printf '[log] %s\\n' "$*"; }
warn() { printf '[warn] %s\\n' "$*" >&2; }
${fn}
seed_baked_plugins
`,
  );
  const result = spawnSync(
    'bash',
    [harness, configDir, seedRoot, seedRoot],
    { encoding: 'utf8', env: { ...process.env } },
  );
  assert.equal(result.status, 0, result.stderr);
  return result;
}

function setup(t) {
  const root = mkdtempSync(join(tmpdir(), 'holyclauder-plugin-seed-'));
  t.after(() => {
    try {
      unlockTree(root);
    } catch {
      // Best-effort cleanup of a partially written tree.
    }
    rmSync(root, { recursive: true, force: true });
  });
  const stateRoot = join(root, 'state');
  const configDir = join(root, 'claude');
  mkdirSync(stateRoot, { recursive: true });
  mkdirSync(configDir, { recursive: true });
  const seed = makeSeed(root);
  lockTree(seed.seedRoot);
  return { root, stateRoot, configDir, seed };
}

test('first start seeds the baked plugin root and writes a hash marker', (t) => {
  const { stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const pluginsDir = join(configDir, 'plugins');
  assert.ok(existsSync(join(pluginsDir, 'cache', 'x', 'a', '1.0.0', 'plugin.json')));
  const installed = readJson(join(pluginsDir, 'installed_plugins.json'));
  assert.deepEqual(Object.keys(installed.plugins).sort(), ['a@x', 'b@y']);

  const marker = readFileSync(
    join(configDir, '.holyclauder-seed-version'),
    'utf8',
  ).trim();
  assert.equal(marker, sha256(join(seed.seedRoot, 'manifest.json')));
});

test('a second start with an unchanged manifest preserves user state', (t) => {
  const { stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'installed_plugins.json');
  const userState = readJson(userFile);
  userState.plugins['a@x'][0].version = 'user-edit';
  userState.plugins['u@user'] = [
    { scope: 'user', installPath: '/home/dev/.claude/plugins/cache/user/u/9.9.9', version: '9.9.9' },
  ];
  delete userState.plugins['b@y'];
  writeJson(userFile, userState);
  const before = readFileSync(userFile, 'utf8');

  const result = runSeed(seed, stateRoot, configDir);
  assert.match(result.stdout + result.stderr, /already seeded/i);
  assert.equal(readFileSync(userFile, 'utf8'), before);
  const after = readJson(userFile);
  assert.equal(after.plugins['a@x'][0].version, 'user-edit');
  assert.ok(after.plugins['u@user']);
  assert.equal(after.plugins['b@y'], undefined, 'unchanged manifest must not re-seed');
});

test('a changed manifest re-seeds while preserving user installs and edits', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'installed_plugins.json');
  const userState = readJson(userFile);
  userState.plugins['a@x'][0].version = 'user-edit';
  userState.plugins['u@user'] = [
    { scope: 'user', installPath: '/home/dev/.claude/plugins/cache/user/u/9.9.9', version: '9.9.9' },
  ];
  writeJson(userFile, userState);

  // Replace the baked seed with the next catalog generation.
  unlockTree(seed.seedRoot);
  rmSync(seed.seedRoot, { recursive: true, force: true });
  const next = makeSeed(root, { instance: 2 });
  lockTree(next.seedRoot);

  const result = runSeed(next, stateRoot, configDir);
  assert.match(result.stdout + result.stderr, /seeded baked plugins/i);
  const after = readJson(userFile);
  assert.equal(after.plugins['a@x'][0].version, 'user-edit');
  assert.ok(after.plugins['u@user'], 'user-installed plugin must survive a re-seed');
  assert.ok(after.plugins['c@z'], 'new baked plugin must be added on a manifest change');
  assert.ok(existsSync(join(configDir, 'plugins', 'cache', 'z', 'c', '3.0.0', 'plugin.json')));
});

test('seeding works with a read-only seed tree', (t) => {
  const { stateRoot, configDir, seed } = setup(t);
  // setup() already chmods the seed read-only; assert and run again.
  assert.equal(readFileSync(join(seed.seedRoot, 'manifest.json'), 'utf8').length > 0, true);
  const result = runSeed(seed, stateRoot, configDir);
  assert.equal(result.status, 0, result.stderr);
  assert.ok(existsSync(join(configDir, 'plugins', 'installed_plugins.json')));
});

test('the marker is only rewritten when the manifest hash changes', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);
  const markerPath = join(configDir, '.holyclauder-seed-version');
  const first = readFileSync(markerPath, 'utf8');

  runSeed(seed, stateRoot, configDir);
  assert.equal(readFileSync(markerPath, 'utf8'), first);

  unlockTree(seed.seedRoot);
  rmSync(seed.seedRoot, { recursive: true, force: true });
  const next = makeSeed(root, { instance: 2 });
  lockTree(next.seedRoot);
  runSeed(next, stateRoot, configDir);
  assert.notEqual(readFileSync(markerPath, 'utf8'), first);
});
