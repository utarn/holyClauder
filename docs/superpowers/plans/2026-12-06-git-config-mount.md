# Host Git configuration implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the container the host Git identity and global config through a new `./data/git` → `/home/dev/.config/git` mount, with setup prompting only for missing identity fields.

**Architecture:** Both setup scripts resolve `git config --global user.name`/`user.email`; a missing value comes from `HOLYCLAUDER_GIT_NAME`/`HOLYCLAUDER_GIT_EMAIL` or an interactive prompt, otherwise the script warns and continues. After the identity step, the active host global config file is copied to `${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}/config`, and both Compose files mount that directory at `/home/dev/.config/git`.

**Tech Stack:** Bash, Windows PowerShell 5.1+, Docker Compose v2, Node `node:test`.

**Spec:** `docs/superpowers/specs/2026-12-06-git-config-mount-design.md`

## Global Constraints

- Prompt **only** when `user.name` or `user.email` is missing; never overwrite an existing value.
- Existing values are never rewritten, even when `HOLYCLAUDER_GIT_NAME`/`HOLYCLAUDER_GIT_EMAIL` are set.
- Non-interactive runs must not block; warn and continue.
- `HOLYCLAUDER_GIT_CONFIG_DIR` defaults to `./data/git`; the container target is `/home/dev/.config/git`; the copied file is named `config`.
- `data/git` is mode `0755`; `setup.ps1` keeps its existing `Everyone` ACL treatment for Windows mount roots.
- `-SkipGitConfig` / `--skip-git-config` / `HOLYCLAUDER_SETUP_GIT=0` skips identity setup and the copy.
- Do not edit `Dockerfile`; do not bump `VERSION`.
- The final push carries `[skip ci]` and must not start `publish-image.yml`.
- PowerShell stays 5.1 compatible (no `??`, no ternary); bash stays `shellcheck`-clean.
- Test commands run with at most 4 vCPUs: prefix `taskset -c 0-3`.
- All repository files use LF.

## Review Focus

- `curl ... | bash` has a pipe on stdin, so the prompt must read from `/dev/tty`, and a no-terminal run must warn instead of hanging.
- An existing identity (including only one of the two fields) must survive a run and only the missing field may be filled.
- The copy must honor `HOLYCLAUDER_GIT_CONFIG_DIR` from `.env`, including spaces and relative paths; a bare name (Docker named volume) must not be copied to a host directory.
- `irm | iex` and `pwsh -NonInteractive` must not call `Read-Host` when input is redirected.
- The pushed commit must not trigger the image workflow, even though `publish-image.yml` normally runs on every `main` push.

Each item is pinned by a test in the task that owns the code, except the CI skip, which is verified after the push.

---

### Task 1: Bash identity prompt and config copy

**Files:**
- Modify: `scripts/setup.sh` (env values, usage, arg parsing, functions, main sequence)
- Test: `tests/setup_script.test.mjs`

**Interfaces:**
- Produces: `git_config_get([string]$key)`, `resolve_git_identity()`, `copy_git_config([string]$repo_root)`; env `HOLYCLAUDER_SETUP_GIT`, `HOLYCLAUDER_GIT_NAME`, `HOLYCLAUDER_GIT_EMAIL`; flag `--skip-git-config`.
- Consumes: existing `env_get`, `ensure_dir`, `info`, `warn`.

- [ ] **Step 1: Write the failing bash tests**

Append to `tests/setup_script.test.mjs`:

```js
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
  assert.ok(!existsSync(join(dir, 'data', 'git', 'config')));
});
```

Extend the `setup.sh exposes the documented setup contract` needle array with:

```js
'HOLYCLAUDER_SETUP_GIT',
'HOLYCLAUDER_GIT_NAME',
'HOLYCLAUDER_GIT_EMAIL',
'HOLYCLAUDER_GIT_CONFIG_DIR',
'--skip-git-config',
'git config --global',
```

Add `'data/git'` to the directory list in the `setup.sh --no-start writes ...` test.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: FAIL — the new tests time out or fail to find `data/git/config`, and the contract test reports the first missing phrase.

- [ ] **Step 3: Add the values, usage, and flag**

