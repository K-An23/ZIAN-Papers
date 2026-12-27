# ZIAN Papers 后端自动启动脚本（兼容 Windows PowerShell 5.1 与 7）
# 用途：登录自启（注册表 Run / 计划任务）调用；已有实例则跳过；
#       否则在候选端口里挑第一个空闲端口启动 uvicorn，并把实际地址写入日志。
# 手动运行（附带打开浏览器）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File "E:\ZIAN-Papers-system\backend\scripts\ops\start-backend.ps1" -OpenBrowser
param(
    [switch]$OpenBrowser
)
$ErrorActionPreference = 'Stop'

$python = 'E:\syn_anaconda\envs\zian-papers\python.exe'
$work = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$logDir = Join-Path $work 'logs'
$candidates = @(8765, 8766, 8767, 8768, 8769)   # 默认 8765，被占用时自动顺延

if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
}

# 检测某个端口当前是否空闲
function Test-PortFree {
    param([int]$port)
    $probe = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $port)
    $started = $false
    try {
        $probe.Start()
        $started = $true
    }
    catch {
        $started = $false
    }
    finally {
        $probe.Stop()
    }
    return $started
}

# 若已有本系统实例在跑（同一 python + uvicorn app.main:app），直接退出避免双开
$alreadyRunning = $false
try {
    $procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction Stop | Where-Object { $_.CommandLine -like '*app.main:app*' }
    if ($procs) {
        $alreadyRunning = $true
    }
}
catch {
    # 权限不足拿不到进程列表时忽略，交给端口检测兜底
}

if ($alreadyRunning) {
    Write-Output '[autostart] ZIAN backend already running, skip.'
    exit 0
}

$port = $null
foreach ($p in $candidates) {
    if (Test-PortFree $p) {
        $port = $p
        break
    }
}

if (-not $port) {
    $msg = "[autostart] No free port in $($candidates -join ', '), skip."
    Write-Output $msg
    Add-Content -Path (Join-Path $logDir 'autostart.log') -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $msg)
    exit 1
}

$outLog = Join-Path $logDir 'autostart.out.log'
$errLog = Join-Path $logDir 'autostart.err.log'

Start-Process -FilePath $python `
    -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$port") `
    -WorkingDirectory $work `
    -WindowStyle Hidden `
    -RedirectStandardOutput $outLog `
    -RedirectStandardError $errLog | Out-Null

$url = "http://localhost:$port"
$msg = "[autostart] ZIAN backend started -> $url (log: $errLog)"
Write-Output $msg
Add-Content -Path (Join-Path $logDir 'autostart.log') -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $msg)

if ($OpenBrowser) {
    Start-Sleep -Seconds 4
    Start-Process "$url/conferences.html"
}
