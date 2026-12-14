#Requires -Version 5.1
# ==============================================================================
# HolyClauder — automatic setup (PowerShell)
#
# Locates (or shallow-clones) the repository, writes a .env with the default
# terminal password and a generated Postgres password, creates the bind-mount
# roots, pulls the published image (falling back to an already-present local
# image, then to a local build), and starts the Compose stack.
#
# Usage:
#   setup.ps1 [-Dir DIR] [-Ref REF] [-NoStart] [-Build] [-Full]
#             [-SkipPrereqs] [-SkipGitConfig] [-ResetKey] [-Help]
#
# The same settings can be given as environment variables:
#   HOLYCLAUDER_SETUP_DIR, HOLYCLAUDER_SETUP_REF, HOLYCLAUDER_SETUP_START,
#   HOLYCLAUDER_SETUP_BUILD, HOLYCLAUDER_SETUP_COMPOSE,
#   HOLYCLAUDER_SETUP_PREREQS, HOLYCLAUDER_SETUP_GIT,
#   HOLYCLAUDER_SETUP_RESET_KEY, HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN,
#   HOLYCLAUDER_GIT_NAME, HOLYCLAUDER_GIT_EMAIL
#
# Typical one-liner:
#   irm https://raw.githubusercontent.com/utarn/holyclauder/main/scripts/setup.ps1 | iex
# ==============================================================================

