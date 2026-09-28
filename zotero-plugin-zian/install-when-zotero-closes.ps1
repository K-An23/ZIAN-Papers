# install-when-zotero-closes.ps1
# Wait for Zotero to exit -> build the XPI -> install it -> bump extensions.json -> relaunch.
#
# Unlike finalize-config.ps1 this does NOT touch prefs.js: it is only a "deploy the new
# build" step, so it cannot disturb settings the user changed in Zotero.
#
# Why it must wait: Zotero holds the profile's extensions dir and its own prefs snapshot
# while running, and it rewrites extensions.json on exit.
#
# SINGLE INSTANCE (2026-09-28): arming this script twice by mistake made two copies race
# through wait -> build -> copy -> relaunch. The loser died with "used by another process"
# and, worse, the interleaved relaunch left Zotero running the OLD code with the NEW xpi on
# disk. So: a lock file now makes a second copy refuse to start.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 parses a non-ASCII .ps1 as ANSI (GBK here)
# and fails with syntax errors.

param(
    [int]$TimeoutSec = 28800,
    [switch]$NoRelaunch
)

$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py   = 'E:\syn_anaconda\envs\zian-papers\python.exe'
$profileRoot = 'C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default'
$srcXpi = Join-Path $here 'zian-papers.xpi'
$dstXpi = Join-Path $profileRoot 'extensions\zian-papers@local.xpi'
$extJson = Join-Path $profileRoot 'extensions.json'
$status = Join-Path $here 'zian-install-status.json'
$lock = Join-Path $here 'zian-install.lock'

# ---- single instance guard ------------------------------------------------------
# A lock file holding the owner PID. Stale locks (owner no longer running) are reclaimed,
# so a previous crash cannot wedge future installs.
if (Test-Path -LiteralPath $lock) {
    $owner = 0
    try { $owner = [int]([System.IO.File]::ReadAllText($lock)).Trim() } catch { $owner = 0 }
    $aliveOwner = $false
    if ($owner -gt 0) {
        $aliveOwner = $null -ne (Get-Process -Id $owner -ErrorAction SilentlyContinue)
    }
    if ($aliveOwner) {
        Write-Host "[install] REFUSING to start: another installer is already armed (pid $owner)."
        Write-Host "[install] Wait for it, or delete $lock if you are sure it is gone."
        exit 8
    }
    Write-Host "[install] reclaiming stale lock (owner pid $owner is gone)."
}
[System.IO.File]::WriteAllText($lock, "$PID")
$lockHeld = $true
function Release-Lock {
    if ($script:lockHeld) {
        try { Remove-Item -LiteralPath $lock -Force } catch { }
        $script:lockHeld = $false
    }
}
Write-Host "[install] lock acquired (pid $PID)."

function Write-Status($obj) {
    $obj | ConvertTo-Json -Depth 5 | Set-Content -Path $status -Encoding UTF8
}
function Zotero-Alive {
    $p = Get-Process zotero -ErrorAction SilentlyContinue
    return ($null -ne $p -and @($p).Count -gt 0)
}

Write-Host "[install] waiting for Zotero to exit (timeout $TimeoutSec s)..."
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$waited = 0
while (Zotero-Alive) {
    if ((Get-Date) -gt $deadline) {
        Write-Host "[install] timeout: Zotero still running, giving up."
        Write-Status @{ state = 'timeout'; at = (Get-Date).ToString('s') }
        Release-Lock
        exit 3
    }
    Start-Sleep -Seconds 3
    $waited += 3
    if ($waited % 60 -eq 0) { Write-Host "[install] waited $waited s..." }
}
Write-Host "[install] Zotero exited."
Start-Sleep -Seconds 6
if (Zotero-Alive) {
    Write-Host "[install] Zotero came back; aborting to avoid a half-written profile."
    Write-Status @{ state = 'abort_relaunched'; at = (Get-Date).ToString('s') }
    Release-Lock
    exit 4
}

# ---- stale prefs: NOT done here any more ----------------------------------------
# The 12 dead keys under extensions.zian.* used to be stripped from prefs.js by this script
# (behind -CleanStalePrefs). That is gone: cleaning prefs.js needs Zotero fully exited, and
# Zotero rewrites the whole file from its in-memory snapshot on exit, so a race with a second
# installer silently restored every key.
# The plugin now clears them itself at startup (ZIAN.STALE_PREFS + ZIAN.clearStalePrefs),
# which needs no shutdown at all and cannot be undone by a later prefs.js write.
# One-shot flags (onceCreateFolders / onceWriteNotes / onceRefreshNotes) likewise reset
# themselves now (ZIAN.runOneShot).

