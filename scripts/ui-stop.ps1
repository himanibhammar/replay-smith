# Stops ONLY the processes that scripts\ui.ps1 started (by recorded PID, including their children).
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root "storage\ui_runs\ui_pids.json"
if (-not (Test-Path $pidFile)) { Write-Host "Nothing recorded; nothing to stop."; exit 0 }
$p = Get-Content $pidFile -Raw | ConvertFrom-Json
foreach ($id in @($p.api, $p.web)) {
  if ($id) { & taskkill.exe /PID $id /T /F 2>$null | Out-Null; Write-Host "Stopped PID $id" }
}
Remove-Item $pidFile -Force
