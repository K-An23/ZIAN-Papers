# refresh-notes-when-zotero-closes.ps1
# Wait for Zotero to exit -> build+install the XPI -> set the one-shot prefs -> relaunch.
#
# Why on-exit (learned the hard way): Zotero keeps its own in-memory copy of prefs.js and
# rewrites the file when it exits, so editing prefs.js while Zotero runs gets overwritten.
#
# What it sets:
#   extensions.zotero.extensions.zian.onceRefreshNotes = true   -> rewrite ALL existing notes
#       with the current note layout (the plugin auto-resets this pref after it runs)
#   extensions.zotero.extensions.zian.onceWriteNotes   = false  -> stop the old "fill missing"
#       pass from running on every startup (it was never being reset)
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM as ANSI
# (GBK here) and mangles non-ASCII bytes, which breaks parsing.

param(
    [int]$TimeoutSec = 14400,
    [switch]$NoRelaunch
)

$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py   = 'E:\syn_anaconda\envs\zian-papers\python.exe'
$profileRoot = 'C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default'
$prefsJs = Join-Path $profileRoot 'prefs.js'
$extJson = Join-Path $profileRoot 'extensions.json'
$srcXpi = Join-Path $here 'zian-papers.xpi'
$dstXpi = Join-Path $profileRoot 'extensions\zian-papers@local.xpi'
$status = Join-Path $here 'zian-install-status.json'

function Write-Status($obj) {
    $obj | ConvertTo-Json -Depth 5 | Set-Content -Path $status -Encoding UTF8
}
function Zotero-Alive {
    $p = Get-Process zotero -ErrorAction SilentlyContinue
    return ($null -ne $p -and @($p).Count -gt 0)
}

Write-Host "[refresh] waiting for Zotero to exit (timeout $TimeoutSec s)..."
# 0.5 s polling (was 3 s): a manual "quit + instantly reopen" leaves a gap shorter than
# 3 s, so the old loop never saw Zotero gone and the install silently never happened
# (hit for real on 2026-10-04: user restarted, status file kept saying 0.23.9).
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$waited = 0
while (Zotero-Alive) {
    if ((Get-Date) -gt $deadline) {
        Write-Host "[refresh] timeout: Zotero still running, giving up."
        Write-Status @{ state = 'timeout'; at = (Get-Date).ToString('s') }
        exit 3
    }
    Start-Sleep -Milliseconds 500
    $waited += 0.5
    if (($waited % 60) -lt 0.5) { Write-Host "[refresh] waited $([int]$waited) s..." }
}
Write-Host "[refresh] Zotero exited."
# settle: Zotero flushes prefs.js right at shutdown; give it a moment before rewriting it
Start-Sleep -Seconds 3
if (Zotero-Alive) {
    Write-Host "[refresh] Zotero came back; aborting."
    Write-Status @{ state = 'abort_relaunched'; at = (Get-Date).ToString('s') }
    exit 4
}

# ---- 0) clear the compiled-script cache ----
# Gecko keeps a *compiled script* cache in the LOCAL profile (startupCache/*.little). On
# 2026-10-04 this bit us: 0.23.10 was installed, Zotero was restarted, and the plugin still
# executed the PREVIOUS zian.js -- the diag fingerprint read tag=...fp24 while the same file
# read back through rootURI had the new script's char/byte counts and the installed file did
# contain the fix. Consequence: the whole note rewrite ran with the old (buggy) renderer.
# Deleting the cache is safe (rebuilt on next start); install-when-zotero-closes.ps1 already
# does this for exactly the same reason.
$localProfile = 'C:\Users\hp\AppData\Local\Zotero\Zotero\Profiles\uez5xscs.default'
$startupCache = Join-Path $localProfile 'startupCache'
if (Test-Path -LiteralPath $startupCache) {
    try {
        Remove-Item -LiteralPath $startupCache -Recurse -Force
        Write-Host "[refresh] cleared startupCache (compiled-script cache)"
    } catch {
        Write-Host "[refresh] warning: could not clear startupCache: $($_.Exception.Message)"
    }
} else {
    Write-Host "[refresh] no startupCache to clear."
}

# ---- 1) build ----
Write-Host "[refresh] building xpi..."
$build = & $py (Join-Path $here 'build_xpi.py') 2>&1 | Out-String
Write-Host $build
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $srcXpi)) {
    Write-Host "[refresh] build failed."
    Write-Status @{ state = 'build_failed'; at = (Get-Date).ToString('s') }
    exit 5
}

