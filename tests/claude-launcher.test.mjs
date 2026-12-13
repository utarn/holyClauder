import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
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
const launcherPath = join(repoRoot, 'scripts', 'holyclauder-claude');
const claudeRunPath = join(
  repoRoot,
  's6-overlay',
  's6-rc.d',
  'terminal-claude',
  'run',
);
const shellRunPath = join(
  repoRoot,
  's6-overlay',
  's6-rc.d',
  'terminal-shell',
  'run',
);
const dockerfile = readFileSync(join(repoRoot, 'Dockerfile'), 'utf8');

const CLAUDE_ARGS = ['claude', '--dangerously-skip-permissions'];

function sessionFor(dir) {
  if (dir === '/workspace') {
    return 'claude';
  }
  const hash = createHash('sha256').update(dir).digest('hex').slice(0, 12);
  return `claude-${hash}`;
}

function expectedArgv(dir) {
  return ['new', '-A', '-s', sessionFor(dir), '-c', dir, ...CLAUDE_ARGS];
}

function makeSandbox() {
  const dir = mkdtempSync(join(tmpdir(), 'holyclauder-claude-launcher-'));
  const binDir = join(dir, 'bin');
  const workspace = join(dir, 'workspace');
  const project = join(workspace, 'proj');
  const outside = join(dir, 'outside');
  const regularFile = join(workspace, 'notes.txt');
  const log = join(dir, 'tmux.log');
  mkdirSync(binDir);
  mkdirSync(project, { recursive: true });
  mkdirSync(outside);
  writeFileSync(regularFile, 'not a directory\n', 'utf8');

  // A stub tmux records its argv (one `<arg>` per line) and never starts
  // Claude. The launcher execs tmux, so this proves the exact command line
  // without requiring tmux or claude in the test environment.
  const stubTmux = `#!/bin/sh
printf '<%s>\\n' "$@" > "\${HC_TMUX_LOG:?}"
`;
  writeFileSync(join(binDir, 'tmux'), stubTmux, 'utf8');
  chmodSync(join(binDir, 'tmux'), 0o755);

  return {
    dir,
    binDir,
    workspace,
    project,
    outside,
    regularFile,
    log,
    cleanup() {
      rmSync(dir, { recursive: true, force: true });
    },
  };
}

function runLauncher(sandbox, args, { workspaceRoot } = {}) {
  if (existsSync(sandbox.log)) {
    rmSync(sandbox.log, { force: true });
  }
  const env = { ...process.env };
  delete env.HOLYCLAUDER_CLAUDE_SELF_TEST;
  delete env.HOLYCLAUDER_WORKSPACE_ROOT;
  env.PATH = `${sandbox.binDir}:${process.env.PATH ?? ''}`;
  env.HC_TMUX_LOG = sandbox.log;
  if (workspaceRoot !== undefined) {
    env.HOLYCLAUDER_WORKSPACE_ROOT = workspaceRoot;
  }
  const result = spawnSync('/bin/sh', [launcherPath, ...args], {
    encoding: 'utf8',
    cwd: sandbox.dir,
    env,
  });
  return {
    status: result.status,
    stdout: result.stdout ?? '',
    stderr: result.stderr ?? '',
  };
}

function recordedArgv(sandbox) {
  const output = readFileSync(sandbox.log, 'utf8');
  return output
    .split('\n')
    .filter(Boolean)
    .map((line) => {
      assert.match(line, /^<.*>$/);
      return line.slice(1, -1);
    });
}

function assertArgv(sandbox, expected, message) {
  assert.deepEqual(recordedArgv(sandbox), expected, message);
}

test('with no argument /claude still attaches the claude session at /workspace', () => {
  const sandbox = makeSandbox();
  try {
    const res = runLauncher(sandbox, []);
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv('/workspace'), res.stderr);
    assert.equal(recordedArgv(sandbox)[3], 'claude');
  } finally {
    sandbox.cleanup();
  }
});

test('explicit /workspace keeps the claude session name', () => {
  const sandbox = makeSandbox();
  try {
    const res = runLauncher(sandbox, ['/workspace']);
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv('/workspace'), res.stderr);
  } finally {
    sandbox.cleanup();
  }
});

test('a project directory starts a stable claude-<hash> session in that directory', () => {
  const sandbox = makeSandbox();
  try {
    const resolved = realpathSync(sandbox.project);
    const first = runLauncher(sandbox, [sandbox.project], {
      workspaceRoot: sandbox.workspace,
    });
    assert.equal(first.status, 0, first.stderr);
    assertArgv(sandbox, expectedArgv(resolved), first.stderr);
    assert.deepEqual(
      expectedArgv(resolved).slice(3, 6),
      [sessionFor(resolved), '-c', resolved],
      'session must hash the resolved directory and set -c to it',
    );

    const second = runLauncher(sandbox, [sandbox.project], {
      workspaceRoot: sandbox.workspace,
    });
    assert.equal(second.status, 0, second.stderr);
    assertArgv(sandbox, expectedArgv(resolved), 'session name must be deterministic');
  } finally {
    sandbox.cleanup();
  }
});

