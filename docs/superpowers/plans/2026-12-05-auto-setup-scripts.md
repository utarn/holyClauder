# Auto-setup scripts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `scripts/setup.sh` and `scripts/setup.ps1` that take a fresh Docker-capable machine to a running HolyClauder stack, and put their one-liners at the top of `README.md`.

**Architecture:** Two platform entry points with identical behavior. Each locates an existing checkout (or shallow-clones one), checks Docker, writes `.env` from `.env.example` with generated secrets and the published image reference, creates the six bind-mount roots, pulls the published image with a local-build fallback, and prints the URL and password. A Node contract test plus a temp-checkout smoke run covers both scripts.

**Tech Stack:** Bash 4+, PowerShell 5.1+, Docker Compose v2, Node `node:test`.

**Spec:** `docs/superpowers/specs/2026-12-05-auto-setup-scripts-design.md`

## Global Constraints

- `bash -n` must pass and `shellcheck` must be clean when shellcheck is installed.
- PowerShell must stay Windows PowerShell 5.1 compatible: no ternary operator (`? :`), no null-coalescing (`??`), no `-Parallel`.
- Never `source` `.env`; parse it as data.
- Never overwrite an existing `.env`, and never install Docker or Git.
- Fresh `.env` values: `TTYD_PASSWORD` is 24 random bytes Base64URL; `POSTGRES_PASSWORD` is 24 random bytes hex; `HOLYCLAUDER_IMAGE` is `registry2.zarimpun.com/ddmt/holyclauder:<VERSION>`.
- Default Compose file is `docker-compose.yaml`; default branch is `main`; the clone remote is `https://github.com/utarn/holyclauder.git`.
- Scripts check Docker only when starting; `--no-start` / `HOLYCLAUDER_SETUP_START=0` must work without Docker.
- Test commands run with at most 4 vCPUs: prefix `taskset -c 0-3` where available.
- All repository files use LF (`* text=auto`, explicit `eol=lf` rules).

## Review Focus

- Re-running setup in a checkout with an existing `.env` must preserve every existing value, including secrets, and stay idempotent.
- A `.env` created on Windows has CRLF endings; parsing it must not leave `\r` in paths or passwords.
- Bind-mount values may contain spaces; directory creation and `chmod`/`icacls` must handle them.
- The four credential directories must end at mode `0700` after the run.
- `--no-start` must not invoke Docker at all, so configuration works on a machine without a running daemon.

---

### Task 1: Bash setup script

**Files:**
- Create: `scripts/setup.sh`
- Create: `tests/setup_script.test.mjs`

**Interfaces:**
- Consumes: `.env.example`, `docker-compose.yaml`, `VERSION` from the checkout.
- Produces: `scripts/setup.sh` with flags `--dir`, `--ref`, `--no-start`, `--build`, `--full`, `--help`, and env vars `HOLYCLAUDER_SETUP_DIR`, `HOLYCLAUDER_SETUP_REF`, `HOLYCLAUDER_SETUP_START`, `HOLYCLAUDER_SETUP_BUILD`, `HOLYCLAUDER_SETUP_COMPOSE`. Exit code `0` on success, non-zero on any failure.

- [ ] **Step 1: Write the failing tests**

Create `tests/setup_script.test.mjs` with the bash tests below. Keep the helpers (they are extended in Tasks 2–3).

