# Windows prerequisite provisioning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `scripts/setup.ps1` provision Git for Windows, Docker Desktop, and VS Code for all users from one UAC-elevated run, then bump the patch version and push to rebuild the image.

**Architecture:** A Windows-only prerequisite phase runs at the start of `setup.ps1`, before the existing locate/clone/Compose flow. It detects missing tools, relaunches the whole script through `Start-Process -Verb RunAs` when any are missing, installs them with winget or the official installers, refreshes the session `PATH`, and handles a pending reboot. A fresh Docker Desktop install uses `--backend=docker-vmm`; an existing install is never touched. Non-Windows and `-SkipPrereqs` behavior is unchanged.

**Tech Stack:** Windows PowerShell 5.1+, winget, Inno Setup installers, Node `node:test`, Docker Compose v2.

**Spec:** `docs/superpowers/specs/2026-12-06-windows-prereqs-design.md`

## Global Constraints

- `scripts/setup.ps1` must stay Windows PowerShell 5.1 compatible: no `??`, no ternary `? :`, no `-Parallel`.
- The Windows prerequisite path is gated on `$env:OS -eq 'Windows_NT'`; the tests run `setup.ps1` under `pwsh` on Linux and must keep passing.
- Docker Desktop installs with `--backend=docker-vmm` only when Docker Desktop is absent; an existing install, on any backend, is skipped.
- Git and VS Code install machine-wide (`--scope machine` / System setup) only when absent.
- Elevation happens once per run: `Start-Process -Verb RunAs` with `-NoExit`, no `-Wait`.
- The documented entry point stays `irm https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.ps1 | iex`.
- Opt-out is `-SkipPrereqs` or `HOLYCLAUDER_SETUP_PREREQS=0`.
- Installer downloads go to a unique directory under `$env:TEMP` and are deleted afterward.
- Test commands run with at most 4 vCPUs: prefix `taskset -c 0-3`.
- All repository files use LF line endings.

## Review Focus

- A normal, non-elevated `irm | iex` run must produce exactly one UAC prompt and must not relaunch in a loop (the elevated child sees `Test-IsElevated` true).
- A machine with any existing tool must not be reinstalled: per-user Git/VS Code and any Docker Desktop backend are accepted as present.
- A machine without winget, or where winget fails, must fall back to the official installer, and the same session must resolve `git`/`docker` afterward via the refreshed `PATH`.
- A fresh Docker Desktop install that requires a reboot must print the instruction instead of hanging; `-NoStart` must still complete the configuration-only run.
- `-SkipPrereqs` / `HOLYCLAUDER_SETUP_PREREQS=0` and every non-Windows run must install nothing and behave exactly as before.

---

### Task 1: Windows prerequisite phase in `setup.ps1`

**Files:**
- Modify: `scripts/setup.ps1` (header usage, constants, functions, main sequence)
- Test: `tests/setup_script.test.mjs` (extend the existing PowerShell contract tests)

**Interfaces:**
- Produces: `Test-IsElevated() -> bool`, `Test-PrereqMissing([string]$Tool) -> bool`, `Get-MissingPrereqs() -> string[]` (values `Git`, `Docker`, `VSCode`), `Get-DockerDesktopPath() -> string`, `Update-SessionPath() -> void`, `Invoke-ElevatedRelaunch([string[]]$ForwardArgs) -> void`, `Install-Prereq([string]$Tool) -> void`, `Install-WithWinget([string]$Tool) -> bool`, `Install-Direct([string]$Tool) -> void`, `Test-PendingReboot() -> bool`, `Start-DockerDesktop([int]$WaitSeconds) -> bool`.
- Consumes: existing `Get-SetupEnvValue`, `Write-Info`, `Write-Warn`, `$argList`, `$SetupStart`, `$SetupRef`.

- [ ] **Step 1: Write the failing contract assertions**

In `tests/setup_script.test.mjs`, extend the `setup.ps1 exists and exposes the documented setup contract` needle array with these strings:

```js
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
```