& {
    param(
        [object[]]$ScriptArgs,
        [bool]$IsFile,
        [string]$ScriptRoot
    )

    $ErrorActionPreference = 'Stop'

    $RepoUrl = 'https://github.com/utarn/holyclauder.git'
    $ImageRepo = 'registry2.zarimpun.com/ddmt/holyclauder'

    function Get-SetupEnvValue {
        param([string]$Name, [string]$Default)
        $value = [Environment]::GetEnvironmentVariable($Name)
        if ([string]::IsNullOrWhiteSpace($value)) {
            return $Default
        }
        return $value
    }

    $SetupDir = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_DIR' './holyclauder'
    $SetupRef = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_REF' 'main'
    $SetupStart = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_START' '1'
    $SetupBuild = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_BUILD' '0'
    $SetupCompose = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_COMPOSE' 'quick'
    $SetupPrereqs = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_PREREQS' '1'
    $SetupSourceUrl = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_SOURCE_URL' ''
    $SetupGit = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_GIT' '1'
    $SetupResetKey = Get-SetupEnvValue 'HOLYCLAUDER_SETUP_RESET_KEY' '0'
    $AuthToken = Get-SetupEnvValue 'HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN' ''
    $GitName = Get-SetupEnvValue 'HOLYCLAUDER_GIT_NAME' ''
    $GitEmail = Get-SetupEnvValue 'HOLYCLAUDER_GIT_EMAIL' ''
    $GitDefaultName = 'HolyClauder User'
    $GitDefaultEmail = 'holyclauder@localhost'

    function Write-Info {
        param([string]$Message)
        Write-Host "[holyclauder-setup] $Message"
    }

    function Write-Warn {
        param([string]$Message)
        Write-Warning "[holyclauder-setup] $Message"
    }

    function Show-Usage {
        Write-Host @'
usage: setup.ps1 [options]

  -Dir DIR    Clone destination when not already in a checkout
               (default: ./holyclauder, env HOLYCLAUDER_SETUP_DIR)
  -Ref REF    Branch or tag to clone (default: main,
               env HOLYCLAUDER_SETUP_REF)
  -NoStart    Configure only; do not pull/build/start
               (env HOLYCLAUDER_SETUP_START=0)
  -Build      Build locally instead of pulling the published image
               (env HOLYCLAUDER_SETUP_BUILD=1)
  -Full       Deprecated: docker-compose.yml is the only Compose file
               (env HOLYCLAUDER_SETUP_COMPOSE=full)
  -SkipPrereqs Do not install Git, Docker Desktop, or VS Code
               (env HOLYCLAUDER_SETUP_PREREQS=0)
  -SkipGitConfig Do not configure the Git identity or copy the host config
               (env HOLYCLAUDER_SETUP_GIT=0)
  -ResetKey   Re-prompt for the Claude API token and replace an existing one
               (env HOLYCLAUDER_SETUP_RESET_KEY=1)
  -Help       Show this help
'@
    }

    function New-HexSecret {
        $bytes = New-Object byte[] 24
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try {
            $rng.GetBytes($bytes)
        } finally {
            $rng.Dispose()
        }
        return (($bytes | ForEach-Object { $_.ToString('x2') }) -join '')
    }

    # Read KEY from an env file without executing it. Mirrors Compose's dotenv
    # rules: trim unquoted whitespace, strip whitespace-preceded `#` comments,
    # accept quoted values, and treat an empty value as unset (the default).
    function Get-EnvValue {
        param([string]$Path, [string]$Key, [string]$Default)
        $pattern = '^\s*' + [regex]::Escape($Key) + '=(.*)$'
        $line = Get-Content -LiteralPath $Path | Where-Object { $_ -match $pattern } | Select-Object -Last 1
        if (-not $line) {
            return $Default
        }
        $value = ([regex]::Match($line, $pattern)).Groups[1].Value.Trim()
        if ($value.StartsWith('"')) {
            $end = $value.IndexOf('"', 1)
            if ($end -ge 0) {
                $value = $value.Substring(1, $end - 1)
            } else {
                $value = $value.Substring(1)
            }
        } elseif ($value.StartsWith("'")) {
            $end = $value.IndexOf("'", 1)
            if ($end -ge 0) {
                $value = $value.Substring(1, $end - 1)
            } else {
                $value = $value.Substring(1)
            }
        } else {
            if ($value.StartsWith('#')) {
                $value = ''
            } else {
                $comment = [regex]::Match($value, '\s+#')
                if ($comment.Success) {
                    $value = $value.Substring(0, $comment.Index)
                }
                $value = $value.Trim()
            }
        }
        if ([string]::IsNullOrEmpty($value)) {
            return $Default
        }
        return $value
    }

    # True when KEY appears in an env file. Get-EnvValue cannot distinguish an
    # absent key from one whose value falls back to the default.
    function Test-EnvKey {
        param([string]$Path, [string]$Key)
        $pattern = '^\s*' + [regex]::Escape($Key) + '='
        $line = Get-Content -LiteralPath $Path | Where-Object { $_ -match $pattern } | Select-Object -First 1
        return [bool]$line
    }

    function Set-EnvValue {
        param([string]$Path, [string]$Key, [string]$Value)
        # [System.IO.File] resolves a relative path against the *process* working
        # directory, which PowerShell's Push-Location does not update. The
        # one-liner starts in the caller's directory (not the clone), so resolve
        # through the PowerShell provider first; otherwise .env is written
        # outside the checkout and Compose keeps .env.example's local image tag.
        $resolved = (Resolve-Path -LiteralPath $Path).Path
        $raw = [System.IO.File]::ReadAllText($resolved)
        $newline = "`n"
        if ($raw.Contains("`r`n")) { $newline = "`r`n" }

        $lines = @()
        if ($raw.Length -gt 0) {
            $lines = @($raw -split "`r?`n")
            if ($lines.Count -gt 0 -and $lines[$lines.Count - 1] -eq '') {
                $lines = @($lines | Select-Object -First ($lines.Count - 1))
            }
        }

        $pattern = '^\s*' + [regex]::Escape($Key) + '='
        $found = $false
        for ($i = 0; $i -lt $lines.Count; $i++) {
            if ($lines[$i] -match $pattern) {
                $lines[$i] = "$Key=$Value"
                $found = $true
                break
            }
        }
        $text = ($lines -join $newline)
        if ($found) {
            $text += $newline
        } else {
            if ($text.Length -gt 0 -and -not $text.EndsWith($newline)) {
                $text += $newline
            }
            $text += "$Key=$Value$newline"
        }
        $utf8 = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($resolved, $text, $utf8)
    }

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
                if ($env:LOCALAPPDATA -and (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd\git.exe'))) { return $false }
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
                if ($env:LOCALAPPDATA -and (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\Code.exe'))) { return $false }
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
        if ($Value -match '[\s"''`$]') {
            return "'" + ($Value -replace "'", "''") + "'"
        }
        return $Value
    }

    function Get-ElevatedCommand {
        param([string[]]$ForwardArgs, [string]$WorkingDirectory, [string]$ScriptPath)
        $forward = ''
        foreach ($item in $ForwardArgs) {
            $forward += ' ' + (Format-ArgumentToken ([string]$item))
        }
        $prefix = ''
        if ($WorkingDirectory) {
            $prefix = "Set-Location -LiteralPath '" + ($WorkingDirectory -replace "'", "''") + "'; "
        }
        if ($ScriptPath) {
            $target = "& '" + ($ScriptPath -replace "'", "''") + "'" + $forward
        } else {
            $url = $SetupSourceUrl
            if (-not $url) {
                $url = 'https://raw.githubusercontent.com/utarn/holyclauder/' + $SetupRef + '/scripts/setup.ps1'
            }
            $target = "irm '" + ($url -replace "'", "''") + "' | iex"
        }
        return '-NoProfile -ExecutionPolicy Bypass -NoExit -Command "' + ($prefix + $target -replace '"', '\"') + '"'
    }

    function Invoke-ElevatedRelaunch {
        param([string[]]$ForwardArgs)
        $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        if (-not (Test-Path -LiteralPath $shell)) { $shell = 'powershell.exe' }
        $arguments = Get-ElevatedCommand -ForwardArgs $ForwardArgs -WorkingDirectory (Get-Location).ProviderPath -ScriptPath $PSCommandPath
        try {
            Start-Process -FilePath $shell -Verb RunAs -ArgumentList $arguments | Out-Null
        } catch {
            throw 'Administrator rights are required to install the missing prerequisites. Re-run this script from an elevated PowerShell.'
        }
    }

    function Update-SessionPath {
        $parts = @()
        $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        if ($machinePath) { $parts += $machinePath }
        if ($userPath) { $parts += $userPath }
        $env:Path = ($parts -join ';')
        $extras = @()
        if ($env:ProgramFiles) {
            $extras += (Join-Path $env:ProgramFiles 'Git\cmd')
            $extras += (Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin')
            $extras += (Join-Path $env:ProgramFiles 'Microsoft VS Code\bin')
        }
        foreach ($extra in $extras) {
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

    function Test-InstallerSuccess {
        param([int]$ExitCode)
        return ($ExitCode -eq 0 -or $ExitCode -eq 1641 -or $ExitCode -eq 3010)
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
            if (-not (Test-InstallerSuccess $process.ExitCode)) {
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

    function Get-GitGlobalValue {
        param([string]$Key)
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) { return '' }
        return ((& git config --global --get $Key 2>$null | Out-String).Trim())
    }

    function Write-GitIdentityGuidance {
        param([bool]$NameMissing, [bool]$EmailMissing)
        if ($NameMissing) {
            Write-Warn 'Git user.name is unset.'
        }
        if ($EmailMissing) {
            Write-Warn 'Git user.email is unset.'
        }
        Write-Info 'Git requires both user.name and user.email before it can create commits;'
        Write-Info 'without them, git commit fails with "Author identity unknown".'
        Write-Info 'Set them on the host, then re-run setup:'
        Write-Info '  git config --global user.name  "Your Name"'
        Write-Info '  git config --global user.email "you@example.com"'
        Write-Info 'Setup copies the global config into HOLYCLAUDER_GIT_CONFIG_DIR (./data/git by default),'
        Write-Info 'which the container mounts at /home/dev/.config/git, so the identity also'
        Write-Info 'applies inside HolyClauder. Non-interactive: set HOLYCLAUDER_GIT_NAME and'
        Write-Info 'HOLYCLAUDER_GIT_EMAIL instead.'
    }

    function Resolve-GitIdentity {
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
            Write-Warn 'git is not installed; skipping Git identity setup.'
            return $false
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
        $nameMissing = $false
        $emailMissing = $false

        if ([string]::IsNullOrEmpty($name)) {
            $value = $GitName
            if ([string]::IsNullOrEmpty($value) -and $interactive) {
                $value = ([string](Read-Host "Git user.name [$GitDefaultName]")).Trim()
                if ([string]::IsNullOrEmpty($value)) {
                    $value = $GitDefaultName
                }
            }
            if ([string]::IsNullOrEmpty($value)) {
                $nameMissing = $true
            } else {
                & git config --global user.name $value | Out-Null
                Write-Info "Set Git user.name to $value"
            }
        }

        if ([string]::IsNullOrEmpty($email)) {
            $value = $GitEmail
            if ([string]::IsNullOrEmpty($value) -and $interactive) {
                $value = ([string](Read-Host "Git user.email [$GitDefaultEmail]")).Trim()
                if ([string]::IsNullOrEmpty($value)) {
                    $value = $GitDefaultEmail
                }
            }
            if ([string]::IsNullOrEmpty($value)) {
                $emailMissing = $true
            } else {
                & git config --global user.email $value | Out-Null
                Write-Info "Set Git user.email to $value"
            }
        }

        if ($nameMissing -or $emailMissing) {
            Write-GitIdentityGuidance -NameMissing $nameMissing -EmailMissing $emailMissing
            return $true
        }
        return $false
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

    function Get-RepoRoot {
        $here = (Get-Location).Path
        if ((Test-Path -LiteralPath (Join-Path $here 'docker-compose.yml')) -and
            (Test-Path -LiteralPath (Join-Path $here '.env.example'))) {
            return $here
        }
        if ($ScriptRoot) {
            $candidate = Split-Path -Parent $ScriptRoot
            if ((Test-Path -LiteralPath (Join-Path $candidate 'docker-compose.yml')) -and
                (Test-Path -LiteralPath (Join-Path $candidate '.env.example'))) {
                return $candidate
            }
        }
        return $null
    }

    function New-MountRoot {
        param([string]$RepoRoot, [string]$Relative, [bool]$Credential)
        if ([System.IO.Path]::IsPathRooted($Relative)) {
            $path = $Relative
        } else {
            $cleaned = $Relative -replace '^\./', ''
            $path = Join-Path $RepoRoot $cleaned
        }
        New-Item -ItemType Directory -Force -Path $path | Out-Null
        if ($Credential) {
            $resolvedRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
            $resolvedTarget = (Resolve-Path -LiteralPath $path).Path
            if ($resolvedTarget -eq $resolvedRoot) {
                throw "refusing to use the repository root as a credential mount ($Relative)"
            }
        }
        if ($env:OS -eq 'Windows_NT') {
            try {
                # Docker Desktop's bind-mount backend opens the source in a
                # context that the profile's user/SYSTEM/Administrators ACEs do
                # not cover, so CreateFile fails with "Access is denied" unless
                # Everyone can open it. Grant Everyone full control with
                # inheritance on every mount root; this also repairs roots an
                # older setup run created. The grant uses the well-known
                # Everyone SID so it works on localized Windows installs.
                & icacls $path /inheritance:e *> $null
                & icacls $path /grant "*S-1-1-0:(OI)(CI)F" *> $null
                if ($LASTEXITCODE -ne 0) {
                    & icacls $path /grant "Everyone:(OI)(CI)F" *> $null
                    if ($LASTEXITCODE -ne 0) {
                        Write-Warn "could not grant Everyone access on $path; Docker Desktop may report Access is denied"
                    }
                }
                & icacls $path /grant:r "$($env:USERNAME):(OI)(CI)F" *> $null
            } catch {
                # Best effort: Docker Desktop maps permissions through its VM.
            }
        } elseif ($Credential) {
            $chmod = Get-Command chmod -ErrorAction SilentlyContinue
            if ($chmod) {
                try {
                    & chmod 700 $path
                    # `chmod 700` preserves a directory's setgid bit on Linux
                    # when the parent is setgid; clear it for an exact 0700.
                    & chmod g-s $path
                } catch {
                    # Best effort.
                }
            }
        }
        Write-Info "  $path"
    }


    # True when the exact Compose image reference already exists locally. Used
    # when the registry pull fails (offline host or registry outage): an image
    # built or pulled earlier must be reused instead of triggering a rebuild.
    function Test-LocalImage {
        param([string]$Reference)
        & docker image inspect $Reference *> $null
        return ($LASTEXITCODE -eq 0)
    }

    # The image Compose will actually start, honoring process-environment
    # precedence over .env. `docker compose config` applies Compose's own
    # interpolation rules, so this is exactly the reference pull/up use. Fall
    # back to the published tag when Compose cannot answer.
    function Get-EffectiveImage {
        param([string]$ComposeFile, [string]$Fallback)
        try {
            $json = (& docker compose -f $ComposeFile config --format json 2>$null | Out-String)
            if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($json)) {
                return $Fallback
            }
            $config = $json | ConvertFrom-Json
            $effective = [string]$config.services.holyclauder.image
            if ([string]::IsNullOrWhiteSpace($effective)) {
                return $Fallback
            }
            return $effective
        } catch {
            return $Fallback
        }
    }

    function Resolve-ClaudeTemplate {
        param([string]$RepoRoot, [string]$ScriptRoot)
        $candidates = @()
        if (-not [string]::IsNullOrWhiteSpace($ScriptRoot)) {
            $candidates += (Join-Path (Split-Path -Parent $ScriptRoot) 'templates/claude-settings.json')
        }
        $candidates += (Join-Path $RepoRoot 'templates/claude-settings.json')
        $candidates += (Join-Path (Get-Location).Path 'templates/claude-settings.json')
        foreach ($candidate in $candidates) {
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
        throw 'templates/claude-settings.json was not found'
    }

    function Render-ClaudeSettings {
        param(
            [string]$RepoRoot,
            [string]$ScriptRoot,
            [string]$ClaudeDir,
            [string]$Token,
            [bool]$ResetKey
        )
        if ([IO.Path]::IsPathRooted($ClaudeDir)) {
            $targetDir = $ClaudeDir
        } else {
            $targetDir = Join-Path $RepoRoot ($ClaudeDir -replace '^\./', '')
        }
        New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
        $target = Join-Path $targetDir 'settings.json'
        if ((Test-Path -LiteralPath $target) -and (-not $ResetKey)) {
            try {
                $existing = Get-Content -LiteralPath $target -Raw | ConvertFrom-Json
            } catch {
                throw "Existing Claude settings are not valid JSON: $target (use -ResetKey)"
            }
            $existingToken = [string]$existing.env.ANTHROPIC_AUTH_TOKEN
            $existingValid = -not ([string]::IsNullOrWhiteSpace($existingToken) -or
                $existingToken -eq '[PLACEHOLDER]' -or
                $existingToken.Length -lt 8 -or
                $existingToken -match '\s')
            if (-not $existingValid) {
                throw "Existing Claude settings have no usable token: $target (use -ResetKey)"
            }
            Write-Info "Preserving existing Claude settings: $target"
            return
        }
        $valid = -not ([string]::IsNullOrWhiteSpace($Token) -or $Token -eq '[PLACEHOLDER]' -or $Token.Length -lt 8 -or $Token -match '\s')
        if (-not $valid -and -not [Console]::IsInputRedirected) {
            $secure = Read-Host -AsSecureString 'Enter your Anthropic-compatible API token (hidden)'
            $Token = [System.Net.NetworkCredential]::new('', $secure).Password
            $valid = -not ([string]::IsNullOrWhiteSpace($Token) -or $Token -eq '[PLACEHOLDER]' -or $Token.Length -lt 8 -or $Token -match '\s')
        }
        if (-not $valid) {
            throw 'No usable token. Set HOLYCLAUDER_ANTHROPIC_AUTH_TOKEN or run interactively.'
        }
        $templatePath = Resolve-ClaudeTemplate -RepoRoot $RepoRoot -ScriptRoot $ScriptRoot
        $settings = Get-Content -LiteralPath $templatePath -Raw | ConvertFrom-Json
        $settings.env.ANTHROPIC_AUTH_TOKEN = $Token
        $json = $settings | ConvertTo-Json -Depth 20
        $tmp = Join-Path $targetDir ('.settings.' + [guid]::NewGuid().ToString('N'))
        [IO.File]::WriteAllText($tmp, $json, (New-Object System.Text.UTF8Encoding($false)))
        # Restrict the secret-bearing temp file before it is renamed into place
        # so settings.json is never briefly readable by group/other.
        if ($env:OS -ne 'Windows_NT') {
            $chmod = Get-Command chmod -ErrorAction SilentlyContinue
            if ($chmod) { & chmod 600 $tmp }
        }
        Move-Item -Force -LiteralPath $tmp -Destination $target
        if ($env:OS -ne 'Windows_NT') {
            $chmod = Get-Command chmod -ErrorAction SilentlyContinue
            if ($chmod) { & chmod 600 $target }
        }
        Write-Info "Wrote $target (mode 0600). This file contains a secret; do not commit it."
    }

    $exitCode = 0
    $pushed = $false

    try {
        $argList = @($ScriptArgs)
        for ($i = 0; $i -lt $argList.Count; $i++) {
            $argument = [string]$argList[$i]
            if ($argument -eq '-Dir') {
                if ($i + 1 -ge $argList.Count) {
                    throw '-Dir needs a value'
                }
                $i++
                $SetupDir = [string]$argList[$i]
            } elseif ($argument -eq '-Ref') {
                if ($i + 1 -ge $argList.Count) {
                    throw '-Ref needs a value'
                }
                $i++
                $SetupRef = [string]$argList[$i]
            } elseif ($argument -eq '-NoStart') {
                $SetupStart = '0'
            } elseif ($argument -eq '-Build') {
                $SetupBuild = '1'
            } elseif ($argument -eq '-Full') {
                $SetupCompose = 'full'
            } elseif ($argument -eq '-SkipPrereqs') {
                $SetupPrereqs = '0'
            } elseif ($argument -eq '-SkipGitConfig') {
                $SetupGit = '0'
            } elseif ($argument -eq '-ResetKey') {
                $SetupResetKey = '1'
            } elseif ($argument -eq '-Help' -or $argument -eq '--help') {
                Show-Usage
                return
            } else {
                throw "unknown argument: $argument (try -Help)"
            }
        }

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

        if ($env:OS -ne 'Windows_NT') {
            $idCommand = Get-Command id -ErrorAction SilentlyContinue
            if ($idCommand) {
                $rootUid = (& id -u 2>$null | Out-String).Trim()
                if ($rootUid -eq '0') {
                    if ($env:HOLYCLAUDER_SETUP_ALLOW_ROOT -ne '1') {
                        throw 'Refusing to run as root. Run setup.ps1 as the user who will own the workspace, or set HOLYCLAUDER_SETUP_ALLOW_ROOT=1 if you accept root-owned files.'
                    }
                    Write-Warn 'Running as root; bind-mount roots and .env may be root-owned.'
                }
            }
        }

        $repoRoot = Get-RepoRoot

        if (-not $repoRoot) {
            if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
                throw 'git is required to clone the repository. Install it, or run setup.ps1 from a checkout.'
            }

            $target = $SetupDir
            if (Test-Path -LiteralPath (Join-Path $target '.git')) {
                $origin = (& git -C $target remote get-url origin 2>$null | Out-String).Trim()
                if ($origin -notlike '*holyclauder*') {
                    throw "$target is a git checkout but not HolyClauder (origin: $origin). Set HOLYCLAUDER_SETUP_DIR."
                }
                Write-Info "Using existing checkout: $target"
            } elseif ((Test-Path -LiteralPath $target) -and
                (Get-ChildItem -LiteralPath $target -Force | Select-Object -First 1)) {
                throw "$target exists and is not a HolyClauder checkout. Set HOLYCLAUDER_SETUP_DIR to an empty or new directory."
            } else {
                Write-Info "Cloning $RepoUrl ($SetupRef) into $target"
                & git clone --depth 1 --branch $SetupRef $RepoUrl $target
                if ($LASTEXITCODE -ne 0) {
                    throw 'git clone failed'
                }
            }
            $repoRoot = (Resolve-Path -LiteralPath $target).Path
        }

        if ((Test-Path -LiteralPath (Join-Path $repoRoot '.git')) -and
            (Get-Command git -ErrorAction SilentlyContinue)) {
            Write-Info 'Refreshing the checkout with git pull --ff-only'
            & git -C $repoRoot pull --ff-only
            if ($LASTEXITCODE -ne 0) {
                Write-Warn 'git pull --ff-only failed; using the current checkout.'
            }
        }

        Push-Location $repoRoot
        $pushed = $true
        Write-Info "Repository root: $repoRoot"

        if ($SetupStart -eq '1') {
            if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
                throw 'Docker is not installed. Install Docker Engine or Docker Desktop: https://docs.docker.com/engine/install/'
            }
            & docker compose version *> $null
            if ($LASTEXITCODE -ne 0) {
                throw 'Docker Compose v2 is required. Install it: https://docs.docker.com/compose/install/'
            }
            & docker info *> $null
            if ($LASTEXITCODE -ne 0 -and $env:OS -eq 'Windows_NT' -and $SetupPrereqs -eq '1') {
                if (Start-DockerDesktop -WaitSeconds 180) {
                    & docker info *> $null
                }
            }
            if ($LASTEXITCODE -ne 0) {
                throw 'The Docker daemon is not reachable. Start Docker Desktop or the docker service.'
            }
        }

        $version = (Get-Content -LiteralPath 'VERSION' -Raw).Trim()
        if ([string]::IsNullOrWhiteSpace($version)) {
            throw 'VERSION is empty'
        }
        $image = "${ImageRepo}:1.1.1"

        $createdEnv = $false
        if (-not (Test-Path -LiteralPath '.env')) {
            Copy-Item -LiteralPath '.env.example' -Destination '.env'
            $createdEnv = $true
        }

        if ($createdEnv) {
            # Keep the documented default terminal password instead of
            # generating one. Users who expose the terminal should replace it.
            Set-EnvValue -Path '.env' -Key 'TTYD_PASSWORD' -Value 'mdmt'
            Set-EnvValue -Path '.env' -Key 'POSTGRES_PASSWORD' -Value (New-HexSecret)
            Set-EnvValue -Path '.env' -Key 'PUID' -Value '1000'
            Set-EnvValue -Path '.env' -Key 'PGID' -Value '1000'
            Set-EnvValue -Path '.env' -Key 'HOLYCLAUDER_IMAGE' -Value $image
            Write-Info 'Wrote .env with the default TTYD_PASSWORD=mdmt and a generated POSTGRES_PASSWORD'
        } else {
            $existingPassword = Get-EnvValue -Path '.env' -Key 'TTYD_PASSWORD' -Default 'mdmt'
            if ([string]::IsNullOrEmpty($existingPassword) -or $existingPassword -eq 'mdmt') {
                Write-Warn 'Existing .env uses the public default TTYD_PASSWORD. Change it before exposing the terminal.'
            }
            # The key must exist so Compose does not silently fall back to its
            # `holyclauder:local` default. An absent *or* empty key is repaired;
            # a different value is updated to the published tag.
            if (-not (Test-EnvKey -Path '.env' -Key 'HOLYCLAUDER_IMAGE')) {
                Set-EnvValue -Path '.env' -Key 'HOLYCLAUDER_IMAGE' -Value $image
                Write-Info "Added HOLYCLAUDER_IMAGE=$image to .env"
            } else {
                $existingImage = Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_IMAGE' -Default ''
                if ($existingImage -ne $image) {
                    Set-EnvValue -Path '.env' -Key 'HOLYCLAUDER_IMAGE' -Value $image
                    Write-Info "Updated HOLYCLAUDER_IMAGE to $image"
                }
            }
            Write-Info 'Using existing .env (other values left unchanged)'
        }

        Write-Info 'Creating bind-mount roots:'
        New-MountRoot -RepoRoot $repoRoot -Relative (Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_WORKSPACE' -Default './workspace') -Credential $false
        $claudeDir = Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_CLAUDE_DIR' -Default './data/claude'
        New-MountRoot -RepoRoot $repoRoot -Relative $claudeDir -Credential $true
        New-MountRoot -RepoRoot $repoRoot -Relative (Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_TERMINAL_STATE' -Default './data/terminal') -Credential $false
        New-MountRoot -RepoRoot $repoRoot -Relative (Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_GH_CONFIG_DIR' -Default './data/gh') -Credential $true
        New-MountRoot -RepoRoot $repoRoot -Relative (Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_GLAB_CONFIG_DIR' -Default './data/glab') -Credential $true
        New-MountRoot -RepoRoot $repoRoot -Relative (Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_BDATA_CONFIG_DIR' -Default './data/bdata') -Credential $true
        New-MountRoot -RepoRoot $repoRoot -Relative (Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_BROWSER_PROFILE_DIR' -Default './data/browser') -Credential $true

        $gitConfigDir = Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_GIT_CONFIG_DIR' -Default './data/git'
        if ($gitConfigDir -match '[\\/]') {
            New-MountRoot -RepoRoot $repoRoot -Relative $gitConfigDir -Credential $false
        } else {
            Write-Warn "HOLYCLAUDER_GIT_CONFIG_DIR=$gitConfigDir is not a host path; the container can use a named volume, but setup cannot copy the config into it."
        }

        $gitIdentityMissing = $false
        if ($SetupGit -eq '1') {
            $gitIdentityMissing = [bool](Resolve-GitIdentity)
            Copy-GitConfig -RepoRoot $repoRoot
        }

        if ($SetupCompose -eq 'full') {
            Write-Warn '-Full / HOLYCLAUDER_SETUP_COMPOSE=full is deprecated; docker-compose.yml is the only Compose file.'
        }
        Render-ClaudeSettings -RepoRoot $repoRoot -ScriptRoot $ScriptRoot -ClaudeDir $claudeDir -Token $AuthToken -ResetKey ($SetupResetKey -eq '1')

        $composeFile = 'docker-compose.yml'

        if ($SetupStart -eq '1') {
            $effectiveImage = Get-EffectiveImage -ComposeFile $composeFile -Fallback $image
            if ($SetupBuild -eq '1') {
                Write-Info 'Building the image locally'
                & docker compose -f $composeFile up -d --build
                if ($LASTEXITCODE -ne 0) {
                    throw "docker compose up failed (exit $LASTEXITCODE)"
                }
            } else {
                Write-Info "Pulling $effectiveImage"
                & docker compose -f $composeFile pull holyclauder
                if ($LASTEXITCODE -eq 0) {
                    & docker compose -f $composeFile up -d
                    if ($LASTEXITCODE -ne 0) {
                        throw "docker compose up failed (exit $LASTEXITCODE)"
                    }
                } else {
                    if (Test-LocalImage -Reference $effectiveImage) {
                        Write-Warn "Pull failed; using the existing local $effectiveImage image (no rebuild)."
                        & docker compose -f $composeFile up -d --no-build
                    } else {
                        Write-Warn "Pull failed and $effectiveImage is not present locally; building the image locally instead."
                        & docker compose -f $composeFile up -d --build
                    }
                    if ($LASTEXITCODE -ne 0) {
                        throw "docker compose up failed (exit $LASTEXITCODE)"
                    }
                }
            }
            & docker compose -f $composeFile ps
        }

        $port = Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_TERMINAL_PORT' -Default '7681'
        $browserPort = Get-EnvValue -Path '.env' -Key 'HOLYCLAUDER_BROWSER_PORT' -Default '27683'
        $password = Get-EnvValue -Path '.env' -Key 'TTYD_PASSWORD' -Default 'mdmt'

        Write-Host ''
        Write-Info 'HolyClauder is ready.'
        Write-Host "  URL:      http://127.0.0.1:${port}"
        Write-Host "  Browser:  http://127.0.0.1:${browserPort} (remote Chromium/noVNC, same password)"
        Write-Host "  Password: $password"
        Write-Host ''
        Write-Host "Next: open http://127.0.0.1:${port}/claude. Setup has stored your API"
        Write-Host 'token in data/claude/settings.json.'

        if ($gitIdentityMissing) {
            Write-Host ''
            Write-Warn 'Git identity is incomplete: commits will fail until user.name and user.email are set.'
            Write-Host '  git config --global user.name  "Your Name"'
            Write-Host '  git config --global user.email "you@example.com"'
            Write-Host 'Then re-run setup so the config is copied into the container.'
        }
    } catch {
        Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
        $exitCode = 1
    } finally {
        if ($pushed) {
            Pop-Location
        }
    }

    if ($IsFile -and $exitCode -ne 0) {
        exit $exitCode
    }
} -ScriptArgs $args -IsFile ([bool]$PSCommandPath) -ScriptRoot $PSScriptRoot
