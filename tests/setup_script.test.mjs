import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import {
  chmodSync,
  cpSync,
  existsSync,
  mkdirSync,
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

process.env.HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN = 'test-token-123456';

const root = fileURLToPath(new URL('..', import.meta.url));
const setupSh = join(root, 'scripts/setup.sh');

function read(relativePath) {
  return readFileSync(join(root, relativePath), 'utf8');
}

function envValue(envText, key) {
  const line = envText
    .split('\n')
    .filter((entry) => entry.startsWith(`${key}=`))
    .pop();
  assert.ok(line, `.env missing ${key}`);
  return line.slice(key.length + 1).trim();
}

function fixtureRepo(t) {
  const dir = mkdtempSync(join(tmpdir(), 'holyclauder-setup-'));
  for (const file of ['.env.example', 'docker-compose.yml', 'VERSION']) {
    cpSync(join(root, file), join(dir, file));
  }
  mkdirSync(join(dir, 'scripts'), { recursive: true });
  for (const script of ['setup.sh', 'render-claude-settings.sh']) {
    cpSync(join(root, 'scripts', script), join(dir, 'scripts', script));
  }
  cpSync(join(root, 'templates'), join(dir, 'templates'), { recursive: true });
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function runSetup(dir, args = [], env = {}) {
  return execFileSync('bash', [setupSh, ...args], {
    cwd: dir,
    env: {
      ...process.env,
      HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
      ...env,
    },
    encoding: 'utf8',
    stdio: 'pipe',
  });
}

function shellQuote(value) {
  return `'${String(value).replace(/'/g, "'\\''")}'`;
}

// Runs a command on a pseudo-terminal so the setup scripts take their
// interactive path, then feeds `input` (newlines accept the defaults).
function runInPty(command, options = {}) {
  return spawnSync('script', ['-qec', command, '/dev/null'], {
    encoding: 'utf8',
    input: '\n\n',
    ...options,
  });
}

function ptyTestsUnsupported(t) {
  if (process.platform !== 'linux') {
    t.skip('requires util-linux script');
    return true;
  }
  if (spawnSync('script', ['--version']).error) {
    t.skip('script is not installed');
    return true;
  }
  return false;
}

test('setup.sh exposes the documented setup contract', () => {
  const script = read('scripts/setup.sh');
  for (const needle of [
    '.env.example',
    'docker compose',
    'VERSION',
    'registry2.zarimpun.com/ddmt/holyclauder',
    'TTYD_PASSWORD',
    'POSTGRES_PASSWORD',
    'HOLYCLAUDER_SETUP_DIR',
    'HOLYCLAUDER_SETUP_REF',
    'HOLYCLAUDER_SETUP_START',
    'HOLYCLAUDER_SETUP_BUILD',
    'HOLYCLAUDER_SETUP_COMPOSE',
    'chmod 700',
    'HOLYCLAUDER_SETUP_GIT',
    'HOLYCLAUDER_GIT_NAME',
    'HOLYCLAUDER_GIT_EMAIL',
    'HOLYCLAUDER_GIT_CONFIG_DIR',
    '--skip-git-config',
    'git config --global',
    'git pull --ff-only',
    'Updated HOLYCLAUDER_IMAGE',
  ]) {
    assert.ok(script.includes(needle), `setup.sh missing ${needle}`);
  }
  execFileSync('bash', ['-n', setupSh]);
});

test('setup.sh --no-start writes the default terminal password and a generated Postgres password', (t) => {
  const dir = fixtureRepo(t);
  const output = runSetup(dir, ['--no-start']);
  const envText = readFileSync(join(dir, '.env'), 'utf8');
  const terminalPassword = envValue(envText, 'TTYD_PASSWORD');
  assert.equal(terminalPassword, 'mdmt');

  const postgresPassword = envValue(envText, 'POSTGRES_PASSWORD');
  assert.notEqual(postgresPassword, 'replace-with-a-postgres-password');
  assert.match(postgresPassword, /^[0-9a-f]{48}$/);

  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );

  const uid = typeof process.getuid === 'function' ? process.getuid() : 1000;
  const gid = typeof process.getgid === 'function' ? process.getgid() : 1000;
  const expectedUid = uid === 0 || uid >= 65536 ? 1000 : String(uid);
  const expectedGid = gid === 0 || gid >= 65536 ? 1000 : String(gid);
  assert.equal(envValue(envText, 'PUID'), expectedUid);
  assert.equal(envValue(envText, 'PGID'), expectedGid);

  for (const dirName of [
    'workspace',
    'data/terminal',
    'data/gh',
    'data/glab',
    'data/bdata',
    'data/git',
  ]) {
    assert.ok(existsSync(join(dir, dirName)), `${dirName} missing`);
  }
  assert.ok(
    !existsSync(join(dir, 'claude')),
    'the claude Docker named volume must not be created on the host',
  );
  for (const dirName of ['data/gh', 'data/glab', 'data/bdata']) {
    assert.equal(
      statSync(join(dir, dirName)).mode & 0o777,
      0o700,
      `${dirName} should be 0700`,
    );
  }

  assert.match(output, /http:\/\/127\.0\.0\.1:7681/);
  assert.ok(output.includes(terminalPassword));
});

test('setup.sh renders a 0700/0600 Claude config and never leaks the token', (t) => {
  const dir = fixtureRepo(t);
  const output = runSetup(dir, ['--no-start'], { HOLYCLAUDER_SETUP_GIT: '0' });
  const claudeDir = join(dir, 'data', 'claude');
  const settingsPath = join(claudeDir, 'settings.json');

  assert.equal(statSync(claudeDir).mode & 0o7777, 0o700);
  assert.equal(statSync(settingsPath).mode & 0o7777, 0o600);
  const settings = JSON.parse(readFileSync(settingsPath, 'utf8'));
  assert.equal(settings.env.ANTHROPIC_AUTH_TOKEN, 'test-token-123456');

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.ok(!envText.includes('test-token-123456'), '.env must not contain the token');
  assert.ok(!output.includes('test-token-123456'), 'setup output must not contain the token');

  // CLAUDE_CONFIG_DIR is the mounted config dir, so .claude.json is stored
  // inside data/claude rather than at the container's home root.
  const compose = read('docker-compose.yml');
  assert.ok(
    compose.includes('${HOLYCLAUDER_CLAUDE_DIR:-./data/claude}:/home/dev/.claude'),
    'data/claude must be mounted as the Claude config dir',
  );
  assert.ok(
    compose.includes('CLAUDE_CONFIG_DIR=/home/dev/.claude'),
    'CLAUDE_CONFIG_DIR must point inside the mounted config dir',
  );
});

test('setup.sh clears an inherited setgid bit so the config directory is exactly 0700', (t) => {
  const dir = fixtureRepo(t);
  chmodSync(dir, 0o2775);

  runSetup(dir, ['--no-start'], { HOLYCLAUDER_SETUP_GIT: '0' });

  assert.equal(statSync(join(dir, 'data', 'claude')).mode & 0o7777, 0o700);
  assert.equal(statSync(join(dir, 'data', 'gh')).mode & 0o7777, 0o700);
});

test('setup.sh preserves valid settings and --reset-key replaces the token', (t) => {
  const dir = fixtureRepo(t);
  const settingsPath = join(dir, 'data', 'claude', 'settings.json');

  runSetup(dir, ['--no-start'], { HOLYCLAUDER_SETUP_GIT: '0' });
  const before = readFileSync(settingsPath);

  const preserved = runSetup(dir, ['--no-start'], {
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'another-token-999',
  });
  assert.deepEqual(readFileSync(settingsPath), before, 're-run must preserve the file byte-for-byte');
  assert.match(preserved, /preserving/i);

  runSetup(dir, ['--no-start', '--reset-key'], {
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'replacement-token-777',
  });
  assert.equal(
    JSON.parse(readFileSync(settingsPath, 'utf8')).env.ANTHROPIC_AUTH_TOKEN,
    'replacement-token-777',
  );
});

test('setup.sh fails without a token and writes no settings when stdin is not a TTY', (t) => {
  if (spawnSync('setsid', ['true']).error) {
    t.skip('setsid not installed');
    return;
  }
  const dir = fixtureRepo(t);
  // setsid detaches the controlling terminal so the renderer cannot fall back
  // to /dev/tty even when the test host is interactive.
  const result = spawnSync('setsid', ['bash', setupSh, '--no-start'], {
    cwd: dir,
    env: {
      ...process.env,
      HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      HOLYCLAUDER_SETUP_GIT: '0',
      HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: '',
    },
    encoding: 'utf8',
    timeout: 30000,
  });
  assert.equal(result.error, undefined, 'setup must not hang when there is no token or terminal');
  assert.notEqual(result.status, 0);
  const combined = `${result.stdout}\n${result.stderr}`;
  assert.match(combined, /no usable token/i);
  assert.match(combined, /HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN/);
  assert.ok(
    !existsSync(join(dir, 'data', 'claude', 'settings.json')),
    'no settings may be written without a token',
  );
});

test('setup.sh runs from a piped stdin one-liner and renders settings at 0600', (t) => {
  const dir = fixtureRepo(t);
  const script = join(dir, 'scripts', 'setup.sh');
  // Exactly the documented `curl ... | bash` shape: the script is stdin, not a
  // file path, so BASH_SOURCE cannot locate the renderer.
  const result = spawnSync('bash', ['-c', `cat ${shellQuote(script)} | bash -s -- --no-start`], {
    cwd: dir,
    env: {
      ...process.env,
      HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      HOLYCLAUDER_SETUP_GIT: '0',
      HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
    },
    encoding: 'utf8',
    timeout: 30000,
  });

  assert.equal(result.status, 0, result.stderr);
  const claudeDir = join(dir, 'data', 'claude');
  const settingsPath = join(claudeDir, 'settings.json');
  assert.equal(statSync(claudeDir).mode & 0o7777, 0o700);
  assert.equal(statSync(settingsPath).mode & 0o7777, 0o600);
  assert.equal(
    JSON.parse(readFileSync(settingsPath, 'utf8')).env.ANTHROPIC_AUTH_TOKEN,
    'test-token-123456',
  );
  assert.ok(!`${result.stdout}${result.stderr}`.includes('test-token-123456'));
});

test('a piped invocation with no token and no terminal fails clearly without hanging', (t) => {
  if (spawnSync('setsid', ['true']).error) {
    t.skip('setsid not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const script = join(dir, 'scripts', 'setup.sh');
  const result = spawnSync(
    'setsid',
    ['bash', '-c', `cat ${shellQuote(script)} | bash -s -- --no-start`],
    {
      cwd: dir,
      env: {
        ...process.env,
        HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
        HOLYCLAUDER_SETUP_GIT: '0',
        HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: '',
      },
      encoding: 'utf8',
      timeout: 30000,
    },
  );

  assert.equal(result.error, undefined, 'the piped no-token path must not hang');
  assert.notEqual(result.status, 0);
  const combined = `${result.stdout}\n${result.stderr}`;
  assert.match(combined, /no usable token/i);
  assert.match(combined, /no terminal|HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN/i);
  assert.ok(
    !existsSync(join(dir, 'data', 'claude', 'settings.json')),
    'no settings may be written without a token',
  );
});

test('a piped setup prompts from /dev/tty when a terminal is attached', (t) => {
  if (ptyTestsUnsupported(t)) {
    return;
  }
  const dir = fixtureRepo(t);
  const script = join(dir, 'scripts', 'setup.sh');
  const pipeline = `cat ${shellQuote(script)} | bash -s -- --no-start`;
  const command = [
    'env',
    'HOLYCLAUDER_SETUP_ALLOW_ROOT=1',
    'HOLYCLAUDER_SETUP_GIT=0',
    'HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN=',
    'sh -c',
    shellQuote(pipeline),
  ].join(' ');
  const result = runInPty(command, {
    cwd: dir,
    env: process.env,
    input: 'test-token-123456\n',
  });

  assert.equal(result.status, 0, result.stderr);
  const settings = JSON.parse(
    readFileSync(join(dir, 'data', 'claude', 'settings.json'), 'utf8'),
  );
  assert.equal(settings.env.ANTHROPIC_AUTH_TOKEN, 'test-token-123456');
  // The hidden prompt must read the terminal, not the exhausted script pipe.
  assert.match(read('scripts/render-claude-settings.sh'), /\/dev\/tty/);
  assert.match(read('scripts/render-claude-settings.sh'), /read -r -s/);
});

test('setup.sh accepts the token from a TTY prompt', (t) => {
  if (ptyTestsUnsupported(t)) {
    return;
  }
  const dir = fixtureRepo(t);
  const command = [
    'env',
    'HOLYCLAUDER_SETUP_ALLOW_ROOT=1',
    'HOLYCLAUDER_SETUP_GIT=0',
    `bash ${shellQuote(setupSh)} --no-start`,
  ].join(' ');
  const result = runInPty(command, {
    cwd: dir,
    env: { ...process.env, HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: '' },
    input: 'test-token-123456\n',
  });

  assert.equal(result.status, 0, result.stderr);
  const settings = JSON.parse(
    readFileSync(join(dir, 'data', 'claude', 'settings.json'), 'utf8'),
  );
  assert.equal(settings.env.ANTHROPIC_AUTH_TOKEN, 'test-token-123456');
  // `script(1)` writes the queued input before `read -s` turns echo off, so the
  // PTY harness cannot observe the hidden-echo behavior. Assert the hidden flag
  // from the renderer source instead.
  assert.match(read('scripts/render-claude-settings.sh'), /read -r -s/);
});

test('setup.sh passes the token in the environment, never in process argv', (t) => {
  const dir = fixtureRepo(t);
  const bin = mkdtempSync(join(tmpdir(), 'holyclauder-jq-'));
  t.after(() => rmSync(bin, { recursive: true, force: true }));
  const log = join(bin, 'argv.log');
  writeFileSync(
    join(bin, 'jq'),
    '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$JQ_ARGV_LOG"\nexec /usr/bin/jq "$@"\n',
    { mode: 0o755 },
  );

  runSetup(dir, ['--no-start'], {
    HOLYCLAUDER_SETUP_GIT: '0',
    PATH: `${bin}:${process.env.PATH}`,
    JQ_ARGV_LOG: log,
  });

  const argv = readFileSync(log, 'utf8');
  assert.ok(argv.includes('ANTHROPIC_AUTH_TOKEN'), 'the renderer must run');
  assert.ok(!argv.includes('test-token-123456'), 'the token must travel via the environment');
});

// A fake Docker CLI: compose startup checks and the pull succeed/fail on
// demand, and every invocation is logged so the test can assert which Compose
// command setup chose. No image is ever pulled or built. When configImage is
// set, `compose config` reports it as the resolved service image (standing in
// for a process-environment override); otherwise the caller's fallback wins.
function fakeDocker(t, { localImage = true, configImage = '' } = {}) {
  const bin = mkdtempSync(join(tmpdir(), 'holyclauder-docker-'));
  const log = join(bin, 'calls.log');
  t.after(() => rmSync(bin, { recursive: true, force: true }));
  writeFileSync(
    join(bin, 'docker'),
    [
      '#!/bin/sh',
      'printf \'%s\\n\' "$*" >> "$FAKE_DOCKER_LOG"',
      'case "$*" in',
      '"compose version") exit 0 ;;',
      '"info") exit 0 ;;',
      '"compose -f docker-compose.yml config --format json")',
      configImage
        ? `  printf '{"services":{"holyclauder":{"image":"%s"}}}\\n' ${shellQuote(configImage)}`
        : '  exit 0',
      '  exit 0 ;;',
      '"image inspect "*) exit ' + (localImage ? '0' : '1') + ' ;;',
      '"compose -f docker-compose.yml pull holyclauder") exit 1 ;;',
      '*) exit 0 ;;',
      'esac',
      '',
    ].join('\n'),
    { mode: 0o755 },
  );
  return { bin, log, configImage };
}

test('setup.sh reuses a present local image when the registry pull fails', (t) => {
  const dir = fixtureRepo(t);
  const fake = fakeDocker(t, { localImage: true });

  const result = spawnSync('bash', [setupSh], {
    cwd: dir,
    env: {
      ...process.env,
      HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      PATH: `${fake.bin}:${process.env.PATH}`,
      FAKE_DOCKER_LOG: fake.log,
      HOLYCLAUDER_SETUP_GIT: '0',
    },
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);

  const calls = readFileSync(fake.log, 'utf8');
  assert.match(calls, /pull holyclauder/);
  assert.match(calls, /up -d --no-build/);
  assert.ok(!/up -d --build/.test(calls), 'a stale local image must not trigger a rebuild');
  assert.match(`${result.stdout}\n${result.stderr}`, /using the existing local .*1\.1\.0/i);
});

test('setup.sh builds locally when the pull fails and no local image exists', (t) => {
  const dir = fixtureRepo(t);
  const fake = fakeDocker(t, { localImage: false });

  const result = spawnSync('bash', [setupSh], {
    cwd: dir,
    env: {
      ...process.env,
      HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      PATH: `${fake.bin}:${process.env.PATH}`,
      FAKE_DOCKER_LOG: fake.log,
      HOLYCLAUDER_SETUP_GIT: '0',
    },
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);

  const calls = readFileSync(fake.log, 'utf8');
  assert.match(calls, /image inspect registry2\.zarimpun\.com\/ddmt\/holyclauder:1\.1\.0/);
  assert.match(calls, /up -d --build/);
  assert.ok(!/up -d --no-build/.test(calls));
  assert.match(`${result.stdout}\n${result.stderr}`, /not present locally/i);
});

test('setup.sh adds HOLYCLAUDER_IMAGE when an existing .env omits the key', (t) => {
  const dir = fixtureRepo(t);
  writeFileSync(join(dir, '.env'), ['TTYD_PASSWORD=keep-me', ''].join('\n'));

  const output = runSetup(dir, ['--no-start'], { HOLYCLAUDER_SETUP_GIT: '0' });

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'keep-me');
  assert.match(output, /Added HOLYCLAUDER_IMAGE/);
});

test('setup.sh uses the process-environment image override for the local-image fallback', (t) => {
  const dir = fixtureRepo(t);
  const fake = fakeDocker(t, { localImage: true, configImage: 'holyclauder:override' });

  const result = spawnSync('bash', [setupSh], {
    cwd: dir,
    env: {
      ...process.env,
      HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      HOLYCLAUDER_SETUP_GIT: '0',
      HOLYCLAUDER_IMAGE: 'holyclauder:override',
      PATH: `${fake.bin}:${process.env.PATH}`,
      FAKE_DOCKER_LOG: fake.log,
    },
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);

  const calls = readFileSync(fake.log, 'utf8');
  // The .env still records the published tag, but the fallback must inspect
  // the image Compose actually resolved (the process-env override).
  assert.equal(
    envValue(readFileSync(join(dir, '.env'), 'utf8'), 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.match(calls, /compose -f docker-compose\.yml config --format json/);
  assert.match(calls, /image inspect holyclauder:override/);
  assert.ok(
    !/image inspect registry2\.zarimpun\.com/.test(calls),
    'the fallback must not inspect the .env tag when the process env overrides it',
  );
  assert.match(calls, /up -d --no-build/);
  assert.match(`${result.stdout}\n${result.stderr}`, /existing local holyclauder:override image/i);
});

test('setup.sh validates the effective image Compose resolved, not the hardcoded tag', (t) => {
  const dir = fixtureRepo(t);
  const fake = fakeDocker(t, { localImage: false, configImage: 'holyclauder:resolved' });

  const result = spawnSync('bash', [setupSh], {
    cwd: dir,
    env: {
      ...process.env,
      HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      HOLYCLAUDER_SETUP_GIT: '0',
      PATH: `${fake.bin}:${process.env.PATH}`,
      FAKE_DOCKER_LOG: fake.log,
    },
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);

  const calls = readFileSync(fake.log, 'utf8');
  assert.match(calls, /image inspect holyclauder:resolved/);
  assert.ok(!/image inspect registry2\.zarimpun\.com/.test(calls));
  assert.match(calls, /up -d --build/);
  assert.match(`${result.stdout}\n${result.stderr}`, /holyclauder:resolved is not present locally/i);
});

test('setup.sh preserves an existing CRLF .env and paths with spaces', (t) => {
  const dir = fixtureRepo(t);
  const original = [
    'TTYD_PASSWORD=keep-this-password',
    'POSTGRES_PASSWORD=keep-this-postgres',
    'HOLYCLAUDER_WORKSPACE=./work space',
    'HOLYCLAUDER_CLAUDE_DIR=./agent area',
    '',
  ].join('\r\n');
  writeFileSync(join(dir, '.env'), original);

  runSetup(dir, ['--no-start']);
  runSetup(dir, ['--no-start']);

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'keep-this-password');
  assert.equal(envValue(envText, 'POSTGRES_PASSWORD'), 'keep-this-postgres');
  assert.ok(existsSync(join(dir, 'work space')));
  assert.ok(existsSync(join(dir, 'agent area')));
  assert.equal(statSync(join(dir, 'agent area')).mode & 0o777, 0o700);
});

test('setup.sh --no-start does not require a working Docker', (t) => {
  const dir = fixtureRepo(t);
  const fakeBin = mkdtempSync(join(tmpdir(), 'holyclauder-nodocker-'));
  t.after(() => rmSync(fakeBin, { recursive: true, force: true }));
  writeFileSync(join(fakeBin, 'docker'), '#!/bin/sh\nexit 1\n', { mode: 0o755 });

  runSetup(dir, ['--no-start'], { PATH: `${fakeBin}:${process.env.PATH}` });
});

const setupPs1 = join(root, 'scripts/setup.ps1');

function runSetupPs1(dir, args = [], env = {}) {
  return spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, ...args],
    {
      cwd: dir,
      env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1', ...env },
      encoding: 'utf8',
    },
  );
}

function hasPwsh() {
  const probe = spawnSync('pwsh', ['-NoProfile', '-Command', 'exit 0'], {
    encoding: 'utf8',
  });
  return !probe.error || probe.error.code !== 'ENOENT';
}

test('setup.ps1 exists and exposes the documented setup contract', () => {
  const script = read('scripts/setup.ps1');
  for (const needle of [
    '.env.example',
    'docker compose',
    'VERSION',
    'registry2.zarimpun.com/ddmt/holyclauder',
    'TTYD_PASSWORD',
    'POSTGRES_PASSWORD',
    'HOLYCLAUDER_SETUP_DIR',
    'HOLYCLAUDER_SETUP_REF',
    'HOLYCLAUDER_SETUP_START',
    'HOLYCLAUDER_SETUP_BUILD',
    'HOLYCLAUDER_SETUP_COMPOSE',
    'icacls',
    'Start-Process',
    '-Verb RunAs',
    '-NoExit',
    'winget',
    'Git.Git',
    'Docker.DockerDesktop',
    'Microsoft.VisualStudioCode',
    '--backend=docker-vmm',
    'HOLYCLAUDER_SETUP_PREREQS',
    '-SkipPrereqs',
    'Get-MissingPrereqs',
    'Test-PendingReboot',
    'Update-SessionPath',
    'HOLYCLAUDER_SETUP_GIT',
    'HOLYCLAUDER_GIT_NAME',
    'HOLYCLAUDER_GIT_EMAIL',
    'HOLYCLAUDER_GIT_CONFIG_DIR',
    '-SkipGitConfig',
    'git config --global',
    'Resolve-GitIdentity',
    'Copy-GitConfig',
    'git pull --ff-only',
    'Updated HOLYCLAUDER_IMAGE',
  ]) {
    assert.ok(script.includes(needle), `setup.ps1 missing ${needle}`);
  }
  assert.ok(!script.includes('??'), 'setup.ps1 must stay PS 5.1 compatible');
  // Docker Desktop's bind-mount backend opens the source in a context that the
  // profile's user/SYSTEM/Administrators ACEs do not cover. Without an
  // Everyone ACE on the mount root, container create fails with "Access is
  // denied".
  assert.ok(
    !/icacls[^\n]*\/inheritance:r/.test(script),
    'setup.ps1 must not create a protected DACL on bind-mount roots',
  );
  assert.ok(
    script.includes('/inheritance:e'),
    'setup.ps1 must restore inherited ACEs on bind-mount roots',
  );
  assert.ok(
    /\*S-1-1-0:\(OI\)\(CI\)F/.test(script) || script.includes('Everyone:(OI)(CI)F'),
    'setup.ps1 must grant Everyone full control on bind-mount roots',
  );
});

test('setup.ps1 parses when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const command = [
    '$tokens = $null; $errors = $null;',
    `[System.Management.Automation.Language.Parser]::ParseFile(${JSON.stringify(setupPs1)}, [ref]$tokens, [ref]$errors) | Out-Null;`,
    'if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_ }; exit 1 }',
  ].join(' ');
  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-Command', command],
    { encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);
});

test('setup.ps1 -NoStart configures a fixture checkout when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    { cwd: dir, env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' }, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'mdmt');
  assert.match(envValue(envText, 'POSTGRES_PASSWORD'), /^[0-9a-f]{48}$/);
  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.ok(existsSync(join(dir, 'workspace')));
  assert.ok(existsSync(join(dir, 'data', 'git')));
  assert.ok(
    !existsSync(join(dir, 'claude')),
    'the claude Docker named volume must not be created on the host',
  );
});

