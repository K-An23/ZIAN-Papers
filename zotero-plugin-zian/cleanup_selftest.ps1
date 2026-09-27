# Pending housekeeping, applied the next time Zotero is closed.
#
# 1. turn OFF the startup self-test (extensions.zian.selftest). It was a temporary probe:
#    while it is set, every Zotero start re-runs a full ZIAN read + 1045-paper dry run
#    (~30s of wasted work at every launch).
# 2. drop the throwaway selftestProbe pref the probe wrote.
# 3. also make sure allThemes is left OFF, so a future import is only started deliberately
#    from the Tools menu and never automatically.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM as ANSI
# (GBK here) and mangles non-ASCII bytes, which breaks parsing.

param(
    [string]$ProfileRoot = "C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default",
    [int]$TimeoutSec = 21600,
    [switch]$SkipWait
)

$ErrorActionPreference = "Stop"
$prefsJs = Join-Path $ProfileRoot "prefs.js"

Write-Host "[clean] target: $prefsJs"
if ($SkipWait) {
    Write-Host "[clean] -SkipWait set: not waiting (only valid with a copied -ProfileRoot)."
} elseif (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
    Write-Host "[clean] Zotero is running; will act when it closes (max $TimeoutSec s)."
    Write-Host "[clean] no need to quit for this -- it runs whenever you next close Zotero."
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline -and (Get-Process -Name zotero -ErrorAction SilentlyContinue)) {
        Start-Sleep -Seconds 5
    }
}
if (-not $SkipWait) {
    if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
        Write-Host "[clean] TIMEOUT: Zotero still running, nothing changed."
        exit 2
    }
    Write-Host "[clean] Zotero is closed; applying."
}

$bak = "$prefsJs.bak-clean"
if (-not (Test-Path -LiteralPath $bak)) {
    Copy-Item -LiteralPath $prefsJs -Destination $bak -Force
    Write-Host "[clean] backed up -> $bak"
}

$text = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)

# set selftest to empty, allThemes to false; remove selftestProbe entirely
$tasks = @(
    @{ key = "extensions.zotero.extensions.zian.selftest";  line = 'user_pref("extensions.zotero.extensions.zian.selftest", "");' },
    @{ key = "extensions.zotero.extensions.zian.allThemes"; line = 'user_pref("extensions.zotero.extensions.zian.allThemes", false);' }
)
foreach ($t in $tasks) {
    $pp = '(?m)^user_pref\("' + [regex]::Escape($t.key) + '",.*$'
    if ($text -match $pp) {
        $text = [regex]::Replace($text, $pp, $t.line)
        Write-Host "[clean] set $($t.key)"
    } else {
        if (-not $text.EndsWith("`n")) { $text += "`r`n" }
        $text += $t.line + "`r`n"
        Write-Host "[clean] appended $($t.key)"
    }
}
$probeKey = "extensions.zotero.extensions.zian.selftestProbe"
$pp2 = '(?m)^user_pref\("' + [regex]::Escape($probeKey) + '",.*\r?\n?'
if ($text -match $pp2) {
    $text = [regex]::Replace($text, $pp2, '')
    Write-Host "[clean] removed $probeKey"
}

[System.IO.File]::WriteAllText($prefsJs, $text, (New-Object System.Text.UTF8Encoding($false)))

# verify
$after = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)
foreach ($t in $tasks) {
    $hit = [regex]::Match($after, '(?m)^user_pref\("' + [regex]::Escape($t.key) + '",\s*"?([^";]*)"?\);\r?$')
    if ($hit.Success) {
        $shown = $hit.Groups[1].Value
        if ($shown -eq "") { $shown = "(empty = off)" }
        Write-Host "[clean] verified $($t.key) = $shown"
    } else {
        Write-Host "[clean] FAILED to verify $($t.key)"
        exit 3
    }
}
if ($after -match [regex]::Escape($probeKey)) {
    Write-Host "[clean] WARNING: $probeKey still present"
} else {
    Write-Host "[clean] verified $probeKey removed"
}

Write-Host ""
Write-Host "[clean] DONE. Next Zotero start will NOT auto-run the import self-test."
Write-Host "[clean] Importing is now only started on purpose, from Tools -> ZIAN menu."
exit 0
