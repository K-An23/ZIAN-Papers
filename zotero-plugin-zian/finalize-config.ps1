# One-shot, on-exit configuration for the ZIAN plugin (Zotero must be closed).
#
# Why on-exit: Zotero keeps its own in-memory copy of prefs.js and rewrites the file when
# it exits, so editing prefs.js while Zotero runs gets overwritten (this bit us once).
#
# What it sets:
#   extensions.zian.writeEnabled      = true   -> allow writing the ZIAN DB (via executor)
#   extensions.zian.autoSyncTheme     = true   -> drag a paper, theme syncs automatically
#   extensions.zian.autoNote          = true   -> write AI-summary notes
#   extensions.zian.selftest          = ""     -> disable the startup self-test (wasted ~63s/start)
#   extensions.zian.diagWrite         = false  -> disable the write probe
#   and removes the leftover selftestProbe value
#   and syncs extensions.json's version to the freshly built .xpi
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM as ANSI
# (GBK here) and mangles non-ASCII bytes, which breaks parsing.

param(
    [int]$TimeoutSec = 3600,
    [switch]$SkipWait,
    [string]$ProfileRoot = "C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$prefsJs = Join-Path $ProfileRoot "prefs.js"
$extJson = Join-Path $ProfileRoot "extensions.json"
$srcXpi = Join-Path $root "zian-papers.xpi"
$dstXpi = Join-Path $ProfileRoot "extensions\zian-papers@local.xpi"
$py = "C:\Users\hp\.workbuddy\binaries\python\versions\3.13.12\python.exe"

# ---- wait for Zotero to close -------------------------------------------------
if (-not $SkipWait) {
    if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
        Write-Host "[finalize] Zotero is running; will apply when it closes (max $TimeoutSec s)."
        $deadline = (Get-Date).AddSeconds($TimeoutSec)
        while ((Get-Date) -lt $deadline -and (Get-Process -Name zotero -ErrorAction SilentlyContinue)) {
            Start-Sleep -Seconds 3
        }
    }
    if (Get-Process -Name zotero -ErrorAction SilentlyContinue) {
        Write-Host "[finalize] TIMEOUT: Zotero still running, nothing changed."
        exit 2
    }
    Write-Host "[finalize] Zotero closed; applying."
}

# ---- 1) install the freshly built xpi and sync its version metadata -------------
if (Test-Path -LiteralPath $srcXpi) {
    Copy-Item -LiteralPath $srcXpi -Destination $dstXpi -Force
    $h1 = (Get-FileHash -LiteralPath $srcXpi -Algorithm SHA256).Hash
    $h2 = (Get-FileHash -LiteralPath $dstXpi -Algorithm SHA256).Hash
    if ($h1 -ne $h2) { Write-Host "[finalize] FAILED: xpi hash mismatch"; exit 3 }
    $srcVer = (& $py -c "import zipfile,json,sys;print(json.loads(zipfile.ZipFile(sys.argv[1]).read('manifest.json').decode('utf-8'))['version'])" $srcXpi).Trim()
    Write-Host "[finalize] xpi installed, version = $srcVer"

    $j = [System.IO.File]::ReadAllText($extJson, [System.Text.Encoding]::UTF8)
    $pattern = '("id":"zian-papers@local","syncGUID":"\{[^}]*\}","version":")[^"]*(")'
    if ([regex]::IsMatch($j, $pattern)) {
        $bak = "$extJson.bak-finalize"
        if (-not (Test-Path -LiteralPath $bak)) { Copy-Item -LiteralPath $extJson -Destination $bak -Force }
        $j2 = [regex]::Replace($j, $pattern, ('${1}' + $srcVer + '${2}'))
        [System.IO.File]::WriteAllText($extJson, $j2, (New-Object System.Text.UTF8Encoding($false)))
        $parsed = ([System.IO.File]::ReadAllText($extJson, [System.Text.Encoding]::UTF8) | ConvertFrom-Json)
        $z = $parsed.addons | Where-Object { $_.id -eq "zian-papers@local" }
        if ($z -and $z.version -eq $srcVer) {
            Write-Host "[finalize] extensions.json version -> $($z.version) (JSON valid, $($parsed.addons.Count) addons)"
        } else {
            Write-Host "[finalize] FAILED: extensions.json version not updated"; exit 4
        }
    }
}

