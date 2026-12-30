# TokenRonin installer (Windows PowerShell)
$ErrorActionPreference = "Stop"
$target = Join-Path $HOME ".claude\skills\token-ronin"
if (Test-Path $target) {
    Write-Host "Target already exists: $target"
    Write-Host "Back it up or remove it first; installer will not overwrite."
    exit 1
}
New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
Copy-Item -Recurse $PSScriptRoot $target
Write-Host "Installed to $target"