test('setup.ps1 renders a 0700/0600 Claude config and never leaks the token when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const result = runSetupPs1(dir, ['-NoStart'], {
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
  });
  assert.equal(result.status, 0, result.stderr);

  const claudeDir = join(dir, 'data', 'claude');
  const settingsPath = join(claudeDir, 'settings.json');
  assert.equal(statSync(claudeDir).mode & 0o7777, 0o700);
  assert.equal(statSync(settingsPath).mode & 0o7777, 0o600);
  const settings = JSON.parse(readFileSync(settingsPath, 'utf8'));
  assert.equal(settings.env.ANTHROPIC_AUTH_TOKEN, 'test-token-123456');

  const combined = `${result.stdout}\n${result.stderr}`;
  assert.ok(!combined.includes('test-token-123456'), 'setup output must not contain the token');
  assert.ok(
    !readFileSync(join(dir, '.env'), 'utf8').includes('test-token-123456'),
    '.env must not contain the token',
  );
});

test('setup.ps1 clears an inherited setgid bit so the config directory is exactly 0700 when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  chmodSync(dir, 0o2775);

  const result = runSetupPs1(dir, ['-NoStart'], { HOLYCLAUDER_SETUP_GIT: '0' });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(statSync(join(dir, 'data', 'claude')).mode & 0o7777, 0o700);
  assert.equal(statSync(join(dir, 'data', 'gh')).mode & 0o7777, 0o700);
});