At the top of `scripts/setup.sh`, with the other settings:

```bash
SETUP_GIT="${HOLYCLAUDER_SETUP_GIT:-1}"
GIT_NAME="${HOLYCLAUDER_GIT_NAME:-}"
GIT_EMAIL="${HOLYCLAUDER_GIT_EMAIL:-}"
```

In the usage block:

```text
  --skip-git-config  Do not configure the Git identity or copy the host config
                     (env HOLYCLAUDER_SETUP_GIT=0)
```

In the argument loop, add:

```bash
    --skip-git-config)
      SETUP_GIT=0
      shift
      ;;
```

- [ ] **Step 4: Add the identity and copy functions**

Add before `repo_root="$(find_repo_root)"`:

```bash
git_config_get() {
  git config --global --get "$1" 2>/dev/null || true
}

resolve_git_identity() {
  local name email value
  name="$(git_config_get user.name)"
  email="$(git_config_get user.email)"

  if [ -z "$name" ]; then
    value="$GIT_NAME"
    if [ -z "$value" ] && : </dev/tty 2>/dev/null; then
      printf 'Git user.name: ' >/dev/tty
      IFS= read -r value </dev/tty || value=""
    fi
    if [ -n "$value" ]; then
      git config --global user.name "$value"
      info "Set Git user.name to $value"
    else
      warn 'Git user.name is unset. Set it with: git config --global user.name "Your Name"'
    fi
  fi

  if [ -z "$email" ]; then
    value="$GIT_EMAIL"
    if [ -z "$value" ] && : </dev/tty 2>/dev/null; then
      printf 'Git user.email: ' >/dev/tty
      IFS= read -r value </dev/tty || value=""
    fi
    if [ -n "$value" ]; then
      git config --global user.email "$value"
      info "Set Git user.email to $value"
    else
      warn 'Git user.email is unset. Set it with: git config --global user.email "you@example.com"'
    fi
  fi
}

copy_git_config() {
  local repo_root="$1" git_dir target source
  git_dir="$(env_get .env HOLYCLAUDER_GIT_CONFIG_DIR ./data/git)"
  case "$git_dir" in
    /*) target="$git_dir" ;;
    */*) target="$repo_root/${git_dir#./}" ;;
    *)
      warn "HOLYCLAUDER_GIT_CONFIG_DIR=$git_dir is not a host path; skipping the Git config copy."
      return 0
      ;;
  esac

  source=""
  if [ -f "${HOME:-}/.gitconfig" ]; then
    source="$HOME/.gitconfig"
  elif [ -n "${XDG_CONFIG_HOME:-}" ] && [ -f "$XDG_CONFIG_HOME/git/config" ]; then
    source="$XDG_CONFIG_HOME/git/config"
  elif [ -f "${HOME:-}/.config/git/config" ]; then
    source="$HOME/.config/git/config"
  fi

  if [ -z "$source" ]; then
    warn 'No host Git config was found to copy.'
    return 0
  fi

  mkdir -p "$target"
  cp "$source" "$target/config"
  info "Copied Git config to $target/config"
}
```

- [ ] **Step 5: Wire the mount root and the steps into the main sequence**

In the bind-mount section, after the Bright Data root, add:

```bash
git_config_dir="$(env_get .env HOLYCLAUDER_GIT_CONFIG_DIR ./data/git)"
case "$git_config_dir" in
  */*)
    ensure_dir "$repo_root" "$git_config_dir" 755
    ;;
  *)
    warn "HOLYCLAUDER_GIT_CONFIG_DIR=$git_config_dir is not a host path; the container can use a named volume, but setup cannot copy the config into it."
    ;;
esac
```

After the bind-mount section and before the Compose file selection, add:

```bash
if [ "$SETUP_GIT" = "1" ]; then
  if command -v git >/dev/null 2>&1; then
    resolve_git_identity
    copy_git_config "$repo_root"
  else
    warn 'git is not installed; skipping Git identity setup.'
  fi
fi
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add scripts/setup.sh tests/setup_script.test.mjs
git commit -m "feat(setup): share the host Git identity and config with the container"
```

---

