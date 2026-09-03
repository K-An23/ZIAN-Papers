# Probes the arXiv export API until it stops returning 429, up to a deadline.
# Usage: pwsh -File wait_arxiv.ps1 [-MaxMinutes 90]
param([int]$MaxMinutes = 90)
$deadline = (Get-Date).AddMinutes($MaxMinutes)
$py = "E:\syn_anaconda\envs\zian-papers\python.exe"
$probePy = "E:\ZIAN-Papers-system\scripts\ops\probe_arxiv.py"
$attempt = 0
while ((Get-Date) -lt $deadline) {
    $attempt++
    $result = (& $py $probePy 2>$null | Select-Object -Last 1)
    Write-Output "$(Get-Date -Format 'HH:mm:ss') probe#$attempt -> $result"
    if ($result -eq "OK") {
        Write-Output "ARXIV_READY"
        exit 0
    }
    Start-Sleep -Seconds 300
}
Write-Output "TIMEOUT_NO_READY"
exit 1