# ---- 2) install ----
if (Test-Path -LiteralPath $dstXpi) { Copy-Item -LiteralPath $dstXpi -Destination "$dstXpi.bak" -Force }
Copy-Item -LiteralPath $srcXpi -Destination $dstXpi -Force
$h1 = (Get-FileHash -LiteralPath $srcXpi -Algorithm SHA256).Hash
$h2 = (Get-FileHash -LiteralPath $dstXpi -Algorithm SHA256).Hash
if ($h1 -ne $h2) {
    Write-Host "[refresh] FAILED: installed xpi hash mismatch."
    Write-Status @{ state = 'hash_mismatch'; at = (Get-Date).ToString('s') }
    exit 6
}
$srcVer = (& $py -c "import zipfile,json,sys;print(json.loads(zipfile.ZipFile(sys.argv[1]).read('manifest.json').decode('utf-8'))['version'])" $srcXpi).Trim()
Write-Host "[refresh] xpi installed, version = $srcVer"

# ---- 3) sync extensions.json version ----
$j = [System.IO.File]::ReadAllText($extJson, [System.Text.Encoding]::UTF8)
$pattern = '("id":"zian-papers@local","syncGUID":"\{[^}]*\}","version":")[^"]*(")'
if ([regex]::IsMatch($j, $pattern)) {
    $ebak = "$extJson.bak-refresh"
    if (-not (Test-Path -LiteralPath $ebak)) { Copy-Item -LiteralPath $extJson -Destination $ebak -Force }
    $j2 = [regex]::Replace($j, $pattern, ('${1}' + $srcVer + '${2}'))
    [System.IO.File]::WriteAllText($extJson, $j2, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "[refresh] extensions.json version -> $srcVer"
}

# ---- 4) one-shot prefs (BEFORE relaunching) ----
# Re-check before writing prefs.js: if Zotero was reopened in the meantime it holds prefs
# in memory and will overwrite our write on exit, silently losing the one-shot flag.
# Failing this step is better than writing a file that is about to be clobbered.
if (Zotero-Alive) {
    Write-Host "[refresh] Zotero reopened before prefs write; aborting."
    Write-Status @{ state = 'abort_relaunched'; at = (Get-Date).ToString('s') }
    exit 4
}
$bak = "$prefsJs.bak-refresh"
if (-not (Test-Path -LiteralPath $bak)) { Copy-Item -LiteralPath $prefsJs -Destination $bak -Force }

$text = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)
$set = [ordered]@{
    'extensions.zotero.extensions.zian.onceRefreshNotes' = 'true'
    'extensions.zotero.extensions.zian.onceWriteNotes'   = 'false'
}
foreach ($k in $set.Keys) {
    $line = 'user_pref("' + $k + '", ' + $set[$k] + ');'
    $pp = '(?m)^user_pref\("' + [regex]::Escape($k) + '",.*$'
    if ($text -match $pp) {
        $text = [regex]::Replace($text, $pp, $line)
    }
    else {
        if (-not $text.EndsWith("`n")) { $text += "`r`n" }
        $text += $line + "`r`n"
    }
    Write-Host "[refresh] set $k = $($set[$k])"
}
[System.IO.File]::WriteAllText($prefsJs, $text, (New-Object System.Text.UTF8Encoding($false)))

# ---- 5) verify ----
$after = [System.IO.File]::ReadAllText($prefsJs, [System.Text.Encoding]::UTF8)
$okAll = $true
foreach ($k in $set.Keys) {
    $hit = [regex]::Match($after, '(?m)^user_pref\("' + [regex]::Escape($k) + '",\s*(true|false)\);\r?$')
    if ($hit.Success) { Write-Host "[refresh] verified $k = $($hit.Groups[1].Value)" }
    else { Write-Host "[refresh] FAILED to verify $k"; $okAll = $false }
}
if (-not $okAll) {
    Write-Status @{ state = 'prefs_verify_failed'; at = (Get-Date).ToString('s') }
    exit 7
}

Write-Status @{ state = 'installed'; version = $srcVer; at = (Get-Date).ToString('s') }

if ($NoRelaunch) {
    Write-Host "[refresh] done. Not relaunching (per flag)."
    exit 0
}

Write-Host "[refresh] relaunching Zotero (it will rewrite all notes on startup)..."
Start-Process -FilePath 'F:\Zotero\zotero.exe'
Start-Sleep -Seconds 25
if (Zotero-Alive) {
    Write-Host "[refresh] Zotero relaunched with $srcVer."
    Write-Status @{ state = 'installed_and_relaunched'; version = $srcVer; at = (Get-Date).ToString('s') }
} else {
    Write-Host "[refresh] warning: Zotero did not start; open it manually."
}
exit 0