### Task 2: PowerShell identity prompt and config copy

**Files:**
- Modify: `scripts/setup.ps1` (env values, usage, arg parsing, functions, main sequence)
- Test: `tests/setup_script.test.mjs`

**Interfaces:**
- Produces: `Get-GitGlobalValue([string]$Key) -> string`, `Resolve-GitIdentity() -> void`, `Copy-GitConfig([string]$RepoRoot) -> void`; env `HOLYCLAUDER_SETUP_GIT`, `HOLYCLAUDER_GIT_NAME`, `HOLYCLAUDER_GIT_EMAIL`; flag `-SkipGitConfig`.
- Consumes: existing `Get-SetupEnvValue`, `Get-EnvValue`, `New-MountRoot`, `Write-Info`, `Write-Warn`.

- [ ] **Step 1: Write the failing PowerShell tests**

Append to `tests/setup_script.test.mjs`:

```js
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
  assert.match(result.stderr, /Git user\.name is unset|Git user\.email is unset/);
  assert.ok(!existsSync(join(dir, 'data', 'git', 'config')));
});
```

Extend the `setup.ps1 exists and exposes the documented setup contract` needle array with:

```js
'HOLYCLAUDER_SETUP_GIT',
'HOLYCLAUDER_GIT_NAME',
'HOLYCLAUDER_GIT_EMAIL',
'HOLYCLAUDER_GIT_CONFIG_DIR',
'-SkipGitConfig',
'git config --global',
'Resolve-GitIdentity',
'Copy-GitConfig',
```

Add `'data/git'` to the directory list in the `setup.ps1 -NoStart configures ...` test.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: FAIL — the new tests cannot find `data/git/config`, and the contract test reports the first missing phrase.

- [ ] **Step 3: Add the values, usage, and flag**

With the other setup values:

```powershell
$SetupGit = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_GIT' '1'
$GitName = Get-SetupEnvValue 'HOLYCLAUDER_GIT_NAME' ''
$GitEmail = Get-SetupEnvValue 'HOLYCLAUDER_GIT_EMAIL' ''
```

In `Show-Usage`:

```text
  -SkipGitConfig Do not configure the Git identity or copy the host config
                 (env HOLYCLAUDER_SETUP_GIT=0)
```

In the argument loop:

```powershell
} elseif ($argument -eq '-SkipGitConfig') {
    $SetupGit = '0'
```

- [ ] **Step 4: Add the identity and copy functions**

Add before `Get-RepoRoot`:

```powershell
function Get-GitGlobalValue {
    param([string]$Key)
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { return '' }
    return ((& git config --global --get $Key 2>$null | Out-String).Trim())
}

function Resolve-GitIdentity {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-Warn 'git is not installed; skipping Git identity setup.'
        return
    }
    $interactive = $false
    try {
        if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
            $interactive = $true
        }
    } catch {
        $interactive = $false
    }
    $name = Get-GitGlobalValue 'user.name'
    $email = Get-GitGlobalValue 'user.email'

    if ([string]::IsNullOrEmpty($name)) {
        $value = $GitName
        if ([string]::IsNullOrEmpty($value) -and $interactive) {
            $value = (Read-Host 'Git user.name').Trim()
        }
        if ([string]::IsNullOrEmpty($value)) {
            Write-Warn 'Git user.name is unset. Set it with: git config --global user.name "Your Name"'
        } else {
            & git config --global user.name $value
            Write-Info "Set Git user.name to $value"
        }
    }

    if ([string]::IsNullOrEmpty($email)) {
        $value = $GitEmail
        if ([string]::IsNullOrEmpty($value) -and $interactive) {
            $value = (Read-Host 'Git user.email').Trim()
        }
        if ([string]::IsNullOrEmpty($value)) {
            Write-Warn 'Git user.email is unset. Set it with: git config --global user.email "you@example.com"'
        } else {
            & git config --global user.email $value
            Write-Info "Set Git user.email to $value"
        }
    }
}

function Copy-GitConfig {
    param([string]$RepoRoot)
    $gitDir = Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_GIT_CONFIG_DIR' -Default './data/git'
    if ($gitDir -notmatch '[\\/]') {
        Write-Warn 'HOLYCLAUDER_GIT_CONFIG_DIR is not a host path; skipping the Git config copy.'
        return
    }
    if ([System.IO.Path]::IsPathRooted($gitDir)) {
        $target = $gitDir
    } else {
        $target = Join-Path $RepoRoot ($gitDir -replace '^\./', '')
    }

    $source = $null
    $homeDir = $HOME
    if ($homeDir -and (Test-Path -LiteralPath (Join-Path $homeDir '.gitconfig'))) {
        $source = Join-Path $homeDir '.gitconfig'
    } elseif ($env:XDG_CONFIG_HOME -and
        (Test-Path -LiteralPath (Join-Path $env:XDG_CONFIG_HOME 'git/config'))) {
        $source = Join-Path $env:XDG_CONFIG_HOME 'git/config'
    } elseif ($homeDir -and
        (Test-Path -LiteralPath (Join-Path $homeDir '.config/git/config'))) {
        $source = Join-Path $homeDir '.config/git/config'
    }

    if (-not $source) {
        Write-Warn 'No host Git config was found to copy.'
        return
    }

    New-Item -ItemType Directory -Force -Path $target | Out-Null
    $destination = Join-Path $target 'config'
    Copy-Item -LiteralPath $source -Destination $destination -Force
    Write-Info "Copied Git config to $destination"
}
```