test('setup.ps1 preserves valid settings and -ResetKey replaces the token when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const settingsPath = join(dir, 'data', 'claude', 'settings.json');

  assert.equal(
    runSetupPs1(dir, ['-NoStart'], {
      HOLYCLAUDER_SETUP_GIT: '0',
      HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
    }).status,
    0,
  );
  const before = readFileSync(settingsPath);

  const preserved = runSetupPs1(dir, ['-NoStart'], {
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'another-token-999',
  });
  assert.equal(preserved.status, 0, preserved.stderr);
  assert.deepEqual(readFileSync(settingsPath), before, 're-run must preserve the file byte-for-byte');
  assert.match(preserved.stdout, /preserving/i);

  const reset = runSetupPs1(dir, ['-NoStart', '-ResetKey'], {
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'replacement-token-777',
  });
  assert.equal(reset.status, 0, reset.stderr);
  assert.equal(
    JSON.parse(readFileSync(settingsPath, 'utf8')).env.ANTHROPIC_AUTH_TOKEN,
    'replacement-token-777',
  );
});

test('setup.ps1 fails without a token and writes no settings when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const result = runSetupPs1(dir, ['-NoStart'], {
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: '',
  });
  assert.notEqual(result.status, 0);
  const combined = `${result.stdout}\n${result.stderr}`;
  assert.match(combined, /no usable token/i);
  assert.match(combined, /HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN/);
  assert.ok(
    !existsSync(join(dir, 'data', 'claude', 'settings.json')),
    'no settings may be written without a token',
  );
});

