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
const seedScript = join(repoRoot, 'scripts', 'seed-claude-skills.sh');
const installScript = join(repoRoot, 'scripts', 'install-claude-skills.sh');
const entrypointScript = join(repoRoot, 'scripts', 'entrypoint.sh');
const dockerfilePath = join(repoRoot, 'Dockerfile');

function makeTempDir(prefix = 'holyclauder-skills-test-') {
  return mkdtempSync(join(tmpdir(), prefix));
}

function createFakeStage(stageDir) {
  mkdirSync(stageDir, { recursive: true });
  const skills = {
    tdd: {
      'SKILL.md': '---\nname: tdd\ndescription: Test-driven development workflow.\n---\n# TDD\n',
    },
    brainstorming: {
      'SKILL.md': '---\nname: brainstorming\ndescription: Design before coding.\n---\n# Brainstorming\n',
      'scripts/start-server.sh': '#!/usr/bin/env bash\necho ok\n',
    },
    'executing-plans': {
      'SKILL.md': '---\nname: executing-plans\ndescription: Execute plans.\n---\nSee ../subagent-driven-development/scripts/sdd-workspace\n',
      'scripts/task-start': '#!/usr/bin/env bash\necho start\n',
    },
    'subagent-driven-development': {
      'SKILL.md': '---\nname: subagent-driven-development\ndescription: Subagent workflow.\n---\n# SDD\n',
      'scripts/sdd-workspace': '#!/usr/bin/env bash\necho workspace\n',
    },
  };

  for (const [skillName, files] of Object.entries(skills)) {
    const skillDir = join(stageDir, skillName);
    for (const [relPath, content] of Object.entries(files)) {
      const fullPath = join(skillDir, relPath);
      mkdirSync(join(fullPath, '..'), { recursive: true });
      writeFileSync(fullPath, content, 'utf8');
      if (relPath.startsWith('scripts/')) {
        chmodSync(fullPath, 0o755);
      }
    }
  }
  // A non-skill directory (no SKILL.md) should be ignored by the seeder.
  mkdirSync(join(stageDir, 'not-a-skill'), { recursive: true });
  writeFileSync(join(stageDir, 'not-a-skill', 'README.md'), '# ignore\n', 'utf8');

  return Object.keys(skills).sort();
}

function runSeed(args) {
  const result = spawnSync('bash', [seedScript, ...args], {
    encoding: 'utf8',
  });
  return {
    status: result.status,
    stdout: result.stdout ?? '',
    stderr: result.stderr ?? '',
  };
}

