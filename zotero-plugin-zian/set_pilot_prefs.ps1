# Configure ZIAN plugin prefs for a pilot import, then you restart Zotero.
#
# Why a waiter: Zotero rewrites prefs.js when it exits and keeps its own copy in memory,
# so editing prefs.js while Zotero runs is pointless (and the old wait-install lesson
# applies: a file swap does not take effect until the next start).
#
# What it sets (real key names - Zotero nests every pref under extensions.zotero.):
#   extensions.zotero.extensions.zian.pilotTheme = <theme>   -> only import this one theme
#   extensions.zotero.extensions.zian.selftest   = <mode>    -> auto-verify on startup
#
# NOTE: keep this file pure ASCII. Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM
# as ANSI (GBK here) and mangles non-ASCII bytes, which breaks parsing.

param(
    [string]$PilotTheme = "",
    [string]$Selftest = "dryrun",
    [switch]$All,
    [int]$TimeoutSec = 1800
)

$ErrorActionPreference = "Stop"
$prof = "C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
$prefs = Join-Path $prof "prefs.js"

# -All means "import every themed paper": pilotTheme becomes an empty string.
# Without -All an empty -PilotTheme would be an easy accidental way to wipe the pilot
# setting, so require the explicit switch.
if ($All) {
    $PilotTheme = ""
} elseif ([string]::IsNullOrEmpty($PilotTheme)) {
    Write-Host "[cfg] ERROR: pass -PilotTheme <theme> for a pilot run, or -All for a full import."
    exit 1
}

$pairs = [ordered]@{
    "extensions.zotero.extensions.zian.pilotTheme" = $PilotTheme
    "extensions.zotero.extensions.zian.selftest"   = $Selftest
}

Write-Host "[cfg] target: $prefs"
Write-Host "[cfg] will set:"
foreach ($k in $pairs.Keys) {
    $shown = $pairs[$k]
    if ($shown -eq "") { $shown = "(empty = full import)" }
    Write-Host ("[cfg]   {0} = {1}" -f $k, $shown)
}

# 1) wait for Zotero to fully exit
if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
    Write-Host "[cfg] Zotero is running, waiting for full exit (max $TimeoutSec s)..."
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline -and (Get-Process -Name zotero -ErrorAction SilentlyContinue)) {
        Start-Sleep -Seconds 2
    }
}
if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
    Write-Host "[cfg] TIMEOUT: Zotero still running, nothing changed."
    exit 2
}
Write-Host "[cfg] Zotero exited."

# 2) back up
$bak = "$prefs.bak-before-pilot"
if (-not (Test-Path -LiteralPath $bak)) {
    Copy-Item -LiteralPath $prefs -Destination $bak -Force
    Write-Host "[cfg] backed up -> $bak"
} else {
    Write-Host "[cfg] backup already exists: $bak"
}

# 3) rewrite the two keys (replace if present, append if absent)
$text = [System.IO.File]::ReadAllText($prefs, [System.Text.Encoding]::UTF8)
foreach ($k in $pairs.Keys) {
    $v = $pairs[$k]
    # escape JS string value
    $jsv = $v.Replace("\", "\\").Replace('"', '\"')
    $line = 'user_pref("' + $k + '", "' + $jsv + '");'
    $pattern = '(?m)^user_pref\("' + [regex]::Escape($k) + '",.*$'
    if ($text -match $pattern) {
        $text = [regex]::Replace($text, $pattern, $line)
        Write-Host "[cfg] replaced: $k"
    } else {
        if (-not $text.EndsWith("`n")) { $text += "`r`n" }
        $text += $line + "`r`n"
        Write-Host "[cfg] appended: $k"
    }
}
[System.IO.File]::WriteAllText($prefs, $text, (New-Object System.Text.UTF8Encoding($false)))

# 4) verify by reading back
# NOTE: the trailing `\r?` is required. prefs.js uses CRLF line endings, and .NET's `$`
# in multiline mode matches only before `\n`, so a pattern ending in `\);$` never matches
# a line that actually ends with `;\r\n`. That bug made this verification report FAILED
# even though the write had succeeded.
$after = [System.IO.File]::ReadAllText($prefs, [System.Text.Encoding]::UTF8)
$okAll = $true
foreach ($k in $pairs.Keys) {
    $hit = [regex]::Match($after, '(?m)^user_pref\("' + [regex]::Escape($k) + '",\s*"(.*)"\);\r?$')
    if ($hit.Success) {
        Write-Host ("[cfg] verified {0} = {1}" -f $k, $hit.Groups[1].Value)
    } else {
        Write-Host "[cfg] FAILED to verify $k"
        $okAll = $false
    }
}
if (-not $okAll) { exit 3 }

Write-Host ""
Write-Host "[cfg] DONE. Start Zotero now; the plugin will auto-run selftest mode '$Selftest'"
Write-Host "[cfg] about 12s after startup and write results into zian-diag.json."