```js
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import {
  cpSync,
  existsSync,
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
  for (const file of ['.env.example', 'docker-compose.yaml', 'VERSION']) {
    cpSync(join(root, file), join(dir, file));
  }
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function runSetup(dir, args = [], env = {}) {
  return execFileSync('bash', [setupSh, ...args], {
    cwd: dir,
    env: { ...process.env, ...env },
    encoding: 'utf8',
    stdio: 'pipe',
  });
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
  ]) {
    assert.ok(script.includes(needle), `setup.sh missing ${needle}`);
  }
  execFileSync('bash', ['-n', setupSh]);
});

test('setup.sh --no-start writes generated secrets and creates mount roots', (t) => {
  const dir = fixtureRepo(t);
  const output = runSetup(dir, ['--no-start']);
  const envText = readFileSync(join(dir, '.env'), 'utf8');
  const version = read('VERSION').trim();

  const terminalPassword = envValue(envText, 'TTYD_PASSWORD');
  assert.notEqual(terminalPassword, 'mdmt');
  assert.match(terminalPassword, /^[A-Za-z0-9_-]{24,}$/);

  const postgresPassword = envValue(envText, 'POSTGRES_PASSWORD');
  assert.notEqual(postgresPassword, 'replace-with-a-postgres-password');
  assert.match(postgresPassword, /^[0-9a-f]{48}$/);

  assert.equal(
    envValue(envText, 'HOLYCLAUDER_IMAGE'),
    `registry2.zarimpun.com/ddmt/holyclauder:${version}`,
  );

  const uid = typeof process.getuid === 'function' ? process.getuid() : 1000;
  const gid = typeof process.getgid === 'function' ? process.getgid() : 1000;
  const expectedUid = uid === 0 || uid >= 65536 ? 1000 : String(uid);
  const expectedGid = gid === 0 || gid >= 65536 ? 1000 : String(gid);
  assert.equal(envValue(envText, 'PUID'), expectedUid);
  assert.equal(envValue(envText, 'PGID'), expectedGid);

  for (const dirName of [
    'workspace',
    'data/agent',
    'data/terminal',
    'data/gh',
    'data/glab',
    'data/bdata',
  ]) {
    assert.ok(existsSync(join(dir, dirName)), `${dirName} missing`);
  }
  for (const dirName of ['data/agent', 'data/gh', 'data/glab', 'data/bdata']) {
    assert.equal(
      statSync(join(dir, dirName)).mode & 0o777,
      0o700,
      `${dirName} should be 0700`,
    );
  }

  assert.match(output, /http:\/\/127\.0\.0\.1:7681/);
  assert.ok(output.includes(terminalPassword));
});

test('setup.sh preserves an existing CRLF .env and paths with spaces', (t) => {
  const dir = fixtureRepo(t);
  const original = [
    'TTYD_PASSWORD=keep-this-password',
    'POSTGRES_PASSWORD=keep-this-postgres',
    'HOLYCLAUDER_WORKSPACE=./work space',
    'HOLYCLAUDER_AGENT_DIR=./agent area',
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: FAIL — `scripts/setup.sh` does not exist.

- [ ] **Step 3: Implement `scripts/setup.sh`**

Create the script with `#!/usr/bin/env bash`, a usage header, and `set -Eeuo pipefail`. Implement:

- Logging helpers `info`, `warn`, `die` (all prefixed `[holyclauder-setup]`; `warn`/`die` write to stderr), and `usage`.
- Defaults read from `HOLYCLAUDER_SETUP_DIR` (`./holyclauder`), `HOLYCLAUDER_SETUP_REF` (`main`), `HOLYCLAUDER_SETUP_START` (`1`), `HOLYCLAUDER_SETUP_BUILD` (`0`), `HOLYCLAUDER_SETUP_COMPOSE` (`quick`). Flags override them.
- `find_repo_root`: print an absolute path when the current directory contains both `docker-compose.yaml` and `.env.example`; otherwise, only when `BASH_SOURCE[0]` names a real file, check `dirname "$BASH_SOURCE[0]"/..` the same way. Print nothing when neither matches (this is what happens under `curl | bash`).
- Clone path: require `git`; reuse `<dir>` when it contains `.git` and its `origin` URL contains `holyclauder` (otherwise `die`); `die` if `<dir>` exists non-empty without `.git`; otherwise `git clone --depth 1 --branch "$ref" https://github.com/utarn/holyclauder.git "$dir"`. Then `cd` to the repo root.
- Docker checks only when `SETUP_START=1`: `command -v docker`, `docker compose version`, `docker info`; each failure `die`s with the official install URL (`https://docs.docker.com/engine/install/` or `https://docs.docker.com/compose/install/`).
- `env_get FILE KEY DEFAULT`: take the last line matching `^[[:space:]]*KEY=`, strip one pair of surrounding single or double quotes, strip a trailing `\r`, and print the value. Never `source` the file.
- `env_set FILE KEY VALUE`: replace the first matching `KEY=` line (whole line becomes `KEY=VALUE`) or append a new one; write through a temp file and `mv` for atomicity. Use `awk -v` (not `sed`) so `&`, `/`, and spaces in values need no escaping.
- `generate_base64url_secret`: `openssl rand -base64 24 | tr '+/' '-_' | tr -d '=\n'`; fall back to `head -c 24 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'`.
- `generate_hex_secret`: `openssl rand -hex 24`; fall back to `od -An -tx1 -N24 /dev/urandom | tr -d ' \n'`.
- `resolve_host_uid` / `resolve_host_gid`: `id -u` / `id -g` when the result is numeric, non-zero, and `< 65536`; otherwise `1000`.
- `.env` handling: when `.env` is absent, `cp .env.example .env` and then `env_set` the generated `TTYD_PASSWORD`, `POSTGRES_PASSWORD`, `PUID`, `PGID`, and `HOLYCLAUDER_IMAGE` (`registry2.zarimpun.com/ddmt/holyclauder:<VERSION>`, with `VERSION` trimmed). When `.env` exists, change nothing; warn when its `TTYD_PASSWORD` is missing or `mdmt`.
- `ensure_dir REPO_ROOT VALUE MODE`: resolve absolute values as-is and relative values against the repo root after stripping a leading `./`; `mkdir -p`; `chmod 700` only for the four credential roots. Create `workspace` (`755`), `data/agent`, `data/terminal`, `data/gh`, `data/glab`, `data/bdata` (`700` for all but `workspace` and `data/terminal`), using the values from `.env` (`HOLYCLAUDER_WORKSPACE`, `HOLYCLAUDER_AGENT_DIR`, `HOLYCLAUDER_TERMINAL_STATE`, `HOLYCLAUDER_GH_CONFIG_DIR`, `HOLYCLAUDER_GLAB_CONFIG_DIR`, `HOLYCLAUDER_BDATA_CONFIG_DIR`).
- Compose file selection: `docker-compose.yaml` unless `SETUP_COMPOSE=full`.
- Start (`SETUP_START=1` only): with `SETUP_BUILD=1` run `docker compose -f FILE up -d --build`; otherwise `docker compose -f FILE pull holyclauder`, then `docker compose -f FILE up -d` on success or `docker compose -f FILE up -d --build` after a warning on failure. Run from the repo root so `.env` is loaded. Then `docker compose -f FILE ps` (ignore its exit status).
- Final report to stdout: URL `http://127.0.0.1:${HOLYCLAUDER_TERMINAL_PORT:-7681}`, the `TTYD_PASSWORD`, and the `/claude` next step (the setup-rendered token). Print the URL and password even with `--no-start`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: PASS for all four bash tests.

