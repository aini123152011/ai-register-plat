# Windows 备份
param([string]$DataDir = "", [string]$OutDir = "")
$Root = Split-Path $PSScriptRoot -Parent
if (-not $DataDir) { $DataDir = Join-Path $Root "data" }
if (-not $OutDir) { $OutDir = Join-Path $DataDir "backups" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (Test-Path "$DataDir\rmf.db") {
  Copy-Item "$DataDir\rmf.db" "$OutDir\rmf_$stamp.db"
  Write-Host "db -> $OutDir\rmf_$stamp.db"
}
Write-Host "backup done"