test('setup.ps1 reuses a present local image when the registry pull fails when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const fake = fakeDocker(t, { localImage: true });

  const result = runSetupPs1(dir, [], {
    PATH: `${fake.bin}:${process.env.PATH}`,
    FAKE_DOCKER_LOG: fake.log,
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
  });
  assert.equal(result.status, 0, result.stderr);

  const calls = readFileSync(fake.log, 'utf8');
  assert.match(calls, /pull holyclauder/);
  assert.match(calls, /up -d --no-build/);
  assert.ok(!/up -d --build/.test(calls), 'a stale local image must not trigger a rebuild');
  assert.match(`${result.stdout}\n${result.stderr}`, /using the existing local .*1\.1\.0/i);
});

test('setup.ps1 builds locally when the pull fails and no local image exists when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const fake = fakeDocker(t, { localImage: false });

  const result = runSetupPs1(dir, [], {
    PATH: `${fake.bin}:${process.env.PATH}`,
    FAKE_DOCKER_LOG: fake.log,
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
  });
  assert.equal(result.status, 0, result.stderr);

  const calls = readFileSync(fake.log, 'utf8');
  assert.match(calls, /image inspect registry2\.zarimpun\.com\/ddmt\/holyclauder:1\.1\.0/);
  assert.match(calls, /up -d --build/);
  assert.ok(!/up -d --no-build/.test(calls));
  assert.match(`${result.stdout}\n${result.stderr}`, /not present locally/i);
});

