# fix-keys-when-zotero-closes.ps1
# Wait for Zotero to fully exit -> repair invalid item keys -> verify -> relaunch Zotero.
#
# Why relaunch: the key repair needs exclusive DB access. After the repair a restart
# lets the plugin's startup "backfill missing notes" pass write the notes that were
# failing for those papers (that pass skips items that already have notes, so it is
# idempotent and safe to run repeatedly).
#
# Usage:
#   .\fix-keys-when-zotero-closes.ps1 [-TimeoutSec 14400] [-NoRelaunch]
#
# ASCII only: Windows PowerShell 5.1 parses non-ASCII bytes as ANSI and fails.

param(
    [int]$TimeoutSec = 14400,
    [switch]$NoRelaunch
)

$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py   = 'E:\syn_anaconda\envs\zian-papers\python.exe'
$status = Join-Path $here 'zian-keyfix-status.json'
$log    = Join-Path $here 'zian-keyfix-log.txt'

function Write-Status($obj) {
    $obj | ConvertTo-Json -Depth 5 | Set-Content -Path $status -Encoding UTF8
}

function Zotero-Alive {
    $p = Get-Process zotero -ErrorAction SilentlyContinue
    return ($null -ne $p -and @($p).Count -gt 0)
}

Write-Host "[keyfix] waiting for Zotero to exit (timeout $TimeoutSec s)..."
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$waited = 0
while (Zotero-Alive) {
    if ((Get-Date) -gt $deadline) {
        Write-Host "[keyfix] timeout: Zotero still running, giving up."
        Write-Status @{ state = 'timeout'; at = (Get-Date).ToString('s'); message = 'Zotero still running after timeout' }
        exit 3
    }
    Start-Sleep -Seconds 3
    $waited += 3
    if ($waited % 60 -eq 0) { Write-Host "[keyfix] waited $waited s..." }
}

Write-Host "[keyfix] Zotero exited; waiting 6 s for file handles to be released..."
Start-Sleep -Seconds 6

# Re-check: avoid a race where Zotero was relaunched in the meantime.
if (Zotero-Alive) {
    Write-Host "[keyfix] Zotero is running again; aborting this round to avoid corrupting the DB."
    Write-Status @{ state = 'abort_relaunched'; at = (Get-Date).ToString('s') }
    exit 4
}

Write-Host "[keyfix] repairing keys..."
$out = & $py (Join-Path $here 'zian-fix-keys.py') 2>&1 | Out-String
Write-Host $out
$code = $LASTEXITCODE
$out | Set-Content -Path $log -Encoding UTF8

$ok = ($code -eq 0)
Write-Status @{
    state    = $(if ($ok) { 'fixed' } else { 'failed' })
    exitCode = $code
    at       = (Get-Date).ToString('s')
    log      = 'zian-keyfix-log.txt'
}

if (-not $ok) {
    Write-Host "[keyfix] repair failed (exit $code); not relaunching Zotero. See zian-keyfix-log.txt"
    exit $code
}

if ($NoRelaunch) {
    Write-Host "[keyfix] repair done. Not relaunching (per flag). Start Zotero to backfill notes."
    exit 0
}

Write-Host "[keyfix] relaunching Zotero (plugin will backfill the missing notes on startup)..."
Start-Process -FilePath 'F:\Zotero\zotero.exe'
Start-Sleep -Seconds 20
if (Zotero-Alive) {
    Write-Host "[keyfix] Zotero relaunched."
    Write-Status @{ state = 'fixed_and_relaunched'; at = (Get-Date).ToString('s'); exitCode = 0 }
} else {
    Write-Host "[keyfix] warning: Zotero did not start; please open it manually."
    Write-Status @{ state = 'fixed_relaunch_failed'; at = (Get-Date).ToString('s'); exitCode = 0 }
}
exit 0
