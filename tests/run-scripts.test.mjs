import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  chmodSync,
  copyFileSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));
const shTemplate = join(repoRoot, 'templates', 'run.sh');
const psTemplate = join(repoRoot, 'templates', 'run.ps1');

function findExecutable(name) {
  for (const dir of (process.env.PATH ?? '').split(':')) {
    if (!dir) {
      continue;
    }
    const candidate = join(dir, name);
    if (existsSync(candidate)) {
      return candidate;
    }
  }
  return null;
}

const pwshPath = findExecutable('pwsh');

function makeApp(template, scriptName) {
  const dir = mkdtempSync(join(tmpdir(), 'holyclauder-run-scripts-test-'));
  const binDir = join(dir, 'bin');
  mkdirSync(binDir);

  const dockerLog = join(dir, 'docker.log');
  // A fake docker that records every invocation and reports one published
  // port for any `ps` call. This proves the scripts' command lines and port
  // parsing without a Docker daemon.
  const fakeDocker = `#!/bin/sh
printf '%s\\n' "$*" >> '${dockerLog}'
case " $* " in
  *" ps "*) printf '%s\\n' '127.0.0.1:3000->3000/tcp' ;;
esac
exit 0
`;
  const fakeDockerPath = join(binDir, 'docker');
  writeFileSync(fakeDockerPath, fakeDocker, 'utf8');
  chmodSync(fakeDockerPath, 0o755);

  const scriptPath = join(dir, scriptName);
  copyFileSync(template, scriptPath);

  return {
    dir,
    binDir,
    dockerLog,
    scriptPath,
    cleanup() {
      rmSync(dir, { recursive: true, force: true });
    },
    logLines() {
      if (!existsSync(dockerLog)) {
        return [];
      }
      return readFileSync(dockerLog, 'utf8').split('\n').filter(Boolean);
    },
  };
}

function runSh(app, args, { path } = {}) {
  const env = { ...process.env };
  env.PATH = path ?? `${app.binDir}:${process.env.PATH}`;
  const result = spawnSync('/bin/bash', [app.scriptPath, ...args], {
    encoding: 'utf8',
    cwd: app.dir,
    env,
  });
  return {
    status: result.status,
    stdout: result.stdout ?? '',
    stderr: result.stderr ?? '',
  };
}

function runPwsh(app, args) {
  const env = { ...process.env };
  env.PATH = `${app.binDir}:${process.env.PATH}`;
  const result = spawnSync(
    pwshPath,
    ['-NoProfile', '-File', app.scriptPath, ...args],
    { encoding: 'utf8', cwd: app.dir, env },
  );
  return {
    status: result.status,
    stdout: result.stdout ?? '',
    stderr: result.stderr ?? '',
  };
}

test('run.sh help exits 0 and lists every command', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    const res = runSh(app, ['help']);
    assert.equal(res.status, 0, res.stderr);
    for (const command of ['start', 'stop', 'restart', 'list']) {
      assert.ok(res.stdout.includes(command), `help must mention ${command}`);
    }
    assert.doesNotMatch(
      res.stderr,
      /command not found|No such file/i,
      'help must not surface a raw command failure',
    );
  } finally {
    app.cleanup();
  }
});

test('run.sh help works when Docker is not on PATH', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    // A PATH containing only the external tools the script needs before the
    // Docker check. `docker` is absent, so any early Docker probe would fail.
    const safeBin = join(app.dir, 'safe-bin');
    mkdirSync(safeBin);
    const dirname = findExecutable('dirname');
    assert.ok(dirname, 'dirname is required to build the safe PATH');
    symlinkSync(dirname, join(safeBin, 'dirname'));

    const res = runSh(app, ['help'], { path: safeBin });
    assert.equal(res.status, 0, res.stderr);
    assert.ok(res.stdout.includes('start'));
    assert.equal(app.logLines().length, 0, 'help must not invoke docker');
  } finally {
    app.cleanup();
  }
});

test('run.sh start builds, starts, and prints access URLs', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    const res = runSh(app, ['start']);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(
      app.logLines().includes('compose -f docker-compose.yml up -d --build'),
      `start must run up -d --build; logged: ${JSON.stringify(app.logLines())}`,
    );
    assert.match(res.stdout, /http:\/\/127\.0\.0\.1:3000/);
  } finally {
    app.cleanup();
  }
});

test('run.sh stop runs docker compose down', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    const res = runSh(app, ['stop']);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(
      app.logLines().includes('compose -f docker-compose.yml down'),
      `stop must run down; logged: ${JSON.stringify(app.logLines())}`,
    );
  } finally {
    app.cleanup();
  }
});

test('run.sh restart runs down and then up -d --build', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    const res = runSh(app, ['restart']);
    assert.equal(res.status, 0, res.stderr);
    const lines = app.logLines();
    const downIndex = lines.indexOf('compose -f docker-compose.yml down');
    const upIndex = lines.indexOf('compose -f docker-compose.yml up -d --build');
    assert.ok(downIndex >= 0, `restart must run down; logged: ${JSON.stringify(lines)}`);
    assert.ok(upIndex >= 0, `restart must run up -d --build; logged: ${JSON.stringify(lines)}`);
    assert.ok(downIndex < upIndex, 'down must run before up');
    assert.match(res.stdout, /http:\/\/127\.0\.0\.1:3000/);
  } finally {
    app.cleanup();
  }
});