Then append this behavioral test at the end of the file:

```js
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: FAIL — the contract test reports the first missing phrase (`Start-Process`), and the new test fails with an unknown-argument error.

- [ ] **Step 3: Add the opt-out flag, env value, and usage**

In `scripts/setup.ps1`:

- Add `$SetupPrereqs = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_PREREQS' '1'` with the other setup values.
- Add `$SetupSourceUrl = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_SOURCE_URL' ''`.
- In the argument loop, add:

```powershell
} elseif ($argument -eq '-SkipPrereqs') {
    $SetupPrereqs = '0'
```

- In `Show-Usage`, add:

```text
  -SkipPrereqs  Do not install Git, Docker Desktop, or VS Code
                (env HOLYCLAUDER_SETUP_PREREQS=0)
```

- [ ] **Step 4: Add detection and elevation functions**

Add these functions before `Get-RepoRoot`:

```powershell
function Test-IsElevated {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-DockerDesktopPath {
    $candidates = @()
    if ($env:ProgramFiles) {
        $candidates += (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe')
    }
    if ($env:LOCALAPPDATA) {
        $candidates += (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe')
    }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            return $candidate
        }
    }
    return $null
}

function Test-PrereqMissing {
    param([string]$Tool)
    switch ($Tool) {
        'Git' {
            if (Get-Command git -ErrorAction SilentlyContinue) { return $false }
            if ($env:ProgramFiles -and (Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'Git\cmd\git.exe'))) { return $false }
            return $true
        }
        'Docker' {
            if (Get-DockerDesktopPath) { return $false }
            if (Get-Service -Name 'com.docker.service' -ErrorAction SilentlyContinue) { return $false }
            return $true
        }
        'VSCode' {
            if (Get-Command code -ErrorAction SilentlyContinue) { return $false }
            if ($env:ProgramFiles -and (Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'Microsoft VS Code\Code.exe'))) { return $false }
            return $true
        }
    }
    return $true
}

function Get-MissingPrereqs {
    $missing = @()
    foreach ($tool in @('Git', 'Docker', 'VSCode')) {
        if (Test-PrereqMissing -Tool $tool) { $missing += $tool }
    }
    return $missing
}

function Format-ArgumentToken {
    param([string]$Value)
    if ($Value -match '[\s"'']') {
        return "'" + ($Value -replace "'", "''") + "'"
    }
    return $Value
}

function Invoke-ElevatedRelaunch {
    param([string[]]$ForwardArgs)
    $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    if (-not (Test-Path -LiteralPath $shell)) { $shell = 'powershell.exe' }
    $forward = ''
    foreach ($item in $ForwardArgs) {
        $forward += ' ' + (Format-ArgumentToken ([string]$item))
    }
    if ($PSCommandPath) {
        $target = "& '" + ($PSCommandPath -replace "'", "''") + "'" + $forward
    } else {
        $url = $SetupSourceUrl
        if (-not $url) {
            $url = 'https://raw.githubusercontent.com/utarn/holyclauder/' + $SetupRef + '/scripts/setup.ps1'
        }
        $target = "irm '" + ($url -replace "'", "''") + "' | iex"
    }
    $arguments = '-NoProfile -ExecutionPolicy Bypass -NoExit -Command "' + ($target -replace '"', '\"') + '"'
    try {
        Start-Process -FilePath $shell -Verb RunAs -ArgumentList $arguments | Out-Null
    } catch {
        throw 'Administrator rights are required to install the missing prerequisites. Re-run this script from an elevated PowerShell.'
    }
}
```

- [ ] **Step 5: Add the PATH refresh and installer functions**

Add before `Get-RepoRoot`:

