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
  statSync,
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

function seedHash(seedRoot) {
  return createHash('sha256')
    .update('holyclauder-plugin-seed-v2\n')
    .update(readFileSync(join(seedRoot, 'manifest.json')))
    .update(readFileSync(join(seedRoot, 'plugins', 'known_marketplaces.json')))
    .digest('hex');
}

function makeSeed(root, { instance = 1 } = {}) {
  const seedRoot = join(root, 'seed');
  const pluginRoot = join(seedRoot, 'plugins');
  const versions = instance === 1 ? { a: '1.0.0', b: '2.0.0' } : { a: '1.1.0', b: '2.0.0', c: '3.0.0' };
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

  writeJson(join(seedRoot, 'settings-seed.json'), {
    enabledPlugins: Object.fromEntries(Object.keys(plugins).map((id) => [id, true])),
    extraKnownMarketplaces: {
      'claude-plugins-official': {
        source: { source: 'github', repo: 'anthropics/claude-plugins-official' },
        autoUpdate: false,
      },
      utarn: {
        source: { source: 'directory', path: join(pluginRoot, 'marketplaces', 'utarn') },
        autoUpdate: false,
      },
      firebase: {
        source: { source: 'directory', path: join(pluginRoot, 'marketplaces', 'firebase') },
        autoUpdate: false,
      },
    },
  });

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
CLAUDE_SETTINGS_PATH="$CLAUDE_STATE_DIR/settings.json"
CLAUDE_SETTINGS_SEED="$3/settings-seed.json"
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
  assert.equal(marker, seedHash(seed.seedRoot));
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

test('a changed manifest repairs a stale baked marketplace registry', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'known_marketplaces.json');
  const userState = readJson(userFile);
  // Simulate a volume seeded by the broken image: the baked entry is wrong and
  // the user also added a marketplace of their own.
  userState.x = {
    source: { source: 'directory', path: '/broken/x', staleKey: 'legacy' },
    installLocation: '/broken/x',
  };
  userState['user-market'] = {
    source: { source: 'directory', path: '/user/market' },
    installLocation: '/user/market',
  };
  writeJson(userFile, userState);

  const baked = readJson(join(seed.seedRoot, 'plugins', 'known_marketplaces.json'));
  const next = replaceSeed(root, seed);
  runSeed(next, stateRoot, configDir);

  const after = readJson(userFile);
  assert.deepEqual(
    after.x,
    baked.x,
    'the baked marketplace entry must replace the stale one on upgrade',
  );
  assert.equal(
    after.x.source.staleKey,
    undefined,
    'a shallow replace must not keep stale keys from the old entry',
  );
  assert.deepEqual(after['user-market'], userState['user-market']);
});

test('a changed manifest repairs the official marketplace source in settings', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  // Simulate settings written by the pre-fix image: the reserved official
  // marketplace uses a directory source, plus a user token and marketplace.
  const settingsPath = join(configDir, 'settings.json');
  writeJson(settingsPath, {
    env: { ANTHROPIC_AUTH_TOKEN: 'fake-token-123' },
    extraKnownMarketplaces: {
      'claude-plugins-official': {
        source: { source: 'directory', path: '/old/official' },
      },
      'user-market': {
        source: { source: 'directory', path: '/user/market' },
      },
    },
  });

  const next = replaceSeed(root, seed);
  runSeed(next, stateRoot, configDir);

  const settings = readJson(settingsPath);
  assert.deepEqual(settings.extraKnownMarketplaces['claude-plugins-official'].source, {
    source: 'github',
    repo: 'anthropics/claude-plugins-official',
  });
  assert.equal(
    settings.extraKnownMarketplaces['claude-plugins-official'].path,
    undefined,
    'the stale directory path must not survive the repair',
  );
  assert.equal(settings.extraKnownMarketplaces['claude-plugins-official'].autoUpdate, false);
  assert.ok(settings.extraKnownMarketplaces['user-market'], 'user marketplaces survive');
  assert.equal(settings.env.ANTHROPIC_AUTH_TOKEN, 'fake-token-123');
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

function replaceSeed(root, seed) {
  unlockTree(seed.seedRoot);
  rmSync(seed.seedRoot, { recursive: true, force: true });
  const next = makeSeed(root, { instance: 2 });
  lockTree(next.seedRoot);
  return next;
}

test('an untouched baked plugin is upgraded across a changed manifest', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'installed_plugins.json');
  assert.equal(readJson(userFile).plugins['a@x'][0].version, '1.0.0');

  const next = replaceSeed(root, seed);
  runSeed(next, stateRoot, configDir);

  const after = readJson(userFile);
  assert.equal(
    after.plugins['a@x'][0].version,
    '1.1.0',
    'an untouched baked plugin must follow the new image version',
  );
  assert.match(after.plugins['a@x'][0].installPath, /cache\/x\/a\/1\.1\.0$/);
  assert.equal(after.plugins['b@y'][0].version, '2.0.0');
  assert.ok(
    existsSync(join(configDir, 'plugins', 'cache', 'x', 'a', '1.1.0', 'plugin.json')),
    'the upgraded plugin cache must be copied into the user tree',
  );

  const snapshot = readJson(
    join(configDir, 'plugins', '.holyclauder-baked-snapshot.json'),
  );
  assert.equal(snapshot.plugins['a@x'][0].version, '1.1.0');
});

test('a user-edited plugin is preserved when the baked version changes', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'installed_plugins.json');
  const userState = readJson(userFile);
  userState.plugins['a@x'][0].version = 'user-edit';
  writeJson(userFile, userState);

  const next = replaceSeed(root, seed);
  runSeed(next, stateRoot, configDir);

  const after = readJson(userFile);
  assert.equal(after.plugins['a@x'][0].version, 'user-edit');
});