test('run.sh list shows services and published URLs', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    const res = runSh(app, ['list']);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(
      app.logLines().some((line) => line.includes('compose -f docker-compose.yml ps --all')),
      `list must run ps --all; logged: ${JSON.stringify(app.logLines())}`,
    );
    assert.match(res.stdout, /http:\/\/127\.0\.0\.1:3000/);
  } finally {
    app.cleanup();
  }
});

test('run.sh applies -f FILE to every compose invocation', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    const res = runSh(app, ['-f', 'custom.yml', 'start']);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(
      app.logLines().includes('compose -f custom.yml up -d --build'),
      `override must be used; logged: ${JSON.stringify(app.logLines())}`,
    );
    assert.ok(
      app.logLines().every((line) => !line.includes('docker-compose.yml')),
      'default compose file must not be used when overridden',
    );
  } finally {
    app.cleanup();
  }
});

test('run.sh rejects an unknown command with a non-zero exit', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    const res = runSh(app, ['bogus']);
    assert.notEqual(res.status, 0);
    assert.match(res.stderr, /unknown command/i);
  } finally {
    app.cleanup();
  }
});

test('run.sh reports missing Docker Compose clearly', () => {
  const app = makeApp(shTemplate, 'run.sh');
  try {
    // Replace the fake docker with one that lacks the compose plugin.
    writeFileSync(
      join(app.binDir, 'docker'),
      '#!/bin/sh\nexit 1\n',
      'utf8',
    );
    chmodSync(join(app.binDir, 'docker'), 0o755);

    const res = runSh(app, ['start']);
    assert.notEqual(res.status, 0);
    assert.match(res.stderr, /Compose/i);
    assert.doesNotMatch(res.stderr, /command not found/i);
  } finally {
    app.cleanup();
  }
});

const shCommands = ['start', 'stop', 'restart', 'list'];

for (const command of shCommands) {
  test(`run.ps1 ${command} matches run.sh behavior`, { skip: !pwshPath }, () => {
    const app = makeApp(psTemplate, 'run.ps1');
    try {
      const res = runPwsh(app, [command]);
      assert.equal(res.status, 0, res.stderr);
      const lines = app.logLines();
      switch (command) {
        case 'start':
          assert.ok(lines.includes('compose -f docker-compose.yml up -d --build'), lines.join(' | '));
          assert.match(res.stdout, /http:\/\/127\.0\.0\.1:3000/);
          break;
        case 'stop':
          assert.ok(lines.includes('compose -f docker-compose.yml down'), lines.join(' | '));
          break;
        case 'restart': {
          const downIndex = lines.indexOf('compose -f docker-compose.yml down');
          const upIndex = lines.indexOf('compose -f docker-compose.yml up -d --build');
          assert.ok(downIndex >= 0, lines.join(' | '));
          assert.ok(upIndex >= 0, lines.join(' | '));
          assert.ok(downIndex < upIndex, 'down must run before up');
          assert.match(res.stdout, /http:\/\/127\.0\.0\.1:3000/);
          break;
        }
        case 'list':
          assert.ok(lines.some((line) => line.includes(' ps --all')), lines.join(' | '));
          assert.match(res.stdout, /http:\/\/127\.0\.0\.1:3000/);
          break;
      }
    } finally {
      app.cleanup();
    }
  });
}

test('run.ps1 -File override is used for every compose invocation', { skip: !pwshPath }, () => {
  const app = makeApp(psTemplate, 'run.ps1');
  try {
    const res = runPwsh(app, ['-File', 'custom.yml', 'start']);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(
      app.logLines().includes('compose -f custom.yml up -d --build'),
      app.logLines().join(' | '),
    );
    assert.ok(app.logLines().every((line) => !line.includes('docker-compose.yml')));
  } finally {
    app.cleanup();
  }
});

test('run.ps1 help exits 0 and lists every command', { skip: !pwshPath }, () => {
  const app = makeApp(psTemplate, 'run.ps1');
  try {
    const res = runPwsh(app, ['help']);
    assert.equal(res.status, 0, res.stderr);
    for (const command of ['start', 'stop', 'restart', 'list']) {
      assert.ok(res.stdout.includes(command), `help must mention ${command}`);
    }
    assert.equal(app.logLines().length, 0, 'help must not invoke docker');
  } finally {
    app.cleanup();
  }
});

test('run.ps1 rejects an unknown command with exit code 2', { skip: !pwshPath }, () => {
  const app = makeApp(psTemplate, 'run.ps1');
  try {
    const res = runPwsh(app, ['bogus']);
    assert.equal(res.status, 2, `stderr: ${res.stderr}`);
  } finally {
    app.cleanup();
  }
});