```powershell
function Update-SessionPath {
    $parts = @()
    $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($machinePath) { $parts += $machinePath }
    if ($userPath) { $parts += $userPath }
    $env:Path = ($parts -join ';')
    foreach ($extra in @(
            (Join-Path $env:ProgramFiles 'Git\cmd'),
            (Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin'),
            (Join-Path $env:ProgramFiles 'Microsoft VS Code\bin'))) {
        if ((Test-Path -LiteralPath $extra) -and ($env:Path -notlike "*$extra*")) {
            $env:Path = "$extra;$env:Path"
        }
    }
}

function Get-GitInstallerUrl {
    $pattern = '^Git-.*-64-bit\.exe$'
    if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { $pattern = '^Git-.*-arm64\.exe$' }
    $release = Invoke-RestMethod -Uri 'https://api.github.com/repos/git-for-windows/git/releases/latest' -Headers @{ 'User-Agent' = 'holyclauder-setup' } -UseBasicParsing
    $asset = $release.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1
    if (-not $asset) { throw 'Could not find the Git for Windows installer.' }
    return $asset.browser_download_url
}

function Get-VSCodeInstallerUrl {
    $arch = 'win32-x64'
    if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { $arch = 'win32-arm64' }
    return "https://update.code.visualstudio.com/latest/$arch/stable"
}

function Get-DockerInstallerUrl {
    $arch = 'amd64'
    if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { $arch = 'arm64' }
    return "https://desktop.docker.com/win/main/$arch/Docker%20Desktop%20Installer.exe"
}

function Install-WithWinget {
    param([string]$Tool)
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) { return $false }
    $common = @('--silent', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity')
    switch ($Tool) {
        'Git' {
            $id = 'Git.Git'
            $extra = @('--scope', 'machine')
        }
        'VSCode' {
            $id = 'Microsoft.VisualStudioCode'
            $extra = @('--scope', 'machine')
        }
        'Docker' {
            $id = 'Docker.DockerDesktop'
            $custom = '--accept-license --always-run-service'
            if ($env:PROCESSOR_ARCHITECTURE -eq 'AMD64') {
                $custom = '--accept-license --backend=docker-vmm --always-run-service'
            } else {
                Write-Warn 'Docker VMM requires x86_64; installing Docker Desktop with its default backend.'
            }
            $extra = @('--scope', 'machine', '--custom', $custom)
        }
        default { return $false }
    }
    Write-Info "Installing $Tool with winget ($id)"
    & $winget.Source install --id $id @extra @common
    return ($LASTEXITCODE -eq 0)
}

function Install-Direct {
    param([string]$Tool)
    $work = Join-Path $env:TEMP ('holyclauder-' + $Tool + '-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        switch ($Tool) {
            'Git' {
                $url = Get-GitInstallerUrl
                $exe = Join-Path $work 'git-installer.exe'
                $installerArgs = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-')
            }
            'VSCode' {
                $url = Get-VSCodeInstallerUrl
                $exe = Join-Path $work 'vscode-installer.exe'
                $installerArgs = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/MERGETASKS=!runcode')
            }
            'Docker' {
                $url = Get-DockerInstallerUrl
                $exe = Join-Path $work 'docker-installer.exe'
                $installerArgs = @('install', '--quiet', '--accept-license')
                if ($env:PROCESSOR_ARCHITECTURE -eq 'AMD64') {
                    $installerArgs += '--backend=docker-vmm'
                }
                $installerArgs += '--always-run-service'
            }
            default { throw "unknown prerequisite: $Tool" }
        }
        Write-Info "Downloading the $Tool installer"
        Invoke-WebRequest -Uri $url -OutFile $exe -UseBasicParsing
        Write-Info "Running the $Tool installer"
        $process = Start-Process -FilePath $exe -ArgumentList $installerArgs -Wait -PassThru
        if ($process.ExitCode -ne 0) {
            throw "$Tool installer exited with code $($process.ExitCode)."
        }
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Install-Prereq {
    param([string]$Tool)
    $installed = $false
    if (Install-WithWinget -Tool $Tool) {
        Update-SessionPath
        $installed = -not (Test-PrereqMissing -Tool $Tool)
    }
    if (-not $installed) {
        Install-Direct -Tool $Tool
        Update-SessionPath
        $installed = -not (Test-PrereqMissing -Tool $Tool)
    }
    if (-not $installed) {
        throw "Could not install $Tool. Install it manually, then re-run this script."
    }
}

function Test-PendingReboot {
    if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') {
        return $true
    }
    $rename = Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager' -Name PendingFileRenameOperations -ErrorAction SilentlyContinue
    return [bool]$rename
}

function Start-DockerDesktop {
    param([int]$WaitSeconds = 180)
    $exe = Get-DockerDesktopPath
    if (-not $exe) { return $false }
    if (-not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
        Write-Info 'Starting Docker Desktop'
        Start-Process -FilePath $exe | Out-Null
    }
    for ($elapsed = 0; $elapsed -lt $WaitSeconds; $elapsed += 5) {
        Start-Sleep -Seconds 5
        & docker info *> $null
        if ($LASTEXITCODE -eq 0) { return $true }
    }
    return $false
}
```

