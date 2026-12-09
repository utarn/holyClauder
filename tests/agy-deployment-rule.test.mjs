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
const ruleScript = join(repoRoot, 'scripts', 'seed-claude-deployment-rule.sh');
const entrypointScript = join(repoRoot, 'scripts', 'entrypoint.sh');
const ruleName = 'holyclauder-app-deployment.md';
const marker = '<!-- managed-by: holyclauder -->';

function makeTempDir(prefix = 'holyclauder-deployment-rule-test-') {
  return mkdtempSync(join(tmpdir(), prefix));
}

function cleanEnv(overrides = {}) {
  // Drop every HOLYCLAUDER_* variable so the seeder is exercised as a purely
  // static writer; callers may still set one explicitly to prove it is ignored.
  const env = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (/^HOLYCLAUDER_/.test(key)) {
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

test('writes a managed app-deployment rule', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(['--dest-dir', destDir]);

    assert.equal(res.status, 0, res.stderr);
    const target = join(destDir, ruleName);
    const content = readFileSync(target, 'utf8');

    assert.equal(content.split('\n')[0], marker);
    assert.ok(content.includes('# App deployment conventions'));
    assert.ok(content.includes('docker-compose.yml'));
    assert.ok(content.includes('run.sh'));
    assert.ok(content.includes('run.ps1'));
    assert.ok(content.includes('start'));
    assert.ok(content.includes('stop'));
    assert.ok(content.includes('restart'));
    assert.ok(content.includes('list'));
    assert.ok(content.includes('/usr/local/share/holyclauder/templates/run.sh'));
    assert.ok(content.includes('postgres:19.0-trixie'));
    assert.ok(!content.includes('docker-compose.full.yaml'));
    assert.ok(content.includes('SQLite'));
    assert.ok(
      content.includes('in-container dev servers') &&
        content.includes('sibling Docker Compose apps'),
      'deployment rule must distinguish in-container dev servers from sibling Docker Compose apps',
    );
    assert.ok(
      content.includes('free host port outside') &&
        content.includes('port is already allocated'),
      'deployment rule must instruct sibling Compose apps to pick free host ports outside HolyClauder published ports',
    );
    assert.equal(statSync(target).mode & 0o777, 0o644);

    // The seeder is static: unrelated HOLYCLAUDER_* variables must not change
    // the generated rule in any way.
    const otherDir = join(root, 'rules-with-env');
    const envRes = runRule(
      ['--dest-dir', otherDir],
      cleanEnv({
        HOLYCLAUDER_PUBLISHED_PORTS: '9999',
        HOLYCLAUDER_APP_DEPLOYMENT: 'nonsense',
      }),
    );
    assert.equal(envRes.status, 0, envRes.stderr);
    assert.equal(readFileSync(join(otherDir, ruleName), 'utf8'), content);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('is idempotent and reports unchanged on the second run', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');

    const first = runRule(['--dest-dir', destDir]);
    assert.equal(first.status, 0, first.stderr);
    assert.match(first.stdout, /wrote/);
    const afterFirst = readFileSync(join(destDir, ruleName));

    const second = runRule(['--dest-dir', destDir]);
    assert.equal(second.status, 0, second.stderr);
    assert.match(second.stdout, /unchanged/);

    const afterSecond = readFileSync(join(destDir, ruleName));
    assert.deepEqual(afterSecond, afterFirst);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('regenerates when the managed file is edited', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const target = join(destDir, ruleName);

    const first = runRule(['--dest-dir', destDir]);
    assert.equal(first.status, 0, first.stderr);

    writeFileSync(target, `${readFileSync(target, 'utf8')}EDITED-BY-TEST\n`, 'utf8');

    const second = runRule(['--dest-dir', destDir]);
    assert.equal(second.status, 0, second.stderr);
    assert.match(second.stdout, /wrote/);
    assert.doesNotMatch(second.stdout, /unchanged/);

    const content = readFileSync(target, 'utf8');
    assert.ok(!content.includes('EDITED-BY-TEST'), 'edited text must be replaced');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a user-authored file without the marker', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const target = join(destDir, ruleName);
    writeFileSync(target, '# my own app deployment rule\n', 'utf8');

    const res = runRule(['--dest-dir', destDir]);

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*preserv/i);
    assert.equal(readFileSync(target, 'utf8'), '# my own app deployment rule\n');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a symlink and a directory at the target path', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const external = join(root, 'external.md');
    writeFileSync(external, '# external rule\n', 'utf8');
    const target = join(destDir, ruleName);
    symlinkSync(external, target);

    const linkRes = runRule(['--dest-dir', destDir]);
    assert.equal(linkRes.status, 0, linkRes.stderr);
    assert.ok(lstatSync(target).isSymbolicLink(), 'target should remain a symlink');
    assert.equal(readlinkSync(target), external);
    assert.equal(readFileSync(external, 'utf8'), '# external rule\n');

    rmSync(target);
    mkdirSync(target, { recursive: true });

    const dirRes = runRule(['--dest-dir', destDir]);
    assert.equal(dirRes.status, 0, dirRes.stderr);
    assert.match(dirRes.stderr, /WARNING:.*preserv.*directory/i);
    assert.ok(statSync(target).isDirectory(), 'target should remain a directory');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('warns and exits 0 when the destination is a regular file or unwritable', () => {
  const root = makeTempDir();
  try {
    const destFile = join(root, 'dest-file');
    writeFileSync(destFile, 'not a dir\n', 'utf8');

    const fileRes = runRule(['--dest-dir', destFile]);
    assert.equal(fileRes.status, 0, fileRes.stderr);
    assert.match(fileRes.stderr, /not a directory/);

    if (!process.getuid || process.getuid() !== 0) {
      const destDir = join(root, 'ro-rules');
      mkdirSync(destDir, { recursive: true });
      chmodSync(destDir, 0o555);
      try {
        const roRes = runRule(['--dest-dir', destDir]);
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

test('Dockerfile installs the app-deployment seeder and reference run scripts', () => {
  const dockerfile = readFileSync(join(repoRoot, 'Dockerfile'), 'utf8');

  assert.match(
    dockerfile,
    /COPY scripts\/seed-claude-deployment-rule\.sh \/usr\/local\/bin\/seed-claude-deployment-rule\.sh/,
    'Dockerfile must copy the app-deployment rule seeder into /usr/local/bin',
  );
  assert.match(
    dockerfile,
    /COPY templates\/run\.sh \/usr\/local\/share\/holyclauder\/templates\/run\.sh/,
    'Dockerfile must copy run.sh into the templates directory',
  );
  assert.match(
    dockerfile,
    /COPY templates\/run\.ps1 \/usr\/local\/share\/holyclauder\/templates\/run\.ps1/,
    'Dockerfile must copy run.ps1 into the templates directory',
  );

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
    chmodRun.includes('/usr/local/bin/seed-claude-deployment-rule.sh'),
    'the same RUN chmod 0755 segment must include the app-deployment rule seeder',
  );
  assert.ok(
    chmodRun.includes('/usr/local/share/holyclauder/templates/run.sh'),
    'the same RUN chmod 0755 segment must include run.sh',
  );
  assert.ok(
    chmodRun.includes('chmod 0644 /usr/local/share/holyclauder/templates/run.ps1'),
    'run.ps1 must be installed with mode 0644',
  );
});

test('entrypoint invokes the app-deployment rule seeder after the ports rule seeder', () => {
  for (const script of [entrypointScript, ruleScript]) {
    const syntax = spawnSync('bash', ['-n', script], { encoding: 'utf8' });
    assert.equal(syntax.status, 0, `bash -n failed for ${script}: ${syntax.stderr}`);
  }

  const entrypoint = readFileSync(entrypointScript, 'utf8');
  assert.ok(
    entrypoint.includes('SEED_DEPLOY_RULE_SCRIPT="/usr/local/bin/seed-claude-deployment-rule.sh"'),
    'entrypoint.sh must define SEED_DEPLOY_RULE_SCRIPT',
  );

  const deployBlock = entrypoint.match(/^if \[ -x "\$SEED_DEPLOY_RULE_SCRIPT" \]; then[\s\S]*?^fi$/m);
  assert.ok(deployBlock, 'entrypoint.sh should have a guarded app-deployment rule seeder block');
  const deployText = deployBlock[0];

  assert.ok(
    deployText.includes('--dest-dir "$AGENT_RULES_DIR"'),
    'app-deployment rule seeder must receive --dest-dir "$AGENT_RULES_DIR"',
  );
  assert.ok(
    deployText.includes('--log-prefix "entrypoint"'),
    'app-deployment rule seeder must receive --log-prefix "entrypoint"',
  );
  assert.match(
    deployText,
    /"\$SEED_DEPLOY_RULE_SCRIPT"[\s\S]*\|\|\s*warn/,
    'app-deployment rule seeder failures must be non-fatal (invocation guarded by || warn)',
  );
  assert.match(
    deployText,
    /if is_root; then[\s\S]*?--owner "\$\{PUID\}:\$\{PGID\}" --check-user "\$DEV_USER"[\s\S]*?fi/,
    'app-deployment rule seeder must pass --owner/--check-user only inside the root branch',
  );

  const portsIndex = entrypoint.indexOf('"$SEED_PORTS_RULE_SCRIPT" "${ports_rule_args[@]}"');
  const deployIndex = entrypoint.indexOf('"$SEED_DEPLOY_RULE_SCRIPT" "${deploy_rule_args[@]}"');
  assert.ok(portsIndex >= 0, 'entrypoint.sh must invoke the ports rule seeder');
  assert.ok(
    deployIndex > portsIndex,
    'app-deployment rule seeder must run after the ports rule seeder',
  );
});
