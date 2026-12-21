# Stops ONLY the processes that scripts\demo_start.ps1 recorded (and their children), after checking each PID still belongs to the process that was started
# (same start time), so a reused PID is never killed. Windows PowerShell 5.1.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root "storage\demo\demo_pids.json"
if (-not (Test-Path $pidFile)) { Write-Host "Nothing recorded; nothing to stop."; exit 0 }
$p = Get-Content $pidFile -Raw | ConvertFrom-Json
foreach ($pair in @(@($p.api, $p.api_started, "API"), @($p.web, $p.web_started, "frontend"))) {
  $id = $pair[0]; $when = $pair[1]; $name = $pair[2]
  if (-not $id) { continue }
  $proc = Get-Process -Id $id -ErrorAction SilentlyContinue
  if (-not $proc) { Write-Host "$name (PID $id) is not running."; continue }
  $same = $false
  try { $same = ([math]::Abs(($proc.StartTime - [datetime]::Parse($when)).TotalSeconds) -lt 3) } catch { $same = $false }
  if (-not $same) { Write-Host "PID $id is no longer the $name process that was started; it was NOT stopped." -ForegroundColor Yellow; continue }
  & taskkill.exe /PID $id /T /F 2>$null | Out-Null
  Write-Host "Stopped $name (PID $id)."
}
Remove-Item $pidFile -Force
foreach ($port in 3100, 8100) {
  $n = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue).Count
  Write-Host "port ${port}: $(if ($n -eq 0) { 'free' } else { 'STILL IN USE by something this script did not start' })"
}