- [ ] **Step 6: Wire the prerequisite phase into the main sequence**

Immediately after the argument-parsing loop and before the non-Windows root guard, add:

```powershell
if ($SetupPrereqs -eq '1' -and $env:OS -eq 'Windows_NT') {
    $missingPrereqs = @(Get-MissingPrereqs)
    if ($missingPrereqs.Count -gt 0) {
        if (-not (Test-IsElevated)) {
            Write-Info ("Missing " + ($missingPrereqs -join ', ') + '; relaunching elevated (one UAC prompt).')
            Invoke-ElevatedRelaunch -ForwardArgs $argList
            return
        }
        foreach ($tool in $missingPrereqs) {
            Install-Prereq -Tool $tool
        }
        Update-SessionPath
        $stillMissing = @(Get-MissingPrereqs)
        if ($stillMissing.Count -gt 0) {
            throw ("Could not install: " + ($stillMissing -join ', ') + '. Install manually, then re-run this script.')
        }
        if (($missingPrereqs -contains 'Docker') -and (Test-PendingReboot)) {
            Write-Warn 'A reboot is required to finish enabling Docker Desktop and Docker VMM.'
            if ($SetupStart -eq '1') {
                throw 'Reboot Windows, then re-run setup.ps1.'
            }
        }
    }
}
```

- [ ] **Step 7: Start Docker Desktop when the daemon is down**

Replace the existing `docker info` check inside the `if ($SetupStart -eq '1')` block with:

