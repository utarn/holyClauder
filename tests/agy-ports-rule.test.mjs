import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  chmodSync,
  existsSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readlinkSync,
  rmSync,
  statSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));
const dockerfilePath = join(repoRoot, 'Dockerfile');
const entrypointScript = join(repoRoot, 'scripts', 'entrypoint.sh');
const ruleScript = join(repoRoot, 'scripts', 'seed-claude-ports-rule.sh');
const ruleName = 'holyclauder-ports.md';
const marker = '<!-- managed-by: holyclauder -->';

function makeTempDir(prefix = 'holyclauder-ports-rule-test-') {
  return mkdtempSync(join(tmpdir(), prefix));
}

function cleanEnv(overrides = {}) {
  const env = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (key === 'HOLYCLAUDER_PUBLISHED_PORTS') {
      continue;
    }
    env[key] = value;
  }
  return { ...env, ...overrides };
}

function runRule(args, env = cleanEnv()) {
  const result = spawnSync('bash', [ruleScript, ...args], { encoding: 'utf8', env });
  return {
    status: result.status,
    stdout: result.stdout ?? '',
    stderr: result.stderr ?? '',
  };
}

test('writes a managed rule listing preferred ports in order', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000, 5173, 8000' }),
    );

    assert.equal(res.status, 0, res.stderr);
    const target = join(destDir, ruleName);
    const content = readFileSync(target, 'utf8');

    assert.equal(content.split('\n')[0], marker);
    assert.ok(content.includes('| 1 | 3000 | 127.0.0.1:3000 | tcp |'));
    assert.ok(content.includes('| 2 | 5173 | 127.0.0.1:5173 | tcp |'));
    assert.ok(content.includes('| 3 | 8000 | 127.0.0.1:8000 | tcp |'));
    assert.ok(content.includes('Preferred container ports (in order): `3000`, `5173`, `8000`'));
    assert.ok(content.includes('0.0.0.0'), 'rule should instruct binding to 0.0.0.0');
    assert.ok(content.includes('7681'), 'rule should mention reserved terminal port 7681');
    assert.ok(
      content.includes('In-container dev servers') &&
        content.includes('Sibling Docker Compose apps'),
      'ports rule must distinguish in-container dev servers from sibling Docker Compose apps',
    );
    assert.ok(
      content.includes('free host port outside') &&
        content.includes('port is already allocated'),
      'ports rule must warn sibling Compose apps not to reuse HolyClauder published host ports',
    );
    assert.equal(statSync(target).mode & 0o777, 0o644);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('supports host:container, ip:host:container, IPv6, and protocol suffixes', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        HOLYCLAUDER_PUBLISHED_PORTS: '13000:3000 127.0.0.1:8080:8080 [::1]:4321:4321/TCP 5353/udp',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| 1 | 3000 | 127.0.0.1:13000 | tcp |'));
    assert.ok(content.includes('| 2 | 8080 | 127.0.0.1:8080 | tcp |'));
    assert.ok(content.includes('| 3 | 4321 | [::1]:4321 | tcp |'));
    assert.ok(content.includes('| 4 | 5353 | 127.0.0.1:5353 | udp |'));
    assert.ok(content.includes('Preferred container ports (in order): `3000`, `8080`, `4321`, `5353`'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('deduplicates repeated entries while preserving priority order', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        HOLYCLAUDER_PUBLISHED_PORTS: '5173, 3000, 127.0.0.1:5173:5173/tcp, 3000',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| 1 | 5173 | 127.0.0.1:5173 | tcp |'));
    assert.ok(content.includes('| 2 | 3000 | 127.0.0.1:3000 | tcp |'));
    assert.ok(!content.includes('| 3 |'), 'duplicate entries should be collapsed');
    assert.ok(content.includes('Preferred container ports (in order): `5173`, `3000`'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('ignores malformed entries with a warning and keeps valid ones', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        HOLYCLAUDER_PUBLISHED_PORTS: '3000, bogus, 0, 70000, 8000/sctp, 5173',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*ignoring invalid port entry/i);
    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| 1 | 3000 | 127.0.0.1:3000 | tcp |'));
    assert.ok(content.includes('| 2 | 5173 | 127.0.0.1:5173 | tcp |'));
    assert.ok(!content.includes('| 3 |'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('skips without writing when all entries are invalid', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: 'notaport, 99999, 0' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*no valid port entries/i);
    assert.equal(existsSync(join(destDir, ruleName)), false);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('is idempotent and reports unchanged on the second run', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const env = cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000,5173' });

    const first = runRule(['--dest-dir', destDir], env);
    assert.equal(first.status, 0, first.stderr);
    assert.match(first.stdout, /wrote/);
    const afterFirst = readFileSync(join(destDir, ruleName));

    const second = runRule(['--dest-dir', destDir], env);
    assert.equal(second.status, 0, second.stderr);
    assert.match(second.stdout, /unchanged/);

    const afterSecond = readFileSync(join(destDir, ruleName));
    assert.deepEqual(afterSecond, afterFirst);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('regenerates the managed rule when published ports change', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const first = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000' }),
    );
    assert.equal(first.status, 0, first.stderr);

    const second = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '8000,8080' }),
    );
    assert.equal(second.status, 0, second.stderr);
    assert.match(second.stdout, /wrote/);
    assert.doesNotMatch(second.stdout, /unchanged/);

    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| 1 | 8000 | 127.0.0.1:8000 | tcp |'));
    assert.ok(content.includes('| 2 | 8080 | 127.0.0.1:8080 | tcp |'));
    assert.ok(!content.includes('| 1 | 3000 |'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('removes a stale managed rule when HOLYCLAUDER_PUBLISHED_PORTS is cleared', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const target = join(destDir, ruleName);

    const first = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000,5173' }),
    );
    assert.equal(first.status, 0, first.stderr);
    assert.equal(existsSync(target), true);

    const second = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '' }),
    );
    assert.equal(second.status, 0, second.stderr);
    assert.match(second.stdout, /removed/);
    assert.equal(existsSync(target), false);

    // Running again when already removed is an idempotent no-op.
    const third = runRule(['--dest-dir', destDir], cleanEnv());
    assert.equal(third.status, 0, third.stderr);
    assert.match(third.stdout, /skipping/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a user-authored file without the managed marker on both update and clear', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const target = join(destDir, ruleName);
    writeFileSync(target, '# my own ports rule\n', 'utf8');

    const updateRes = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000' }),
    );
    assert.equal(updateRes.status, 0, updateRes.stderr);
    assert.match(updateRes.stderr, /WARNING:.*preserv/i);
    assert.equal(readFileSync(target, 'utf8'), '# my own ports rule\n');

    const clearRes = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '' }),
    );
    assert.equal(clearRes.status, 0, clearRes.stderr);
    assert.match(clearRes.stderr, /WARNING:.*preserv/i);
    assert.equal(readFileSync(target, 'utf8'), '# my own ports rule\n');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a user-authored file whose prose mentions the marker', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const target = join(destDir, ruleName);
    const userContent = `# my own ports rule\n\nMentions ${marker} in prose.\n`;
    writeFileSync(target, userContent, 'utf8');

    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*preserv/i);
    assert.equal(readFileSync(target, 'utf8'), userContent);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a symlink and a directory at the target path', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const external = join(root, 'external-ports.md');
    writeFileSync(external, '# external ports rule\n', 'utf8');
    const target = join(destDir, ruleName);
    symlinkSync(external, target);

    for (const ports of ['3000', '']) {
      const res = runRule(
        ['--dest-dir', destDir],
        cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: ports }),
      );
      assert.equal(res.status, 0, res.stderr);
      assert.ok(lstatSync(target).isSymbolicLink(), 'target should remain a symlink');
      assert.equal(readlinkSync(target), external);
      assert.equal(readFileSync(external, 'utf8'), '# external ports rule\n');
    }

    rmSync(target);
    mkdirSync(target, { recursive: true });
    for (const ports of ['3000', '']) {
      const res = runRule(
        ['--dest-dir', destDir],
        cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: ports }),
      );
      assert.equal(res.status, 0, res.stderr);
      assert.match(res.stderr, /WARNING:.*preserv.*directory/i);
      assert.ok(statSync(target).isDirectory(), 'target should remain a directory');
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('rejects multiline HOLYCLAUDER_PUBLISHED_PORTS without writing', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });

    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000\n# injected' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /invalid|newline/i);
    assert.equal(existsSync(join(destDir, ruleName)), false);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('warns and exits 0 when destination is a regular file or unwritable', () => {
  const root = makeTempDir();
  try {
    const destFile = join(root, 'dest-file');
    writeFileSync(destFile, 'not a dir\n', 'utf8');

    const fileRes = runRule(
      ['--dest-dir', destFile],
      cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000' }),
    );
    assert.equal(fileRes.status, 0, fileRes.stderr);
    assert.match(fileRes.stderr, /not a directory/);

    if (!process.getuid || process.getuid() !== 0) {
      const destDir = join(root, 'ro-rules');
      mkdirSync(destDir, { recursive: true });
      chmodSync(destDir, 0o555);
      try {
        const roRes = runRule(
          ['--dest-dir', destDir],
          cleanEnv({ HOLYCLAUDER_PUBLISHED_PORTS: '3000' }),
        );
        assert.equal(roRes.status, 0, roRes.stderr);
        assert.match(roRes.stderr, /not writable/);
        assert.equal(existsSync(join(destDir, ruleName)), false);
      } finally {
        chmodSync(destDir, 0o755);
      }
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('exits 2 on an unknown argument', () => {
  const res = runRule(['--bogus']);
  assert.equal(res.status, 2);
});

test('Dockerfile installs and makes the ports rule seeder executable and pins Docker CLI', () => {
  const dockerfile = readFileSync(dockerfilePath, 'utf8');

  assert.match(
    dockerfile,
    /COPY scripts\/seed-claude-ports-rule\.sh \/usr\/local\/bin\/seed-claude-ports-rule\.sh/,
    'Dockerfile must copy the ports rule seeder into /usr/local/bin',
  );
  assert.match(dockerfile, /^ARG DOCKER_CLI_VERSION=/m);
  assert.match(dockerfile, /^ARG DOCKER_CLI_SHA256=/m);
  assert.match(dockerfile, /^ARG DOCKER_COMPOSE_VERSION=/m);
  assert.match(dockerfile, /^ARG DOCKER_COMPOSE_SHA256=/m);
  assert.match(dockerfile, /^ARG DOCKER_BUILDX_VERSION=/m);
  assert.match(dockerfile, /^ARG DOCKER_BUILDX_SHA256=/m);

  const runSegments = [];
  const lines = dockerfile.split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    if (!lines[i].startsWith('RUN ')) {
      continue;
    }
    const segment = [lines[i]];
    while (segment[segment.length - 1].endsWith('\\') && i + 1 < lines.length) {
      i += 1;
      segment.push(lines[i]);
    }
    runSegments.push(segment.join('\n'));
  }

  const chmodRun = runSegments.find(
    (segment) =>
      segment.includes('chmod 0755') && segment.includes('/usr/local/bin/seed-claude-skills.sh'),
  );
  assert.ok(chmodRun, 'Dockerfile should chmod 0755 the pinned skills seeder');
  assert.ok(
    chmodRun.includes('/usr/local/bin/seed-claude-ports-rule.sh'),
    'the same RUN chmod 0755 segment must include the ports rule seeder',
  );
});

test('entrypoint invokes the ports rule seeder and prepares the Docker socket group', () => {
  for (const script of [entrypointScript, ruleScript]) {
    const syntax = spawnSync('bash', ['-n', script], { encoding: 'utf8' });
    assert.equal(syntax.status, 0, `bash -n failed for ${script}: ${syntax.stderr}`);
  }

  const entrypoint = readFileSync(entrypointScript, 'utf8');
  for (const expected of [
    'SEED_PORTS_RULE_SCRIPT="/usr/local/bin/seed-claude-ports-rule.sh"',
    'DOCKER_SOCKET="/var/run/docker.sock"',
    'prepare_docker_socket',
  ]) {
    assert.ok(entrypoint.includes(expected), `entrypoint.sh missing: ${expected}`);
  }

  const portsBlock = entrypoint.match(/^if \[ -x "\$SEED_PORTS_RULE_SCRIPT" \]; then[\s\S]*?^fi$/m);
  assert.ok(portsBlock, 'entrypoint.sh should have a guarded ports rule seeder block');
  const portsText = portsBlock[0];

  assert.ok(
    portsText.includes('--dest-dir "$AGENT_RULES_DIR"'),
    'ports rule seeder must receive --dest-dir "$AGENT_RULES_DIR"',
  );
  assert.ok(
    portsText.includes('--log-prefix "entrypoint"'),
    'ports rule seeder must receive --log-prefix "entrypoint"',
  );
  assert.match(
    portsText,
    /"\$SEED_PORTS_RULE_SCRIPT"[\s\S]*\|\|\s*warn/,
    'ports rule seeder failures must be non-fatal (invocation guarded by || warn)',
  );
  assert.match(
    portsText,
    /if is_root; then[\s\S]*?--owner "\$\{PUID\}:\$\{PGID\}" --check-user "\$DEV_USER"[\s\S]*?fi/,
    'ports rule seeder must pass --owner/--check-user only inside the root branch',
  );

  const dbIndex = entrypoint.indexOf('"$SEED_DB_RULE_SCRIPT" "${rule_args[@]}"');
  const portsIndex = entrypoint.indexOf('"$SEED_PORTS_RULE_SCRIPT" "${ports_rule_args[@]}"');
  assert.ok(dbIndex >= 0, 'entrypoint.sh must invoke the database rule seeder');
  assert.ok(portsIndex > dbIndex, 'ports rule seeder must run after the database rule seeder');
});
