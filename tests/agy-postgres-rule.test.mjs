import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  chmodSync,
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
const ruleScript = join(repoRoot, 'scripts', 'seed-claude-database-rule.sh');
const ruleName = 'holyclauder-postgresql.md';
const marker = '<!-- managed-by: holyclauder -->';

function makeTempDir(prefix = 'holyclauder-db-rule-test-') {
  return mkdtempSync(join(tmpdir(), prefix));
}

function cleanEnv(overrides = {}) {
  const env = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (/^PG[A-Z]+$/.test(key) || key === 'DATABASE_URL') {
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

test('writes a managed rule with literal connection details and no secrets', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const databaseUrl = 'postgresql://holyclauder:s3cr3t-pa$$@postgres:5432/holyclauder';
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        PGHOST: 'postgres',
        PGPORT: '5432',
        PGUSER: 'holyclauder',
        PGDATABASE: 'holyclauder',
        PGPASSWORD: 's3cr3t-pa$$',
        DATABASE_URL: databaseUrl,
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    const target = join(destDir, ruleName);
    const content = readFileSync(target, 'utf8');

    assert.equal(content.split('\n')[0], marker);
    assert.ok(content.includes('| Host | postgres |'), 'host value should be literal');
    assert.ok(content.includes('| Port | 5432 |'), 'port value should be literal');
    assert.ok(content.includes('| Database | holyclauder |'), 'database value should be literal');
    assert.ok(content.includes('| User | holyclauder |'), 'user value should be literal');
    assert.ok(content.includes('`postgres` service'));
    assert.ok(!content.includes('docker-compose.full.yaml'));
    assert.ok(content.includes('docker-compose.yml'));
    assert.ok(content.includes('Do not start or install another PostgreSQL server'));
    assert.ok(content.includes('$PGPASSWORD'), 'rule should name the PGPASSWORD variable');
    assert.ok(content.includes('$DATABASE_URL'), 'rule should name the DATABASE_URL variable');
    assert.ok(!content.includes('s3cr3t-pa$$'), 'rule must not contain the password value');
    assert.ok(!content.includes(databaseUrl), 'rule must not contain the DATABASE_URL value');
    assert.ok(!res.stdout.includes('s3cr3t-pa$$'), 'stdout must not contain the password value');
    assert.ok(!res.stderr.includes('s3cr3t-pa$$'), 'stderr must not contain the password value');
    assert.ok(!res.stdout.includes(databaseUrl), 'stdout must not contain the DATABASE_URL value');
    assert.ok(!res.stderr.includes(databaseUrl), 'stderr must not contain the DATABASE_URL value');
    assert.equal(statSync(target).mode & 0o777, 0o644);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('honors overridden connection values', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        PGHOST: 'db.internal',
        PGPORT: '6543',
        PGUSER: 'appuser',
        PGDATABASE: 'appdb',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| Host | db.internal |'));
    assert.ok(content.includes('| Port | 6543 |'));
    assert.ok(content.includes('| User | appuser |'));
    assert.ok(content.includes('| Database | appdb |'));
    assert.ok(
      content.includes('it is at db.internal:6543'),
      'closing bullet must reflect the overridden host and port',
    );
    assert.ok(
      !content.includes('postgres:5432'),
      'literal default endpoint must not appear when host/port are overridden',
    );
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('defaults PGHOST to postgres when only DATABASE_URL is set', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        DATABASE_URL: 'postgresql://holyclauder@postgres:5432/holyclauder',
        PGPORT: '5432',
        PGUSER: 'holyclauder',
        PGDATABASE: 'holyclauder',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| Host | postgres |'), 'PGHOST should default to postgres');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('renders connection values containing an ampersand literally', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        PGHOST: 'a&b',
        PGPORT: '5432',
        PGUSER: 'holyclauder',
        PGDATABASE: 'holyclauder',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| Host | a&b |'), 'ampersand must not be treated as a replacement token');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('escapes pipe characters so table cells stay intact', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        PGHOST: 'postgres',
        PGPORT: '5432',
        PGUSER: 'a|b',
        PGDATABASE: 'holyclauder',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| User | a\\|b |'), 'pipe must be escaped in the cell');
    assert.ok(!content.includes('| User | a|b |'), 'a raw pipe must not split the table cell');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a directory at the target path', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const target = join(destDir, ruleName);
    mkdirSync(target, { recursive: true });

    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ PGHOST: 'postgres', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*preserv.*directory/i);
    assert.ok(statSync(target).isDirectory(), 'target should still be a directory');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('is idempotent and reports unchanged on the second run', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const env = cleanEnv({
      PGHOST: 'postgres',
      PGPORT: '5432',
      PGUSER: 'holyclauder',
      PGDATABASE: 'holyclauder',
    });

    const first = runRule(['--dest-dir', destDir], env);
    assert.equal(first.status, 0, first.stderr);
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

test('regenerates the managed rule when the connection values change', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const first = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ PGHOST: 'postgres', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
    );
    assert.equal(first.status, 0, first.stderr);
    assert.match(first.stdout, /wrote/);

    const second = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ PGHOST: 'db.internal', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
    );
    assert.equal(second.status, 0, second.stderr);
    assert.match(second.stdout, /wrote/);
    assert.doesNotMatch(second.stdout, /unchanged/);

    const content = readFileSync(join(destDir, ruleName), 'utf8');
    assert.ok(content.includes('| Host | db.internal |'), 'file must be regenerated with the new host');
    assert.ok(!content.includes('| Host | postgres |'), 'old host must be gone');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a user-authored file without the managed marker', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const target = join(destDir, ruleName);
    writeFileSync(target, '# my own postgres rule\n', 'utf8');

    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ PGHOST: 'postgres', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*preserv/i);
    assert.equal(readFileSync(target, 'utf8'), '# my own postgres rule\n');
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
    const userContent = `# my own postgres rule\n\nThis file mentions ${marker} in prose but does not start with it.\n`;
    writeFileSync(target, userContent, 'utf8');

    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ PGHOST: 'postgres', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*preserv/i);
    assert.equal(readFileSync(target, 'utf8'), userContent);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a symlink at the target path', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const external = join(root, 'external-rule.md');
    writeFileSync(external, '# external rule\n', 'utf8');
    const target = join(destDir, ruleName);
    symlinkSync(external, target);

    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({ PGHOST: 'postgres', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.ok(lstatSync(target).isSymbolicLink(), 'target should still be a symlink');
    assert.equal(readlinkSync(target), external);
    assert.equal(readFileSync(external, 'utf8'), '# external rule\n');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('skips when no companion database is configured', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(['--dest-dir', destDir], cleanEnv());

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /no companion PostgreSQL configured/);
    assert.throws(() => lstatSync(join(destDir, ruleName)));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('warns and exits 0 when the destination is a regular file', () => {
  const root = makeTempDir();
  try {
    const destFile = join(root, 'dest-file');
    writeFileSync(destFile, 'not a dir\n', 'utf8');

    const res = runRule(
      ['--dest-dir', destFile],
      cleanEnv({ PGHOST: 'postgres', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /not a directory/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('rejects connection values containing a newline without writing', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });

    const res = runRule(
      ['--dest-dir', destDir],
      cleanEnv({
        PGHOST: 'postgres\n# injected',
        PGPORT: '5432',
        PGUSER: 'holyclauder',
        PGDATABASE: 'holyclauder',
      }),
    );

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /invalid|newline/);
    assert.throws(() => lstatSync(join(destDir, ruleName)));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('warns and exits 0 when the destination directory is unwritable', () => {
  if (process.getuid && process.getuid() === 0) {
    return;
  }

  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    chmodSync(destDir, 0o555);

    try {
      const res = runRule(
        ['--dest-dir', destDir],
        cleanEnv({ PGHOST: 'postgres', PGPORT: '5432', PGUSER: 'holyclauder', PGDATABASE: 'holyclauder' }),
      );

      assert.equal(res.status, 0, res.stderr);
      assert.match(res.stderr, /not writable/);
      assert.throws(() => lstatSync(join(destDir, ruleName)));
    } finally {
      chmodSync(destDir, 0o755);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('exits 2 on an unknown argument', () => {
  const res = runRule(['--bogus']);
  assert.equal(res.status, 2);
});

test('Dockerfile installs and makes the rule seeder executable', () => {
  const dockerfile = readFileSync(dockerfilePath, 'utf8');

  assert.match(
    dockerfile,
    /COPY scripts\/seed-claude-database-rule\.sh \/usr\/local\/bin\/seed-claude-database-rule\.sh/,
    'Dockerfile must copy the rule seeder into /usr/local/bin',
  );

  // Collect logical RUN instructions (joining continuation lines), then find the
  // pinned-skills chmod segment: the RUN that chmods the skills seeder. Do not
  // couple the assertion to the other commands in that RUN (e.g. install-claude-skills).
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
    chmodRun.includes('/usr/local/bin/seed-claude-database-rule.sh'),
    'the same RUN chmod 0755 segment must include the rule seeder',
  );
});

test('entrypoint prepares the rules dir and invokes the seeder', () => {
  for (const script of [entrypointScript, ruleScript]) {
    const syntax = spawnSync('bash', ['-n', script], { encoding: 'utf8' });
    assert.equal(syntax.status, 0, `bash -n failed for ${script}: ${syntax.stderr}`);
  }

  const entrypoint = readFileSync(entrypointScript, 'utf8');
  for (const expected of [
    'AGENT_RULES_DIR="$AGENT_CONFIG_DIR/rules"',
    'SEED_DB_RULE_SCRIPT="/usr/local/bin/seed-claude-database-rule.sh"',
    'prepare_dir "$AGENT_RULES_DIR"',
  ]) {
    assert.ok(entrypoint.includes(expected), `entrypoint.sh missing: ${expected}`);
  }

  assert.match(
    entrypoint,
    /for state_dir in [^\n]*"\$AGENT_RULES_DIR"/,
    'entrypoint.sh chmod loop must include $AGENT_RULES_DIR',
  );

  // Scope the invocation assertions to the guarded rules block so they cannot
  // be satisfied by the preceding (identical) skills seeder block.
  const rulesBlock = entrypoint.match(/^if \[ -x "\$SEED_DB_RULE_SCRIPT" \]; then[\s\S]*?^fi$/m);
  assert.ok(rulesBlock, 'entrypoint.sh should have a guarded rules seeder block');
  const rulesText = rulesBlock[0];

  assert.ok(
    rulesText.includes('--dest-dir "$AGENT_RULES_DIR"'),
    'rules seeder must receive --dest-dir "$AGENT_RULES_DIR"',
  );
  assert.ok(
    rulesText.includes('--log-prefix "entrypoint"'),
    'rules seeder must receive --log-prefix "entrypoint" (scoped to the rules block)',
  );
  assert.match(
    rulesText,
    /"\$SEED_DB_RULE_SCRIPT"[\s\S]*\|\|\s*warn/,
    'rules seeder failures must be non-fatal (invocation guarded by || warn)',
  );
  assert.match(
    rulesText,
    /if is_root; then[\s\S]*?--owner "\$\{PUID\}:\$\{PGID\}" --check-user "\$DEV_USER"[\s\S]*?fi/,
    'rules seeder must pass --owner/--check-user only inside the root branch',
  );

  const skillsIndex = entrypoint.indexOf('"$SEED_SKILLS_SCRIPT" "${seed_args[@]}"');
  const rulesIndex = entrypoint.indexOf('"$SEED_DB_RULE_SCRIPT" "${rule_args[@]}"');
  assert.ok(skillsIndex >= 0, 'entrypoint.sh must invoke the skills seeder');
  assert.ok(rulesIndex > skillsIndex, 'rules seeder must run after the skills seeder');
});
