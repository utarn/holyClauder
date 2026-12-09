# Windows prerequisite provisioning in setup.ps1

Date: 2026-12-06
Status: proposed

## Intent

A fresh Windows developer machine should go from the documented one-liner to the
HolyGravity terminal without a manual install of Git, Docker Desktop, or VS
Code. The script should trigger UAC once at the start and keep running in that
elevated terminal, so the three installers do not each prompt. A fresh Docker
Desktop install should use the container-optimized Docker VMM backend. An
existing install, including its backend, is left alone.

## Goals

- On Windows only, and before the clone/Compose flow, make sure Git for Windows,
  Docker Desktop, and VS Code are installed.
- Install Git and VS Code machine-wide ("for all users").
- Install Docker Desktop machine-wide with `--backend=docker-vmm` **only** when
  Docker Desktop is absent. If any Docker Desktop install exists, leave it and
  its backend untouched; any backend is accepted.
- Trigger UAC once by relaunching the whole script elevated. Installers and
  Compose then run in that elevated window with no further prompts.
- Keep `irm ... | iex` as the documented entry point.
- Re-running is idempotent: present tools are skipped.
- Add `-SkipPrereqs` / `HOLYGRAVITY_SETUP_PREREQS=0` for users who manage tools
  themselves.
- Leave Linux and macOS behavior unchanged.

## Non-goals

- Uninstalling Docker Desktop or switching an existing install's backend.
- Installing Docker Engine, WSL, or a Linux distribution; enabling Hyper-V.
- Rebooting Windows automatically.
- Windows on Arm. It is already out of scope for the project, and Docker VMM is
  x86_64-only.
- Changing the image, Compose files, or the `.env` contract.

## Anti-goals

- One UAC prompt per installer.
- Force-reinstalling an existing Docker Desktop just to change its backend.
- Hanging the run while waiting for a reboot.
- Writing installer downloads or generated files outside the checkout and the
  user's temp directory.

## Constraints

- PowerShell 5.1 compatible. The existing test asserts the script contains no
  `??`.
- `tests/setup_script.test.mjs` runs `setup.ps1` under `pwsh` on Linux with
  `-NoStart`; the Windows path must be gated on `$env:OS -eq 'Windows_NT'`.
- When piped through `iex`, `$PSCommandPath` is empty and the script block does
  not contain the whole file. Piped self-elevation must re-fetch the script from
  its source URL. File runs relaunch the file directly.
- Docker VMM requires the Windows Hypervisor Platform and Virtual Machine
  Platform features. The all-users installer enables them and may require a
  reboot. Firmware virtualization cannot be automated.
- Download sizes are large: Docker Desktop is roughly 600 MB, VS Code roughly
  280 MB, Git roughly 70 MB.
- Repo style: LF line endings, short output, no runtime dependency beyond what
  Windows and PowerShell already provide.

## Approaches

### Installer source

1. **Winget first, official-installer fallback (chosen).** `winget install
   --scope machine` handles versions and hashes, and the official installers are
   the fallback for machines without App Installer or when winget fails.
2. **Direct official installers only.** Deterministic and has no winget
   dependency, but the script owns latest-version resolution (Git needs the
   GitHub releases API).
3. **Winget only.** Least code, but a fresh or locked-down Windows image without
   App Installer cannot bootstrap.

### Elevation

1. **Relaunch the whole script elevated (chosen, per user).** One UAC prompt;
   installers and Compose run in one elevated window. Windows elevation keeps
   the same user identity, so the checkout is still owned by the invoking user.
2. Elevate only an installer child process, then continue unelevated. Cleaner
   isolation but more moving parts.
3. Require an already-elevated terminal and fail otherwise. Simplest, but the
   documented one-liner would need a separate "open PowerShell as
   administrator" step.

## Design

### Sequence

1. Parse flags and environment variables as today.
2. On Windows, when prerequisites are enabled, detect Git, Docker Desktop, and
   VS Code (table below).
3. If anything is missing and the session is not elevated, relaunch the script
   elevated and exit the non-elevated instance.
4. In the elevated instance, install the missing tools (winget, then direct
   download on failure).
