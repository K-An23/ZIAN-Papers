# Toggle ZIAN backend between "static mode" (plugin owns writes) and "normal mode".
#
# Why this exists
# ---------------
# The uvicorn backend IS the ZIAN web UI (http://localhost:8765 serves the page).
# It holds a database connection, and the database is in WAL mode, which allows many
# readers but only ONE writer. If the backend and the Zotero plugin both write, that is
# two writers -> corruption risk. So they must not both write.
#
#   -On   : stop the backend, disable its autostart, write a marker file telling the
#           plugin "the backend has yielded, direct DB writes are allowed".
#           The ZIAN UI becomes unavailable until you run -Off.
#   -Off  : restore everything -- remove the marker, restore the autostart entry,
#           and start the backend again.
#   (no switch) : report current state.
#
# Everything this script changes is reversible; the registry entry is backed up to a
# .reg file before being removed.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM as ANSI
# (GBK here) and mangles non-ASCII bytes, which breaks parsing.

param(
    [switch]$On,
    [switch]$Off,
    [string]$ProfileRoot = "C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
)

$ErrorActionPreference = "Stop"

$runKey   = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$runName  = "ZIANPapersBackend"
$marker   = Join-Path $ProfileRoot "zian-static-mode.json"
$regBak   = Join-Path $ProfileRoot "zian-static-mode-RunEntryBackup.reg"
$startPs1 = "E:\ZIAN-Papers-system\backend\scripts\ops\start-backend.ps1"

function Get-BackendProcs {
    # Identify by command line, not by port: the start script may pick 8766..8769
    # if 8765 is taken, so port probing alone can miss a running backend.
    try {
        Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction Stop |
            Where-Object { $_.CommandLine -and $_.CommandLine -like '*app.main:app*' }
    }
    catch {
        @()
    }
}

function Get-PortListening {
    try {
        (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction Stop | Select-Object -First 1)
    }
    catch {
        $null
    }
}

function Show-State {
    $procs = @(Get-BackendProcs)
    $listen = Get-PortListening
    $hasMarker = Test-Path -LiteralPath $marker
    $hasRun = $null -ne (Get-ItemProperty -Path $runKey -Name $runName -ErrorAction SilentlyContinue)

    Write-Host "[static] backend processes : $(if ($procs.Count) { $procs.Count.ToString() + ' running' } else { 'none' })"
    foreach ($p in $procs) { Write-Host "[static]   pid=$($p.ProcessId)" }
    Write-Host "[static] port 8765 listener : $(if ($listen) { 'yes (pid ' + $listen.OwningProcess + ')' } else { 'no' })"
    Write-Host "[static] autostart entry    : $(if ($hasRun) { 'present' } else { 'removed' })"
    Write-Host "[static] static-mode marker : $(if ($hasMarker) { 'present -> plugin MAY write' } else { 'absent -> plugin MUST NOT write while backend runs' })"
    if ($hasMarker) {
        try { Write-Host "[static] marker content     : " (Get-Content -LiteralPath $marker -Raw) } catch {}
    }
}

if ($On -and $Off) {
    Write-Host "[static] ERROR: pass either -On or -Off, not both."
    exit 1
}

if (-not $On -and -not $Off) {
    Show-State
    exit 0
}

if ($On) {
    Write-Host "[static] switching to STATIC MODE (plugin becomes the only writer)"

    # 1) stop backend processes
    $procs = @(Get-BackendProcs)
    if ($procs.Count) {
        foreach ($p in $procs) {
            Write-Host "[static] stopping backend pid=$($p.ProcessId)"
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Seconds 2
    }
    else {
        Write-Host "[static] no backend process found (nothing to stop)"
    }

    # 2) disable autostart, backing up the entry first
    $val = (Get-ItemProperty -Path $runKey -Name $runName -ErrorAction SilentlyContinue).$runName
    if ($val) {
        if (-not (Test-Path -LiteralPath $regBak)) {
            $esc = $val.Replace('\', '\\').Replace('"', '\"')
            $regText = @"
Windows Registry Editor Version 5.00

[HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run]
"$runName"="$esc"
"@
            [System.IO.File]::WriteAllText($regBak, $regText, (New-Object System.Text.UTF8Encoding($false)))
            Write-Host "[static] autostart entry backed up -> $regBak"
        }
        Remove-ItemProperty -Path $runKey -Name $runName -Force
        Write-Host "[static] autostart entry removed (restore with -Off)"
    }
    else {
        Write-Host "[static] autostart entry already absent"
    }

    # 3) write the marker the plugin reads
    $payload = [ordered]@{
        on            = $true
        ts            = [int][double]::Parse((Get-Date -UFormat %s))
        note          = "plugin owns writes; ZIAN backend stopped by zian-static.ps1 -On"
        backendStopped = ($procs.Count -gt 0)
        autostartRemoved = [bool]$val
    } | ConvertTo-Json
    [System.IO.File]::WriteAllText($marker, $payload, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "[static] marker written -> $marker"

    Write-Host ""
    Write-Host "[static] DONE. The plugin may now write the ZIAN database."
    Write-Host "[static] NOTE: the ZIAN web UI is now unavailable. Run -Off to bring it back."
    Show-State
    exit 0
}

if ($Off) {
    Write-Host "[static] restoring NORMAL MODE (backend back in charge)"

    # 1) remove marker first, so the plugin stops writing immediately
    if (Test-Path -LiteralPath $marker) {
        Remove-Item -LiteralPath $marker -Force
        Write-Host "[static] marker removed"
    }
    else {
        Write-Host "[static] marker already absent"
    }

    # 2) restore autostart entry
    if (Test-Path -LiteralPath $regBak) {
        $line = [System.IO.File]::ReadAllText($regBak)
        $m = [regex]::Match($line, '"' + [regex]::Escape($runName) + '"="(.*)"\s*$', [System.Text.RegularExpressions.RegexOptions]::Multiline)
        if ($m.Success) {
            $cmd = $m.Groups[1].Value.Replace('\\', '\').Replace('\"', '"')
            New-ItemProperty -Path $runKey -Name $runName -Value $cmd -PropertyType String -Force | Out-Null
            Write-Host "[static] autostart entry restored"
        }
        else {
            Write-Host "[static] WARNING: could not parse backup $regBak"
        }
    }
    else {
        Write-Host "[static] no autostart backup found; not restoring that entry"
    }

    # 3) start backend again
    if (Test-Path -LiteralPath $startPs1) {
        Write-Host "[static] starting backend via $startPs1"
        $shell = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
        Start-Process -FilePath $shell -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $startPs1) -WindowStyle Hidden
        Start-Sleep -Seconds 5
    }
    else {
        Write-Host "[static] WARNING: start script not found: $startPs1"
    }

    Write-Host ""
    Write-Host "[static] DONE. ZIAN UI should be back at http://localhost:8765"
    Show-State
    exit 0
}