test('setup.ps1 adds HOLYCLAUDER_IMAGE when an existing .env omits the key when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  writeFileSync(join(dir, '.env'), ['TTYD_PASSWORD=keep-me', ''].join('\n'));

  const result = runSetupPs1(dir, ['-NoStart'], { HOLYCLAUDER_SETUP_GIT: '0' });
  assert.equal(result.status, 0, result.stderr);

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'keep-me');
  assert.match(result.stdout, /Added HOLYCLAUDER_IMAGE/);
});

test('setup.ps1 uses the effective Compose image for the local-image fallback when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const fake = fakeDocker(t, { localImage: true, configImage: 'holyclauder:override' });

  const result = runSetupPs1(dir, [], {
    PATH: `${fake.bin}:${process.env.PATH}`,
    FAKE_DOCKER_LOG: fake.log,
    HOLYCLAUDER_SETUP_GIT: '0',
    HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
    HOLYCLAUDER_IMAGE: 'holyclauder:override',
  });
  assert.equal(result.status, 0, result.stderr);

  const calls = readFileSync(fake.log, 'utf8');
  assert.equal(
    envValue(readFileSync(join(dir, '.env'), 'utf8'), 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.match(calls, /compose -f docker-compose\.yml config --format json/);
  assert.match(calls, /image inspect holyclauder:override/);
  assert.ok(!/image inspect registry2\.zarimpun\.com/.test(calls));
  assert.match(calls, /up -d --no-build/);
  assert.match(`${result.stdout}\n${result.stderr}`, /existing local holyclauder:override image/i);
});

test('setup.ps1 rejects an existing short or whitespace token and says -ResetKey when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  for (const badToken of ['short', 'has two words']) {
    const dir = fixtureRepo(t);
    const settingsDir = join(dir, 'data', 'claude');
    mkdirSync(settingsDir, { recursive: true });
    const settingsPath = join(settingsDir, 'settings.json');
    writeFileSync(
      settingsPath,
      JSON.stringify({ env: { ANTHROPIC_AUTH_TOKEN: badToken } }, null, 2),
    );

    const result = runSetupPs1(dir, ['-NoStart'], {
      HOLYCLAUDER_SETUP_GIT: '0',
      HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN: 'test-token-123456',
    });
    assert.notEqual(result.status, 0, `token ${JSON.stringify(badToken)} must be rejected`);
    assert.match(`${result.stdout}\n${result.stderr}`, /usable token/i);
    assert.match(`${result.stdout}\n${result.stderr}`, /-ResetKey/);
    assert.equal(
      JSON.parse(readFileSync(settingsPath, 'utf8')).env.ANTHROPIC_AUTH_TOKEN,
      badToken,
      'a rejected existing settings file must be left untouched',
    );
  }
});

test('setup.ps1 writes .env into the checkout, not the process working directory', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  // The README one-liner starts in the caller's directory and clones into a
  // subdirectory. [System.IO.File] resolves relative paths against the process
  // CWD, which Push-Location does not change, so this layout used to write the
  // generated .env outside the checkout and leave Compose with the local tag.
  const parent = mkdtempSync(join(tmpdir(), 'holyclauder-setup-cwd-'));
  t.after(() => rmSync(parent, { recursive: true, force: true }));
  const dir = join(parent, 'holyclauder');
  mkdirSync(join(dir, 'scripts'), { recursive: true });
  for (const file of ['.env.example', 'docker-compose.yml', 'VERSION']) {
    cpSync(join(root, file), join(dir, file));
  }
  cpSync(setupPs1, join(dir, 'scripts', 'setup.ps1'));
  cpSync(join(root, 'templates'), join(dir, 'templates'), { recursive: true });

  const result = spawnSync(
    'pwsh',
    [
      '-NoProfile',
      '-NonInteractive',
      '-File',
      join(dir, 'scripts', 'setup.ps1'),
      '-NoStart',
    ],
    {
      cwd: parent,
      env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' },
      encoding: 'utf8',
    },
  );
  assert.equal(result.status, 0, result.stderr);

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'mdmt');
  assert.ok(
    !existsSync(join(parent, '.env')),
    '.env must not be written to the process working directory',
  );
});

test('setup.ps1 preserves an existing CRLF .env and paths with spaces when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  writeFileSync(
    join(dir, '.env'),
    [
      'TTYD_PASSWORD=keep-this-password',
      'POSTGRES_PASSWORD=keep-this-postgres',
      'HOLYCLAUDER_WORKSPACE=./work space',
      'HOLYCLAUDER_CLAUDE_DIR=./agent area',
      '',
    ].join('\r\n'),
  );

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    { cwd: dir, env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' }, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'keep-this-password');
  assert.equal(envValue(envText, 'POSTGRES_PASSWORD'), 'keep-this-postgres');
  assert.ok(existsSync(join(dir, 'work space')));
  assert.ok(existsSync(join(dir, 'agent area')));
  assert.equal(statSync(join(dir, 'agent area')).mode & 0o777, 0o700);
});

test('README puts both one-liners above the manual quick start', () => {
  const readme = read('README.md');
  const manual = readme.indexOf('## Manual quick start');
  assert.notEqual(manual, -1, 'README must have a Manual quick start section');

  const bashLine =
    'curl -fsSL https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.sh | bash';
  const psLine =
    'irm https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.ps1 | iex';

  const bashAt = readme.indexOf(bashLine);
  const psAt = readme.indexOf(psLine);
  assert.ok(bashAt > -1 && bashAt < manual, 'bash one-liner must precede manual steps');
  assert.ok(psAt > -1 && psAt < manual, 'PowerShell one-liner must precede manual steps');

  const firstThirtyLines = readme.split('\n').slice(0, 30).join('\n');
  assert.ok(firstThirtyLines.includes(bashLine), 'bash one-liner must be in the top 30 lines');
  assert.ok(firstThirtyLines.includes(psLine), 'PowerShell one-liner must be in the top 30 lines');

  for (const name of [
    'HOLYCLAUDER_SETUP_DIR',
    'HOLYCLAUDER_SETUP_REF',
    'HOLYCLAUDER_SETUP_START',
    'HOLYCLAUDER_SETUP_BUILD',
    'HOLYCLAUDER_SETUP_COMPOSE',
    'HOLYCLAUDER_SETUP_PREREQS',
    'HOLYCLAUDER_SETUP_GIT',
    'HOLYCLAUDER_GIT_CONFIG_DIR',
  ]) {
    assert.ok(readme.includes(name), `README must document ${name}`);
  }
});

function fakeRootBin(t) {
  const bin = mkdtempSync(join(tmpdir(), 'holyclauder-root-'));
  t.after(() => rmSync(bin, { recursive: true, force: true }));
  writeFileSync(
    join(bin, 'id'),
    '#!/bin/sh\nif [ "$1" = "-u" ]; then echo 0; elif [ "$1" = "-g" ]; then echo 0; else exit 1; fi\n',
    { mode: 0o755 },
  );
  return bin;
}

test('setup.sh treats empty .env values as Compose defaults and never chmods the repo root', (t) => {
  const dir = fixtureRepo(t);
  chmodSync(dir, 0o755);
  writeFileSync(
    join(dir, '.env'),
    [
      'TTYD_PASSWORD=',
      'POSTGRES_PASSWORD=',
      'HOLYCLAUDER_CLAUDE_DIR=',
      'HOLYCLAUDER_TERMINAL_PORT=',
      '',
    ].join('\n'),
  );

  const output = runSetup(dir, ['--no-start']);

  assert.equal(statSync(dir).mode & 0o777, 0o755, 'repo root must not be chmodded');
  assert.ok(
    !existsSync(join(dir, 'data/agent')),
    'the claude Docker named volume must not be created on the host',
  );
  assert.match(output, /http:\/\/127\.0\.0\.1:7681/);
  assert.match(output, /Password: mdmt/);
});