# ---- clear the script cache -----------------------------------------------------
# Gecko keeps a *compiled script* cache in the LOCAL profile (startupCache/*.little).
# 2026-09-28: after a clean restart Zotero was still executing pre-0.13 code while the
# installed xpi was 0.14.0 (the diag contained a log line that exists nowhere on disk,
# and none of the new UI lines). The plugin's own fingerprint line now reports the
# char/byte/hash of the script it read back through rootURI, so a stale cache is provable.
# Deleting it is safe: it is a cache, rebuilt on the next start.
$localProfile = 'C:\Users\hp\AppData\Local\Zotero\Zotero\Profiles\uez5xscs.default'
$startupCache = Join-Path $localProfile 'startupCache'
if (Test-Path -LiteralPath $startupCache) {
    try {
        Remove-Item -LiteralPath $startupCache -Recurse -Force
        Write-Host "[install] cleared startupCache (compiled-script cache)"
    } catch {
        Write-Host "[install] warning: could not clear startupCache: $($_.Exception.Message)"
    }
} else {
    Write-Host "[install] no startupCache to clear."
}

# ---- build ---------------------------------------------------------------------
Write-Host "[install] building xpi..."
$build = & $py (Join-Path $here 'build_xpi.py') 2>&1 | Out-String
Write-Host $build
if ($LASTEXITCODE -ne 0) {
    Write-Host "[install] build failed (exit $LASTEXITCODE)."
    Write-Status @{ state = 'build_failed'; at = (Get-Date).ToString('s') }
    Release-Lock
    exit 5
}
if (-not (Test-Path -LiteralPath $srcXpi)) {
    Write-Host "[install] build produced no xpi."
    Write-Status @{ state = 'build_missing'; at = (Get-Date).ToString('s') }
    Release-Lock
    exit 5
}

# ---- install -------------------------------------------------------------------
$bak = "$dstXpi.bak"
if (Test-Path -LiteralPath $dstXpi) { Copy-Item -LiteralPath $dstXpi -Destination $bak -Force }
Copy-Item -LiteralPath $srcXpi -Destination $dstXpi -Force
$h1 = (Get-FileHash -LiteralPath $srcXpi -Algorithm SHA256).Hash
$h2 = (Get-FileHash -LiteralPath $dstXpi -Algorithm SHA256).Hash
if ($h1 -ne $h2) {
    Write-Host "[install] FAILED: installed xpi hash mismatch."
    Write-Status @{ state = 'hash_mismatch'; at = (Get-Date).ToString('s') }
    Release-Lock
    exit 6
}

$srcVer = (& $py -c "import zipfile,json,sys;print(json.loads(zipfile.ZipFile(sys.argv[1]).read('manifest.json').decode('utf-8'))['version'])" $srcXpi).Trim()
Write-Host "[install] xpi installed, version = $srcVer"

# ---- sync extensions.json version ---------------------------------------------
$j = [System.IO.File]::ReadAllText($extJson, [System.Text.Encoding]::UTF8)
$pattern = '("id":"zian-papers@local","syncGUID":"\{[^}]*\}","version":")[^"]*(")'
if ([regex]::IsMatch($j, $pattern)) {
    $ebak = "$extJson.bak-install"
    if (-not (Test-Path -LiteralPath $ebak)) { Copy-Item -LiteralPath $extJson -Destination $ebak -Force }
    $j2 = [regex]::Replace($j, $pattern, ('${1}' + $srcVer + '${2}'))
    [System.IO.File]::WriteAllText($extJson, $j2, (New-Object System.Text.UTF8Encoding($false)))
    $parsed = ([System.IO.File]::ReadAllText($extJson, [System.Text.Encoding]::UTF8) | ConvertFrom-Json)
    $z = $parsed.addons | Where-Object { $_.id -eq 'zian-papers@local' }
    if ($z -and $z.version -eq $srcVer) {
        Write-Host "[install] extensions.json version -> $($z.version) ($($parsed.addons.Count) addons)"
    } else {
        Write-Host "[install] FAILED to update extensions.json version."
        Write-Status @{ state = 'extjson_failed'; at = (Get-Date).ToString('s') }
        Release-Lock
        exit 7
    }
}

Write-Status @{ state = 'installed'; version = $srcVer; at = (Get-Date).ToString('s') }

if ($NoRelaunch) {
    Write-Host "[install] done. Not relaunching (per flag)."
    Release-Lock
    exit 0
}

Write-Host "[install] relaunching Zotero..."
Start-Process -FilePath 'F:\Zotero\zotero.exe'
Start-Sleep -Seconds 25
if (Zotero-Alive) {
    Write-Host "[install] Zotero relaunched with $srcVer."
    Write-Status @{ state = 'installed_and_relaunched'; version = $srcVer; at = (Get-Date).ToString('s') }
} else {
    Write-Host "[install] warning: Zotero did not start; open it manually."
}
Release-Lock
exit 0