- [ ] **Step 5: Lint the script**

Run: `shellcheck scripts/setup.sh && bash -n scripts/setup.sh`
Expected: no output, exit 0.

- [ ] **Step 6: Commit**

```bash
git add scripts/setup.sh tests/setup_script.test.mjs
git commit -m "feat: add bash auto-setup script"
```

---

### Task 2: PowerShell setup script

**Files:**
- Create: `scripts/setup.ps1`
- Modify: `tests/setup_script.test.mjs` (append PowerShell tests)
- Modify: `.gitattributes` (add `*.ps1 text eol=lf`)

**Interfaces:**
- Consumes: the same checkout files and env var contract as Task 1.
- Produces: `scripts/setup.ps1` with parameters `-Dir`, `-Ref`, `-NoStart`, `-Build`, `-Full`, `-Help`, parsed manually from `$args` (no top-level `param()` block, so `irm | iex` works). Same env vars as Task 1.

- [ ] **Step 1: Write the failing tests**

Append to `tests/setup_script.test.mjs`:

```js
const setupPs1 = join(root, 'scripts/setup.ps1');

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
  ]) {
    assert.ok(script.includes(needle), `setup.ps1 missing ${needle}`);
  }
  assert.ok(!script.includes('??'), 'setup.ps1 must stay PS 5.1 compatible');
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
    { cwd: dir, env: { ...process.env }, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.notEqual(envValue(envText, 'TTYD_PASSWORD'), 'mdmt');
  assert.match(envValue(envText, 'POSTGRES_PASSWORD'), /^[0-9a-f]{48}$/);
  assert.ok(existsSync(join(dir, 'workspace')));
  assert.ok(existsSync(join(dir, 'data/agent')));
  assert.equal(statSync(join(dir, 'data/agent')).mode & 0o777, 0o700);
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
      'HOLYCLAUDER_AGENT_DIR=./agent area',
      '',
    ].join('\r\n'),
  );

  const result = spawnSync(
    'pwsh',
    ['-NoProfile', '-NonInteractive', '-File', setupPs1, '-NoStart'],
    { cwd: dir, env: { ...process.env }, encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);

  const envText = readFileSync(join(dir, '.env'), 'utf8');
  assert.equal(envValue(envText, 'TTYD_PASSWORD'), 'keep-this-password');
  assert.equal(envValue(envText, 'POSTGRES_PASSWORD'), 'keep-this-postgres');
  assert.ok(existsSync(join(dir, 'work space')));
  assert.ok(existsSync(join(dir, 'agent area')));
  assert.equal(statSync(join(dir, 'agent area')).mode & 0o777, 0o700);
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: FAIL — `scripts/setup.ps1` is missing.

- [ ] **Step 3: Implement `scripts/setup.ps1`**

Create the script with `#Requires -Version 5.1`, `$ErrorActionPreference = 'Stop'`, and a usage comment. Implement:

