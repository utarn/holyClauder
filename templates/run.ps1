# ==============================================================================
# HolyClauder — reference application run script (PowerShell)
#
# Deploy an app in this directory with Docker Compose:
#
#   ./run.ps1 start      # build + start, then print access URLs
#   ./run.ps1 stop       # stop and remove the services
#   ./run.ps1 restart    # recreate the services, then print access URLs
#   ./run.ps1 list       # show services and published access URLs
#   ./run.ps1 help       # usage
#
# Defaults to docker-compose.yml next to this script. Override with
# -ComposeFile FILE (alias: -File) or the COMPOSE_FILE environment variable.
# ==============================================================================
#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Command = 'list',

    [Alias('File')]
    [string]$ComposeFile = $(if ($env:COMPOSE_FILE) { $env:COMPOSE_FILE } else { 'docker-compose.yml' })
)

$ErrorActionPreference = 'Stop'

$scriptDir = $PSScriptRoot
if (-not $scriptDir) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
Set-Location -LiteralPath $scriptDir

function Show-Usage {
    param([switch]$ToStderr)
    $lines = @(
        'Usage: run.ps1 [-ComposeFile FILE] <command>'
        ''
        'Commands:'
        '  start    Build and start the Compose services, then print access URLs'
        '  stop     Stop and remove the Compose services'
        '  restart  Recreate the Compose services, then print access URLs'
        '  list     Show services and published access URLs'
        '  help     Show this help'
        ''
        'Options:'
        '  -ComposeFile FILE, -File FILE   Compose file to use (default: docker-compose.yml)'
        ''
        'The COMPOSE_FILE environment variable is also honored.'
    )
    if ($ToStderr) {
        foreach ($line in $lines) {
            [Console]::Error.WriteLine($line)
        }
    } else {
        $lines | Write-Output
    }
}

function Show-ServicesAndPorts {
    & docker compose -f $ComposeFile ps --all
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    Write-Output ''
    Write-Output 'Published ports (access URLs):'

    $raw = & docker compose -f $ComposeFile ps --format '{{.Ports}}' 2>$null
    if ($LASTEXITCODE -ne 0) {
        [Console]::Error.WriteLine('run.ps1: could not list published ports from Docker Compose.')
    }
    $seen = @{}
    foreach ($chunk in (($raw -join ',') -split ',')) {
        if ($chunk -match ':(\d+)->\d+/(tcp|udp)') {
            $url = 'http://127.0.0.1:' + $Matches[1]
            if (-not $seen.ContainsKey($url)) {
                $seen[$url] = $true
                Write-Output $url
            }
        }
    }
}

# Usage works on any host; only the real commands need Docker.
if ($Command -eq 'help') {
    Show-Usage
    exit 0
}

if (@('start', 'stop', 'restart', 'list') -notcontains $Command) {
    [Console]::Error.WriteLine("run.ps1: unknown command: $Command")
    Show-Usage -ToStderr
    exit 2
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    [Console]::Error.WriteLine('run.ps1: Docker is required but "docker" was not found in PATH.')
    [Console]::Error.WriteLine('Install Docker with the Compose plugin, then retry.')
    exit 1
}

& docker compose version *> $null
if ($LASTEXITCODE -ne 0) {
    [Console]::Error.WriteLine('run.ps1: the Docker Compose plugin ("docker compose") is not available.')
    [Console]::Error.WriteLine('Install the Compose plugin, then retry.')
    exit 1
}

switch ($Command) {
    'start' {
        & docker compose -f $ComposeFile up -d --build
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
        Show-ServicesAndPorts
    }
    'stop' {
        & docker compose -f $ComposeFile down
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
    'restart' {
        & docker compose -f $ComposeFile down
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
        & docker compose -f $ComposeFile up -d --build
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
        Show-ServicesAndPorts
    }
    'list' {
        Show-ServicesAndPorts
    }
}
