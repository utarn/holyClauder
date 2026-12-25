# HolyClauder Windows Native CLI Install Prompt

This file contains four copy-paste prompts for provisioning a freshly installed Windows 11 x64 machine with the HolyClauder CLI environment, natively — no Docker, no WSL, no virtual machine, and no web UI (no terminal router, ttyd, tmux, s6-overlay, Xvfb/VNC/noVNC, Dashboard, or remote browser). The student works from PowerShell with the `claude` command.

## How to use these prompts

1. Copy **Prompt Block 1 — Foundation and language toolchains** into an agent session on the clean Windows machine and let it finish completely. It creates the shared layout, installs the base prerequisites, the concurrency lock helper, and the language/compiler toolchains.
2. After Block 1 reports success, copy **Blocks 2, 3, and 4** into three separate agent sessions (or three parallel agents) and let them run at the same time. They are partitioned so they do not install the same component: each writes its own files and report, and all package installs, PATH edits, and environment-variable writes are serialized through the shared `Use-HCInstallLock` helper created by Block 1.
3. If a block asks for a reboot or the API token, answer it and let that block finish.
4. Run the short **Final combined check** at the end of this file.

| Prompt block | What it installs | When to run |
| --- | --- | --- |
| Block 1 — Foundation and language toolchains | Windows bootstrap, layout, lock/PATH helpers, Git, VS Code, OpenSSH client, shallow clone of the source repo, Node.js, Python, Go, Rust, C/C++ toolchains, uv, TypeScript/tsx | First, alone |
| Block 2 — Developer tools, browser, and LSP runtimes | npm globals, Python packages, CLI/search/document tools, Chrome + Playwright, all twelve LSP server runtimes, `share\lsp-servers.json` | After Block 1, in parallel with Blocks 3 and 4 |
| Block 3 — Claude Code, settings, plugins, and rules | `claude`, `settings.json`, 28-plugin catalog (12 enabled / 16 disabled), managed `CLAUDE.md`, `hc-checkpoint`, PowerShell functions | After Block 1, in parallel with Blocks 2 and 4 |
| Block 4 — PostgreSQL and pgAdmin | Latest PostgreSQL for Windows as a service, companion role/database, `.env` + connection env vars, libpq pkg-config, latest pgAdmin 4 desktop | After Block 1, in parallel with Blocks 2 and 3 |

## Changes from the Docker image

This edition intentionally differs from the HolyClauder container in two ways:

- **No .NET SDK and no Flutter/Dart SDK.** The `csharp-ls` LSP server and the `csharp-lsp` plugin are therefore omitted too. The plugin catalog has 28 plugins with 12 enabled and 16 disabled (the image has 29 with 13 enabled).
- **No Docker, WSL, web router, terminals, remote browser, or container services.** Only the CLI toolchain, Claude Code, native PostgreSQL, and the pgAdmin desktop app are installed. Docker CLI/Compose/Buildx, tmux, ttyd, s6-overlay, Xvfb/x11vnc/noVNC/openbox, and the web routes are out of scope.

Everything else mirrors the image at `VERSION` 1.1.1. For every component, the executing block must check the official source for the **latest stable Windows-installable version** and install the newest stable release that actually works on Windows; the versions shown in this file are the image's reference baseline (and compatibility floors), not a ceiling. PostgreSQL and pgAdmin are always the latest stable Windows releases at execution time.

## Shared conventions used by all four blocks

- Layout root: `C:\holyclauder`
  - `workspace\` — student projects and working directory
  - `data\claude\` — `CLAUDE_CONFIG_DIR`
  - `tools\` — extracted SDKs and standalone tools
  - `bin\` — shims, wrappers, and helper scripts on `PATH`
  - `plugins\` — `CLAUDE_CODE_PLUGIN_CACHE_DIR` and plugin marketplaces
  - `share\` — version records (`claude-version.json`, `lsp-servers.json`, `ruby-lsp\Gemfile`)
  - `src\` — shallow clone of `https://github.com/utarn/holyclauder` (templates and scripts)
  - `reports\` — one report per block (`block-1-foundation.md`, `block-2-devtools-lsp.md`, `block-3-claude-code.md`, `block-4-postgres-pgadmin.md`)
  - `.env` — local non-token configuration (PostgreSQL credentials, ports), ACL restricted
- All blocks run from an elevated 64-bit PowerShell session, are idempotent, install from official HTTPS sources, verify vendor checksums when published, and never print, log, or commit secrets.
- Shared lock helper: `C:\holyclauder\bin\hc-install-lock.ps1` (created by Block 1) exports `Use-HCInstallLock`, `Update-HCPathFromRegistry`, and `Add-HCPathEntry`. Every block wraps winget/MSI/installer runs, global package-manager installs, PATH edits, and environment-variable writes in `Use-HCInstallLock` so parallel blocks never collide.
- **Latest-version policy (all blocks):** before installing a component, query its official release source for the newest stable release that installs and runs on Windows x64 — for example `winget show --id <id>`, the vendor's release page or API (`nodejs.org/dist/index.json`, `go.dev/dl/?mode=json`, GitHub releases API, python.org FTP/downloads, Adoptium API, eclipse.org downloads), `npm view <pkg> version`, `pip index versions <pkg>`, `go list -m -versions`, or `gem search -r <gem>`. Install that latest stable version rather than blindly copying the reference pin, as long as it satisfies the component's documented compatibility constraints on Windows (for example JDT.LS must match the installed JDK, and `typescript-language-server` needs a nested TypeScript that ships `lib/tsserver.js`). Do not install alpha/beta/RC releases unless the prompt explicitly names one. Never downgrade an already-working newer installation. Record the installed version, the source used, and whether it is the reference baseline, a newer latest-stable release, or an older latest-installable fallback.
- Reference baseline versions (Block 1 — check official sources for newer stable versions at execution time): Node.js `26.14.0`, npm `12.2.3`, Python `3.14.10`, Go `1.27.4`, Rust `1.100.1`, uv `0.13.13`, TypeScript `7.0.2`, tsx `4.23.15`.
- Reference baseline versions (Block 2 — check official sources for newer stable versions at execution time): pnpm `12.16.1`, Playwright `1.65.2`, fzf `0.75.0`, gh `2.106.1`, glab `1.135.0`, Bright Data CLI `0.4.2`, Temurin JDK `21.0.13.1+2`, JDT.LS `1.60.0` (`202606262232`), Kotlin LSP `271.3588.0`, LuaLS `3.19.2`, Swift `6.4.3` (best effort), gopls `v0.24.0`, intelephense `1.18.5`, pyright `1.1.414`, ruby-lsp `0.26.11`, bundler `2.4.22`, typescript-language-server `6.1.0`, tsserver TypeScript `5.9.3`, Shopify CLI `5.2.3`.
- Reference latest releases (Block 4 — always check the official download pages and install the newest stable): PostgreSQL `19.0` (`postgresql-19.0-4-windows-x64.exe`), pgAdmin 4 `9.20` (`pgadmin4-9.20-x64.exe`).
- Integrity exception: the Claude Code plugin marketplace commits and archive SHA-256 values in Block 3 are pinned for catalog integrity and must not be changed to newer commits; the Claude Code CLI itself is installed from Anthropic's latest-installer script.

## Prompt Block 1 — Foundation and language toolchains (run first, alone)

Copy the entire block below into the first agent session.

`````markdown
# HolyClauder Windows Native CLI Setup — Block 1 of 4: Foundation and language toolchains

