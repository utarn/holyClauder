import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  existsSync,
  mkdtempSync,
  readFileSync,
  rmSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const root = fileURLToPath(new URL('..', import.meta.url));
const fixtures = join(root, 'tests', 'fixtures');
const listFixturePath = join(fixtures, 'claude-plugin-list.json');

const DETAILS_PLUGINS = [
  // official marketplace (one LSP and one authored plugin)
  'php-lsp@claude-plugins-official',
  'code-review@claude-plugins-official',
  'utarn-skills@utarn',
  'firebase@firebase',
];

function readList() {
  return JSON.parse(readFileSync(listFixturePath, 'utf8'));
}

test('the real CLI catalog fixture has zero registry errors', () => {
  const catalog = readList().filter((plugin) => !plugin.id.endsWith('@builtin'));
  assert.equal(catalog.length, 29, 'catalog plugin count');
  assert.equal(catalog.filter((plugin) => plugin.enabled).length, 13, 'enabled count');
  assert.equal(catalog.filter((plugin) => !plugin.enabled).length, 16, 'disabled count');
  for (const plugin of catalog) {
    assert.deepEqual(
      plugin.errors ?? [],
      [],
      `${plugin.id} must resolve without registry errors`,
    );
  }
});

test('the real CLI details fixtures resolve enabled plugins', () => {
  for (const id of DETAILS_PLUGINS) {
    const text = readFileSync(join(fixtures, 'plugin-details', `${id}.txt`), 'utf8');
    assert.doesNotMatch(text, /corrupt/i, `${id} must not report registry corruption`);
    assert.doesNotMatch(text, /not found/i, `${id} must resolve`);
    assert.match(text, /Source:/, `${id} details must name its marketplace source`);
  }
});

// The fixture above is captured from a real build. Set HOLYCLAUDER_VERIFY_IMAGE
// to also exercise the actual built image offline (Docker required); CI keeps
// the fixture-only path.
const image = process.env.HOLYCLAUDER_VERIFY_IMAGE;

test(
  'the built image resolves the baked registry with no network',
  { skip: image ? false : 'set HOLYCLAUDER_VERIFY_IMAGE to run against an image' },
  (t) => {
    const configDir = mkdtempSync(join(tmpdir(), 'holyclauder-registry-'));
    const name = `holyclauder-registry-${process.pid}-${Date.now()}`;
    const uid = process.getuid ? process.getuid() : 1000;
    const gid = process.getgid ? process.getgid() : 1000;
    const execClaude = (...args) =>
      spawnSync(
        'docker',
        [
          'exec',
          '-u',
          'dev',
          '-e',
          'HOME=/home/dev',
          '-e',
          'CLAUDE_CONFIG_DIR=/home/dev/.claude',
          name,
          'claude',
          ...args,
        ],
        { encoding: 'utf8' },
      );

    t.after(() => {
      spawnSync('docker', ['rm', '-f', name], { encoding: 'utf8' });
      rmSync(configDir, { recursive: true, force: true });
    });

    const started = spawnSync(
      'docker',
      [
        'run',
        '-d',
        '--name',
        name,
        '--network',
        'none',
        '-v',
        `${configDir}:/home/dev/.claude`,
        '-e',
        `PUID=${uid}`,
        '-e',
        `PGID=${gid}`,
        '-e',
        'TTYD_PASSWORD=fake-registry-test',
        image,
      ],
      { encoding: 'utf8' },
    );
    assert.equal(started.status, 0, started.stderr);

    const deadline = Date.now() + 90_000;
    while (
      Date.now() < deadline &&
      !(
        existsSync(join(configDir, '.holyclauder-seed-version')) &&
        existsSync(join(configDir, 'plugins', 'installed_plugins.json'))
      )
    ) {
      spawnSync('sleep', ['1']);
    }
    assert.ok(
      existsSync(join(configDir, 'plugins', 'installed_plugins.json')),
      'the entrypoint must seed the baked plugin root',
    );

    const marketplaceList = execClaude('plugin', 'marketplace', 'list');
    assert.equal(marketplaceList.status, 0, marketplaceList.stderr);
    assert.doesNotMatch(
      `${marketplaceList.stdout}${marketplaceList.stderr}`,
      /corrupt/i,
    );

    const listed = execClaude('plugin', 'list', '--json');
    assert.equal(listed.status, 0, listed.stderr);
    const catalog = JSON.parse(listed.stdout).filter(
      (plugin) => !plugin.id.endsWith('@builtin'),
    );
    assert.equal(catalog.length, 29);
    assert.equal(catalog.filter((plugin) => plugin.enabled).length, 13);
    assert.equal(catalog.filter((plugin) => !plugin.enabled).length, 16);
    for (const plugin of catalog) {
      assert.deepEqual(plugin.errors ?? [], [], `${plugin.id} errors`);
    }

    for (const id of DETAILS_PLUGINS) {
      const details = execClaude('plugin', 'details', id);
      const output = `${details.stdout}${details.stderr}`;
      assert.equal(details.status, 0, `${id}: ${output}`);
      assert.doesNotMatch(output, /corrupt/i);
      assert.doesNotMatch(output, /not found/i);
    }
  },
);
