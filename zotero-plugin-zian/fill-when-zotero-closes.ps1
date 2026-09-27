# Run zian-fill-missing.py as soon as Zotero is closed.
#
# Why a waiter: writing Zotero's database externally requires exclusive access, so it can
# only happen while Zotero is shut down. Waiting here means the user just quits Zotero
# once and the 21 missing papers get filled in automatically.
#
# What it does on Zotero exit:
#   1) run zian-fill-missing.py  (13 new preprint items + ZIAN markers on 8 existing ones)
#   2) write the full output to zian-fill-missing.log next to this script
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM as ANSI
# (GBK here) and mangles non-ASCII bytes, which breaks parsing.

param(
    [int]$TimeoutSec = 14400,
    [switch]$SkipWait
)

$ErrorActionPreference = "Continue"
$root = $PSScriptRoot
$py = "E:\syn_anaconda\envs\zian-papers\python.exe"
$script = Join-Path $root "zian-fill-missing.py"
$log = Join-Path $root "zian-fill-missing.log"

if (-not (Test-Path -LiteralPath $py)) { Write-Host "[fill] ERROR: python not found: $py"; exit 1 }
if (-not (Test-Path -LiteralPath $script)) { Write-Host "[fill] ERROR: script not found: $script"; exit 1 }

if (-not $SkipWait) {
    if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
        Write-Host "[fill] Zotero is running; will fill the missing papers when it closes (max $TimeoutSec s)."
        $deadline = (Get-Date).AddSeconds($TimeoutSec)
        while ((Get-Date) -lt $deadline -and (Get-Process -Name zotero -ErrorAction SilentlyContinue)) {
            Start-Sleep -Seconds 3
        }
    }
    if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
        Write-Host "[fill] TIMEOUT: Zotero still running, nothing changed."
        exit 2
    }
}
Write-Host "[fill] Zotero is closed; filling missing papers."

# extra safety: confirm no zotero.exe anywhere
$still = Get-Process -Name zotero -ErrorAction SilentlyContinue
if ($still) { Write-Host "[fill] still running, abort"; exit 2 }

$out = & $py $script 2>&1
$code = $LASTEXITCODE
$out | ForEach-Object { Write-Host "[fill] $_" }
try {
    $out | Out-File -FilePath $log -Encoding utf8
    Write-Host "[fill] log -> $log"
} catch {
    Write-Host "[fill] log write failed: $($_.Exception.Message)"
}
Write-Host "[fill] exit code = $code"
exit $code