5. If Docker Desktop was just installed and Windows reports a pending reboot,
   print the reboot instruction. With start requested, exit non-zero because the
   daemon cannot run yet. With `-NoStart`, finish the configuration-only run with
   a warning.
6. If Docker Desktop is installed but the daemon is not reachable and start is
   requested, start Docker Desktop and poll `docker info` for up to 180 seconds.
7. Continue the existing locate/clone/`.env`/bind-mounts/Compose sequence
   unchanged.

### Detection

| Tool | Considered present when |
| --- | --- |
| Git | `Get-Command git` succeeds, or `%ProgramFiles%\Git\cmd\git.exe` exists. |
| Docker Desktop | `%ProgramFiles%\Docker\Docker\Docker Desktop.exe` or `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe` exists, or the `com.docker.service` service exists. |
| VS Code | `Get-Command code` succeeds, or `%ProgramFiles%\Microsoft VS Code\Code.exe` exists. |

A present tool is never reinstalled, even if it was installed per-user. The
script only fills gaps.

### Installation

| Tool | winget | Direct fallback | Silent arguments |
| --- | --- | --- | --- |
| Git | `Git.Git --scope machine` | Latest `Git-*-64-bit.exe` from the GitHub releases API | `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-` |
| Docker Desktop | `Docker.DockerDesktop --scope machine` with `--custom "--accept-license --backend=docker-vmm --always-run-service"` | `https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe` | `install --quiet --accept-license --backend=docker-vmm --always-run-service` |
| VS Code | `Microsoft.VisualStudioCode --scope machine` | `https://update.code.visualstudio.com/latest/win32-x64/stable` (System setup) | `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS=!runcode` |

All winget calls use `--silent --accept-package-agreements
--accept-source-agreements --disable-interactivity`. Direct downloads go to a
new directory under `$env:TEMP`, are run with `Start-Process -Wait`, and are
removed afterward. After each install the script re-checks detection and fails
with the official URL if the tool is still missing.

Docker VMM is x86_64-only. On other architectures the installer is run without
`--backend=docker-vmm` and the script prints that the project does not support
that host.

### Elevation

- Admin check:
  `([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)`.
- File run: relaunch `powershell.exe -NoProfile -ExecutionPolicy Bypass -File
  $PSCommandPath` with the original arguments.
- Piped run: relaunch
  `powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "irm '<url>' | iex"`,
  where `<url>` is `HOLYGRAVITY_SETUP_SOURCE_URL` when set, otherwise
  `https://raw.githubusercontent.com/utarn/holygravity/<ref>/scripts/setup.ps1`.
- Use `Start-Process -Verb RunAs` and add `-NoExit` to the child so the elevated
  window stays open with the final URL and password. Do not use `-Wait`; the
  parent exits immediately after launch.
- Environment variables are inherited by the child. Arguments are quoted
  individually when forwarded.
- If the user cancels UAC, print that administrator rights are required to
  install the missing tools and exit non-zero.

### Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `HOLYGRAVITY_SETUP_PREREQS` / `-SkipPrereqs` | `1` / absent | `0` / present skips all Windows prerequisite work. |
| `HOLYGRAVITY_SETUP_SOURCE_URL` | canonical raw URL | URL used when a piped run self-elevates. |

### README and tests

- README: note that the Windows one-liner prompts for UAC once, installs the
  three tools for all users when missing, and uses Docker VMM only for a fresh
  Docker Desktop install. Document the opt-out.
- Platform matrix: keep Windows 11 x86_64; mention Docker VMM as the default for
  a fresh install.
- `tests/setup_script.test.mjs`: extend the `setup.ps1` contract test with
  `Start-Process`, `-Verb RunAs`, `docker-vmm`, `winget`, `-SkipPrereqs`, and
  `HOLYGRAVITY_SETUP_PREREQS`. The existing parser and behavioral tests must keep
  passing; they do not exercise the Windows path on Linux.

## Left to the builder

- Exact progress wording, keeping the existing `[holygravity-setup]` prefix.
- Whether to log winget/direct-install output to the console or only on failure.
- How long to keep the elevated window open after success (`-NoExit` is the
  simplest option).
- Exact reboot-pending keys checked; `Component Based Servicing\RebootPending`
  and `PendingFileRenameOperations` are sufficient for this purpose.
