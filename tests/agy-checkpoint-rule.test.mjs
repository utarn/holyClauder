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
const ruleScript = join(repoRoot, 'scripts', 'seed-claude-checkpoint-rule.sh');
const entrypointScript = join(repoRoot, 'scripts', 'entrypoint.sh');
const aliasesScript = join(repoRoot, 'scripts', 'profile.d-aliases.sh');
const ruleName = 'holyclauder-checkpoints.md';
const marker = '<!-- managed-by: holyclauder -->';

function makeTempDir(prefix = 'holyclauder-checkpoint-rule-test-') {
  return mkdtempSync(join(tmpdir(), prefix));
}

function cleanEnv(overrides = {}) {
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

test('writes a managed checkpoint rule with safe defaults and non-destructive undo guidance', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    const res = runRule(['--dest-dir', destDir]);

    assert.equal(res.status, 0, res.stderr);
    const target = join(destDir, ruleName);
    const content = readFileSync(target, 'utf8');

    assert.equal(content.split('\n')[0], marker);
    assert.ok(content.includes('# Checkpoints and undo safety'));
    assert.ok(content.includes('hc-checkpoint init'));
    assert.ok(content.includes('hc-checkpoint save'));
    assert.ok(content.includes('hc-checkpoint undo'));
    assert.ok(content.includes('hc-checkpoint redo'));
    assert.ok(content.includes('refs/holyclauder/undo-backups/*'));
    assert.ok(content.includes('.gitignore'));
    assert.ok(content.includes('.env.example'));
    assert.ok(content.includes('*.pem'));
    assert.ok(content.includes('*.key'));
    assert.equal(statSync(target).mode & 0o777, 0o644);

    // Static writer: unrelated HOLYCLAUDER_* variables must not alter output.
    const otherDir = join(root, 'rules-with-env');
    const envRes = runRule(
      ['--dest-dir', otherDir],
      cleanEnv({
        HOLYCLAUDER_PUBLISHED_PORTS: '9999',
        HOLYCLAUDER_CHECKPOINT_RULE: 'ignored',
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

test('upgrades older managed files that begin with the managed marker', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const target = join(destDir, ruleName);
    writeFileSync(target, `${marker}\n# Old managed checkpoint rule\n`, 'utf8');

    const res = runRule(['--dest-dir', destDir]);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /wrote/);
    assert.doesNotMatch(res.stdout, /unchanged/);

    const content = readFileSync(target, 'utf8');
    assert.ok(!content.includes('Old managed checkpoint rule'));
    assert.ok(content.includes('hc-checkpoint save'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('preserves a user-authored rule without the managed marker', () => {
  const root = makeTempDir();
  try {
    const destDir = join(root, 'rules');
    mkdirSync(destDir, { recursive: true });
    const target = join(destDir, ruleName);
    writeFileSync(target, '# my own checkpoint workflow\n', 'utf8');

    const res = runRule(['--dest-dir', destDir]);

    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stderr, /WARNING:.*preserv/i);
    assert.equal(readFileSync(target, 'utf8'), '# my own checkpoint workflow\n');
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
    writeFileSync(external, '# external checkpoint rule\n', 'utf8');
    const target = join(destDir, ruleName);
    symlinkSync(external, target);

    const linkRes = runRule(['--dest-dir', destDir]);
    assert.equal(linkRes.status, 0, linkRes.stderr);
    assert.ok(lstatSync(target).isSymbolicLink(), 'target should remain a symlink');
    assert.equal(readlinkSync(target), external);
    assert.equal(readFileSync(external, 'utf8'), '# external checkpoint rule\n');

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

test('Dockerfile installs hc-checkpoint, the checkpoint rule seeder, and verifies login-shell aliases', () => {
  const dockerfile = readFileSync(join(repoRoot, 'Dockerfile'), 'utf8');

  assert.match(
    dockerfile,
    /COPY scripts\/seed-claude-checkpoint-rule\.sh \/usr\/local\/bin\/seed-claude-checkpoint-rule\.sh/,
    'Dockerfile must copy the checkpoint rule seeder into /usr/local/bin',
  );
  assert.match(
    dockerfile,
    /COPY scripts\/hc-checkpoint \/usr\/local\/bin\/hc-checkpoint/,
    'Dockerfile must copy scripts/hc-checkpoint into /usr/local/bin/hc-checkpoint',
  );
  assert.match(
    dockerfile,
    /alias claudey >\/dev\/null && alias checkpoint >\/dev\/null && alias undo >\/dev\/null/,
    'Dockerfile must verify claudey, checkpoint, and undo login-shell aliases',
  );
  assert.match(
    dockerfile,
    /\/usr\/local\/bin\/hc-checkpoint --help >\/dev\/null/,
    'Dockerfile must verify non-root dev can invoke hc-checkpoint',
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

  const skillsChmodRun = runSegments.find(
    (segment) =>
      segment.includes('chmod 0755') && segment.includes('/usr/local/bin/seed-claude-skills.sh'),
  );
  assert.ok(skillsChmodRun, 'Dockerfile should chmod 0755 the pinned skills seeder');
  assert.ok(
    skillsChmodRun.includes('/usr/local/bin/seed-claude-checkpoint-rule.sh'),
    'the same RUN chmod 0755 segment must include the checkpoint rule seeder',
  );

  const routerChmodRun = runSegments.find(
    (segment) =>
      segment.includes('chmod 0755') && segment.includes('/usr/local/bin/terminal-router.py'),
  );
  assert.ok(routerChmodRun, 'Dockerfile should chmod 0755 terminal-router.py');
  assert.ok(
    routerChmodRun.includes('/usr/local/bin/hc-checkpoint'),
    'the router RUN chmod 0755 segment must include /usr/local/bin/hc-checkpoint',
  );
});

test('entrypoint invokes the checkpoint rule seeder after the app-deployment rule seeder', () => {
  for (const script of [entrypointScript, ruleScript, aliasesScript]) {
    const syntax = spawnSync('bash', ['-n', script], { encoding: 'utf8' });
    assert.equal(syntax.status, 0, `bash -n failed for ${script}: ${syntax.stderr}`);
  }

  const entrypoint = readFileSync(entrypointScript, 'utf8');
  assert.ok(
    entrypoint.includes('SEED_CHECKPOINT_RULE_SCRIPT="/usr/local/bin/seed-claude-checkpoint-rule.sh"'),
    'entrypoint.sh must define SEED_CHECKPOINT_RULE_SCRIPT',
  );

  const checkpointBlock = entrypoint.match(
    /^if \[ -x "\$SEED_CHECKPOINT_RULE_SCRIPT" \]; then[\s\S]*?^fi$/m,
  );
  assert.ok(checkpointBlock, 'entrypoint.sh should have a guarded checkpoint rule seeder block');
  const blockText = checkpointBlock[0];

  assert.ok(
    blockText.includes('--dest-dir "$AGENT_RULES_DIR"'),
    'checkpoint rule seeder must receive --dest-dir "$AGENT_RULES_DIR"',
  );
  assert.ok(
    blockText.includes('--log-prefix "entrypoint"'),
    'checkpoint rule seeder must receive --log-prefix "entrypoint"',
  );
  assert.match(
    blockText,
    /"\$SEED_CHECKPOINT_RULE_SCRIPT"[\s\S]*\|\|\s*warn/,
    'checkpoint rule seeder failures must be non-fatal (invocation guarded by || warn)',
  );
  assert.match(
    blockText,
    /if is_root; then[\s\S]*?--owner "\$\{PUID\}:\$\{PGID\}" --check-user "\$DEV_USER"[\s\S]*?fi/,
    'checkpoint rule seeder must pass --owner/--check-user only inside the root branch',
  );

  const deployIndex = entrypoint.indexOf('"$SEED_DEPLOY_RULE_SCRIPT" "${deploy_rule_args[@]}"');
  const checkpointIndex = entrypoint.indexOf(
    '"$SEED_CHECKPOINT_RULE_SCRIPT" "${checkpoint_rule_args[@]}"',
  );
  assert.ok(deployIndex >= 0, 'entrypoint.sh must invoke the app-deployment rule seeder');
  assert.ok(
    checkpointIndex > deployIndex,
    'checkpoint rule seeder must run after the app-deployment rule seeder',
  );
});

test('profile.d-aliases.sh exposes claudey, checkpoint, and undo aliases in bash', () => {
  const probe = spawnSync(
    'bash',
    [
      '-ec',
      'shopt -s expand_aliases; source "$1"; alias claudey; alias checkpoint; alias undo',
      '--',
      aliasesScript,
    ],
    { encoding: 'utf8' },
  );
  assert.equal(probe.status, 0, probe.stderr);
  assert.match(probe.stdout, /alias claudey='claude --dangerously-skip-permissions'/);
  assert.match(probe.stdout, /alias checkpoint='hc-checkpoint save'/);
  assert.match(probe.stdout, /alias undo='hc-checkpoint undo'/);
});
