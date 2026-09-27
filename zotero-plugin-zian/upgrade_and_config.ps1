# One-shot Zotero plugin upgrade + config, performed while Zotero is closed.
#
# Why this exists: a sideloaded .xpi is NOT upgraded just by replacing the file.
# Zotero reads the installed version from extensions.json at startup and, if that version
# is unchanged, reuses what it has instead of re-reading the .xpi. So a version bump needs
# BOTH the new .xpi and the extensions.json version field updated together.
#
# Steps (all after Zotero has fully exited):
#   1. back up extensions.json and prefs.js
#   2. copy the newly built .xpi over the installed one
#   3. rewrite the version field for zian-papers@local in extensions.json
#   4. set the ZIAN prefs (pilotTheme / selftest)
#   5. read everything back and fail loudly if any check does not hold
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM as ANSI
# (GBK here), which corrupts non-ASCII bytes and breaks parsing.

param(
    [string]$PilotTheme = "",
    [string]$Selftest = "import",
    [switch]$All,
    [int]$TimeoutSec = 1800,
    [string]$ProfileRoot = "C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default",
    [switch]$SkipWait
)
# -ProfileRoot exists so this script can be validated against a copy of the profile first;
# it defaults to the real one.

$ErrorActionPreference = "Stop"
$prof = $ProfileRoot
$srcXpi = "E:\ZIAN-Papers-system\zotero-plugin-zian\zian-papers.xpi"
$dstXpi = Join-Path $prof "extensions\zian-papers@local.xpi"
$extJson = Join-Path $prof "extensions.json"
$prefsJs = Join-Path $prof "prefs.js"
$pyExe = "C:\Users\hp\.workbuddy\binaries\python\versions\3.13.12\python.exe"

if ($All) {
    $PilotTheme = ""
} elseif ([string]::IsNullOrEmpty($PilotTheme)) {
    Write-Host "[up] ERROR: pass -PilotTheme <theme> for a pilot run, or -All for a full import."
    exit 1
}

# version inside the xpi we are about to install
$srcVer = (& $pyExe -c "import zipfile,json,sys;print(json.loads(zipfile.ZipFile(sys.argv[1]).read('manifest.json').decode('utf-8'))['version'])" $srcXpi).Trim()
Write-Host "[up] source xpi version = $srcVer"
Write-Host "[up] pilotTheme = '$PilotTheme'   selftest = $Selftest"

# 1) wait for Zotero (skip only for validating this script against a copied profile)
if ($SkipWait) {
    Write-Host "[up] -SkipWait set: not waiting for Zotero (only valid with a copied -ProfileRoot)."
} elseif (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
    Write-Host "[up] Zotero is running, waiting for full exit (max $TimeoutSec s)..."
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline -and (Get-Process -Name zotero -ErrorAction SilentlyContinue)) {
        Start-Sleep -Seconds 2
    }
}
if (-not $SkipWait) {
    if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
        Write-Host "[up] TIMEOUT: Zotero still running, nothing changed."
        exit 2
    }
    Write-Host "[up] Zotero exited."
}

# 2) backups
foreach ($f in @($extJson, $prefsJs)) {
    $bak = "$f.bak-040"
    if (-not (Test-Path -LiteralPath $bak)) {
        Copy-Item -LiteralPath $f -Destination $bak -Force
        Write-Host "[up] backed up -> $bak"
    }
}

# 3) swap the xpi
Copy-Item -LiteralPath $srcXpi -Destination $dstXpi -Force
$h1 = (Get-FileHash -LiteralPath $srcXpi -Algorithm SHA256).Hash
$h2 = (Get-FileHash -LiteralPath $dstXpi -Algorithm SHA256).Hash
if ($h1 -ne $h2) { Write-Host "[up] FAILED: xpi SHA256 mismatch"; exit 3 }
Write-Host "[up] xpi replaced, SHA256 matches ($($h1.Substring(0,12))...)"

# 4) rewrite the version field in extensions.json
$j = [System.IO.File]::ReadAllText($extJson, [System.Text.Encoding]::UTF8)
$pattern = '("id":"zian-papers@local","syncGUID":"\{[^}]*\}","version":")[^"]*(")'
$m = [regex]::Match($j, $pattern)
if (-not $m.Success) { Write-Host "[up] FAILED: cannot locate zian version field in extensions.json"; exit 4 }
$oldVer = $m.Groups[0].Value -replace '^.*"version":""?', ''
$j2 = [regex]::Replace($j, $pattern, ('${1}' + $srcVer + '${2}'))
[System.IO.File]::WriteAllText($extJson, $j2, (New-Object System.Text.UTF8Encoding($false)))
# must still be valid JSON, and zian version must now be the new one
$parsed = [System.IO.File]::ReadAllText($extJson, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
$z = $parsed.addons | Where-Object { $_.id -eq "zian-papers@local" }
if (-not $z) { Write-Host "[up] FAILED: zian addon disappeared from extensions.json"; exit 5 }
if ($z.version -ne $srcVer) { Write-Host "[up] FAILED: extensions.json version is $($z.version), expected $srcVer"; exit 6 }
Write-Host "[up] extensions.json: version -> $($z.version) (JSON still valid, $($parsed.addons.Count) addons)"

# 5) prefs. allThemes is the semantic switch ("import every themed paper") and is
# independent of the plugin version -- that is the point: relying on "pilotTheme is empty"
# to mean "full import" broke twice when the code changed but the new build was not loaded.
$pairs = [ordered]@{
    "extensions.zotero.extensions.zian.pilotTheme" = $PilotTheme
    "extensions.zotero.extensions.zian.allThemes"  = $(if ($PilotTheme -eq "") { "true" } else { "false" })
    "extensions.zotero.extensions.zian.selftest"   = $Selftest
}
$text = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)
foreach ($k in $pairs.Keys) {
    $v = $pairs[$k]
    # booleans must be written unquoted so the pref service reads them as bool
    $isBool = ($v -eq "true" -or $v -eq "false")
    $jsv = $v.Replace("\", "\\").Replace('"', '\"')
    $line = $(if ($isBool) { 'user_pref("' + $k + '", ' + $v + ');' }
              else { 'user_pref("' + $k + '", "' + $jsv + '");' })
    $pp = '(?m)^user_pref\("' + [regex]::Escape($k) + '",.*$'
    if ($text -match $pp) {
        $text = [regex]::Replace($text, $pp, $line)
    } else {
        if (-not $text.EndsWith("`n")) { $text += "`r`n" }
        $text += $line + "`r`n"
    }
}
[System.IO.File]::WriteAllText($prefsJs, $text, (New-Object System.Text.UTF8Encoding($false)))
# verify (note the \r? -- prefs.js is CRLF and .NET's $ does not match before \r\n)
$after = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)
foreach ($k in $pairs.Keys) {
    $hit = [regex]::Match($after, '(?m)^user_pref\("' + [regex]::Escape($k) + '",\s*"?([^";]*)"?\);\r?$')
    if ($hit.Success) {
        $shown = $hit.Groups[1].Value
        if ($shown -eq "") { $shown = "(empty)" }
        Write-Host "[up] verified $k = $shown"
    } else {
        Write-Host "[up] FAILED to verify $k"
        exit 7
    }
}

Write-Host ""
Write-Host "[up] DONE. Start Zotero now."
Write-Host "[up] Expected: startup version=$srcVer, then selftest mode '$Selftest' runs ~12s later."
exit 0