test('setup.sh refuses to use the repository root as a credential mount', (t) => {
  const dir = fixtureRepo(t);
  chmodSync(dir, 0o755);
  writeFileSync(join(dir, '.env'), 'HOLYCLAUDER_CLAUDE_DIR=.\n');

  assert.throws(() => runSetup(dir, ['--no-start']), /repository root|credential/i);
  assert.equal(statSync(dir).mode & 0o777, 0o755);
});

test('setup.sh parses inline comments and trailing whitespace like Compose', (t) => {
  const dir = fixtureRepo(t);
  writeFileSync(
    join(dir, '.env'),
    [
      'TTYD_PASSWORD=keep-this-password   # old value',
      'HOLYCLAUDER_WORKSPACE=./work space   # projects',
      'HOLYCLAUDER_CLAUDE_DIR=./agent   # creds',
      'HOLYCLAUDER_GH_CONFIG_DIR="./gh dir"   # gh',
      '',
    ].join('\n'),
  );

  const output = runSetup(dir, ['--no-start']);

  assert.ok(existsSync(join(dir, 'work space')));
  assert.ok(existsSync(join(dir, 'agent')));
  assert.ok(!existsSync(join(dir, 'agent   # creds')));
  assert.ok(existsSync(join(dir, 'gh dir')));
  assert.equal(statSync(join(dir, 'agent')).mode & 0o777, 0o700);
  assert.match(output, /Password: keep-this-password/);
});

test('setup.sh refuses to run as root unless HOLYCLAUDER_SETUP_ALLOW_ROOT=1', (t) => {
  const dir = fixtureRepo(t);
  const bin = fakeRootBin(t);
  const env = { PATH: `${bin}:${process.env.PATH}` };

  assert.throws(
    () => runSetup(dir, ['--no-start'], { ...env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '0' }),
    /root/i,
  );

  const output = runSetup(dir, ['--no-start'], { ...env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' });
  assert.match(output, /http:\/\/127\.0\.0\.1:7681/);
});

test('setup.ps1 treats empty .env values as Compose defaults and never chmods the repo root when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  chmodSync(dir, 0o755);
  writeFileSync(
    join(dir, '.env'),
    [
      'TTYD_PASSWORD=',
      'POSTGRES_PASSWORD=',
      'HOLYCLAUDER_CLAUDE_DIR=',
      'HOLYCLAUDER_TERMINAL_PORT=',
      '',
    ].join('\n'),
  );

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    { cwd: dir, env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' }, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);
  assert.equal(statSync(dir).mode & 0o777, 0o755, 'repo root must not be chmodded');
  assert.ok(
    !existsSync(join(dir, 'data/agent')),
    'the claude Docker named volume must not be created on the host',
  );
  assert.match(result.stdout, /URL:.*7681/);
  assert.match(result.stdout, /Password: mdmt/);
});

test('setup.ps1 parses inline comments and trailing whitespace like Compose when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  writeFileSync(
    join(dir, '.env'),
    [
      'TTYD_PASSWORD=keep-this-password   # old value',
      'HOLYCLAUDER_WORKSPACE=./work space   # projects',
      'HOLYCLAUDER_CLAUDE_DIR=./agent   # creds',
      'HOLYCLAUDER_GH_CONFIG_DIR="./gh dir"   # gh',
      '',
    ].join('\n'),
  );

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    { cwd: dir, env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' }, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);
  assert.ok(existsSync(join(dir, 'work space')));
  assert.ok(existsSync(join(dir, 'agent')));
  assert.ok(!existsSync(join(dir, 'agent   # creds')));
  assert.ok(existsSync(join(dir, 'gh dir')));
  assert.equal(statSync(join(dir, 'agent')).mode & 0o777, 0o700);
});

test('setup.ps1 refuses to run as root unless HOLYCLAUDER_SETUP_ALLOW_ROOT=1 when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  if (process.platform === 'win32') {
    t.skip('no root guard on Windows');
    return;
  }
  const dir = fixtureRepo(t);
  const bin = fakeRootBin(t);
  const env = { ...process.env, PATH: `${bin}:${process.env.PATH}` };

  const refused = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    { cwd: dir, env: { ...env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '0' }, encoding: 'utf8' },
  );
  assert.notEqual(refused.status, 0);

  const allowed = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    { cwd: dir, env: { ...env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' }, encoding: 'utf8' },
  );
  assert.equal(allowed.status, 0, allowed.stderr);
});

test('setup.ps1 accepts -SkipPrereqs on non-Windows when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart', '-SkipPrereqs'],
    { cwd: dir, env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' }, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);
  assert.ok(existsSync(join(dir, 'workspace')));
});