test('a user-installed plugin is preserved across a re-seed', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'installed_plugins.json');
  const userState = readJson(userFile);
  userState.plugins['u@user'] = [
    { scope: 'user', installPath: '/home/dev/.claude/plugins/cache/user/u/9.9.9', version: '9.9.9' },
  ];
  writeJson(userFile, userState);

  const next = replaceSeed(root, seed);
  runSeed(next, stateRoot, configDir);

  const after = readJson(userFile);
  assert.deepEqual(after.plugins['u@user'], userState.plugins['u@user']);
});

test('a user-uninstalled baked plugin stays removed after a re-seed', (t) => {
  const { root, stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'installed_plugins.json');
  const userState = readJson(userFile);
  delete userState.plugins['b@y'];
  writeJson(userFile, userState);

  const next = replaceSeed(root, seed);
  runSeed(next, stateRoot, configDir);

  const after = readJson(userFile);
  assert.equal(
    after.plugins['b@y'],
    undefined,
    'a plugin the user removed must not be re-added by a manifest change',
  );
  assert.ok(after.plugins['c@z'], 'genuinely new baked plugins are still added');
});

test('the baked snapshot records the applied baked plugin records', (t) => {
  const { stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const snapshot = readJson(
    join(configDir, 'plugins', '.holyclauder-baked-snapshot.json'),
  );
  assert.equal(snapshot.version, 2);
  assert.deepEqual(Object.keys(snapshot.plugins).sort(), ['a@x', 'b@y']);
  assert.equal(snapshot.plugins['a@x'][0].version, '1.0.0');
  assert.equal(snapshot.plugins['b@y'][0].version, '2.0.0');
});

// ---------------------------------------------------------------------------
// Token-free settings seeding.
// ---------------------------------------------------------------------------

function settingsSeedFunction() {
  const text = readFileSync(entrypointScript, 'utf8');
  const match = text.match(/^seed_claude_settings\(\) \{[\s\S]*?^\}$/m);
  assert.ok(match, 'entrypoint.sh should define seed_claude_settings');
  return match[0];
}

function runSettingsSeed(t, { seedContent = '{"enabledPlugins":{}}\n', existing = null } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'holyclauder-settings-seed-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const configDir = join(root, 'claude');
  mkdirSync(configDir, { recursive: true });
  const seed = join(root, 'settings-seed.json');
  if (seedContent !== null) {
    writeFileSync(seed, seedContent);
  }
  const settingsPath = join(configDir, 'settings.json');
  if (existing !== null) {
    writeFileSync(settingsPath, existing, { mode: 0o600 });
  }
  const harness = join(root, 'harness.sh');
  writeFileSync(
    harness,
    `#!/usr/bin/env bash
set -euo pipefail
CLAUDE_SETTINGS_PATH="$1"
CLAUDE_SETTINGS_SEED="$2"
PUID=1000
PGID=1000
is_root() { return 1; }
log() { printf '[log] %s\\n' "$*"; }
warn() { printf '[warn] %s\\n' "$*" >&2; }
${settingsSeedFunction()}
seed_claude_settings
`,
  );
  const result = spawnSync('bash', [harness, settingsPath, seed], {
    encoding: 'utf8',
    env: { ...process.env },
  });
  assert.equal(result.status, 0, result.stderr);
  return { root, configDir, settingsPath, result };
}

test('an empty config directory is seeded with the token-free settings file', (t) => {
  const seedContent = `${JSON.stringify({ enabledPlugins: { 'a@x': true } }, null, 2)}\n`;
  const { settingsPath, result } = runSettingsSeed(t, { seedContent });
  assert.equal(readFileSync(settingsPath, 'utf8'), seedContent);
  assert.equal(statSync(settingsPath).mode & 0o777, 0o600);
  assert.match(result.stdout, /seeded token-free Claude settings/);
});

test('an existing settings file is never overwritten by the seed', (t) => {
  const existing = '{"env":{"ANTHROPIC_AUTH_TOKEN":"user-token"}}\n';
  const { settingsPath, result } = runSettingsSeed(t, { existing });
  assert.equal(readFileSync(settingsPath, 'utf8'), existing);
  assert.match(result.stdout, /preserving existing Claude settings/);
});

test('a missing settings seed is not an error', (t) => {
  const { configDir } = runSettingsSeed(t, { seedContent: null });
  assert.equal(existsSync(join(configDir, 'settings.json')), false);
});

test('an unchanged manifest restores a missing upgrade baseline without re-seeding', (t) => {
  const { stateRoot, configDir, seed } = setup(t);
  runSeed(seed, stateRoot, configDir);

  const userFile = join(configDir, 'plugins', 'installed_plugins.json');
  const userState = readJson(userFile);
  userState.plugins['u@user'] = [
    { scope: 'user', installPath: '/home/dev/.claude/plugins/cache/user/u/9.9.9', version: '9.9.9' },
  ];
  writeJson(userFile, userState);
  const before = readFileSync(userFile, 'utf8');

  rmSync(join(configDir, 'plugins', '.holyclauder-baked-snapshot.json'));

  const result = runSeed(seed, stateRoot, configDir);
  assert.match(result.stdout + result.stderr, /already seeded/i);
  assert.equal(readFileSync(userFile, 'utf8'), before);
  const snapshot = readJson(
    join(configDir, 'plugins', '.holyclauder-baked-snapshot.json'),
  );
  assert.deepEqual(Object.keys(snapshot.plugins).sort(), ['a@x', 'b@y']);
});