- [ ] **Step 5: Wire the mount root and the steps into the main sequence**

After the Bright Data `New-MountRoot` call, add:

```powershell
$gitConfigDir = Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_GIT_CONFIG_DIR' -Default './data/git'
if ($gitConfigDir -match '[\\/]') {
    New-MountRoot -RepoRoot $repoRoot -Relative $gitConfigDir -Credential $false
} else {
    Write-Warn "HOLYCLAUDER_GIT_CONFIG_DIR=$gitConfigDir is not a host path; the container can use a named volume, but setup cannot copy the config into it."
}
```

After the bind-mount block and before the Compose file selection, add:

```powershell
if ($SetupGit -eq '1') {
    Resolve-GitIdentity
    Copy-GitConfig -RepoRoot $repoRoot
}
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add scripts/setup.ps1 tests/setup_script.test.mjs
git commit -m "feat(setup): share the host Git identity and config on Windows"
```

---

### Task 3: Compose mount, environment example, docs, and contract tests

**Files:**
- Modify: `docker-compose.yaml`, `docker-compose.full.yaml`, `.env.example`, `docs/configuration.md`, `README.md`
- Modify: `tests/docs_contract.test.mjs`, `tests/compose_contract_smoke.sh`

**Interfaces:**
- Consumes: the env names and defaults from Tasks 1–2.

- [ ] **Step 1: Write the failing contract tests**

In `tests/docs_contract.test.mjs`, change the expected mount counts:

```js
    ['docker-compose.yaml', quickCompose, 7],
    ['docker-compose.full.yaml', fullCompose, 8],
```

Add to the README/setup-options contract loop or the needle arrays as appropriate:
`'HOLYCLAUDER_SETUP_GIT'`, `'HOLYCLAUDER_GIT_CONFIG_DIR'`.

In `tests/compose_contract_smoke.sh`:

- Add `/home/dev/.config/git` to `expected_volumes`:
  ```python
  "/home/dev/.config/git": os.path.abspath(os.path.join(repo_root, "data", "git")),
  ```
- Add `"$REACH_DIR/git"` to the `mkdir -p` list.
- Add `'HOLYCLAUDER_GIT_CONFIG_DIR'` to the `markers` array.
- Change the header comment from "the five bind mounts" to "the six bind mounts".
- Change the final summary from `mounts=5(quick)` to `mounts=6(quick)`.

- [ ] **Step 2: Run the contract tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/docs_contract.test.mjs`
Expected: FAIL — the compose files still declare the old mount count.

- [ ] **Step 3: Add the Compose mount**

In `docker-compose.yaml`, after the Bright Data mount:

```yaml
      # Host Git identity and global config copied by the setup scripts.
      - ${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}:/home/dev/.config/git