test('setup.ps1 does not leak state when invoked through iex when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const pathLiteral = `'${setupPs1.replace(/'/g, "''")}'`;
  const command = [
    '$before = $ErrorActionPreference',
    `$content = Get-Content -LiteralPath ${pathLiteral} -Raw`,
    'Invoke-Expression $content',
    '$after = $ErrorActionPreference',
    'if ($before -ne $after) { Write-Error "preference leaked: $before -> $after"; exit 1 }',
    "$leaked = @('RepoUrl','ImageRepo','ScriptRoot','SetupDir','SetupRef','SetupStart','SetupBuild','SetupCompose','repoRoot','exitCode','pushed') | Where-Object { Get-Variable -Name $_ -ErrorAction SilentlyContinue }",
    'if ($leaked) { Write-Error "variables leaked: $($leaked -join \', \')"; exit 1 }',
    "$leakedFunctions = @('Get-EnvValue','New-MountRoot','Get-RepoRoot') | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue }",
    'if ($leakedFunctions) { Write-Error "functions leaked: $($leakedFunctions -join \', \')"; exit 1 }',
  ].join('; ');

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-Command', command],
    {
      cwd: dir,
      env: {
        ...process.env,
        HOLYCLAUDER_SETUP_START: '0',
        HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
      },
      encoding: 'utf8',
    },
  );
  assert.equal(result.status, 0, result.stderr);
});

// Runs selected function definitions from setup.ps1 without executing the
// script's main body. The Windows-only paths cannot run end to end on the Linux
// test host, so this exercises the pure decision logic directly.
function runSetupFunctions(functionNames, body) {
  const quotedNames = functionNames.map((name) => JSON.stringify(name)).join(', ');
  const command = [
    '$tokens = $null; $errors = $null;',
    `$ast = [System.Management.Automation.Language.Parser]::ParseFile(${JSON.stringify(setupPs1)}, [ref]$tokens, [ref]$errors);`,
    'if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_ }; exit 1 }',
    `$names = @(${quotedNames});`,
    '$defs = $ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true) | Where-Object { $names -contains $_.Name };',
    'foreach ($def in $defs) { Invoke-Expression $def.Extent.Text }',
    body,
  ].join('\n');
  return spawnSync('pwsh', ['-NoProfile', '-NonInteractive', '-Command', command], {
    encoding: 'utf8',
  });
}

test('setup.ps1 elevated relaunch preserves the working directory when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const work = mkdtempSync(join(tmpdir(), 'holyclauder-cwd-'));
  t.after(() => rmSync(work, { recursive: true, force: true }));

  const result = runSetupFunctions(['Format-ArgumentToken', 'Get-ElevatedCommand'], [
    "$SetupSourceUrl = ''",
    "$SetupRef = 'main'",
    `Set-Location -LiteralPath ${JSON.stringify(work)}`,
    "$command = Get-ElevatedCommand -ForwardArgs @() -WorkingDirectory (Get-Location).ProviderPath -ScriptPath ''",
    '[Console]::Out.Write($command)',
  ].join('\n'));

  assert.equal(result.status, 0, result.stderr);
  assert.ok(
    result.stdout.includes(`Set-Location -LiteralPath '${work}'`),
    `elevated command must preserve the caller directory: ${result.stdout}`,
  );
  assert.ok(
    result.stdout.includes(
      "irm 'https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.ps1'",
    ),
    result.stdout,
  );
  assert.ok(result.stdout.startsWith('-NoProfile'), result.stdout);
});

test('setup.ps1 elevated relaunch forwards file runs and spaced arguments when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }

  const result = runSetupFunctions(['Format-ArgumentToken', 'Get-ElevatedCommand'], [
    "$SetupSourceUrl = ''",
    "$SetupRef = 'main'",
    "$command = Get-ElevatedCommand -ForwardArgs @('-NoStart', '-Dir', 'C:\\a b', '-Ref', 'x$y') -WorkingDirectory 'C:\\work' -ScriptPath 'C:\\fake\\setup.ps1'",
    '[Console]::Out.Write($command)',
  ].join('\n'));

  assert.equal(result.status, 0, result.stderr);
  assert.ok(result.stdout.includes("Set-Location -LiteralPath 'C:\\work'"), result.stdout);
  assert.ok(
    result.stdout.includes("& 'C:\\fake\\setup.ps1' -NoStart -Dir 'C:\\a b' -Ref 'x$y'"),
    result.stdout,
  );
});

test('setup.ps1 treats per-user Git and VS Code installs as present when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const root = mkdtempSync(join(tmpdir(), 'holyclauder-peruser-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const emptyBin = join(root, 'empty-bin');
  const local = join(root, 'local');
  mkdirSync(emptyBin, { recursive: true });
  mkdirSync(join(local, 'Programs', 'Git', 'cmd'), { recursive: true });
  writeFileSync(join(local, 'Programs', 'Git', 'cmd', 'git.exe'), '');
  mkdirSync(join(local, 'Programs', 'Microsoft VS Code'), { recursive: true });
  writeFileSync(join(local, 'Programs', 'Microsoft VS Code', 'Code.exe'), '');

  const result = runSetupFunctions(['Get-DockerDesktopPath', 'Test-PrereqMissing'], [
    `$env:PATH = ${JSON.stringify(emptyBin)}`,
    `$env:LOCALAPPDATA = ${JSON.stringify(local)}`,
    "$env:ProgramFiles = ''",
    '$gitMissing = Test-PrereqMissing -Tool Git',
    '$codeMissing = Test-PrereqMissing -Tool VSCode',
    '[Console]::Out.Write("$gitMissing,$codeMissing")',
  ].join('\n'));

  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), 'False,False');
});

test('setup.ps1 treats reboot-required installer exit codes as success when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }

  const result = runSetupFunctions(['Test-InstallerSuccess'], [
    '$results = @((Test-InstallerSuccess 0), (Test-InstallerSuccess 1641), (Test-InstallerSuccess 3010), (Test-InstallerSuccess 1))',
    '[Console]::Out.Write(($results -join \',\'))',
  ].join('\n'));

  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), 'True,True,True,False');
});

test('setup.sh sets a missing Git identity and copies the global config', (t) => {
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));

  runSetup(dir, ['--no-start'], {
    HOME: home,
    HOLYCLAUDER_GIT_NAME: 'Test User',
    HOLYCLAUDER_GIT_EMAIL: 'test@example.com',
  });

  const globalConfig = readFileSync(join(home, '.gitconfig'), 'utf8');
  assert.match(globalConfig, /name = Test User/);
  assert.match(globalConfig, /email = test@example.com/);
  assert.equal(readFileSync(join(dir, 'data', 'git', 'config'), 'utf8'), globalConfig);
});

test('setup.sh does not overwrite an existing Git identity', (t) => {
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  writeFileSync(
    join(home, '.gitconfig'),
    '[user]\n\tname = Existing Name\n\temail = existing@example.com\n',
  );

  runSetup(dir, ['--no-start'], {
    HOME: home,
    HOLYCLAUDER_GIT_NAME: 'Ignored',
    HOLYCLAUDER_GIT_EMAIL: 'ignored@example.com',
  });

  const globalConfig = readFileSync(join(home, '.gitconfig'), 'utf8');
  assert.match(globalConfig, /name = Existing Name/);
  assert.match(globalConfig, /email = existing@example.com/);
  assert.ok(!globalConfig.includes('Ignored'));
  assert.equal(readFileSync(join(dir, 'data', 'git', 'config'), 'utf8'), globalConfig);
});

test('setup.sh fills only the missing Git identity field', (t) => {
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  writeFileSync(join(home, '.gitconfig'), '[user]\n\tname = Existing Name\n');

  runSetup(dir, ['--no-start'], {
    HOME: home,
    HOLYCLAUDER_GIT_NAME: 'Ignored',
    HOLYCLAUDER_GIT_EMAIL: 'new@example.com',
  });

  const globalConfig = readFileSync(join(home, '.gitconfig'), 'utf8');
  assert.match(globalConfig, /name = Existing Name/);
  assert.match(globalConfig, /email = new@example.com/);
  assert.ok(!globalConfig.includes('Ignored'));
});

test('setup.sh does not block when the Git identity is missing and no terminal is available', (t) => {
  if (spawnSync('setsid', ['true']).error) {
    t.skip('setsid not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));

  const result = spawnSync('setsid', ['bash', setupSh, '--no-start'], {
    cwd: dir,
    env: { ...process.env, HOME: home, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' },
    encoding: 'utf8',
    timeout: 30000,
  });

  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stderr, /Git user\.name is unset|Git user\.email is unset/);
  const combined = `${result.stdout}\n${result.stderr}`;
  assert.match(combined, /git config --global user\.name/);
  assert.match(combined, /git config --global user\.email/);
  assert.match(combined, /Author identity unknown/);
  assert.ok(!existsSync(join(dir, 'data', 'git', 'config')));
});

test('setup.sh uses the default Git identity when the prompts are empty', (t) => {
  if (ptyTestsUnsupported(t)) {
    return;
  }
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));

  const command = [
    'env',
    `HOME=${shellQuote(home)}`,
    'HOLYCLAUDER_SETUP_ALLOW_ROOT=1',
    `bash ${shellQuote(setupSh)} --no-start`,
  ].join(' ');
  const result = runInPty(command, { cwd: dir, env: process.env });

  assert.equal(result.status, 0, result.stderr);
  const globalConfig = readFileSync(join(home, '.gitconfig'), 'utf8');
  assert.match(globalConfig, /name = HolyClauder User/);
  assert.match(globalConfig, /email = holyclauder@localhost/);
});

test('setup.ps1 sets a missing Git identity and copies the global config when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    {
      cwd: dir,
      env: {
        ...process.env,
        HOME: home,
        HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
        HOLYCLAUDER_GIT_NAME: 'Test User',
        HOLYCLAUDER_GIT_EMAIL: 'test@example.com',
      },
      encoding: 'utf8',
    },
  );

  assert.equal(result.status, 0, result.stderr);
  const globalConfig = readFileSync(join(home, '.gitconfig'), 'utf8');
  assert.match(globalConfig, /name = Test User/);
  assert.match(globalConfig, /email = test@example.com/);
  assert.equal(readFileSync(join(dir, 'data', 'git', 'config'), 'utf8'), globalConfig);
});

test('setup.ps1 does not overwrite an existing Git identity when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  writeFileSync(
    join(home, '.gitconfig'),
    '[user]\n\tname = Existing Name\n\temail = existing@example.com\n',
  );

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    {
      cwd: dir,
      env: {
        ...process.env,
        HOME: home,
        HOLYCLAUDER_SETUP_ALLOW_ROOT: '1',
        HOLYCLAUDER_GIT_NAME: 'Ignored',
        HOLYCLAUDER_GIT_EMAIL: 'ignored@example.com',
      },
      encoding: 'utf8',
    },
  );

  assert.equal(result.status, 0, result.stderr);
  const globalConfig = readFileSync(join(home, '.gitconfig'), 'utf8');
  assert.match(globalConfig, /name = Existing Name/);
  assert.match(globalConfig, /email = existing@example.com/);
  assert.ok(!globalConfig.includes('Ignored'));
  assert.equal(readFileSync(join(dir, 'data', 'git', 'config'), 'utf8'), globalConfig);
});

test('setup.ps1 warns without prompting when stdin is redirected and the identity is missing', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    {
      cwd: dir,
      env: { ...process.env, HOME: home, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1' },
      encoding: 'utf8',
      timeout: 30000,
    },
  );

  assert.equal(result.status, 0, result.stderr);
  const combined = `${result.stdout}\n${result.stderr}`;
  assert.match(combined, /Git user\.name is unset|Git user\.email is unset/);
  assert.match(combined, /git config --global user\.name/);
  assert.match(combined, /git config --global user\.email/);
  assert.match(combined, /Author identity unknown/);
  assert.ok(!existsSync(join(dir, 'data', 'git', 'config')));
});

test('setup.ps1 uses the default Git identity when the prompts are empty when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  if (ptyTestsUnsupported(t)) {
    return;
  }
  const dir = fixtureRepo(t);
  const home = mkdtempSync(join(tmpdir(), 'holyclauder-home-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));

  const command = [
    'env',
    `HOME=${shellQuote(home)}`,
    'HOLYCLAUDER_SETUP_ALLOW_ROOT=1',
    `pwsh -NoProfile -File ${shellQuote(setupPs1)} -NoStart`,
  ].join(' ');
  const result = runInPty(command, { cwd: dir, env: process.env });

  assert.equal(result.status, 0, result.stderr);
  const globalConfig = readFileSync(join(home, '.gitconfig'), 'utf8');
  assert.match(globalConfig, /name = HolyClauder User/);
  assert.match(globalConfig, /email = holyclauder@localhost/);
});

function checkoutFixture(t) {
  const origin = mkdtempSync(join(tmpdir(), 'holyclauder-origin-'));
  const parent = mkdtempSync(join(tmpdir(), 'holyclauder-clone-'));
  const dir = join(parent, 'holyclauder');
  t.after(() => {
    rmSync(origin, { recursive: true, force: true });
    rmSync(parent, { recursive: true, force: true });
  });
  for (const file of ['.env.example', 'docker-compose.yml', 'VERSION']) {
    cpSync(join(root, file), join(origin, file));
  }
  mkdirSync(join(origin, 'scripts'), { recursive: true });
  for (const script of ['setup.sh', 'render-claude-settings.sh']) {
    cpSync(join(root, 'scripts', script), join(origin, 'scripts', script));
  }
  cpSync(join(root, 'templates'), join(origin, 'templates'), { recursive: true });
  const git = (args) =>
    execFileSync(
      'git',
      ['-c', 'user.name=Test', '-c', 'user.email=test@example.com', ...args],
      { cwd: origin, encoding: 'utf8' },
    );
  git(['init', '-q']);
  git(['add', '.']);
  git(['commit', '-qm', 'initial']);
  execFileSync('git', ['clone', '-q', origin, dir], { encoding: 'utf8' });
  writeFileSync(join(origin, 'refresh-marker.txt'), 'refreshed\n');
  git(['add', 'refresh-marker.txt']);
  git(['commit', '-qm', 'refresh']);
  return dir;
}

test('setup.sh refreshes an existing checkout with git pull --ff-only', (t) => {
  const dir = checkoutFixture(t);

  runSetup(dir, ['--no-start'], { HOLYCLAUDER_SETUP_GIT: '0' });

  assert.ok(existsSync(join(dir, 'refresh-marker.txt')), 'setup.sh must pull the checkout');
});

test('setup.sh updates a non-latest HOLYCLAUDER_IMAGE in an existing .env', (t) => {
  const dir = fixtureRepo(t);
  writeFileSync(
    join(dir, '.env'),
    [
      'TTYD_PASSWORD=keep-me',
      'HOLYCLAUDER_IMAGE=registry2.zarimpun.com/ddmt/holyclauder:1.0.0',
      '',
    ].join('\n'),
  );

  runSetup(dir, ['--no-start'], { HOLYCLAUDER_SETUP_GIT: '0' });

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'keep-me');
});

test('setup.sh leaves an existing current-version HOLYCLAUDER_IMAGE untouched', (t) => {
  const dir = fixtureRepo(t);
  const original = [
    'TTYD_PASSWORD=keep-me',
    'HOLYCLAUDER_IMAGE=registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
    '',
  ].join('\n');
  writeFileSync(join(dir, '.env'), original);

  runSetup(dir, ['--no-start'], { HOLYCLAUDER_SETUP_GIT: '0' });

  assert.equal(readFileSync(join(dir, '.env'), 'utf8'), original);
});

test('setup.ps1 refreshes an existing checkout with git pull --ff-only when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = checkoutFixture(t);

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    {
      cwd: dir,
      env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1', HOLYCLAUDER_SETUP_GIT: '0' },
      encoding: 'utf8',
    },
  );

  assert.equal(result.status, 0, result.stderr);
  assert.ok(existsSync(join(dir, 'refresh-marker.txt')), 'setup.ps1 must pull the checkout');
});

test('setup.ps1 updates a non-latest HOLYCLAUDER_IMAGE in an existing .env when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  writeFileSync(
    join(dir, '.env'),
    [
      'TTYD_PASSWORD=keep-me',
      'HOLYCLAUDER_IMAGE=registry2.zarimpun.com/ddmt/holyclauder:1.0.0',
      '',
    ].join('\n'),
  );

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    {
      cwd: dir,
      env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1', HOLYCLAUDER_SETUP_GIT: '0' },
      encoding: 'utf8',
    },
  );

  assert.equal(result.status, 0, result.stderr);
  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    'registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
  );
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'keep-me');
});

test('setup.ps1 leaves an existing current-version HOLYCLAUDER_IMAGE untouched when pwsh is available', (t) => {
  if (!hasPwsh()) {
    t.skip('pwsh not installed');
    return;
  }
  const dir = fixtureRepo(t);
  const original = [
    'TTYD_PASSWORD=keep-me',
    'HOLYCLAUDER_IMAGE=registry2.zarimpun.com/ddmt/holyclauder:1.1.0',
    '',
  ].join('\n');
  writeFileSync(join(dir, '.env'), original);

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    {
      cwd: dir,
      env: { ...process.env, HOLYCLAUDER_SETUP_ALLOW_ROOT: '1', HOLYCLAUDER_SETUP_GIT: '0' },
      encoding: 'utf8',
    },
  );

  assert.equal(result.status, 0, result.stderr);
  assert.equal(readFileSync(join(dir, '.env'), 'utf8'), original);
});