# ---- 2) write the plugin prefs -------------------------------------------------
$boolPrefs = [ordered]@{
    "extensions.zotero.extensions.zian.writeEnabled"  = "true"
    "extensions.zotero.extensions.zian.autoSyncTheme" = "true"
    "extensions.zotero.extensions.zian.autoNote"      = "true"
    "extensions.zotero.extensions.zian.diagWrite"     = "false"
    # one-shot actions, consumed on the next start:
    #   onceCreateFolders -> build any ZIAN theme folder missing under ZIAN-Papers
    #                        (this is how a theme that exists only in ZIAN's papers table,
    #                         not in Zotero, gets its folder -- without needing any click)
    #   onceReport        -> write <profile>\zian-once-report.json comparing ZIAN themes
    #                        against Zotero folders, so I can verify from outside
    "extensions.zotero.extensions.zian.onceCreateFolders" = "true"
    "extensions.zotero.extensions.zian.onceReport"        = "true"
    #   onceWriteNotes    -> write the ZIAN AI-summary note for every mirrored paper that
    #                        still lacks one. Notes are only produced when a paper's pane
    #                        renders, so a bulk import leaves most of them missing
    #                        (measured: 61 had notes out of 402 papers that have summaries)
    "extensions.zotero.extensions.zian.onceWriteNotes"    = "true"
}
$stringPrefs = [ordered]@{
    "extensions.zotero.extensions.zian.selftest" = ""
}

$bak = "$prefsJs.bak-finalize"
if (-not (Test-Path -LiteralPath $bak)) { Copy-Item -LiteralPath $prefsJs -Destination $bak -Force; Write-Host "[finalize] prefs backed up -> $bak" }

$text = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)
foreach ($k in $boolPrefs.Keys) {
    $line = 'user_pref("' + $k + '", ' + $boolPrefs[$k] + ');'
    $pp = '(?m)^user_pref\("' + [regex]::Escape($k) + '",.*$'
    if ($text -match $pp) { $text = [regex]::Replace($text, $pp, $line) } else { if (-not $text.EndsWith("`n")) { $text += "`r`n" }; $text += $line + "`r`n" }
    Write-Host "[finalize] set $k = $($boolPrefs[$k])"
}
foreach ($k in $stringPrefs.Keys) {
    $line = 'user_pref("' + $k + '", "");'
    $pp = '(?m)^user_pref\("' + [regex]::Escape($k) + '",.*$'
    if ($text -match $pp) { $text = [regex]::Replace($text, $pp, $line) } else { if (-not $text.EndsWith("`n")) { $text += "`r`n" }; $text += $line + "`r`n" }
    Write-Host "[finalize] cleared $k"
}
$probeKey = "extensions.zotero.extensions.zian.selftestProbe"
$pp2 = '(?m)^user_pref\("' + [regex]::Escape($probeKey) + '",.*\r?\n?'
if ($text -match $pp2) { $text = [regex]::Replace($text, $pp2, ''); Write-Host "[finalize] removed $probeKey" }

[System.IO.File]::WriteAllText($prefsJs, $text, (New-Object System.Text.UTF8Encoding($false)))

# ---- 3) verify (note the \r? : prefs.js is CRLF and .NET's $ does not match before \r\n)
$after = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)
$okAll = $true
foreach ($k in $boolPrefs.Keys) {
    $hit = [regex]::Match($after, '(?m)^user_pref\("' + [regex]::Escape($k) + '",\s*(true|false)\);\r?$')
    if ($hit.Success) { Write-Host "[finalize] verified $k = $($hit.Groups[1].Value)" }
    else { Write-Host "[finalize] FAILED to verify $k"; $okAll = $false }
}
$hitS = [regex]::Match($after, '(?m)^user_pref\("' + [regex]::Escape("extensions.zotero.extensions.zian.selftest") + '",\s*""\);\r?$')
if ($hitS.Success) { Write-Host "[finalize] verified selftest = (empty)" } else { Write-Host "[finalize] FAILED to verify selftest"; $okAll = $false }
if ($okAll) { Write-Host "[finalize] DONE. Start Zotero."; exit 0 } else { exit 5 }
