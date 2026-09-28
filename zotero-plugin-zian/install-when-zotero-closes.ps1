# install-when-zotero-closes.ps1
# Wait for Zotero to exit -> build the XPI -> install it -> bump extensions.json -> relaunch.
#
# Unlike finalize-config.ps1 this does NOT touch prefs.js: it is only a "deploy the new
# build" step, so it cannot disturb settings the user changed in Zotero.
#
# Why it must wait: Zotero holds the profile's extensions dir and its own prefs snapshot
# while running, and it rewrites extensions.json on exit.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 parses a non-ASCII .ps1 as ANSI (GBK here)
# and fails with syntax errors.

param(
    [int]$TimeoutSec = 28800,
    [switch]$NoRelaunch,
    [switch]$CleanStalePrefs
)

$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py   = 'E:\syn_anaconda\envs\zian-papers\python.exe'
$profileRoot = 'C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default'
$srcXpi = Join-Path $here 'zian-papers.xpi'
$dstXpi = Join-Path $profileRoot 'extensions\zian-papers@local.xpi'
$extJson = Join-Path $profileRoot 'extensions.json'
$status = Join-Path $here 'zian-install-status.json'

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
    exit 4
}

# ---- optional: clean stale prefs ------------------------------------------------
# Only when -CleanStalePrefs is passed. Default is still "never touch prefs.js":
# the user's own settings must survive a plain deploy.
# Why a list of keys instead of "delete everything under extensions.zian":
#   the same prefix also carries live settings (dbPath / cbcExe / scopeCollectionName...).
# Each key below has **no reader left in the code** (checked by scanning for `pref("<key>",`):
#   autoSyncTheme, writeEnabled, onceReport, diagWrite   -> belonged to the deleted sync layer
#   importTagThemes, pilotTheme, allThemes               -> belonged to the deleted bulk-import flow
#   maxSummaryChars, showAbstractFallback                -> the panel no longer renders the summary
#   onceImportFromPool                                   -> one-off migration, already done
#   selftest, selftestProbe                              -> the old startup self-test probe
# onceCreateFolders is NOT deleted but forced to false: it is a one-shot that never resets,
# so it re-scans the theme folders on every single startup.
if ($CleanStalePrefs) {
    $prefsFile = Join-Path $profileRoot 'prefs.js'
    if (Test-Path -LiteralPath $prefsFile) {
        $prefBak = "$prefsFile.bak-cleanprefs"
        if (-not (Test-Path -LiteralPath $prefBak)) {
            Copy-Item -LiteralPath $prefsFile -Destination $prefBak -Force
        }
        $txt = [System.IO.File]::ReadAllText($prefsFile, [System.Text.Encoding]::UTF8)
        $dead = @(
            'autoSyncTheme', 'writeEnabled', 'onceReport', 'diagWrite',
            'importTagThemes', 'pilotTheme', 'allThemes',
            'maxSummaryChars', 'showAbstractFallback', 'onceImportFromPool',
            'selftest', 'selftestProbe'
        )
        $removed = 0
        foreach ($k in $dead) {
            $pat = 'user_pref\("extensions\.zotero\.extensions\.zian\.' + $k + '",[^\r\n]*\);\r?\n?'
            $before = $txt.Length
            $txt = [regex]::Replace($txt, $pat, '')
            if ($txt.Length -ne $before) { $removed++; Write-Host "[install] removed pref: $k" }
        }
        # onceCreateFolders -> false (keep the key, flip the value)
        $patC = 'user_pref\("extensions\.zotero\.extensions\.zian\.onceCreateFolders",[^)]*\);'
        if ([regex]::IsMatch($txt, $patC)) {
            $txt = [regex]::Replace($txt, $patC,
                'user_pref("extensions.zotero.extensions.zian.onceCreateFolders", false);')
            Write-Host "[install] onceCreateFolders -> false"
        }
        [System.IO.File]::WriteAllText($prefsFile, $txt, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host "[install] prefs cleaned: $removed dead keys removed (backup: prefs.js.bak-cleanprefs)"
    } else {
        Write-Host "[install] prefs.js not found; skipping pref cleanup."
    }
}

# ---- build ---------------------------------------------------------------------
Write-Host "[install] building xpi..."
$build = & $py (Join-Path $here 'build_xpi.py') 2>&1 | Out-String
Write-Host $build
if ($LASTEXITCODE -ne 0) {
    Write-Host "[install] build failed (exit $LASTEXITCODE)."
    Write-Status @{ state = 'build_failed'; at = (Get-Date).ToString('s') }
    exit 5
}
if (-not (Test-Path -LiteralPath $srcXpi)) {
    Write-Host "[install] build produced no xpi."
    Write-Status @{ state = 'build_missing'; at = (Get-Date).ToString('s') }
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
        exit 7
    }
}

Write-Status @{ state = 'installed'; version = $srcVer; at = (Get-Date).ToString('s') }

if ($NoRelaunch) {
    Write-Host "[install] done. Not relaunching (per flag)."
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
exit 0