```powershell
            & docker info *> $null
            if ($LASTEXITCODE -ne 0 -and $env:OS -eq 'Windows_NT' -and $SetupPrereqs -eq '1') {
                if (Start-DockerDesktop -WaitSeconds 180) {
                    & docker info *> $null
                }
            }
            if ($LASTEXITCODE -ne 0) {
                throw 'The Docker daemon is not reachable. Start Docker Desktop or the docker service.'
            }
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: PASS for all tests, including the parser check and `-SkipPrereqs`.

- [ ] **Step 9: Verify PowerShell 5.1 compatibility and the full suite**

Run: `taskset -c 0-3 node --test tests/*.test.mjs`
Expected: PASS. If the suite includes Docker-dependent smoke tests that cannot run here, report which ones were skipped and why; the `setup_script` contract and pwsh tests must pass.

- [ ] **Step 10: Commit**

```bash
git add scripts/setup.ps1 tests/setup_script.test.mjs
git commit -m "feat(setup): provision Windows prerequisites from one elevated run"
```

---

### Task 2: Document the Windows prerequisite behavior

**Files:**
- Modify: `README.md` (intro, setup options table, platform matrix, troubleshooting)
- Test: `tests/setup_script.test.mjs` (README contract list)

**Interfaces:**
- Consumes: the behavior and flag names from Task 1.

- [ ] **Step 1: Add the README contract entry**

In the test `README puts both one-liners above the manual quick start`, add `'HOLYCLAUDER_SETUP_PREREQS'` to the environment-variable loop.

- [ ] **Step 2: Update the README Windows paragraphs**

In the "Run it in one line" section, after the PowerShell block, add one sentence:

> On Windows, the script asks for UAC once and then installs Git for Windows,
> Docker Desktop (all users; Docker VMM on a fresh install), and VS Code (all
> users) only when they are missing. Set `HOLYCLAUDER_SETUP_PREREQS=0` or pass
> `-SkipPrereqs` to manage those tools yourself.

In the "Setup script options" table, add a row:

```markdown
| `HOLYCLAUDER_SETUP_PREREQS` | `-SkipPrereqs` (PowerShell) | `1` | Set to `0` to skip installing Git, Docker Desktop, and VS Code on Windows. |
```

Add a short note below the table:

> On Windows, `HOLYCLAUDER_SETUP_SOURCE_URL` overrides the URL used when a piped
> run relaunches itself elevated.

- [ ] **Step 3: Update the platform matrix and troubleshooting**

In the `Windows 11 x86_64` row, add that a fresh `setup.ps1` install uses Docker
VMM, while an existing Docker Desktop keeps its backend. In the Windows
troubleshooting bullet under the ownership section, add:

> The first Docker Desktop install enables Windows Hypervisor Platform and
> Virtual Machine Platform and may require a reboot. Reboot, then re-run
> `setup.ps1`.

- [ ] **Step 4: Run the README contract test**

Run: `taskset -c 0-3 node --test tests/setup_script.test.mjs`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add README.md tests/setup_script.test.mjs
git commit -m "docs: describe Windows prerequisite provisioning"
```

---

### Task 3: Bump the patch version, verify, and push

**Files:**
- Modify: `VERSION`, `Dockerfile`, `README.md` (via the bump script)

**Interfaces:**
- Consumes: all prior tasks.

- [ ] **Step 1: Bump the patch version**

Run: `node scripts/bump-version.mjs patch`
Expected: `VERSION` changes from `1.1.0` to `1.1.1`, and the Dockerfile/README version strings change with it.

- [ ] **Step 2: Verify the bump**

Run: `git diff -- VERSION Dockerfile README.md | head -80`
Expected: the only version changes are `1.1.0` → `1.1.1`; pinned tool versions in `Dockerfile` are untouched.

- [ ] **Step 3: Run the full test suite with the 4-vCPU cap**

Run: `taskset -c 0-3 node --test tests/*.test.mjs`
Expected: PASS, or only tests that require Docker/network skipped with a clear message.

- [ ] **Step 4: Check for whitespace and unintended files**

Run: `git diff --check && git status --short`
Expected: no whitespace errors; only the intended files are modified.

- [ ] **Step 5: Commit the version bump**

```bash
git add VERSION Dockerfile README.md
git commit -m "chore: bump version to 1.1.1"
```

- [ ] **Step 6: Push to main to trigger the image rebuild**

The user explicitly asked to push to rebuild the Docker image; `publish-image.yml`
triggers on pushes to `main`.

Run: `git push origin main`
Expected: the push succeeds and GitHub Actions starts the
`Publish image to registry2.zarimpun.com/ddmt/holyclauder` workflow.

- [ ] **Step 7: Confirm the workflow started**

Run: `gh run list --workflow=publish-image.yml --limit 3`
Expected: a run for the new commit in `queued` or `in_progress`. Report the run
URL; do not wait for the build unless asked.

---

## Self-Review

- Spec coverage: detection, elevation, install sources, Docker VMM only when
  fresh, reboot handling, daemon start, opt-out, README, tests, and the version
  bump/push are each mapped to a task.
- Type consistency: the function names in Task 1's Interfaces block match every
  call in Steps 4–7.
- Review Focus: each failure mode has either a behavioral test (`-SkipPrereqs`,
  existing pwsh tests) or a contract assertion (`-Verb RunAs`, `-NoExit`,
  `--backend=docker-vmm`, `Test-PendingReboot`, `Update-SessionPath`). Windows
  installer behavior itself cannot run on the Linux CI host; the plan states that
  limitation instead of pretending it is covered.
