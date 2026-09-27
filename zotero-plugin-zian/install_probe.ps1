# Install the instrumented ZIAN-Papers XPI into the Zotero profile extensions dir,
# waiting for Zotero to fully quit first.
#
# Why wait: while Zotero runs it keeps extensions\zian-papers@local.xpi memory-mapped,
# so Copy-Item fails with "user-mapped section open". Zotero must be fully closed.
#
# Usage (do NOT launch with `pwsh` - there is no pwsh on PATH on this machine):
#   powershell -NoProfile -ExecutionPolicy Bypass -File install_probe.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File install_probe.ps1 -TimeoutSec 60
#
# NOTE: keep this file pure ASCII. Windows PowerShell 5.1 reads a .ps1 without a UTF-8
# BOM as ANSI (GBK on this machine), which corrupts non-ASCII bytes and breaks parsing.
# A UTF-8 BOM fixes that, but any editor rewrite can silently drop the BOM (this already
# happened once), so ASCII-only is the robust choice.

param(
    [int]$TimeoutSec = 900
)

$ErrorActionPreference = "Stop"
$src = Join-Path $PSScriptRoot "zian-papers.xpi"
$dst = "C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default\extensions\zian-papers@local.xpi"

# This machine has several pythons; the sandbox bare python has no project deps.
# Only the stdlib zipfile module is needed here, so prefer .workbuddy and fall back.
$pyCandidates = @(
    "C:\Users\hp\.workbuddy\binaries\python\versions\3.13.12\python.exe",
    "E:\syn_anaconda\envs\zian-papers\python.exe",
    "python"
)
$py = $null
foreach ($c in $pyCandidates) {
    if ($c -eq "python") { $py = "python"; break }
    if (Test-Path -LiteralPath $c) { $py = $c; break }
}
Write-Host "[probe] python = $py"

function Get-XpiVersion([string]$path) {
    $code = "import zipfile,json,sys;print(json.loads(zipfile.ZipFile(sys.argv[1]).read('manifest.json').decode('utf-8'))['version'])"
    try { return (& $py -c $code $path).Trim() } catch { return "unknown" }
}

if (-not (Test-Path -LiteralPath $src)) {
    throw "XPI not found: $src (run build_xpi.py first)"
}
$srcHash = (Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash
Write-Host "[probe] source XPI : $src ($((Get-Item $src).Length) bytes)"
Write-Host "[probe] target     : $dst"

function Test-ZoteroAlive {
    return [bool](Get-Process -Name zotero -ErrorAction SilentlyContinue)
}

# 1) Wait for Zotero to exit.
$deadline = (Get-Date).AddSeconds($TimeoutSec)
if (Test-ZoteroAlive) {
    Write-Host "[probe] Zotero still running, waiting for full exit (max $TimeoutSec s)..."
    while ((Get-Date) -lt $deadline -and (Test-ZoteroAlive)) {
        Start-Sleep -Seconds 2
    }
}
if (Test-ZoteroAlive) {
    Write-Host "[probe] TIMEOUT: Zotero still running, nothing changed. Quit Zotero fully and rerun."
    exit 2
}
Write-Host "[probe] Zotero exited."

# 2) Back up whatever is currently installed (only if that backup does not exist yet,
#    so the original 0.4.1 copy is never overwritten by a later probe build).
if (Test-Path -LiteralPath $dst) {
    $ver = Get-XpiVersion $dst
    $bak = "$dst.$ver.bak"
    if (-not (Test-Path -LiteralPath $bak)) {
        Copy-Item -LiteralPath $dst -Destination $bak -Force
        Write-Host "[probe] backed up old version $ver -> $bak"
    }
    else {
        Write-Host "[probe] backup already exists, skipped: $bak"
    }
}

# 3) Replace: remove first, to clear any leftover memory mapping.
Remove-Item -LiteralPath $dst -Force -ErrorAction SilentlyContinue
Copy-Item -LiteralPath $src -Destination $dst -Force

$dstHash = (Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash
if ($dstHash -ne $srcHash) {
    Write-Host "[probe] FAILED: SHA256 mismatch after copy (source $srcHash / target $dstHash)"
    exit 3
}
Write-Host "[probe] replaced, SHA256 matches: $dstHash"
Write-Host "[probe] installed size: $((Get-Item $dst).Length) bytes"

# 4) Read the installed XPI back and confirm it really is the probe build.
$verify = @"
import zipfile, json, sys
z = zipfile.ZipFile(sys.argv[1])
d = json.loads(z.read('manifest.json').decode('utf-8'))
js = z.read('chrome/content/zian.js').decode('utf-8')
print('[probe] installed version      =', d['version'])
print('[probe] installed zian.js bytes=', len(js.encode('utf-8')))
print('[probe] probe diagPane present =', 'diagPane(tag)' in js)
print('[probe] diag menu item present =', 'zian-tools-diag' in js)
"@
& $py -c $verify $dst

Write-Host ""
Write-Host "[probe] DONE. You can start Zotero now."