```

In `docker-compose.full.yaml`, after the Bright Data block:

```yaml
      # Host Git identity and global configuration copied by the setup
      # scripts (user.name/user.email plus any aliases or settings).
      - ${HOLYCLAUDER_GIT_CONFIG_DIR:-./data/git}:/home/dev/.config/git
```

- [ ] **Step 4: Add the variable and docs**

`.env.example`, after `HOLYCLAUDER_BDATA_CONFIG_DIR`:

```dotenv
HOLYCLAUDER_GIT_CONFIG_DIR=./data/git
```

`docs/configuration.md`, in the bind-mount table:

```markdown
| `HOLYCLAUDER_GIT_CONFIG_DIR` | `./data/git` | Host directory mounted at `/home/dev/.config/git`; the setup scripts copy the host's global Git config here as `config`. |
```

`README.md`, in the setup options table:

```markdown
| `HOLYCLAUDER_SETUP_GIT` | `--skip-git-config` / `-SkipGitConfig` | `1` | Set to `0` to skip Git identity setup and copying the host config. |
| `HOLYCLAUDER_GIT_NAME` | — | empty | Git `user.name` to set when the host has none. |
| `HOLYCLAUDER_GIT_EMAIL` | — | empty | Git `user.email` to set when the host has none. |
```

And add one sentence near the one-liners: “The setup scripts prompt only for a
missing Git identity and copy your global Git config into `./data/git` for the
container.”

- [ ] **Step 5: Run the contract tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/docs_contract.test.mjs tests/setup_script.test.mjs`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add docker-compose.yaml docker-compose.full.yaml .env.example docs/configuration.md README.md tests/docs_contract.test.mjs tests/compose_contract_smoke.sh
git commit -m "feat(compose): mount the host Git config for the container"
```

---

### Task 4: Verify, document the plan, and push without rebuilding

**Files:**
- Add: `docs/superpowers/specs/2026-12-06-git-config-mount-design.md`, `docs/superpowers/plans/2026-12-06-git-config-mount.md`

**Interfaces:**
- Consumes: all prior tasks.

- [ ] **Step 1: Run the full Node suite**

Run: `taskset -c 0-3 node --test tests/*.test.mjs`
Expected: PASS. The Docker-dependent shell smoke tests are not part of this run.

- [ ] **Step 2: Check whitespace and the working tree**

Run: `git diff --check && git status --short`
Expected: no whitespace errors; only the intended files.

- [ ] **Step 3: Confirm no image inputs changed**

Run: `git diff --stat HEAD -- Dockerfile VERSION`
Expected: empty. `VERSION` stays `1.1.2`.

- [ ] **Step 4: Commit the design and plan with the CI skip marker**

```bash
git add docs/superpowers/specs/2026-12-06-git-config-mount-design.md docs/superpowers/plans/2026-12-06-git-config-mount.md
git commit -m "docs: add Git config mount design and plan [skip ci]"
```

The `[skip ci]` marker is on the head commit of the push, so
`publish-image.yml` must not run.

- [ ] **Step 5: Push**

```bash
git push origin main
```

Expected: the push succeeds.

- [ ] **Step 6: Confirm no image run started**

Run: `gh run list --workflow=publish-image.yml --limit 3 --json databaseId,status,headSha,createdAt`
Expected: no run whose `headSha` is the new commit. Report the existing 1.1.2
run's status; if a run for the new SHA appears, report it as a failure of the
skip marker.

---

## Self-Review

- Spec coverage: identity prompting only when missing, env overrides, skip
  flags, copy source selection, mount root, both Compose files, `.env.example`,
  docs, contract tests, no Dockerfile/version change, and the `[skip ci]` push
  are each mapped to a task.
- Type consistency: `HOLYCLAUDER_SETUP_GIT`, `HOLYCLAUDER_GIT_NAME`,
  `HOLYCLAUDER_GIT_EMAIL`, and `HOLYCLAUDER_GIT_CONFIG_DIR` are used with the
  same names in Tasks 1–3.
- Review Focus: the `/dev/tty` prompt, overwrite protection, partial identity,
  relative/space paths, redirected stdin, and the CI skip each have a test or a
  verification step.
