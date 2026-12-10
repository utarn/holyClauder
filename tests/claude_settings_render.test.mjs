import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const root = fileURLToPath(new URL('..', import.meta.url));
const renderScript = join(root, 'scripts', 'render-claude-settings.sh');
const template = join(root, 'templates', 'claude-settings.json');
const TOKEN = 'test-token-123456';

function withDir(t) {
  const dir = mkdtempSync(join(tmpdir(), 'holyclauder-settings-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function run(dir, args = [], env = {}) {
  return spawnSync('bash', [renderScript, '--dir', dir, ...args], {
    encoding: 'utf8',
    stdio: 'pipe',
    env: {
      ...process.env,
      HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: '',
      ...env,
    },
  });
}

function settingsPath(dir) {
  return join(dir, 'settings.json');
}

// Run the renderer detached from the controlling terminal so the /dev/tty
// fallback cannot prompt (and block) when an invalid or missing token is
// expected to fail.
function runNoTty(t, dir, args = [], env = {}) {
  if (spawnSync('setsid', ['true']).error) {
    t.skip('setsid not installed');
    return null;
  }
  return spawnSync('setsid', ['bash', renderScript, '--dir', dir, ...args], {
    encoding: 'utf8',
    stdio: 'pipe',
    timeout: 30000,
    env: {
      ...process.env,
      HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: '',
      ...env,
    },
  });
}

test('renders the supplied settings with the prompted token at 0600', (t) => {
  const dir = withDir(t);
  const result = run(dir, [], { HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: TOKEN });

  assert.equal(result.status, 0, result.stderr);
  const settings = JSON.parse(readFileSync(settingsPath(dir), 'utf8'));
  assert.equal(settings.env.ANTHROPIC_AUTH_TOKEN, TOKEN);
  assert.equal(settings.env.ANTHROPIC_BASE_URL, 'https://coding.scigrad.com');
  assert.equal(settings.env.CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT, '1');
  assert.equal(settings.model, 'sonnet');
  assert.equal(settings.alwaysThinkingEnabled, true);
  assert.equal(settings.enabledPlugins['utarn-skills@utarn'], true);
  assert.equal(settings.enabledPlugins['firebase@firebase'], true);
  const enabledPlugins = settings.enabledPlugins;
  assert.equal(Object.keys(enabledPlugins).length, 29);
  assert.equal(
    Object.values(enabledPlugins).filter((value) => value === true).length,
    13,
  );
  assert.equal(
    Object.values(enabledPlugins).filter((value) => value === false).length,
    16,
  );
  for (const extra of [
    'context7@claude-plugins-official',
    'brightdata-plugin@claude-plugins-official',
    'stripe@claude-plugins-official',
    'figma@claude-plugins-official',
  ]) {
    assert.equal(enabledPlugins[extra], false, `${extra} must be installed but off`);
  }
  assert.deepEqual(
    Object.keys(settings.extraKnownMarketplaces).sort(),
    ['claude-plugins-official', 'firebase', 'utarn'],
  );
  const official = settings.extraKnownMarketplaces['claude-plugins-official'];
  assert.equal(official.source.source, 'github');
  assert.equal(official.source.repo, 'anthropics/claude-plugins-official');
  assert.equal(official.autoUpdate, false);
  for (const name of ['utarn', 'firebase']) {
    const marketplace = settings.extraKnownMarketplaces[name];
    assert.equal(marketplace.source.source, 'directory');
    assert.equal(
      marketplace.source.path,
      `/usr/local/share/holyclauder/plugins/marketplaces/${name}`,
    );
    assert.equal(marketplace.autoUpdate, false);
  }
  assert.equal(statSync(settingsPath(dir)).mode & 0o777, 0o600);
  assert.equal(statSync(dir).mode & 0o777, 0o700);
  assert.ok(!result.stdout.includes(TOKEN), 'stdout must not contain the token');
  assert.ok(!result.stderr.includes(TOKEN), 'stderr must not contain the token');
});

test('preserves an existing valid settings file on re-run', (t) => {
  const dir = withDir(t);
  assert.equal(run(dir, [], { HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: TOKEN }).status, 0);
  const before = readFileSync(settingsPath(dir), 'utf8');

  const second = run(dir, [], { HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'another-token-999' });
  assert.equal(second.status, 0, second.stderr);
  assert.equal(readFileSync(settingsPath(dir), 'utf8'), before);
  assert.match(second.stdout, /preserving/i);
});

test('--reset-key rewrites the token', (t) => {
  const dir = withDir(t);
  assert.equal(run(dir, [], { HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: TOKEN }).status, 0);

  const reset = run(dir, ['--reset-key'], {
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'replacement-token-777',
  });
  assert.equal(reset.status, 0, reset.stderr);
  const settings = JSON.parse(readFileSync(settingsPath(dir), 'utf8'));
  assert.equal(settings.env.ANTHROPIC_AUTH_TOKEN, 'replacement-token-777');
});

test('fails non-interactively when no token is provided', (t) => {
  const dir = withDir(t);
  const result = runNoTty(t, dir);
  if (!result) {
    return;
  }
  assert.equal(result.error, undefined, 'the renderer must not hang without a terminal');
  assert.notEqual(result.status, 0);
  assert.equal(result.status, 2);
  assert.match(result.stderr + result.stdout, /token/i);
  assert.throws(() => readFileSync(settingsPath(dir), 'utf8'));
});

test('rejects the literal placeholder token', (t) => {
  const dir = withDir(t);
  const result = runNoTty(t, dir, [], { HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: '[PLACEHOLDER]' });
  if (!result) {
    return;
  }
  assert.equal(result.status, 2);
  assert.throws(() => readFileSync(settingsPath(dir), 'utf8'));
});

test('rejects a token shorter than eight characters', (t) => {
  const dir = withDir(t);
  const result = runNoTty(t, dir, [], { HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'short' });
  if (!result) {
    return;
  }
  assert.equal(result.status, 2);
  assert.throws(() => readFileSync(settingsPath(dir), 'utf8'));
});

test('refuses to overwrite invalid JSON without --reset-key', (t) => {
  const dir = withDir(t);
  const path = settingsPath(dir);
  writeFileSync(path, '{not json', { mode: 0o600 });
  const result = run(dir, [], { HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: TOKEN });
  assert.equal(result.status, 3);
  assert.equal(readFileSync(path, 'utf8'), '{not json');
});

test('the template contains no real secret', () => {
  const text = readFileSync(template, 'utf8');
  assert.match(text, /\[PLACEHOLDER\]/);
  assert.doesNotMatch(text, /cpk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{16,}/);
});