- No top-level `param()` block. Defaults come from `[Environment]::GetEnvironmentVariable(...)`: `HOLYCLAUDER_SETUP_DIR` (`./holyclauder`), `HOLYCLAUDER_SETUP_REF` (`main`), `HOLYCLAUDER_SETUP_START` (`1`), `HOLYCLAUDER_SETUP_BUILD` (`0`), `HOLYCLAUDER_SETUP_COMPOSE` (`quick`). Parse `$args` manually for `-Dir <value>`, `-Ref <value>`, `-NoStart`, `-Build`, `-Full`, `-Help`.
- `Write-Info` / `Write-Warn` prefixed `[holyclauder-setup]`.
- Repo detection: current directory containing `docker-compose.yaml` and `.env.example`, else `$PSScriptRoot`'s parent when `$PSScriptRoot` is non-empty and matches. Otherwise clone; when `$PSScriptRoot` is empty the script is being `iex`-ed, so do not rely on it.
- Clone path: require `git` (`Get-Command`); reuse a target containing `.git` whose `origin` contains `holyclauder`; throw when the target exists non-empty without `.git`; otherwise `git clone --depth 1 --branch <ref> https://github.com/utarn/holyclauder.git <dir>` and check `$LASTEXITCODE`.
- Wrap the work in `Push-Location $repoRoot` / `finally { Pop-Location }` so an `iex` run does not change the caller's directory.
- Docker checks only when `$SetupStart -eq '1'`: `Get-Command docker`, `docker compose version`, `docker info`, each failing with a message containing the official install URL.
- `Get-EnvValue -Path -Key -Default`: last matching `^\s*KEY=(.*)$` line, trim, strip one pair of surrounding quotes. `Set-EnvValue -Path -Key -Value`: replace the first matching line or append; write with `[System.IO.File]::WriteAllText` using `New-Object System.Text.UTF8Encoding($false)` and join lines with `` `n `` so the file stays LF.
- `New-Base64UrlSecret`: 24 random bytes via `System.Security.Cryptography.RandomNumberGenerator`, Base64, `+`→`-`, `/`→`_`, trim `=`. `New-HexSecret`: 24 random bytes formatted `x2` and joined.
- `.env` handling mirrors Task 1: create from `.env.example` only when absent, then set `TTYD_PASSWORD`, `POSTGRES_PASSWORD`, `HOLYCLAUDER_IMAGE`, `PUID=1000`, `PGID=1000`. Existing `.env` is untouched; warn on missing or `mdmt` password.
- `New-MountRoot -RepoRoot -Relative -Credential`: resolve absolute paths unchanged and relative paths from the repo root; `New-Item -ItemType Directory -Force`. For credential roots, when `$env:OS -eq 'Windows_NT'` run best-effort `& icacls $path /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" *> $null` inside `try`/`catch`; otherwise, when `chmod` is on `PATH`, run `& chmod 700 $path`. A missing `icacls`/`chmod` must not fail. Create the same six roots with the same credential flags as Task 1.
- Compose: select `docker-compose.full.yaml` when `$SetupCompose -eq 'full'`, else `docker-compose.yaml`. Start only when `$SetupStart -eq '1'`; build with `-Build`, otherwise `docker compose -f <file> pull holyclauder` then `up -d`, falling back to `up -d --build` on a non-zero pull exit. Check `$LASTEXITCODE` after each Docker call; on failure, throw a message that includes the command.
- Error handling: run the body in `try`/`catch`; in `catch`, print `ERROR: <message>` in red and set `$exitCode = 1`. After the `try`, run `if ($PSCommandPath -and $exitCode -ne 0) { exit $exitCode }` — never call `exit` in the `iex` path, because it would close the caller's interactive session.
- Final report: URL, `TTYD_PASSWORD`, and the `/claude` next step (the setup-rendered token).