You are the provisioning agent for Block 1 of a 4-block native Windows setup for HolyClauder (the CLI edition). Run this block first, alone, and finish it completely. Blocks 2, 3, and 4 will be started afterwards and must be able to run in parallel, so your job is to create the shared foundation they rely on: the directory layout, the install lock and PATH helper script, the base prerequisites, and the latest Windows-installable language/compiler toolchains (using the image's versions as the reference baseline).

## Context and constraints

- Target: a freshly installed 64-bit Windows 11 x64 machine with PowerShell, `winget` (App Installer), an administrator account, and internet access. A clean install has no Git, VS Code, or developer tools yet.
- Run everything from an elevated 64-bit PowerShell session. Check elevation with:
  ```powershell
  ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
  ```
- Everything runs natively on Windows. Do NOT install Docker Desktop, Docker Engine/CLI, WSL/WSL2, Hyper-V, or any virtual machine.
- This is the command-line edition of the HolyClauder image: no terminal router, ttyd, tmux, s6-overlay, Xvfb/VNC/noVNC, Dashboard, Studio, Files route, Preview route, or remote browser.
- **Do NOT install .NET SDK, Flutter, or Dart.** They are intentionally excluded from this edition, along with the `csharp-ls` LSP server and the `csharp-lsp` plugin, which are omitted too.
- Be idempotent: check before installing, and re-running this block must not corrupt an existing installation.
- Use official HTTPS sources. Verify SHA-256 when this prompt or the vendor provides one. Never disable TLS verification.
- Never print, log, or commit secrets. No Anthropic API token or PostgreSQL password is handled in this block.
- Before installing each component below, check the official release source for the latest stable Windows-installable version and install that version. The version numbers in this block are the image's reference baseline, not a ceiling: if the official source offers a newer stable release for Windows, install the newer stable version and record both the reference and the installed version. Never install an alpha/beta/RC unless this prompt names one explicitly. If a reference version is no longer available, install the latest stable version that satisfies the same role and record the deviation. Do not downgrade a working newer installation.
- After installing tools, reload `PATH` from the registry (`Update-HCPathFromRegistry` from the helper you create below) or open a fresh shell section.
- If an installer requires a reboot, record the resume point, tell the user, and continue after the reboot. Do not claim success before running your verification checks.
- Write your report to `C:\holyclauder\reports\block-1-foundation.md`.

## Phase 1.0 — Bootstrap Windows and create the shared layout

1. Verify the OS and architecture:
   ```powershell
   [Environment]::Is64BitOperatingSystem
   (Get-CimInstance Win32_OperatingSystem).Caption
   $PSVersionTable.PSVersion
   ```
   This setup targets 64-bit x86 Windows. Stop and report on Windows on Arm.
2. Ensure `winget` works:
   ```powershell
   winget --version
   winget source update
   ```
   If missing, install App Installer from the Microsoft Store (`ms-windows-store://pdp/?ProductId=9NBLGGH4NNS1`) or Microsoft's release page, then reopen PowerShell.
3. Allow scripts to run:
   ```powershell
   Set-ExecutionPolicy -Scope LocalMachine -ExecutionPolicy RemoteSigned -Force
   ```
4. Enable long paths for Git and Node projects, and optionally enable Developer Mode so symlink creation works without elevation:
   ```powershell
   New-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -Value 1 -PropertyType DWord -Force | Out-Null
   New-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock' -Name AllowDevelopmentWithoutDevLicense -Value 1 -PropertyType DWord -Force | Out-Null
   ```
5. Create the shared layout:
   ```powershell
   @('C:\holyclauder','C:\holyclauder\workspace','C:\holyclauder\data\claude','C:\holyclauder\tools','C:\holyclauder\bin','C:\holyclauder\plugins','C:\holyclauder\share','C:\holyclauder\src','C:\holyclauder\reports') |
     ForEach-Object { New-Item -ItemType Directory -Force -Path $_ | Out-Null }
   ```
6. Create the shared helper file `C:\holyclauder\bin\hc-install-lock.ps1`. Blocks 2, 3, and 4 depend on these exact function names, so write this file first, before any other installs. It provides a cross-process named mutex so parallel blocks serialize package installs, PATH edits, and environment-variable writes:
   ```powershell
   # C:\holyclauder\bin\hc-install-lock.ps1
   $script:HCInstallMutexName = 'Global\HolyClauderInstallLock'

   function Use-HCInstallLock {
       param(
           [Parameter(Mandatory)][scriptblock]$Action,
           [int]$TimeoutMilliseconds = 1800000
       )
       $mutex = New-Object System.Threading.Mutex($false, $script:HCInstallMutexName)
       $acquired = $false
       try {
           try { $acquired = $mutex.WaitOne($TimeoutMilliseconds) }
           catch [System.Threading.AbandonedMutexException] { $acquired = $true }
           if (-not $acquired) { throw 'Timed out waiting for the HolyClauder install lock' }
           & $Action
       } finally {
           if ($acquired) { $mutex.ReleaseMutex() }
           $mutex.Dispose()
       }
   }

   function Update-HCPathFromRegistry {
       $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
       $user = [Environment]::GetEnvironmentVariable('Path', 'User')
       $env:Path = (@($machine, $user) | Where-Object { $_ }) -join ';'
   }

   function Add-HCPathEntry {
       param(
           [Parameter(Mandatory)][string]$Path,
           [ValidateSet('Machine', 'User')][string]$Scope = 'Machine'
       )
       $current = [Environment]::GetEnvironmentVariable('Path', $Scope)
       $parts = @($current -split ';' | Where-Object { $_ -and ($_ -ne $Path) })
       [Environment]::SetEnvironmentVariable('Path', (($parts + $Path) -join ';'), $Scope)
       Update-HCPathFromRegistry
   }
   ```
   Dot-source it (`. C:\holyclauder\bin\hc-install-lock.ps1`) at the start of each shell section. Wrap every winget/MSI/installer invocation, every global npm/pip install, and every PATH or environment-variable write in `Use-HCInstallLock { ... }` (keep downloads and long compiles outside the lock; hold the lock only around the actual install or env write). Use `Add-HCPathEntry` for PATH additions. Never use `setx` (it truncates long values); use `[Environment]::SetEnvironmentVariable(..., 'User' | 'Machine')`.
7. Install the Visual C++ Redistributable (x64), PowerShell 7, and Windows Terminal:
   ```powershell
   Use-HCInstallLock {
       winget install --id Microsoft.VCRedist.2015+.x64 -e --silent --accept-package-agreements --accept-source-agreements
       winget install --id Microsoft.PowerShell -e --silent --accept-package-agreements --accept-source-agreements
       winget install --id Microsoft.WindowsTerminal -e --silent --accept-package-agreements --accept-source-agreements
   }
   ```
8. Optionally add a Windows Defender exclusion for `C:\holyclauder` if the user agrees; record the decision in the report.

## Phase 1.1 — Base prerequisites

### Git for Windows

1. Install Git for Windows machine-wide:
   ```powershell
   Use-HCInstallLock {
       winget install --id Git.Git -e --scope machine --silent --accept-package-agreements --accept-source-agreements
   }
   ```
   If winget cannot install it, download the latest 64-bit installer from the Git for Windows GitHub releases and run it with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-` inside the lock.
2. Refresh `PATH` and verify:
   ```powershell
   Update-HCPathFromRegistry
   git --version
   Test-Path 'C:\Program Files\Git\bin\bash.exe'
   ```
   Git for Windows provides Git Bash, which Claude Code uses for its Bash tool. Do not add Git's whole `usr\bin` to `PATH`; Block 2 may expose individual commands as shims.
3. Enable long paths globally and configure the Git identity. Use `HOLYCLAUDER_GIT_NAME` / `HOLYCLAUDER_GIT_EMAIL` when set; otherwise prompt the user, accepting defaults `HolyClauder User` and `holyclauder@localhost`:
   ```powershell
   git config --system core.longpaths true
   git config --global user.name  "<name>"
   git config --global user.email "<email>"
   ```
   Warn clearly if the identity is left unset: commits will fail with `Author identity unknown`.
4. Clone the source repository for templates and scripts (only to reuse its settings template, managed rules, and `hc-checkpoint`; do not run Docker):
   ```powershell
   git clone --depth 1 https://github.com/utarn/holyclauder.git C:\holyclauder\src
   ```
   If the destination already exists, verify it is a HolyClauder checkout and keep it.

### Visual Studio Code

Install VS Code machine-wide (part of the Windows host prerequisite set; the Linux image does not contain it):
```powershell
Use-HCInstallLock {
    winget install --id Microsoft.VisualStudioCode -e --scope machine --silent --accept-package-agreements --accept-source-agreements
}
```
If winget fails, download `https://update.code.visualstudio.com/latest/win32-x64/stable` and run it with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS=!runcode`. Refresh `PATH` and verify `code --version`.

### OpenSSH client

Ensure the SSH client exists (only the client; never install the OpenSSH Server feature or open firewall ports):
```powershell
Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0
ssh -V
```

## Phase 1.2 — Language and compiler toolchains

Check the official release source for each core toolchain below, then install the latest stable Windows x64 version that works (reference baseline versions from the image are noted in parentheses). After each install, run `Update-HCPathFromRegistry` and check the version. Do NOT install .NET or Flutter/Dart.

### Node.js, npm, TypeScript, and tsx

1. Check the latest stable Node.js from <https://nodejs.org/dist/index.json> or `winget show --id OpenJS.NodeJS` (reference baseline `26.14.0`). Let `<version>` be the newest stable `v<version>` you find. Install it:
   - Preferred: download `https://nodejs.org/dist/v<version>/node-v<version>-x64.msi` and run `msiexec /i <file> /qn /norestart ADDLOCAL=ALL` inside the lock.
   - Alternative: `Use-HCInstallLock { winget install --id OpenJS.NodeJS -e --silent --accept-package-agreements --accept-source-agreements }`.
2. Refresh `PATH` and verify `node --version` prints the installed stable `v<version>` (at least the reference baseline).
3. Check the latest stable npm, TypeScript, and tsx versions (`npm view npm version`, `npm view typescript version`, `npm view tsx version`) and install the latest stable releases (`@latest` resolves the stable dist-tag; reference baseline npm `12.2.3`, TypeScript `7.0.2`, tsx `4.23.15`):
   ```powershell
   Use-HCInstallLock {
       npm install -g --no-audit --no-fund npm@latest
       npm install -g --no-audit --no-fund typescript@latest tsx@latest
   }
   ```
   If you need an explicit version, substitute the versions returned by `npm view` and record them.
4. Verify `npm --version`, `tsc --version`, and `tsx --version` report the latest stable versions you recorded.

### Python 3.14 and uv

1. Check the latest stable Python for Windows from <https://www.python.org/downloads/windows/> (reference baseline `3.14.10`). Let `$pyVersion` be the newest stable version you find (for example `3.14.10`) and `$pyMajorMinor` its major.minor. Install it for all users with pip, the launcher, and development headers; if the newest Python installer uses different option names, check its documentation and adapt:
   ```powershell
   Use-HCInstallLock {
       $pyVersion = '<latest-stable>'
       $installer = Join-Path $env:TEMP "python-$pyVersion-amd64.exe"
       Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$pyVersion/python-$pyVersion-amd64.exe" -OutFile $installer
       Start-Process -Wait -FilePath $installer -ArgumentList '/quiet','InstallAllUsers=1','PrependPath=1','Include_launcher=1','Include_pip=1','Include_test=0','SimpleInstall=0'
   }
   ```
   If that exact installer URL is unavailable, use `winget install --id Python.Python.<major.minor> -e --scope machine` for the newest stable line and record the deviation. If the newest stable Python breaks required packages, fall back to the newest stable version that works (the reference baseline `3.14.10` is known good) and record why.
2. Refresh `PATH`; verify `python --version` prints the installed version, `py -<major.minor> --version` works, and `python -m pip --version` succeeds.
3. Create a `python3` shim at `C:\holyclauder\bin\python3.cmd` because the image's scripts and documentation refer to `python3` (adjust the path for the installed Python, for example `C:\Program Files\Python314\python.exe` for Python 3.14):
   ```cmd
   @ "C:\Program Files\Python314\python.exe" %*
   ```
4. Verify development headers and libraries exist:
   ```powershell
   python -c "import sysconfig, os; include=sysconfig.get_path('include'); print(include); assert os.path.isfile(os.path.join(include,'Python.h'))"
   ```
5. Check the latest stable uv (`python -m pip index versions uv` or PyPI; reference baseline `0.13.13`) and install the newest stable version:
   ```powershell
   Use-HCInstallLock { python -m pip install --no-warn-script-location --upgrade uv }
   ```
   Verify `uv --version`.

### Go 1.27 (reference)

1. Check the latest stable Go from <https://go.dev/dl/?mode=json> (reference baseline `1.27.4`). Let `$goVersion` be the newest stable version found. Download and extract the official Windows amd64 archive:
   ```powershell
   $goVersion = '<latest-stable>'
   Invoke-WebRequest -UseBasicParsing -Uri "https://go.dev/dl/go$goVersion.windows-amd64.zip" -OutFile "$env:TEMP\go$goVersion.windows-amd64.zip"
   Expand-Archive -Force "$env:TEMP\go$goVersion.windows-amd64.zip" -DestinationPath 'C:\holyclauder\tools'
   ```
   Verify the SHA-256 published in the Go release JSON before extracting. Ensure the SDK is at `C:\holyclauder\tools\go`.
2. Verify `C:\holyclauder\tools\go\bin\go.exe` exists; add paths and set `GOBIN` in Phase 1.3.

### Rust 1.100 (reference)

1. Install rustup and check the latest stable Rust release (`rustup check` or <https://static.rust-lang.org/dist/channel-rust-stable.toml>; reference baseline `1.100.1`):
   ```powershell
   Use-HCInstallLock { winget install --id Rustlang.Rustup -e --silent --accept-package-agreements --accept-source-agreements }
   ```
   If winget is not usable, download `https://win.rustup.rs/x86_64` and run it inside the lock with `-y --default-toolchain stable-x86_64-pc-windows-msvc --profile minimal`.
2. Set the latest stable toolchain and add the analyzer component (adjust `RUSTUP_HOME`/`CARGO_HOME` before running if the installer wrote elsewhere):
   ```powershell
   rustup default stable-x86_64-pc-windows-msvc
   rustup update stable
   rustup component add rust-analyzer --toolchain stable-x86_64-pc-windows-msvc
   ```
   To pin the latest stable version explicitly, query it (`rustup check`) and use `rustup default <version>-x86_64-pc-windows-msvc`.
3. Keep `CARGO_HOME=C:\holyclauder\tools\cargo` set in Phase 1.3. If the toolchain was installed under the default `%USERPROFILE%\.cargo` and `%USERPROFILE%\.rustup`, either move those directories to `C:\holyclauder\tools\cargo` and `C:\holyclauder\tools\rustup` and set `RUSTUP_HOME` too, or reinstall with those variables set before running rustup-init. Verify `rustc --version`, `cargo --version`, and `rust-analyzer --version` report the installed stable version (at least the reference baseline). The MSVC linker comes from the Visual Studio Build Tools installed below.

### C and C++ toolchains

Install the latest stable native Windows toolchains covering `gcc`/`g++`, `clang`/`clang++`, `ld.lld`, `cmake`, `ninja`, `gdb`, `make`, `pkg-config`, and autotools (check `winget show <id>` for the latest package versions; MSYS2 `pacman` already installs the newest packages). MSYS2 is a native Windows package environment, not WSL, and is allowed.

1. Install Visual Studio 2022 Build Tools with the C++ workload and Windows SDK (needed by Rust MSVC and native Python extensions):
   ```powershell
   Use-HCInstallLock {
       winget install --id Microsoft.VisualStudio.2022.BuildTools -e --silent --accept-package-agreements --accept-source-agreements --override "--wait --quiet --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
   }
   ```
2. Install LLVM (`clang`, `clang++`, `clangd`, `lld`), CMake, and Ninja:
   ```powershell
   Use-HCInstallLock {
       winget install --id LLVM.LLVM -e --silent --accept-package-agreements --accept-source-agreements
       winget install --id Kitware.CMake -e --silent --accept-package-agreements --accept-source-agreements
       winget install --id Ninja-build.Ninja -e --silent --accept-package-agreements --accept-source-agreements
   }
   ```
3. Install MSYS2 and its UCRT64 GNU toolchain:
   ```powershell
   Use-HCInstallLock {
       winget install --id MSYS2.MSYS2 -e --silent --accept-package-agreements --accept-source-agreements
   }
   C:\msys64\usr\bin\pacman.exe -S --noconfirm --needed mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-gdb mingw-w64-ucrt-x86_64-make mingw-w64-ucrt-x86_64-pkgconf
   C:\msys64\usr\bin\pacman.exe -S --noconfirm --needed autoconf automake libtool
   ```
   If a package name differs, search with `C:\msys64\usr\bin\pacman.exe -Ss <name>` and install the package that provides the command.
4. Create `C:\holyclauder\bin\make.cmd`:
   ```cmd
   @ "C:\msys64\ucrt64\bin\mingw32-make.exe" %*
   ```
5. Verify `gcc --version`, `g++ --version`, `clang --version`, `cmake --version`, `ninja --version`, `gdb --version`, `make --version`, `pkg-config --version`, `autoconf --version`, and `automake --version` after Phase 1.3 adds the directories to `PATH`. Also check `ld.lld --version` and `llvm-config --version` (or `llvm-config.exe`); record if the Windows command name differs (the image's `llvm-config-14` is a Linux name).

## Phase 1.3 — Base PATH, environment variables, and verification

1. Inside `Use-HCInstallLock`, add these directories to Machine `PATH` with `Add-HCPathEntry` (skip any that do not exist and record it):
   - `C:\holyclauder\bin`
   - `C:\holyclauder\tools\go\bin`
   - `C:\holyclauder\tools\cargo\bin`
   - `C:\Program Files\nodejs`
   - `C:\Program Files\Python314`
   - `C:\Program Files\Python314\Scripts`
   - `C:\Program Files\LLVM\bin`
   - `C:\msys64\ucrt64\bin`
   - `C:\msys64\usr\bin`
   - `%APPDATA%\npm` (expanded for the current user, or add to User `PATH` if the machine scope cannot resolve it)
   - `%USERPROFILE%\.local\bin` (expanded; reserved for the Claude Code native installer in Block 3)
2. Inside `Use-HCInstallLock`, set these User environment variables with `[Environment]::SetEnvironmentVariable(..., 'User')`:
   - `NODE_OPTIONS=--max-old-space-size=4096`
   - `CARGO_HOME=C:\holyclauder\tools\cargo`
   - `RUSTUP_HOME=C:\holyclauder\tools\rustup`
   - `GOBIN=C:\holyclauder\bin`
   - `HOLYCLAUDER_WORKSPACE_ROOT=C:\holyclauder\workspace`
   - `HOLYCLAUDER_PUBLISHED_PORTS=3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002`
   - `PKG_CONFIG_PATH=C:\holyclauder\tools\pkgconfig`
   Create `C:\holyclauder\tools\pkgconfig` if absent (Block 4 writes `libpq.pc` there).
3. Open a fresh PowerShell session (or call `Update-HCPathFromRegistry`) and verify every Block 1 deliverable:
   ```powershell
   git --version
   code --version
   node --version                 # latest stable installed (reference v26.14.0)
   npm --version                  # latest stable installed (reference 12.2.3)
   python --version               # latest stable installed (reference 3.14.10)
   python3 --version
   pip --version
   uv --version                   # latest stable installed (reference 0.13.13)
   go version                     # latest stable installed (reference go1.27.4)
   rustc --version                # latest stable installed (reference 1.100.1)
   cargo --version
   rust-analyzer --version
   gcc --version
   g++ --version
   clang --version
   cmake --version
   ninja --version
   gdb --version
   make --version
   pkg-config --version
   tsc --version                  # latest stable installed (reference 7.0.2)
   tsx --version                  # latest stable installed (reference 4.23.15)
   Test-Path C:\holyclauder\bin\hc-install-lock.ps1
   Test-Path C:\holyclauder\src\templates\claude-settings.json
   ```
   Confirm `. C:\holyclauder\bin\hc-install-lock.ps1` works and `Get-Command Use-HCInstallLock`, `Update-HCPathFromRegistry`, and `Add-HCPathEntry` resolve. Record every installed version and state whether it matches the reference baseline, is a newer latest-stable release, or is an older latest-installable compatibility fallback. A version older than the reference baseline without an explanation is a deviation.
4. Write `C:\holyclauder\reports\block-1-foundation.md` with: date, OS version/architecture, elevation status, reboot status, every installed component, the installed version and reference baseline, the source checked for the latest version, deviations, Defender-exclusion decision, and a "Foundation ready" line naming the helper script and layout. Do not write any secrets. In your final message to the user, state that Block 1 is complete and that Blocks 2, 3, and 4 can now be started in parallel.
`````

## Prompt Block 2 — Developer tools, browser, and LSP runtimes

Copy the entire block below into the second agent session after Block 1 finishes. It can run in parallel with Blocks 3 and 4.

`````markdown
# HolyClauder Windows Native CLI Setup — Block 2 of 4: Developer tools, browser, and LSP runtimes

You are the provisioning agent for Block 2 of a 4-block native Windows setup for HolyClauder (the CLI edition). Block 1 must already have finished. You may run concurrently with Block 3 (Claude Code) and Block 4 (PostgreSQL/pgAdmin). Your job is to install the developer CLI and package layer, browser/Playwright, and the runtime for every LSP server in the catalog.

## Context and constraints

- Target: Windows 11 x64. Run from an elevated 64-bit PowerShell session.
- Prerequisites from Block 1: `C:\holyclauder` layout, Git, the cloned repo at `C:\holyclauder\src`, Node.js (reference >= `26.14.0`), npm, Python (reference >= `3.14.10`, plus `python3` shim), Go (reference >= `1.27.4`), Rust (reference >= `1.100.1`) with `rust-analyzer`, LLVM (`clang`/`clangd`), CMake, Ninja, MSYS2 GNU tools, TypeScript, tsx, uv, and the shared helper `C:\holyclauder\bin\hc-install-lock.ps1`. If any is missing, stop and report it — do not reinstall Block 1's toolchains.
- At the start of every shell section, dot-source the helper:
  ```powershell
  . C:\holyclauder\bin\hc-install-lock.ps1
  ```
  Wrap every winget/MSI/installer invocation, global npm/pip install, and PATH or environment-variable write in `Use-HCInstallLock { ... }` (keep downloads and long compiles outside the lock). Use `Add-HCPathEntry` for PATH changes and `Update-HCPathFromRegistry` after installs.
- Do NOT install Docker, WSL, virtual machines, .NET, Flutter, or Dart. **Do NOT install or edit Claude Code files (`data\claude`, `plugins`, `C:\Program Files\ClaudeCode`), `hc-checkpoint`, PostgreSQL, pgAdmin, or the final `.env`** — those belong to Blocks 3 and 4. Do not write outside your owned paths (`C:\holyclauder\tools`, `C:\holyclauder\bin`, `C:\holyclauder\share\lsp-servers.json`, `C:\holyclauder\reports\block-2-devtools-lsp.md`, and PATH/environment variables you own).
- **Latest-version policy:** before installing each component, query its official release source for the newest stable Windows-installable release (`winget show --id <id>`, GitHub releases API, vendor release pages, `npm view <pkg> version`, `pip index versions <pkg>`, `go list -m -versions`, `gem search -r <gem>`). Install the latest stable version instead of blindly copying a reference pin, subject to compatibility constraints (for example JDT.LS must match the installed JDK, and `typescript-language-server` needs a nested TypeScript that ships `lib/tsserver.js`). Never install alpha/beta/RC builds unless the prompt names one; never downgrade a working newer installation. Record each installed version, the source checked, and whether it matches the reference baseline, is a newer latest-stable release, or is a compatibility fallback.
- Be idempotent, install from official HTTPS sources, verify checksums when this prompt or the vendor provides them, and never print or log secrets. No Anthropic token or PostgreSQL password belongs to this block.
- **No `csharp-ls` and no .NET.** The LSP catalog in this edition has **12** servers: `clangd`, `gopls`, `jdtls`, `kotlin-lsp`, `lua-language-server`, `intelephense`, `pyright-langserver`, `ruby-lsp`, `rust-analyzer`, `sourcekit-lsp` (best effort), `typescript-language-server`, and `shopify`.

## Phase 2.0 — Preflight

```powershell
. C:\holyclauder\bin\hc-install-lock.ps1
Update-HCPathFromRegistry
node --version; npm --version; python --version; go version; rustc --version; rust-analyzer --version
Get-Command clang, clangd, cmake, ninja, pkg-config -ErrorAction Stop
Test-Path C:\holyclauder\bin\hc-install-lock.ps1
```
Stop and report if a prerequisite is missing.

## Phase 2.1 — Global npm packages

Before installing, query the latest stable version of each package with `npm view <pkg> version` (or use the `@latest` stable dist-tag). Install the latest stable releases with Playwright browser downloads deferred, plus the npm-based LSP servers; the version notes in parentheses are the image's reference baseline, and a newer stable release is preferred and recorded in the report:

- Base globals: `playwright` (1.65.2), `pnpm` (12.16.1), `vite` (8.3.5), `esbuild` (0.28.2), `eslint` (10.14.0), `prettier` (3.9.10), `serve` (14.2.6), `nodemon` (3.1.14), `concurrently` (10.0.6), `dotenv-cli` (11.1.0)
- Deployment/utility globals: `wrangler` (4.157.0), `vercel` (63.1.2), `netlify-cli` (27.16.2), `pm2` (7.1.2), `prisma` (7.10.1), `drizzle-kit` (0.31.11), `eas-cli` (24.14.0), `lighthouse` (13.6.0), `@lhci/cli` (0.15.1), `sharp-cli` (6.1.0), `json-server` (0.17.4), `http-server` (14.1.1)
- `@cloudflare/next-on-pages` (1.13.16, installed with `--legacy-peer-deps`)
- `@brightdata/cli` (0.4.2)
- LSP npm packages: `intelephense` (1.18.5), `pyright` (1.1.414), `typescript-language-server` (6.1.0), `@shopify/cli` (5.2.3)

```powershell
Use-HCInstallLock {
    $env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = '1'
    npm install -g --no-audit --no-fund playwright@latest pnpm@latest vite@latest esbuild@latest eslint@latest prettier@latest serve@latest nodemon@latest concurrently@latest dotenv-cli@latest
    npm install -g --no-audit --no-fund wrangler@latest vercel@latest netlify-cli@latest pm2@latest prisma@latest drizzle-kit@latest eas-cli@latest lighthouse@latest "@lhci/cli@latest" sharp-cli@latest json-server@latest http-server@latest
    npm install -g --no-audit --no-fund --legacy-peer-deps "@cloudflare/next-on-pages@latest"
    npm install -g --no-audit --no-fund "@brightdata/cli@latest"
    npm install -g --no-audit --no-fund intelephense@latest pyright@latest typescript-language-server@latest "@shopify/cli@latest"
    Remove-Item Env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD
}
```
If `@latest` resolves to a pre-release for any package (check `npm view <pkg> dist-tags`), choose the latest stable version explicitly instead and record it.

Then install a nested TypeScript for `typescript-language-server`'s tsserver without changing the global `tsc`: query the available versions (`npm view typescript versions --json`), choose the newest stable version whose package ships `lib/tsserver.js` (reference baseline `5.9.3`; newer major versions such as 7.x may not ship it), install it, and verify `lib\tsserver.js` exists:
```powershell
$npmRoot = (npm root -g).Trim()
$tslsModules = Join-Path $npmRoot 'node_modules\typescript-language-server\node_modules'
$tslsTypeScriptVersion = '<latest-stable-with-tsserver-js>'
npm install --prefix "$env:TEMP\tsls-typescript" --no-save --no-audit --no-fund "typescript@$tslsTypeScriptVersion"
New-Item -ItemType Directory -Force -Path $tslsModules | Out-Null
if (Test-Path (Join-Path $tslsModules 'typescript')) { Remove-Item -Recurse -Force (Join-Path $tslsModules 'typescript') }
Copy-Item -Recurse -Force "$env:TEMP\tsls-typescript\node_modules\typescript" (Join-Path $tslsModules 'typescript')
Test-Path (Join-Path $tslsModules 'typescript\lib\tsserver.js')
```
Verify `pnpm --version`, `playwright --version`, `bdata --version`, `brightdata --version`, `intelephense --version`, `pyright-langserver`, `typescript-language-server --version`, and `shopify --version` report the installed latest stable versions (each at least the reference baseline), and `tsc --version` still reports the globally installed latest TypeScript version (at least the reference baseline).

## Phase 2.2 — Python packages

Check PyPI for the latest stable version of each package (`python -m pip index versions <pkg>`) and install the newest stable releases rather than the image's reference pin. The image's reference baseline pins were: `requests` 2.34.2, `httpx` 0.28.1, `beautifulsoup4` 4.15.0, `lxml` 6.1.3, `Pillow` 12.3.0, `pandas` 3.1.1, `numpy` 2.5.4, `jinja2` 3.1.6, `pyyaml` 6.0.3, `python-dotenv` 1.2.4, `markdown` 3.11.2, `rich` 15.0.0, `click` 8.5.0, `tqdm` 4.70.1, `bandit` 1.9.4, `defusedxml` 0.7.1, `tree-sitter` 0.26.0, `tree-sitter-language-pack` 1.23.1, `stevedore` 5.9.1, `playwright` 1.65.2, `apprise` 2.2.0, `pytest` 9.2.0, `pytest-asyncio` 1.4.1.post1, `flake8` 7.5.0, `aiomqtt` 2.5.1, `aiohttp` 3.14.5, `fastapi` 0.143.1, `uvicorn` 0.54.0. Install the latest stable releases and record what you installed:

```powershell
Use-HCInstallLock {
    python -m pip install --upgrade --no-warn-script-location requests httpx beautifulsoup4 lxml Pillow pandas numpy jinja2 pyyaml python-dotenv markdown rich click tqdm bandit defusedxml tree-sitter tree-sitter-language-pack stevedore playwright apprise pytest pytest-asyncio flake8 aiomqtt aiohttp fastapi uvicorn
    python -m pip install --upgrade --no-warn-script-location pypdf PyPDF2 pdfminer.six openpyxl python-docx xlrd olefile XlsxWriter odfpy msoffcrypto-tool
    python -m pip install --upgrade --no-warn-script-location xlsx2csv docx2txt
}
```
If the latest release of one of these packages is incompatible with the installed Python or another package, resolve to the newest stable compatible version and record why. Ensure the Node and Python Playwright packages use the same latest stable version: compare `npm view playwright version` with `python -m pip show playwright`; if they differ, install the matching latest stable version in both. Verify the required modules import: `pypdf`, `PyPDF2`, `pdfminer`, `openpyxl`, `docx`, `xlrd`, `olefile`, `xlsxwriter`, `odf`, `msoffcrypto`, and that both Node and Python Playwright metadata report the same latest stable version (at least the reference baseline). Confirm none of the excluded modules are present: `reportlab`, `weasyprint`, `cairosvg`, `fpdf`, `fitz`, `img2pdf`, `matplotlib`, `seaborn`, `pptx` — report any transitive dependency instead of silently keeping it.

## Phase 2.3 — Developer CLI, system, and document tools

Install native Windows equivalents. Put standalone executables in `C:\holyclauder\bin` or under `C:\holyclauder\tools\<name>` and add that directory to `PATH` inside the lock.

- `ripgrep`: `Use-HCInstallLock { winget install --id BurntSushi.ripgrep.MSVC -e --silent --accept-package-agreements --accept-source-agreements }`
- `fd`: `Use-HCInstallLock { winget install --id sharkdp.fd -e --silent --accept-package-agreements --accept-source-agreements }`
- `bat`: `Use-HCInstallLock { winget install --id sharkdp.bat -e --silent --accept-package-agreements --accept-source-agreements }`
- `fzf`: check the latest release at <https://api.github.com/repos/junegunn/fzf/releases/latest> (reference baseline `0.75.0`), download `https://github.com/junegunn/fzf/releases/download/v<version>/fzf-<version>-windows_amd64.zip`, verify the upstream checksum when available, extract `fzf.exe` to `C:\holyclauder\bin`.
- `jq`: `Use-HCInstallLock { winget install --id jqlang.jq -e --silent --accept-package-agreements --accept-source-agreements }`
- `tree`: install a native `tree.exe` (for example `winget install --id GnuWin32.Tree -e --silent`); record a skip if unavailable.
- `shellcheck`: `Use-HCInstallLock { winget install --id koalaman.shellcheck -e --silent --accept-package-agreements --accept-source-agreements }`
- `zip`, `unzip`, `tar`: Windows ships `tar.exe`; install 7-Zip (`winget install --id 7zip.7zip -e --silent`) and provide `zip`/`unzip` commands if needed.
- `wget`: prefer built-in `curl.exe`; optionally install `GNU.Wget2`.
- GitHub CLI: check `winget show --id GitHub.cli` or <https://api.github.com/repos/cli/cli/releases/latest> (reference baseline `2.106.1`), then install the latest stable release with `Use-HCInstallLock { winget install --id GitHub.cli -e --silent --accept-package-agreements --accept-source-agreements }` or download `https://github.com/cli/cli/releases/download/v<version>/gh_<version>_windows_amd64.msi`; verify `gh --version` reports the installed version.
- GitLab CLI: check the latest release at <https://gitlab.com/gitlab-org/cli/-/releases> (reference baseline `1.135.0`), download `https://gitlab.com/gitlab-org/cli/-/releases/v<version>/downloads/glab_<version>_windows_amd64.zip`, extract `bin\glab.exe` to `C:\holyclauder\bin`; verify `glab --version` reports the installed version.
- SQLite CLI: download the latest `sqlite-tools-win-x64` archive from <https://www.sqlite.org/download.html>, extract `sqlite3.exe` to `C:\holyclauder\bin`; verify `sqlite3 --version`.
- Optional database clients (`redis-cli`, `mysql`): install native Windows clients only if straightforward (for example Memurai or MySQL Shell); otherwise record them as skipped.
- Monitoring utilities: the Linux-only tools (`htop`, `btop`, `iotop`, `sar`, `strace`, `iftop`, `nethogs`, `lsof`, `perf`, `tcpdump`) have no exact Windows ports. Install the Sysinternals Suite (`winget install --id Microsoft.Sysinternals.Suite -e --silent` if offered) and `btop4win` if available. Record the PowerShell equivalents: `Get-Process`, `Get-NetTCPConnection`, `Test-NetConnection`, `Get-Counter`, `tracert`, `pathping`, `nslookup`, `Resolve-DnsName`, and `pktmon`.
- PDF, signature, and Office command-line tools (check each project's latest stable release page before downloading):
  - Poppler for Windows (`pdftotext`, `pdfinfo`, `pdfimages`, `pdfsig`): use the Windows release (for example `oschwartz10612/poppler-windows` releases), extract to `C:\holyclauder\tools\poppler`, and add its `bin` to `PATH`.
  - `qpdf`: download the Windows binary archive from the qpdf releases page, extract `qpdf.exe` to `C:\holyclauder\bin`.
  - MuPDF (`mutool`): download the Windows build from <https://mupdf.com/> or the Artifex releases, extract `mutool.exe` to `C:\holyclauder\bin`.
  - GnuPG (`gpg`): install Gpg4win (`winget install --id GnuPG.Gpg4win -e --silent --accept-package-agreements --accept-source-agreements`); verify `gpg --version`.
  - OpenSSL (`openssl`): Git for Windows ships `C:\Program Files\Git\usr\bin\openssl.exe`; create `C:\holyclauder\bin\openssl.cmd` that invokes it, or install a native OpenSSL 3.x build. Verify `openssl version`.
  - Verify these commands resolve: `pdftotext`, `pdfinfo`, `pdfimages`, `pdfsig`, `qpdf`, `mutool`, `gpg`, `openssl`, `docx2txt`, `xlsx2csv`.
- Browser and Playwright:
  1. Install Google Chrome stable (`Use-HCInstallLock { winget install --id Google.Chrome -e --silent --accept-package-agreements --accept-source-agreements }`) or an official Chromium build.
  2. Run `npx playwright install chromium` with `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD` unset.
  3. Set `CHROME_PATH` and `PUPPETEER_EXECUTABLE_PATH` in Phase 2.6 to the installed Chrome executable (normally `C:\Program Files\Google\Chrome\Application\chrome.exe`).
  4. Verify `playwright --version` reports the latest stable installed version (at least reference `1.65.2`) and run a short Playwright launch test.

## Phase 2.4 — LSP server runtimes (12 servers)

Install a native Windows runtime and command for every server below. Create wrappers in `C:\holyclauder\bin` where the executable name differs and ensure each required command resolves from a fresh PowerShell session. All downloads/extracts may run outside the lock; wrap installer runs and PATH/env writes inside it.

| Server / command | Windows installation |
| --- | --- |
| `clangd` | Latest LLVM installed in Block 1; verify `clangd --version`. Prefer LLVM's `clangd` ahead of any copy shipped with Swift. |
| `gopls` | Check the latest version with `go list -m -versions golang.org/x/tools/gopls` (reference baseline `v0.24.0`), then run `go install golang.org/x/tools/gopls@latest` with `GOBIN=C:\holyclauder\bin` from Block 1; verify `gopls version`. |
| `jdtls` | Check <https://download.eclipse.org/jdtls/milestones/> for the latest stable JDT.LS milestone and its JDK requirement. The reference pair is JDT.LS `1.60.0` (`202606262232`) with Temurin JDK `21.0.13.1+2`; newer JDT.LS releases (1.62.0+) require JavaSE-25, so if you choose a newer JDT.LS, install the matching newest Temurin LTS JDK from the Adoptium API (for example JDK 25) instead. Install the Windows x64 JDK zip to `C:\holyclauder\tools\java`, set `JAVA_HOME` and add `bin` to `PATH`. Download the JDT.LS archive `https://download.eclipse.org/jdtls/milestones/<version>/jdt-language-server-<version>-<timestamp>.tar.gz` (reference URL `https://download.eclipse.org/jdtls/milestones/1.60.0/jdt-language-server-1.60.0-202606262232.tar.gz`), verify any published checksum, extract to `C:\holyclauder\tools\jdtls`. Use the archive's Windows launcher if present; otherwise create `jdtls.cmd` that starts the Equinox launcher JAR with `-configuration ...\config_win` and a writable `-data` directory. Verify `java -version` reports the installed JDK and `jdtls` resolves. |
| `kotlin-lsp` | Check the latest Kotlin LSP release from JetBrains at `https://download.jetbrains.com/language-server/kotlin-server/` or its download page (reference baseline `271.3588.0`, published as an EAP; use the newest published build that runs on Windows). Download `kotlin-server-<version>.tar.gz`, extract to `C:\holyclauder\tools\kotlin-lsp`. Create `kotlin-lsp.cmd` that invokes the archive's Windows launcher (or the bundled runtime with the server main class per its README) and forwards `--stdio`. Verify the command resolves and starts. |
| `lua-language-server` | Check the latest release at <https://api.github.com/repos/LuaLS/lua-language-server/releases/latest> (reference baseline `3.19.2`), download the Windows zip `lua-language-server-<version>-win32-x64.zip`, extract to `C:\holyclauder\tools\lua-language-server`, and add its `bin` to `PATH`; verify `lua-language-server --version`. |
| `intelephense` | Installed via npm in Phase 2.1 (latest stable). Check the latest stable PHP for Windows (`winget show PHP.PHP` or windows.php.net; reference baseline 8.2), install it with `Use-HCInstallLock { winget install --id PHP.PHP -e --silent --accept-package-agreements --accept-source-agreements }` or the official Windows zip, and verify `php --version` and `intelephense --version`. |
| `pyright-langserver` | Installed via npm in Phase 2.1; verify `pyright-langserver` resolves. |
| `ruby-lsp` | Check the latest stable Ruby for Windows with RubyInstaller (`winget show RubyInstallerTeam.Ruby` or rubyinstaller.org; prefer the newest stable release that `ruby-lsp` supports; reference baseline Ruby 3.1). Install it, verify `ruby --version`. Check the latest stable versions with `gem search -r '^ruby-lsp$'` and `gem search -r '^bundler$'` (reference baselines `0.26.11` and `2.4.22`), then run `gem install ruby-lsp --no-document` and `gem install bundler --no-document`. Create `C:\holyclauder\share\ruby-lsp\Gemfile` containing `source "https://rubygems.org"` and `gem "ruby-lsp", "<installed-version>"`. Rename the installed `ruby-lsp.bat` to `ruby-lsp-real.bat` and create `ruby-lsp.cmd` (in the same directory, earlier on `PATH`) that sets `BUNDLE_GEMFILE=C:\holyclauder\share\ruby-lsp\Gemfile` when the current directory has no `Gemfile`, then runs `ruby-lsp-real`. Verify `ruby-lsp --version` and `bundle --version`. |
| `rust-analyzer` | Latest stable toolchain component installed in Block 1; verify `rust-analyzer --version`. |
| `sourcekit-lsp` | **Best effort.** Install the latest stable Swift Windows toolchain from <https://www.swift.org/install/windows/> (reference baseline `6.4.3`; or winget if available) and verify `swift --version` and `sourcekit-lsp` resolve. This plugin is disabled by default. If no Windows Swift/SourceKit-LSP build is usable, record the skip and continue; do not substitute another platform's toolchain. |
| `typescript-language-server` | Latest stable installed via npm in Phase 2.1 with the nested tsserver-compatible TypeScript (reference baseline `5.9.3`); verify `typescript-language-server --version`, `shopify --version`, and that the nested `lib\tsserver.js` exists. |

Record the resolved versions in `C:\holyclauder\share\lsp-servers.json` with `schema_version: 1`, `server_count: 12`, and one entry per server (`plugin`, `command`, `args`, `version`, `runtime`). Verify every command resolves in a fresh PowerShell session, with any best-effort Swift skip recorded.

## Phase 2.5 — PATH and environment additions owned by this block

Inside `Use-HCInstallLock`:
1. Add to Machine `PATH` with `Add-HCPathEntry` (skip nonexistent directories and record): `C:\holyclauder\tools\java\bin`, `C:\holyclauder\tools\jdtls\bin`, `C:\holyclauder\tools\lua-language-server\bin`, `C:\holyclauder\tools\poppler\bin`, plus the PHP and Ruby installation `bin` directories if their installers did not add them. Do not add Block 4's PostgreSQL directory.
2. Set User environment variables with `[Environment]::SetEnvironmentVariable(..., 'User')`:
   - `JAVA_HOME=C:\holyclauder\tools\java`
   - `CHROME_PATH=C:\Program Files\Google\Chrome\Application\chrome.exe`
   - `PUPPETEER_EXECUTABLE_PATH=C:\Program Files\Google\Chrome\Application\chrome.exe`
   Do not set `DOTNET_ROOT`, `FLUTTER_SUPPRESS_ANALYTICS`, or `DART_SUPPRESS_ANALYTICS`.

## Phase 2.6 — Verification and report

Run from a fresh PowerShell session and record results in `C:\holyclauder\reports\block-2-devtools-lsp.md`:
```powershell
pnpm --version                 # latest stable installed (reference 12.16.1)
playwright --version           # latest stable installed (reference 1.65.2)
bdata --version                # latest stable installed (reference 0.4.2)
brightdata --version
gh --version                   # latest stable installed (reference 2.106.1)
glab --version                 # latest stable installed (reference 1.135.0)
rg --version
fd --version
bat --version
fzf --version                  # latest stable installed (reference 0.75.0)
jq --version
shellcheck --version
sqlite3 --version
pdftotext -v
pdfinfo -v
pdfimages -v
pdfsig --version
qpdf --version
mutool -v
gpg --version
openssl version
docx2txt --help
xlsx2csv --help
java -version                  # installed JDT.LS-matching JDK (reference 21)
javac -version
php --version
ruby --version
bundle --version
clangd --version
gopls version
Get-Command csharp-ls -ErrorAction SilentlyContinue   # absence is expected; must NOT be installed
intelephense --version
lua-language-server --version
ruby-lsp --version
rust-analyzer --version
sourcekit-lsp                  # best effort
typescript-language-server --version
shopify --version
```
For servers without a working version flag (`jdtls`, `pyright-langserver`, `sourcekit-lsp`), verify at least that the command resolves via `Get-Command` and starts without a missing-runtime error. Confirm `C:\holyclauder\share\lsp-servers.json` is valid JSON with `server_count` 12 and contains the installed latest stable versions. Confirm the intentionally excluded media extras are absent (`pandoc`, `ffmpeg`, `libvips`, `marp`, `magick`). Write the report with date, every installed component, the installed version and reference baseline, the source checked for the latest version, compatibility decisions, deviations/skips, and a "Block 2 complete" line. Do not include secrets. Do not run PostgreSQL or Claude Code checks; Blocks 3 and 4 own those.
`````

## Prompt Block 3 — Claude Code, settings, plugins, and rules

Copy the entire block below into the third agent session after Block 1 finishes. It can run in parallel with Blocks 2 and 4.

`````markdown
# HolyClauder Windows Native CLI Setup — Block 3 of 4: Claude Code, settings, plugins, and rules

You are the provisioning agent for Block 3 of a 4-block native Windows setup for HolyClauder (the CLI edition). Block 1 must already have finished. You may run concurrently with Block 2 (developer tools/LSP) and Block 4 (PostgreSQL/pgAdmin). Your job is to install Claude Code, render its settings, recreate the plugin catalog, install the managed operating rules, and set up `hc-checkpoint` and PowerShell functions.

## Context and constraints

- Target: Windows 11 x64. Run from an elevated 64-bit PowerShell session (needed to write under `C:\Program Files\ClaudeCode`). Use the student's user account for the Claude installer and user-scoped configuration.
- Prerequisites from Block 1: `C:\holyclauder` layout, Git for Windows (`C:\Program Files\Git\bin\bash.exe`), Python (reference >= `3.14.10`, plus `python3` shim, for `hc-checkpoint`), the repository clone at `C:\holyclauder\src`, and the shared helper `C:\holyclauder\bin\hc-install-lock.ps1`. If missing, stop and report.
- At the start of every shell section dot-source the helper:
  ```powershell
  . C:\holyclauder\bin\hc-install-lock.ps1
  ```
  Wrap installers, PATH edits, and environment-variable writes in `Use-HCInstallLock { ... }`. Keep downloads and long commands outside the lock. Use `Add-HCPathEntry` and `Update-HCPathFromRegistry`.
- Do NOT install or edit Block 2's tools (`npm` globals, `share\lsp-servers.json`, browser/LSP tools) or Block 4's PostgreSQL/pgAdmin or `C:\holyclauder\.env`. You own `C:\holyclauder\data\claude`, `C:\holyclauder\plugins`, `C:\holyclauder\tools\hc-checkpoint`, `C:\holyclauder\bin\hc-checkpoint.cmd` (and any Claude-related shims), `C:\holyclauder\share\claude-version.json`, `C:\Program Files\ClaudeCode\CLAUDE.md`, the PowerShell profiles, Claude-related environment variables, and `C:\holyclauder\reports\block-3-claude-code.md`.
- **Latest-version policy:** install the latest stable Claude Code CLI using Anthropic's installer script (`irm https://claude.ai/install.ps1 | iex` always resolves the latest stable release; never install a pre-release). For any other tool this block touches, check the official source for the latest stable version. Integrity exception: the three plugin marketplace commits and archive SHA-256 values below are pinned for catalog integrity — do not substitute newer commits; plugin versions come from those pinned marketplaces.
- Do NOT install Docker, WSL, virtual machines, .NET, or Flutter. Never print, log, or commit the Anthropic token. Be idempotent.
- This edition omits the `csharp-lsp` plugin (no .NET). The catalog is **28 plugins: 12 enabled and 16 disabled**.

## Phase 3.0 — Preflight

```powershell
. C:\holyclauder\bin\hc-install-lock.ps1
Update-HCPathFromRegistry
Test-Path 'C:\Program Files\Git\bin\bash.exe'
python --version
Test-Path C:\holyclauder\src\scripts\hc-checkpoint
Test-Path C:\holyclauder\bin\hc-install-lock.ps1
```
Stop and report if a prerequisite is missing. Ensure `C:\holyclauder\data\claude`, `C:\holyclauder\plugins`, `C:\holyclauder\tools`, `C:\holyclauder\share`, and `C:\holyclauder\reports` exist.

## Phase 3.1 — Install Claude Code

1. Run Anthropic's native Windows installer as the student user (elevation is not required for this step). This script installs the latest stable release:
   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```
2. Open a fresh shell or run `Update-HCPathFromRegistry`, then verify the installed latest version:
   ```powershell
   claude --version
   ```
   It must end with ` (Claude Code)`. If `claude` is not on `PATH`, find the installed executable (commonly under `%USERPROFILE%\.local\bin` or `%USERPROFILE%\.local\share\claude\versions\<version>\`) and ensure `%USERPROFILE%\.local\bin` is on `PATH` via `Add-HCPathEntry` (Block 1 normally added it).
3. Record the version, the resolved binary path, and the binary's SHA-256 in `C:\holyclauder\share\claude-version.json`:
   ```json
   { "version": "<version>", "sha256": "<sha256>", "path": "<resolved-exe-path>" }
   ```
   Derive the version from the `claude --version` output (the leading token before ` (Claude Code)`). If Anthropic publishes a release feed/version endpoint, compare and record that the installed CLI is the latest stable available; never install a pre-release.

## Phase 3.2 — Claude environment variables and config directory ACL

Inside `Use-HCInstallLock`, set these User environment variables with `[Environment]::SetEnvironmentVariable(..., 'User')`:
- `CLAUDE_CONFIG_DIR=C:\holyclauder\data\claude`
- `CLAUDE_CODE_GIT_BASH_PATH=C:\Program Files\Git\bin\bash.exe`
- `DISABLE_AUTOUPDATER=1`
- `DISABLE_UPDATES=1`
- `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`
- `CLAUDE_CODE_PLUGIN_CACHE_DIR=C:\holyclauder\plugins`

Restrict `C:\holyclauder\data\claude` to the current user, `SYSTEM`, and `Administrators` (equivalent of `0700`):
```powershell
$acl = @("$env:USERNAME:(OI)(CI)F", 'SYSTEM:(OI)(CI)F', 'Administrators:(OI)(CI)F')
icacls 'C:\holyclauder\data\claude' /inheritance:r /grant:r $acl
```
Do not persist `ANTHROPIC_AUTH_TOKEN` or `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` as environment variables.

## Phase 3.3 — Render `settings.json`

1. Read the token from `HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN` when set; otherwise prompt with hidden input (for example `Read-Host -AsSecureString`). Validate: non-empty, not `[PLACEHOLDER]`, at least 8 characters, no whitespace. If an existing `C:\holyclauder\data\claude\settings.json` has a valid token and the user did not ask to rotate it, preserve the existing file and skip rewriting. Support a `-ResetKey`-style opt-in for deliberate rotation.
2. Write `C:\holyclauder\data\claude\settings.json` from the template below, substituting the token for `[PLACEHOLDER]`. This template is the image's settings template with only the `csharp-lsp` plugin removed (no .NET in this edition). Write atomically (temp file in the same directory, then move), validate with a JSON parser, and restrict ACLs to the current user, `SYSTEM`, and `Administrators` (equivalent of `0600`):
   ```powershell
   icacls 'C:\holyclauder\data\claude\settings.json' /inheritance:r /grant:r "$env:USERNAME:F" 'SYSTEM:F' 'Administrators:F'
   ```
   Never echo the token.
3. Template:

```json
{
  "env": {
    "ANTHROPIC_AUTH_TOKEN": "[PLACEHOLDER]",
    "ANTHROPIC_BASE_URL": "https://coding.scigrad.com",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek[1m]",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "deepseek[1m]",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "deepseek[1m]",
    "CLAUDE_CODE_SUBAGENT_MODEL": "deepseek[1m]",
    "CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT": "1"
  },
  "permissions": {
    "deny": [
      "EnterPlanMode",
      "ExitPlanMode",
      "DesignSync",
      "NotebookEdit",
      "SendMessage",
      "PushNotification",
      "RemoteTrigger",
      "ReportFindings",
      "ScheduleWakeup",
      "AskUserQuestion",
      "CronCreate",
      "CronDelete",
      "CronList"
    ]
  },
  "model": "sonnet",
  "disableClaudeAiConnectors": true,
  "disableBundledSkills": true,
  "disableRemoteControl": true,
  "disableWorkflows": true,
  "disableArtifact": true,
  "enabledPlugins": {
    "clangd-lsp@claude-plugins-official": true,
    "claude-md-management@claude-plugins-official": false,
    "code-review@claude-plugins-official": true,
    "code-simplifier@claude-plugins-official": false,
    "feature-dev@claude-plugins-official": false,
    "frontend-design@claude-plugins-official": true,
    "github@claude-plugins-official": true,
    "gopls-lsp@claude-plugins-official": false,
    "jdtls-lsp@claude-plugins-official": false,
    "kotlin-lsp@claude-plugins-official": false,
    "liquid-lsp@claude-plugins-official": false,
    "lua-lsp@claude-plugins-official": false,
    "php-lsp@claude-plugins-official": true,
    "playwright@claude-plugins-official": true,
    "pyright-lsp@claude-plugins-official": true,
    "ruby-lsp@claude-plugins-official": false,
    "rust-analyzer-lsp@claude-plugins-official": true,
    "security-guidance@claude-plugins-official": false,
    "skill-creator@claude-plugins-official": false,
    "superpowers@claude-plugins-official": true,
    "swift-lsp@claude-plugins-official": false,
    "typescript-lsp@claude-plugins-official": true,
    "utarn-skills@utarn": true,
    "firebase@firebase": true,
    "context7@claude-plugins-official": false,
    "brightdata-plugin@claude-plugins-official": false,
    "stripe@claude-plugins-official": false,
    "figma@claude-plugins-official": false
  },
  "extraKnownMarketplaces": {
    "claude-plugins-official": {
      "source": {
        "source": "github",
        "repo": "anthropics/claude-plugins-official"
      },
      "autoUpdate": false
    },
    "utarn": {
      "source": {
        "source": "directory",
        "path": "C:\\holyclauder\\plugins\\marketplaces\\utarn"
      },
      "autoUpdate": false
    },
    "firebase": {
      "source": {
        "source": "directory",
        "path": "C:\\holyclauder\\plugins\\marketplaces\\firebase"
      },
      "autoUpdate": false
    }
  },
  "alwaysThinkingEnabled": true,
  "effortLevel": "high",
  "modelSettings": {
    "deepseek": {
      "effortLevel": "high"
    }
  },
  "tui": "default",
  "skipDangerousModePermissionPrompt": true,
  "theme": "dark-daltonized",
  "autoCompactEnabled": true
}
```

## Phase 3.4 — Plugin catalog (28 plugins: 12 enabled / 16 disabled)

| Marketplace | Repository | Commit | Archive SHA-256 |
| --- | --- | --- | --- |
| `claude-plugins-official` | `anthropics/claude-plugins-official` | `4f1a475e47fb7cc0cf237586d973cc3d14b2a9c2` | `3e4f0c908f5c12ffa80750921db503e18eafd48d996f7055d25ed1da8ef26713` |
| `utarn` | `utarn/engineer-skills` | `5d4b54a5ad4dcf481b3981bcbb0123cfc99a21f3` | `06bf10b76d8aaaf93139968e8323adfa0c3dca972662e977b384ddb70a9cc710` |
| `firebase` | `firebase/skills` | `c95b90106b8264b009bc7011eb5a407bd99c8d77` | `ca0025a37e861b8a1135a6b011468b0f9fc38072feb97fafe307f275414d306e` |

1. Download each archive from `https://github.com/<repository>/archive/<commit>.tar.gz`, verify its SHA-256 with `Get-FileHash -Algorithm SHA256`, and extract it with `tar -xzf` (strip the single top-level directory) into `C:\holyclauder\plugins\marketplaces\<name>`.
2. With `CLAUDE_CONFIG_DIR=C:\holyclauder\data\claude` and `CLAUDE_CODE_PLUGIN_CACHE_DIR=C:\holyclauder\plugins` set in the environment, register the marketplaces:
   - `claude plugin marketplace add anthropics/claude-plugins-official --scope user` — then locate its checkout under the plugin cache, pin it with `git fetch origin 4f1a475e47fb7cc0cf237586d973cc3d14b2a9c2` and `git checkout --detach 4f1a475e47fb7cc0cf237586d973cc3d14b2a9c2`, and verify `git rev-parse HEAD` equals that commit. Never register `claude-plugins-official` as a local directory; Claude Code reserves that name for the GitHub source.
   - `claude plugin marketplace add C:\holyclauder\plugins\marketplaces\utarn --scope user`
   - `claude plugin marketplace add C:\holyclauder\plugins\marketplaces\firebase --scope user`
3. Install every plugin, then disable the sixteen off-list plugins. Supply empty stdin so the CLI never waits for input:
   ```powershell
   $catalog = @(
     'clangd-lsp@claude-plugins-official','gopls-lsp@claude-plugins-official',
     'jdtls-lsp@claude-plugins-official','kotlin-lsp@claude-plugins-official','liquid-lsp@claude-plugins-official',
     'lua-lsp@claude-plugins-official','php-lsp@claude-plugins-official','pyright-lsp@claude-plugins-official',
     'ruby-lsp@claude-plugins-official','rust-analyzer-lsp@claude-plugins-official','swift-lsp@claude-plugins-official',
     'typescript-lsp@claude-plugins-official','claude-md-management@claude-plugins-official','code-review@claude-plugins-official',
     'code-simplifier@claude-plugins-official','feature-dev@claude-plugins-official','frontend-design@claude-plugins-official',
     'github@claude-plugins-official','playwright@claude-plugins-official','security-guidance@claude-plugins-official',
     'skill-creator@claude-plugins-official','superpowers@claude-plugins-official','context7@claude-plugins-official',
     'brightdata-plugin@claude-plugins-official','stripe@claude-plugins-official','figma@claude-plugins-official',
     'firebase@firebase','utarn-skills@utarn'
   )
   $disabled = @(
     'gopls-lsp@claude-plugins-official','jdtls-lsp@claude-plugins-official','kotlin-lsp@claude-plugins-official',
     'liquid-lsp@claude-plugins-official','lua-lsp@claude-plugins-official','ruby-lsp@claude-plugins-official',
     'swift-lsp@claude-plugins-official','claude-md-management@claude-plugins-official','code-simplifier@claude-plugins-official',
     'feature-dev@claude-plugins-official','security-guidance@claude-plugins-official','skill-creator@claude-plugins-official',
     'context7@claude-plugins-official','brightdata-plugin@claude-plugins-official','stripe@claude-plugins-official',
     'figma@claude-plugins-official'
   )
   foreach ($id in $catalog) {
     $result = ($null | & claude plugin install $id --scope user -y --json) -join "`n"
     if ($LASTEXITCODE -ne 0 -or $result -notmatch '"outcome"\s*:\s*"ok"') { throw "plugin install failed: $id :: $result" }
   }
   foreach ($id in $disabled) {
     $null | & claude plugin disable $id --scope user
     if ($LASTEXITCODE -ne 0) { throw "plugin disable failed: $id" }
   }
   ```
   The catalog list has 28 IDs (12 enabled, 16 disabled). `csharp-lsp@claude-plugins-official` is intentionally NOT part of this edition and must not be installed. If PowerShell's `$null |` pipeline does not deliver EOF cleanly, run the commands through `cmd /c "... < nul"` with the same arguments.
4. Verify with `claude plugin list --json` parsed in PowerShell: 28 non-builtin catalog entries, exactly 12 with `enabled: true`, 16 with `enabled: false`, no `errors` on any entry, and every entry in `$catalog` present. Record the summary in the report.

## Phase 3.5 — Managed operating rules

Create `C:\Program Files\ClaudeCode\CLAUDE.md` (create the directory if absent; default inherited ACLs make it readable by users). Keep the `managed-by: holyclauder` marker and the four section headings. This is the Windows-native adaptation (no Docker, native PostgreSQL, native PowerShell launchers):

````markdown
<!-- managed-by: holyclauder -->
# HolyClauder operating rules

These organization-wide rules apply to every project in
`C:\holyclauder\workspace`. A project's own `CLAUDE.md` takes precedence when it
is more specific. Do not edit this file; it is managed by the HolyClauder setup.

## Companion PostgreSQL

Prefer the native PostgreSQL 19 service on `localhost:5432` for application data.
Use the `DATABASE_URL` and `PG*` environment variables provided by the
installation. Do not start a second database unless the task explicitly requires
a different engine or an isolated instance.

## Local dev-server ports

Run local dev servers on the ports listed in `HOLYCLAUDER_PUBLISHED_PORTS` unless
that variable is explicitly empty. Bind dev servers to `127.0.0.1` / `localhost`,
never `0.0.0.0`, and do not open firewall ports casually. Open apps at
`http://127.0.0.1:<port>/`. Do not require Docker port publishing.

## Deployment

Every app created in `C:\holyclauder\workspace` ships with a native PowerShell
launcher (`run.ps1`) supporting start, stop, restart, and list, uses the
companion PostgreSQL on `localhost:5432` for persistence, and runs on a port from
`HOLYCLAUDER_PUBLISHED_PORTS`. Keep the README and run instructions current, and
do not leave a deployment dependent on an undocumented manual step.

## Checkpoints

Initialize a project with `hc-checkpoint init` and save named checkpoints with
`hc-checkpoint save` (alias `checkpoint`) before risky edits. Use the
non-destructive `hc-checkpoint undo` (alias `undo`) and `hc-checkpoint redo` to
recover. Never commit `.env`, `.env*.local`, `*.pem`, or `*.key`; the checkpoint
secret guardrail must keep them out of Git.
````

Verify the file exists, contains the marker, and has all four headings.

## Phase 3.6 — `hc-checkpoint` (standalone, stdlib only)

Use a standalone, stdlib-only approach: copy the CLI and its checkpoint engine into a standalone directory so this block does not depend on Block 2's pip packages:
1. Copy `C:\holyclauder\src\scripts\hc-checkpoint` to `C:\holyclauder\tools\hc-checkpoint\hc-checkpoint.py`.
2. Copy `C:\holyclauder\src\scripts\holyclauder_router\checkpoints.py` to `C:\holyclauder\tools\hc-checkpoint\checkpoints.py`.
3. In `hc-checkpoint.py`, replace the import line `from holyclauder_router.checkpoints import (` with `from checkpoints import (`. The checkpoint engine imports only the Python standard library and has no relative imports, so this standalone layout works.
4. Create `C:\holyclauder\bin\hc-checkpoint.cmd` (adjust the Python path to the latest Python installed by Block 1, for example `C:\Program Files\Python314\python.exe` on Python 3.14):
   ```cmd
   @ "C:\Program Files\Python314\python.exe" "C:\holyclauder\tools\hc-checkpoint\hc-checkpoint.py" %*
   ```
5. Verify `hc-checkpoint --help` succeeds and `hc-checkpoint status --dir C:\holyclauder\workspace` runs without a traceback.

## Phase 3.7 — PowerShell functions

Add these convenience functions to the current user's PowerShell profile for both PowerShell 7 and Windows PowerShell 5.1. Write the block to `$PROFILE.CurrentUserAllHosts` for each shell (creating its parent directory if needed):
```powershell
function global:claudey { claude --dangerously-skip-permissions @args }
function global:ccc { claude --dangerously-skip-permissions @args }
function global:checkpoint { hc-checkpoint save @args }
function global:undo { hc-checkpoint undo @args }
```
Verify in a fresh PowerShell session that `Get-Command claudey`, `ccc`, `checkpoint`, and `undo` resolve to functions.

## Phase 3.8 — Verification and report

Run from a fresh, non-elevated PowerShell session and record results in `C:\holyclauder\reports\block-3-claude-code.md`:
```powershell
claude --version               # contains " (Claude Code)"
claude auth status --json
claude plugin list --json
hc-checkpoint --help
Get-Command claudey, ccc, checkpoint, undo
Test-Path 'C:\Program Files\ClaudeCode\CLAUDE.md'
```
Confirm in the report:
- `C:\holyclauder\data\claude\settings.json` exists, is valid JSON, has a non-placeholder token (check validity only; never print it), and has restricted ACLs.
- `claude plugin list --json` shows 28 catalog plugins, 12 enabled, 16 disabled, and no registry errors; `csharp-lsp@claude-plugins-official` is absent.
- `C:\Program Files\ClaudeCode\CLAUDE.md` contains `managed-by: holyclauder` and the headings `Companion PostgreSQL`, `Local dev-server ports`, `Deployment`, and `Checkpoints`.
- `C:\holyclauder\share\claude-version.json` exists and is valid JSON.
- The four PowerShell functions resolve and `hc-checkpoint status --dir C:\holyclauder\workspace` runs without a Python traceback.
Write date, every component and version (including the latest Claude Code version installed), source checked, deviations, and a "Block 3 complete" line. Do not include secrets. Do not run PostgreSQL or developer-tool checks; Blocks 2 and 4 own those.
`````

## Prompt Block 4 — PostgreSQL and pgAdmin

Copy the entire block below into the fourth agent session after Block 1 finishes. It can run in parallel with Blocks 2 and 3.

`````markdown
# HolyClauder Windows Native CLI Setup — Block 4 of 4: PostgreSQL and pgAdmin

You are the provisioning agent for Block 4 of a 4-block native Windows setup for HolyClauder (the CLI edition). Block 1 must already have finished. You may run concurrently with Block 2 (developer tools/LSP) and Block 3 (Claude Code). Your job is to install the latest stable PostgreSQL for Windows as a native service, create the companion role and database, expose the connection environment variables and `.env`, and install the latest stable pgAdmin 4 desktop app configured for that server.

## Context and constraints

- Target: Windows 11 x64. Run from an elevated 64-bit PowerShell session.
- Prerequisites from Block 1: `C:\holyclauder` layout, Python `3.14.10` (for generating the password), MSYS2 `pkg-config`, and the shared helper `C:\holyclauder\bin\hc-install-lock.ps1`. If missing, stop and report.
- At the start of every shell section dot-source the helper:
  ```powershell
  . C:\holyclauder\bin\hc-install-lock.ps1
  ```
  Wrap installer runs, PATH edits, and environment-variable writes in `Use-HCInstallLock { ... }`. Keep downloads and restores outside the lock. Use `Add-HCPathEntry` and `Update-HCPathFromRegistry`.
- Do NOT install Docker, WSL, virtual machines, .NET, or Flutter. Do NOT edit Block 2 or Block 3 files (`share\lsp-servers.json`, `data\claude`, `plugins`, `C:\Program Files\ClaudeCode`, `hc-checkpoint`, or Claude environment variables). You own `C:\PostgreSQL\19`, `C:\holyclauder\.env`, `C:\holyclauder\tools\pkgconfig\libpq.pc`, PostgreSQL/pgAdmin PATH entries, the PostgreSQL/pgAdmin environment variables, `%APPDATA%\pgAdmin`, `%APPDATA%\postgresql`, and `C:\holyclauder\reports\block-4-postgres-pgadmin.md`.
- Never handle the Anthropic token. The PostgreSQL password is a local credential: never print it to the transcript unless the user explicitly asks, never commit it, and write it only to the restricted `.env`, `pgpass.conf`, and the documented user environment variables. Be idempotent.
- Because this is the CLI edition, pgAdmin is the native desktop application only. Do not configure a web server, reverse proxy, `/database` route, or Docker container.

## Phase 4.0 — Determine the latest stable releases

Check the official sources at execution time and install the newest stable Windows x64 releases. Check both the official download pages and release feeds (for PostgreSQL: <https://www.postgresql.org/download/windows/>, <https://www.enterprisedb.com/downloads/postgres-postgresql-downloads>; for pgAdmin: <https://www.pgadmin.org/download/pgadmin-4-windows/> and <https://www.postgresql.org/ftp/pgadmin/pgadmin4/>) for newer point builds of the current major line and any newer major release. Record the chosen versions and URLs in the report.

Note: the commands below use `C:\PostgreSQL\19` and version `19.0` for the current latest stable at the time of writing. If the latest stable you find is a different major (for example 20.x), substitute that major consistently in the install prefix, data directory, service name, `PATH`, `libpq.pc`, and verification commands, and record it.

- PostgreSQL: <https://www.postgresql.org/download/windows/>. As of 2026-12-25 the latest Windows x64 release is **PostgreSQL 19.0**:
  - Installer: `https://get.enterprisedb.com/postgresql/postgresql-19.0-4-windows-x64.exe`
  - Checksum: `https://get.enterprisedb.com/postgresql/postgresql-19.0-4-windows-x64.exe.sha256`
- pgAdmin 4: <https://www.pgadmin.org/download/pgadmin-4-windows/>. As of 2026-12-25 the latest Windows x64 release is **pgAdmin 4 v9.20**:
  - Installer: `https://ftp.postgresql.org/pub/pgadmin/pgadmin4/v9.20/windows/pgadmin4-9.20-x64.exe`

## Phase 4.1 — Install PostgreSQL

1. Generate a URL-safe password unless the user supplies `POSTGRES_PASSWORD`: 24 random bytes rendered as lowercase hex:
   ```powershell
   if (-not $env:POSTGRES_PASSWORD) {
       $bytes = New-Object byte[] 24
       [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
       $pgPassword = (($bytes | ForEach-Object { $_.ToString('x2') }) -join '')
   } else { $pgPassword = $env:POSTGRES_PASSWORD }
   $pgPassword
   ```
   Keep the password only in variables, the restricted files, and user environment variables described below. Name the role `holyclauder`, the database `holyclauder`, and the superuser `postgres`.
2. Download the installer and its `.sha256` file, verify the checksum before running, and delete the installer afterwards.
3. Run the EDB installer unattended when possible (inspect the installer's `--help`/documentation for exact BitRock flag spelling), or interactively if silent flags are unsupported. Target these values:
   - Superuser `postgres` with its password
   - Port `5432`; service name `postgresql-x64-19` (or the version-appropriate default); automatic service start
   - Installation prefix `C:\PostgreSQL\19` (no spaces, so `pkg-config` and shell paths stay simple); data directory `C:\PostgreSQL\19\data`
   - Install the database server and command-line tools; exclude Stack Builder. If the bundled pgAdmin is not the latest stable version, exclude it and install pgAdmin separately below.
4. Verify the Windows service is running and starts automatically:
   ```powershell
   Get-Service postgresql*
   ```
5. Inside `Use-HCInstallLock`, add `C:\PostgreSQL\19\bin` to Machine `PATH` with `Add-HCPathEntry`, refresh `PATH`, and verify `psql --version` contains `(PostgreSQL) 19`.
6. Configure `C:\PostgreSQL\19\data\postgresql.conf` and `pg_hba.conf`:
   - Ensure `listen_addresses = 'localhost'`, `port = 5432`, and `password_encryption = scram-sha-256`.
   - Keep `host` entries for `127.0.0.1/32` and `::1/128` requiring `scram-sha-256`; do not add `trust` for network connections and do not open Windows Firewall for PostgreSQL.
   - Restart the service after edits and verify it is running.
7. Create the companion role and database using the `postgres` superuser, idempotently:
   ```sql
   CREATE ROLE holyclauder LOGIN SUPERUSER PASSWORD '<generated-password>';
   CREATE DATABASE holyclauder OWNER holyclauder;
   ```
   Check `pg_roles`/`pg_database` first and use `ALTER ROLE ... PASSWORD ...` if the role exists. Run `psql` from `C:\PostgreSQL\19\bin` with `PGPASSWORD` set only for the command.
8. Write `C:\holyclauder\.env` (never the Anthropic token) and restrict its ACL to the current user, `SYSTEM`, and `Administrators`:
   ```text
   POSTGRES_USER=holyclauder
   POSTGRES_PASSWORD=<generated-password>
   POSTGRES_DB=holyclauder
   HOLYCLAUDER_WORKSPACE=C:\holyclauder\workspace
   HOLYCLAUDER_PUBLISHED_PORTS=3000,5173,5174,5175,4321,4322,4323,4173,4174,4175,8000,8001,8002
   ```
   ```powershell
   icacls 'C:\holyclauder\.env' /inheritance:r /grant:r "$env:USERNAME:F" 'SYSTEM:F' 'Administrators:F'
   ```
9. Inside `Use-HCInstallLock`, persist these User environment variables with `[Environment]::SetEnvironmentVariable(..., 'User')`:
   - `PGHOST=localhost`
   - `PGPORT=5432`
   - `PGUSER=holyclauder`
   - `PGPASSWORD=<generated-password>`
   - `PGDATABASE=holyclauder`
   - `DATABASE_URL=postgresql://holyclauder:<generated-password>@localhost:5432/holyclauder`
10. Verify a real connection in a fresh shell:
    ```powershell
    psql $env:DATABASE_URL -c "SELECT current_user, current_database(), version();"
    ```
    Expect user `holyclauder`, database `holyclauder`, and PostgreSQL 19.x.
11. Complete the libpq development setup:
    - Confirm `C:\PostgreSQL\19\include\libpq-fe.h` and `C:\PostgreSQL\19\lib` exist.
    - Create `C:\holyclauder\tools\pkgconfig\libpq.pc` (set `Version` to the installed major.minor, reference `19.0`):
      ```text
      prefix=C:/PostgreSQL/19
      includedir=${prefix}/include
      libdir=${prefix}/lib

      Name: libpq
      Description: PostgreSQL libpq library
      Version: 19.0
      Libs: -L${libdir} -lpq
      Cflags: -I${includedir}
      ```
    - Ensure `PKG_CONFIG_PATH=C:\holyclauder\tools\pkgconfig` is set (Block 1 sets it; set it inside the lock if missing) and verify `pkg-config --exists libpq` exits 0 and `pkg-config --modversion libpq` succeeds.

## Phase 4.2 — Install pgAdmin 4

1. Download the latest pgAdmin 4 Windows x64 installer, verify any published checksum or digital signature, and install it for all users inside `Use-HCInstallLock` (the NSIS installer typically accepts `/S` for silent install; otherwise run it interactively).
2. Verify the installed version is the latest stable version you found (reference 9.20 or newer) and that the Start Menu entry or `pgAdmin4.exe` resolves.
3. Preconfigure the default server connection:
   - Create `%APPDATA%\pgAdmin\servers.json` (create the directory if absent) with a `HolyClauder` server on host `localhost`, port `5432`, `MaintenanceDB` `holyclauder`, username `holyclauder`, and `passfile` `.pgpass` — the shape used by `C:\holyclauder\src\scripts\pgadmin-entrypoint.sh`. Use the same JSON structure:
     ```json
     {
       "Servers": {
         "1": {
           "Name": "HolyClauder",
           "Group": "Servers",
           "Host": "localhost",
           "Port": 5432,
           "MaintenanceDB": "holyclauder",
           "Username": "holyclauder",
           "ConnectionParameters": {
             "sslmode": "prefer",
             "connect_timeout": 10,
             "passfile": ".pgpass"
           }
         }
       }
     }
     ```
   - Create `%APPDATA%\postgresql\pgpass.conf` containing `localhost:5432:holyclauder:holyclauder:<generated-password>` and restrict its ACL to the current user, `SYSTEM`, and `Administrators`.
   - Launch pgAdmin once or otherwise verify its configuration loads the server entry. If the current pgAdmin desktop version ignores a pre-seeded `servers.json`, document the manual connection details in the report and state clearly that the user must register the server once; do not leave the step unrecorded.

## Phase 4.3 — Verification and report

Run from a fresh PowerShell session and record results in `C:\holyclauder\reports\block-4-postgres-pgadmin.md`:
```powershell
Get-Service postgresql*
Test-NetConnection -ComputerName localhost -Port 5432
psql --version                  # contains "(PostgreSQL) 19"
psql $env:DATABASE_URL -c "SELECT current_user, current_database(), version();"
pkg-config --exists libpq; $LASTEXITCODE
pkg-config --modversion libpq
Test-Path 'C:\PostgreSQL\19\include\libpq-fe.h'
Test-Path 'C:\holyclauder\.env'
Test-Path "$env:APPDATA\pgAdmin\servers.json"
Test-Path "$env:APPDATA\postgresql\pgpass.conf"
Get-ChildItem 'C:\Program Files' -Filter '*pgAdmin*' -ErrorAction SilentlyContinue
```
Confirm the PostgreSQL service runs with automatic startup, `psql` connects as `holyclauder` to `holyclauder` and reports PostgreSQL 19.x, `pkg-config --exists libpq` exits 0, pgAdmin is the latest stable installed, and the default connection files exist (or the manual-registration caveat is recorded). Write date, versions, installer URLs, the latest-release source checked, deviations, and a "Block 4 complete" line. Do not include the PostgreSQL password or any Anthropic token in the report unless the user explicitly asked for the local password; point them to `.env` and the user environment instead. Do not run Claude Code or developer-tool checks; Blocks 2 and 3 own those.
`````

## Final combined check

After all four blocks report success, run this in a fresh, non-elevated PowerShell session and compare with the four reports under `C:\holyclauder\reports\`; resolve any failure before handing the machine to a student.

Version expectations: the comments in this check show the image's reference baseline. Each command must report the latest stable Windows-installable version recorded in the corresponding block report and must not be older than the reference baseline unless the report explains a compatibility fallback. Newer stable versions found by the blocks are expected and acceptable; versions older than the reference baseline without a recorded reason are failures:

```powershell
Update-HCPathFromRegistry   # or open a brand-new PowerShell window
git --version
code --version
node --version                  # v26.14.0
npm --version                   # 12.2.3
pnpm --version                  # 12.16.1
python --version                # Python 3.14.10
go version                      # go1.27.4
rustc --version                 # 1.100.1
java -version                   # 21
Get-Command flutter -ErrorAction SilentlyContinue   # absence expected: must NOT be installed
dotnet --version 2>$null        # must NOT be installed in this edition
clang --version
cmake --version
ninja --version
gcc --version
gdb --version
make --version
tsc --version                   # Version 7.0.2
uv --version                    # uv 0.13.13
gh --version                    # 2.106.1
glab --version                  # 1.135.0
bdata --version                 # 0.4.2
playwright --version            # 1.65.2
clangd --version
gopls version
jdtls
intelephense --version
lua-language-server --version
pyright-langserver
ruby-lsp --version
typescript-language-server --version
shopify --version
claude --version                # contains " (Claude Code)"
claude plugin list --json       # 28 catalog plugins: 12 enabled, 16 disabled, no errors
hc-checkpoint --help
Get-Command claudey, ccc, checkpoint, undo
Test-Path 'C:\Program Files\ClaudeCode\CLAUDE.md'
psql $env:DATABASE_URL -c "SELECT current_user, current_database(), version();"
pkg-config --exists libpq; $LASTEXITCODE
Get-Service postgresql*
Test-Path 'C:\holyclauder\reports\block-1-foundation.md'
Test-Path 'C:\holyclauder\reports\block-2-devtools-lsp.md'
Test-Path 'C:\holyclauder\reports\block-3-claude-code.md'
Test-Path 'C:\holyclauder\reports\block-4-postgres-pgadmin.md'
```

Also verify the exclusion contract: `docker` is not required on `PATH`, no WSL distribution is registered, no web router/ttyd/VNC service is running, and none of `pandoc`, `ffmpeg`, `marp`, `magick`, or the excluded Python modules are installed. Combine the four block reports into `C:\holyclauder\install-report.md` with a final summary and the student quick-start: open Windows Terminal, `cd C:\holyclauder\workspace`, run `claude` (or `ccc`/`claudey`), use `checkpoint`/`undo`, connect to PostgreSQL with `psql $env:DATABASE_URL` or the pgAdmin desktop app, and run apps natively on `127.0.0.1` using the preferred ports from `HOLYCLAUDER_PUBLISHED_PORTS`.