test('the session hash is the first 12 hex digits of sha256(realpath)', () => {
  const sandbox = makeSandbox();
  try {
    const resolved = realpathSync(sandbox.project);
    const res = runLauncher(sandbox, [sandbox.project], {
      workspaceRoot: sandbox.workspace,
    });
    assert.equal(res.status, 0, res.stderr);
    assert.equal(
      recordedArgv(sandbox)[3],
      `claude-${createHash('sha256').update(resolved).digest('hex').slice(0, 12)}`,
    );
  } finally {
    sandbox.cleanup();
  }
});

test('extra URL arguments are ignored beyond the first', () => {
  const sandbox = makeSandbox();
  try {
    const resolved = realpathSync(sandbox.project);
    const res = runLauncher(
      sandbox,
      [sandbox.project, '--evil', '/etc/passwd'],
      { workspaceRoot: sandbox.workspace },
    );
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv(resolved), res.stderr);
  } finally {
    sandbox.cleanup();
  }
});

test('an absolute outside directory falls back to /workspace by default', () => {
  const sandbox = makeSandbox();
  try {
    const res = runLauncher(sandbox, [sandbox.outside]);
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv('/workspace'), res.stderr);
    assert.match(res.stderr, /outside .*; falling back to \/workspace/);
  } finally {
    sandbox.cleanup();
  }
});

test('an absolute outside directory falls back to the configured workspace root', () => {
  const sandbox = makeSandbox();
  try {
    const root = realpathSync(sandbox.workspace);
    const res = runLauncher(sandbox, [sandbox.outside], {
      workspaceRoot: sandbox.workspace,
    });
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv(root), res.stderr);
    assert.match(res.stderr, /falling back to/);
  } finally {
    sandbox.cleanup();
  }
});

test('nonexistent, traversal, symlink-escape, and relative paths fall back safely', () => {
  const sandbox = makeSandbox();
  try {
    const root = realpathSync(sandbox.workspace);
    const escape = join(sandbox.workspace, 'escape');
    symlinkSync(sandbox.outside, escape);

    const cases = [
      { label: 'nonexistent', arg: join(sandbox.workspace, 'missing') },
      { label: 'traversal', arg: `${sandbox.workspace}/..` },
      { label: 'symlink escape', arg: escape },
      { label: 'relative', arg: 'relative-dir' },
    ];

    for (const { label, arg } of cases) {
      const res = runLauncher(sandbox, [arg], { workspaceRoot: sandbox.workspace });
      assert.equal(res.status, 0, `${label}: ${res.stderr}`);
      assertArgv(sandbox, expectedArgv(root), `${label} must fall back to the root`);
      assert.match(res.stderr, /falling back to/, `${label} must emit a notice`);
    }
  } finally {
    sandbox.cleanup();
  }
});

test('a regular file path falls back to the workspace root', () => {
  const sandbox = makeSandbox();
  try {
    const root = realpathSync(sandbox.workspace);
    const res = runLauncher(sandbox, [sandbox.regularFile], {
      workspaceRoot: sandbox.workspace,
    });
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv(root), 'a regular file must fall back to the root');
    assert.match(res.stderr, /not a directory/);
    assert.match(res.stderr, /falling back to/);
  } finally {
    sandbox.cleanup();
  }
});

test('a symlinked project that stays inside the workspace is allowed', () => {
  const sandbox = makeSandbox();
  try {
    const link = join(sandbox.workspace, 'alias');
    symlinkSync(sandbox.project, link);
    const resolved = realpathSync(sandbox.project);
    const res = runLauncher(sandbox, [link], { workspaceRoot: sandbox.workspace });
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv(resolved), res.stderr);
  } finally {
    sandbox.cleanup();
  }
});