test('seed-claude-skills.sh seeds an empty mount and preserves helper scripts and sibling refs', () => {
  const root = makeTempDir();
  try {
    const stageDir = join(root, 'stage', 'skills');
    const expected = createFakeStage(stageDir);
    const destDir = join(root, 'claude', 'config', 'skills');

    const res = runSeed(['--stage-dir', stageDir, '--dest-dir', destDir]);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /seeded=4, unchanged=0, updated=0, preserved=0, pruned=0/);

    for (const name of expected) {
      const linkPath = join(destDir, name);
      assert.ok(lstatSync(linkPath).isSymbolicLink(), `${name} should be a symlink`);
      assert.equal(readlinkSync(linkPath), join(stageDir, name));
      assert.ok(
        readFileSync(join(linkPath, 'SKILL.md'), 'utf8').includes(`name: ${name}`),
        `${name}/SKILL.md should be readable through symlink`,
      );
    }

    // Non-skill directories without SKILL.md must not be linked.
    assert.throws(() => lstatSync(join(destDir, 'not-a-skill')));

    // Executable helper scripts and cross-skill sibling relative paths resolve cleanly.
    const helperMode = statSync(join(destDir, 'executing-plans', 'scripts', 'task-start')).mode;
    assert.ok((helperMode & 0o111) !== 0, 'helper script must remain executable');
    const siblingScript = join(
      destDir,
      'executing-plans',
      '..',
      'subagent-driven-development',
      'scripts',
      'sdd-workspace',
    );
    assert.ok(statSync(siblingScript).isFile(), 'cross-skill sibling reference must resolve');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('seed-claude-skills.sh is idempotent across repeated runs', () => {
  const root = makeTempDir();
  try {
    const stageDir = join(root, 'stage', 'skills');
    createFakeStage(stageDir);
    const destDir = join(root, 'claude', 'config', 'skills');

    const first = runSeed(['--stage-dir', stageDir, '--dest-dir', destDir]);
    assert.equal(first.status, 0, first.stderr);
    assert.match(first.stdout, /seeded=4, unchanged=0/);

    const second = runSeed(['--stage-dir', stageDir, '--dest-dir', destDir]);
    assert.equal(second.status, 0, second.stderr);
    assert.match(second.stdout, /seeded=0, unchanged=4, updated=0, preserved=0, pruned=0/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('seed-claude-skills.sh never clobbers user overrides, custom skills, or OAuth tokens', () => {
  const root = makeTempDir();
  try {
    const stageDir = join(root, 'stage', 'skills');
    createFakeStage(stageDir);

    const claudeDir = join(root, 'claude');
    const cliDir = join(claudeDir, 'claude-cli');
    const configDir = join(claudeDir, 'config');
    const destDir = join(configDir, 'skills');
    mkdirSync(cliDir, { recursive: true });
    mkdirSync(destDir, { recursive: true });

    // Existing OAuth token (mode 0600) and config.json must never be touched.
    const tokenPath = join(cliDir, 'claude-oauth-token');
    writeFileSync(tokenPath, 'secret-token-content\n', { mode: 0o600 });
    chmodSync(tokenPath, 0o600);
    const configJsonPath = join(configDir, 'config.json');
    writeFileSync(configJsonPath, '{"plugins":{}}\n', 'utf8');

    // User custom skill directory.
    const customSkillDir = join(destDir, 'my-custom-skill');
    mkdirSync(customSkillDir, { recursive: true });
    writeFileSync(join(customSkillDir, 'SKILL.md'), '---\nname: my-custom-skill\ndescription: Custom\n---\n', 'utf8');

    // User directory overriding built-in skill name `tdd`.
    const userTddDir = join(destDir, 'tdd');
    mkdirSync(userTddDir, { recursive: true });
    writeFileSync(join(userTddDir, 'SKILL.md'), '---\nname: tdd\ndescription: User fork\n---\n', 'utf8');

    // User symlink overriding built-in skill name `brainstorming` pointing outside stageDir.
    const externalBrainstorm = join(root, 'user-external', 'brainstorming');
    mkdirSync(externalBrainstorm, { recursive: true });
    writeFileSync(join(externalBrainstorm, 'SKILL.md'), '---\nname: brainstorming\ndescription: External\n---\n', 'utf8');
    symlinkSync(externalBrainstorm, join(destDir, 'brainstorming'));

    const res = runSeed(['--stage-dir', stageDir, '--dest-dir', destDir]);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /seeded=2, unchanged=0, updated=0, preserved=2, pruned=0/);

    // Verify overrides and custom skill survived untouched.
    assert.ok(!lstatSync(userTddDir).isSymbolicLink(), 'user directory override must remain a directory');
    assert.match(readFileSync(join(userTddDir, 'SKILL.md'), 'utf8'), /User fork/);
    assert.equal(readlinkSync(join(destDir, 'brainstorming')), externalBrainstorm);
    assert.ok(statSync(join(customSkillDir, 'SKILL.md')).isFile());

    // Remaining built-in skills were seeded.
    assert.equal(readlinkSync(join(destDir, 'executing-plans')), join(stageDir, 'executing-plans'));
    assert.equal(
      readlinkSync(join(destDir, 'subagent-driven-development')),
      join(stageDir, 'subagent-driven-development'),
    );

    // OAuth token and config.json untouched with mode 0600 preserved.
    assert.equal(readFileSync(tokenPath, 'utf8'), 'secret-token-content\n');
    assert.equal(statSync(tokenPath).mode & 0o777, 0o600);
    assert.equal(readFileSync(configJsonPath, 'utf8'), '{"plugins":{}}\n');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('seed-claude-skills.sh prunes stale managed symlinks and updates moved managed symlinks without deleting user dangling symlinks', () => {
  const root = makeTempDir();
  try {
    const stageDir = join(root, 'stage', 'skills');
    createFakeStage(stageDir);
    const destDir = join(root, 'claude', 'config', 'skills');
    mkdirSync(destDir, { recursive: true });

    // Stale HolyClauder-managed symlink pointing to a removed skill inside stageDir.
    symlinkSync(join(stageDir, 'retired-skill'), join(destDir, 'retired-skill'));
    // Managed symlink pointing to an existing but different target inside stageDir.
    symlinkSync(join(stageDir, 'brainstorming'), join(destDir, 'tdd'));
    // User dangling symlink pointing OUTSIDE stageDir must NOT be removed.
    symlinkSync(join(root, 'somewhere-else', 'user-broken'), join(destDir, 'user-broken'));

    const res = runSeed(['--stage-dir', stageDir, '--dest-dir', destDir]);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /seeded=3, unchanged=0, updated=1, preserved=0, pruned=1/);

    assert.throws(() => lstatSync(join(destDir, 'retired-skill')), 'stale managed symlink must be pruned');
    assert.equal(readlinkSync(join(destDir, 'tdd')), join(stageDir, 'tdd'));
    assert.ok(lstatSync(join(destDir, 'user-broken')).isSymbolicLink(), 'user dangling symlink must be preserved');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('seed-claude-skills.sh degrades gracefully on missing stage dir, read-only dest, regular file dest, or self-symlink', () => {
  const root = makeTempDir();
  try {
    const stageDir = join(root, 'stage', 'skills');
    createFakeStage(stageDir);

    // 1. Missing stage dir
    const missingStage = runSeed(['--stage-dir', join(root, 'nope'), '--dest-dir', join(root, 'd1')]);
    assert.equal(missingStage.status, 0);
    assert.match(missingStage.stderr, /WARNING:.*not found/);

    // 2. Destination is a regular file
    const fileDest = join(root, 'file-dest');
    writeFileSync(fileDest, 'not a dir\n', 'utf8');
    const fileRes = runSeed(['--stage-dir', stageDir, '--dest-dir', fileDest]);
    assert.equal(fileRes.status, 0);
    assert.match(fileRes.stderr, /WARNING:.*not a directory/);

    // 3. Destination is a symlink pointing into stageDir
    const selfLink = join(root, 'self-link');
    symlinkSync(stageDir, selfLink);
    const selfRes = runSeed(['--stage-dir', stageDir, '--dest-dir', selfLink]);
    assert.equal(selfRes.status, 0);
    assert.match(selfRes.stderr, /WARNING:.*resolves inside staged skills directory/);

    // 4. Unwritable destination directory (skip only when running as root, which bypasses mode 0555)
    if (process.getuid && process.getuid() !== 0) {
      const roDest = join(root, 'ro-dest');
      mkdirSync(roDest, { recursive: true });
      chmodSync(roDest, 0o555);
      try {
        const roRes = runSeed(['--stage-dir', stageDir, '--dest-dir', roDest]);
        assert.equal(roRes.status, 0);
        assert.match(roRes.stderr, /WARNING:.*not writable/);
      } finally {
        chmodSync(roDest, 0o755);
      }
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('Dockerfile pins both upstream skill repos with full commit SHAs and SHA-256 checksums', () => {
  const dockerfile = readFileSync(dockerfilePath, 'utf8');
  const args = new Map();
  for (const line of dockerfile.split('\n')) {
    const match = line.match(/^ARG ([A-Z0-9_]+)=(.+)$/);
    if (match) {
      args.set(match[1], match[2].trim());
    }
  }

  for (const prefix of ['ENGINEER_SKILLS', 'SUPERPOWERS']) {
    assert.ok(args.get(`${prefix}_VERSION`), `missing ${prefix}_VERSION ARG`);
    assert.match(
      args.get(`${prefix}_COMMIT`) ?? '',
      /^[0-9a-f]{40}$/,
      `${prefix}_COMMIT must be a pinned 40-char commit SHA`,
    );
    assert.match(
      args.get(`${prefix}_SHA256`) ?? '',
      /^[0-9a-f]{64}$/,
      `${prefix}_SHA256 must be a 64-char SHA-256 hex digest`,
    );
  }

  assert.match(dockerfile, /COPY scripts\/seed-claude-skills\.sh \/usr\/local\/bin\/seed-claude-skills\.sh/);
  assert.match(dockerfile, /COPY scripts\/install-claude-skills\.sh \/tmp\/install-claude-skills\.sh/);
  assert.match(dockerfile, /bash \/tmp\/install-claude-skills\.sh/);
});

test('entrypoint.sh prepares agent config/skills and CLI config mount dirs and invokes seed-claude-skills.sh', () => {
  for (const script of [seedScript, installScript, entrypointScript]) {
    const syntax = spawnSync('bash', ['-n', script], { encoding: 'utf8' });
    assert.equal(syntax.status, 0, `bash -n failed for ${script}: ${syntax.stderr}`);
  }

  const entrypoint = readFileSync(entrypointScript, 'utf8');
  for (const expectedDir of [
    'AGENT_CONFIG_DIR="$AGENT_STATE_DIR/config"',
    'AGENT_SKILLS_DIR="$AGENT_CONFIG_DIR/skills"',
    'CLI_CONFIG_DIR="$DEV_HOME/.config"',
    'GH_CONFIG_DIR="$CLI_CONFIG_DIR/gh"',
    'GLAB_CONFIG_DIR="$CLI_CONFIG_DIR/glab-cli"',
    'BRIGHTDATA_CONFIG_DIR="$CLI_CONFIG_DIR/brightdata-cli"',
    'prepare_dir "$AGENT_CONFIG_DIR"',
    'prepare_dir "$AGENT_SKILLS_DIR"',
    'prepare_dir "$CLI_CONFIG_DIR"',
    'prepare_dir "$GH_CONFIG_DIR"',
    'prepare_dir "$GLAB_CONFIG_DIR"',
    'prepare_dir "$BRIGHTDATA_CONFIG_DIR"',
    'SEED_SKILLS_SCRIPT="/usr/local/bin/seed-claude-skills.sh"',
  ]) {
    assert.ok(entrypoint.includes(expectedDir), `entrypoint.sh missing: ${expectedDir}`);
  }
});
