# Keep the ZIAN journal executor alive (auto-restart).
#
# What it is for
# --------------
# After the FTS-trigger problem was fixed (see zian-rebuild-papers.py), the Zotero plugin
# should be able to write the `papers` table directly, so this executor is only a FALLBACK:
# if a direct write ever fails, the plugin queues the operation into
#   <profile>\zian-outbox.json
# and this process applies it (with its own backup + SQL whitelist + all-or-nothing transaction).
#
# Smart idle mode
# ---------------
# With -SmartIdle the watcher sleeps while there is nothing to do and only wakes when the
# outbox file's timestamp changes, so it costs ~nothing while the direct path works.
#
# Usage
# -----
#   powershell -NoProfile -ExecutionPolicy Bypass -File start-executor.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File start-executor.ps1 -SmartIdle
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM as ANSI
# (GBK here) and mangles non-ASCII bytes, which breaks parsing.

param(
    [switch]$SmartIdle,
    [int]$RestartDelaySec = 10,
    # Smart-idle polling interval. Checking a file's mtime is cheap (no read of contents),
    # so 1 second keeps the total "drag -> applied" latency around 2 seconds.
    [int]$PollMs = 1000
)

$ErrorActionPreference = "Continue"
$root = $PSScriptRoot
$py = "E:\syn_anaconda\envs\zian-papers\python.exe"
$apply = Join-Path $root "zian-apply.py"
$arxiv = Join-Path $root "zian-arxiv.py"
$prof = "C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
$outbox = Join-Path $prof "zian-outbox.json"
# External-library search/import requests (Phase 6). The plugin only WRITES this file;
# this watcher runs the handler, so "only the executor writes ZIAN" still holds.
$arxivReq = Join-Path $prof "zian-arxiv-request.json"

if (-not (Test-Path -LiteralPath $py)) {
    Write-Host "[exec] ERROR: python not found: $py"
    exit 1
}
if (-not (Test-Path -LiteralPath $apply)) {
    Write-Host "[exec] ERROR: executor not found: $apply"
    exit 1
}

Write-Host "[exec] python  : $py"
Write-Host "[exec] apply   : $apply"
Write-Host "[exec] outbox  : $outbox"
Write-Host "[exec] smartIdle: $SmartIdle"

if ($SmartIdle) {
    # Poll the outbox mtime; invoke the executor only when it actually changes.
    # NOTE: this mode never starts `zian-apply.py --watch`, so anything that lives in the
    # Python watch loop would silently never run. The arXiv request file MUST therefore be
    # polled here as well -- otherwise the "search external library" window just times out.
    Write-Host "[exec] smart-idle mode: polling every $PollMs ms, waking only on outbox/arxiv-request change."
    $last = $null
    $lastArxiv = $null
    while ($true) {
        try {
            if (Test-Path -LiteralPath $outbox) {
                $m = (Get-Item -LiteralPath $outbox).LastWriteTimeUtc.Ticks
                if ($m -ne $last) {
                    $last = $m
                    Write-Host "[exec] outbox changed, running executor..."
                    & $py $apply --profile $prof
                }
            }
            if ((Test-Path -LiteralPath $arxiv) -and (Test-Path -LiteralPath $arxivReq)) {
                $am = (Get-Item -LiteralPath $arxivReq).LastWriteTimeUtc.Ticks
                if ($am -ne $lastArxiv) {
                    $lastArxiv = $am
                    Write-Host "[exec] external search request detected, handling..."
                    & $py $arxiv handle --path $arxivReq
                }
            }
        }
        catch {
            Write-Host "[exec] watch error: $($_.Exception.Message)"
        }
        Start-Sleep -Milliseconds $PollMs
    }
}
else {
    while ($true) {
        try {
            Write-Host "[exec] starting executor --watch ..."
            & $py $apply --profile $prof --watch
            Write-Host "[exec] executor exited, restarting in $RestartDelaySec s"
        }
        catch {
            Write-Host "[exec] executor crashed: $($_.Exception.Message)"
        }
        Start-Sleep -Seconds $RestartDelaySec
    }
}