test('the Studio-generated raw ?arg= URL resolves to the selected project', () => {
  const sandbox = makeSandbox();
  try {
    // The renderer only accepts container paths under /workspace; map the
    // resulting URL onto the sandbox host workspace before invoking the
    // launcher (which sees the sandbox workspace as its root).
    const containerPath = '/workspace/proj';
    const code = [
      'import json, sys',
      'sys.path.insert(0, "scripts")',
      'from holyclauder_router.studio import render_studio_html',
      `json.dump({"html": render_studio_html(agent_cwd=${JSON.stringify(containerPath)})}, sys.stdout)`,
    ].join('\n');
    const rendered = spawnSync('python3', ['-I', '-c', code], {
      cwd: repoRoot,
      encoding: 'utf8',
    });
    assert.equal(rendered.status, 0, rendered.stderr);
    const html = JSON.parse(rendered.stdout).html;
    const match = html.match(
      /id="hc-studio-claude-frame"[^>]*\bsrc="([^"]+)"/,
    );
    assert.ok(match, 'agent iframe must render an explicit src');
    const src = match[1];
    // Raw, not percent-encoded: ttyd-mobile 1.7.9 passes the arg through
    // without decoding, so encoded forms would reach the launcher literally.
    assert.equal(src, `/claude/?arg=${containerPath}`);
    assert.ok(!src.includes('%2F'));

    // Feed the launcher exactly what ttyd passes: strdup of the raw arg value.
    const arg = src
      .slice(src.indexOf('?arg=') + 5)
      .replace(/^\/workspace/, sandbox.workspace);
    const res = runLauncher(sandbox, [arg], {
      workspaceRoot: sandbox.workspace,
    });
    assert.equal(res.status, 0, res.stderr);
    assertArgv(sandbox, expectedArgv(realpathSync(sandbox.project)), res.stderr);

    // ...whereas handing the launcher a percent-encoded value (as ttyd does,
    // without decoding) fails the realpath check and falls back to the
    // workspace root. In production the router's yarl proxy normalizes %2F
    // back to / on this route, which is why the renderer emits the path raw
    // instead of relying on encoding.
    const encoded = encodeURIComponent(sandbox.project);
    const encodedRes = runLauncher(sandbox, [encoded], {
      workspaceRoot: sandbox.workspace,
    });
    assert.equal(encodedRes.status, 0, encodedRes.stderr);
    assertArgv(
      sandbox,
      expectedArgv(realpathSync(sandbox.workspace)),
      encodedRes.stderr,
    );
  } finally {
    sandbox.cleanup();
  }
});

test('the launcher is executable', () => {
  const { mode } = statSync(launcherPath);
  assert.ok((mode & 0o111) !== 0, `launcher must be executable (mode ${(mode & 0o777).toString(8)})`);
});

test('the Claude ttyd enables URL args but the shell ttyd does not', () => {
  const claudeRun = readFileSync(claudeRunPath, 'utf8');
  const shellRun = readFileSync(shellRunPath, 'utf8');

  assert.match(claudeRun, /^\s+-a(?:\s|$)/m, 'terminal-claude must pass -a');
  assert.ok(
    claudeRun.includes('/usr/local/bin/holyclauder-claude'),
    'terminal-claude must run the launcher',
  );
  assert.doesNotMatch(claudeRun, /tmux new -A -s claude/, 'tmux must be exec\'d by the launcher');

  // Authentication, loopback binding, writability, cross-origin rejection, the
  // client cap, working directory, and base path must be unchanged.
  for (const flag of ['-i 127.0.0.1', '-W', '-O', '-m 4', '-w /workspace', '-b /claude']) {
    assert.ok(claudeRun.includes(flag), `terminal-claude must keep ${flag}`);
  }
  assert.match(claudeRun, /-c ":\$\{TTYD_PASSWORD\}"/, 'terminal-claude must keep Basic auth');

  assert.doesNotMatch(shellRun, /^\s+-a(?:\s|$)/m, 'terminal-shell must not pass -a');
  assert.doesNotMatch(shellRun, /--url-arg/, 'terminal-shell must not enable URL args');
  assert.match(shellRun, /-i 127\.0\.0\.1/, 'terminal-shell must stay loopback-only');
});

test('the image installs and validates the launcher', () => {
  assert.match(
    dockerfile,
    /COPY scripts\/holyclauder-claude \/usr\/local\/bin\/holyclauder-claude/,
    'Dockerfile must copy the launcher into the runtime image',
  );
  assert.match(
    dockerfile,
    /\/usr\/local\/bin\/holyclauder-claude/,
    'Dockerfile must reference the installed launcher',
  );
  assert.match(dockerfile, /test -x \/usr\/local\/bin\/holyclauder-claude/, 'build must assert the launcher is executable');
  assert.match(
    dockerfile,
    /HOLYCLAUDER_CLAUDE_SELF_TEST/,
    'build must run the launcher self-test without starting tmux or claude',
  );
  // The chmod list that makes the installed scripts executable must include it.
  const chmodBlock = dockerfile.match(/RUN chmod 0755[\s\S]*?entrypoint\.sh/);
  assert.ok(chmodBlock, 'Dockerfile chmod block must exist');
  assert.ok(
    chmodBlock[0].includes('/usr/local/bin/holyclauder-claude'),
    'Dockerfile must chmod the launcher executable',
  );
});