- [ ] **Step 4: Add the PowerShell line-ending rule**

Append to `.gitattributes`:

```gitattributes
*.ps1 text eol=lf
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: PASS for all PowerShell tests (parser and behavior tests run because `pwsh` is installed locally).

- [ ] **Step 6: Commit**

```bash
git add scripts/setup.ps1 tests/setup_script.test.mjs .gitattributes
git commit -m "feat: add PowerShell auto-setup script"
```

---

### Task 3: README one-liners

**Files:**
- Modify: `README.md` (top block; rename `## Quick start`; add setup options table; update repository layout)
- Modify: `tests/setup_script.test.mjs` (append README contract test)

**Interfaces:**
- Consumes: `scripts/setup.sh` and `scripts/setup.ps1` from Tasks 1–2.
- Produces: the install instructions users copy.

- [ ] **Step 1: Write the failing test**

Append to `tests/setup_script.test.mjs`:

```js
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
  ]) {
    assert.ok(readme.includes(name), `README must document ${name}`);
  }
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: FAIL — no `## Manual quick start` and no one-liners.

- [ ] **Step 3: Edit `README.md`**

Insert immediately after `# HolyClauder` (before the intro paragraph):

```markdown
**Run it in one line.** The setup script clones the repository, writes a `.env`
with generated terminal and PostgreSQL passwords, creates the bind-mount
directories, pulls the published image (falling back to a local build), and
starts the stack. It prints the terminal URL and password when it finishes.

Linux and macOS:

```bash
curl -fsSL https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.ps1 | iex
```

Prefer the manual path, or need the annotated Compose file? Use the
[manual quick start](#manual-quick-start).
```

Rename the existing `## Quick start` heading to `## Manual quick start`. Keep its content intact.

Add a `### Setup script options` subsection at the end of the manual quick start (before `### Sign in to Claude Code`):

```markdown
### Setup script options

Both scripts accept the same settings as environment variables, which is how
you pass options through the one-liners (`irm | iex` cannot forward arguments).
Bash also accepts the equivalent flags.

| Variable | Flag (bash) | Default | Meaning |
| --- | --- | --- | --- |
| `HOLYCLAUDER_SETUP_DIR` | `--dir` | `./holyclauder` | Directory to clone into when not already in a checkout. |
| `HOLYCLAUDER_SETUP_REF` | `--ref` | `main` | Branch or tag to clone. |
| `HOLYCLAUDER_SETUP_START` | `--no-start` | `1` | Set to `0` to configure only and start nothing. |
| `HOLYCLAUDER_SETUP_BUILD` | `--build` | `0` | Set to `1` to skip the pull and build locally. |
| `HOLYCLAUDER_SETUP_COMPOSE` | `--full` | `quick` | Set to `full` to use `docker-compose.full.yaml`. |

An existing `.env` is never modified. Re-running the script is safe.
```

Update the `scripts/` line in the repository layout comment to mention the setup scripts, for example:

```text
├── scripts/                   # entrypoint, router, installers, release gate,
│                              # auto-setup (setup.sh / setup.ps1), and
│                              # publish-debian-dev.mjs
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: PASS for all tests.

- [ ] **Step 5: Run the docs contract test**

Run: `taskset -c 0-3 node --test tests/docs_contract.test.mjs`
Expected: PASS (the new text must not mention excluded tools or omit `.env.example` variables).

- [ ] **Step 6: Commit**

```bash
git add README.md tests/setup_script.test.mjs
git commit -m "docs: add setup one-liners to README"
```

---

### Task 4: Full regression

**Files:**
- No new files.

- [ ] **Step 1: Run the full Node suite**

Run: `taskset -c 0-3 node --test tests/*.test.mjs`
Expected: PASS (all existing tests plus `tests/setup_script.test.mjs`).

- [ ] **Step 2: Re-run script checks**

Run: `shellcheck scripts/setup.sh && bash -n scripts/setup.sh`
Expected: no output, exit 0.

- [ ] **Step 3: Verify the working tree and commit the plan**

Run: `git status --short`
Expected: only the plan/spec files remain untracked or modified as intended. Commit the design and plan if they are not already committed:

```bash
git add docs/superpowers/specs/2026-12-05-auto-setup-scripts-design.md docs/superpowers/plans/2026-12-05-auto-setup-scripts.md
git commit -m "docs: add auto-setup design and plan"
```
