param(
    [string]$ConfigPath = (Join-Path $PSScriptRoot 'postgres-sync.local.psd1'),
    [switch]$DryRun,
    [int]$MaxWindows = 0,
    [string]$Since = ''
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$python = Join-Path $repoRoot '.venv-sync\Scripts\python.exe'
$syncArgs = @((Join-Path $PSScriptRoot 'run_postgres_sync.py'), '--config', $ConfigPath)
if ($DryRun) { $syncArgs += '--dry-run' }
if ($MaxWindows -gt 0) { $syncArgs += @('--max-windows', [string]$MaxWindows) }
if ($Since) { $syncArgs += @('--since', $Since) }
& $python @syncArgs
exit $LASTEXITCODE
