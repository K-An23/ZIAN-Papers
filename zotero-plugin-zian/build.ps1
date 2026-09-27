param(
    [string]$Out = "zian-papers.xpi"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# Building must go through Python: PowerShell 5.1's Compress-Archive writes backslash
# paths into the zip central directory, which Gecko's nsZipArchive does not normalize,
# so the plugin fails to start with "Error opening input stream (invalid filename?)".
#
# NOTE: keep this file pure ASCII. Windows PowerShell 5.1 reads a .ps1 without a UTF-8 BOM
# as ANSI (GBK on this machine), which corrupts non-ASCII bytes and breaks parsing.
# build_xpi.py enforces this for every .ps1 in the folder.
$candidates = @(
    "C:\Users\hp\.workbuddy\binaries\python\versions\3.13.12\python.exe",
    "python"
)
$python = $null
foreach ($c in $candidates) {
    if ($c -eq "python") { $python = $c; break }
    if (Test-Path -LiteralPath $c) { $python = $c; break }
}

Write-Host "using python: $python"
& $python (Join-Path $root "build_xpi.py")
if ($LASTEXITCODE -ne 0) {
    throw "build_xpi.py failed with exit code $LASTEXITCODE"
}
