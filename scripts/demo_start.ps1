# Starts ONLY what the demo needs: the workspace API (127.0.0.1:8100) and the built frontend (127.0.0.1:3100). Windows PowerShell 5.1.
#
# Run this yourself, from your own terminal. It starts no model client, no budget proxy and no DemoShop; those are started per run by the runner subprocess.
# Key handling: this script never reads GEMINI_API_KEY, never prints it, and removes it from the environment of the API and frontend processes ($env:GEMINI_API_KEY = $null).
# The API process never touches the key. Only the runner subprocess of a paid run loads your user-level key itself, after the typed confirmation and every budget guard.
# The PIDs of what this script starts are recorded in storage\demo\demo_pids.json; scripts\demo_stop.ps1 stops only those.
param([switch]$Rebuild)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root "storage\demo\demo_pids.json"
$logDir = Join-Path $root "storage\demo"
New-Item -ItemType Directory -Force $logDir | Out-Null
if (Test-Path $pidFile) { Write-Host "The demo was already started (see $pidFile). Run scripts\demo_stop.ps1 first." -ForegroundColor Yellow; exit 1 }
foreach ($p in 8100, 3100) {
  if (Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue) { Write-Host "Port $p is already in use. Free it first (nothing was started)." -ForegroundColor Red; exit 1 }
}
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { Write-Host "python not found on PATH" -ForegroundColor Red; exit 1 }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Write-Host "node not found on PATH" -ForegroundColor Red; exit 1 }
if ([int](node -v).TrimStart("v").Split(".")[0] -lt 18) { Write-Host "Node 18 or newer is required." -ForegroundColor Red; exit 1 }

$fe = Join-Path $root "frontend"
if (-not (Test-Path (Join-Path $fe "node_modules"))) { Write-Host "Installing frontend dependencies (needs the network once)..."; Push-Location $fe; npm install --no-audit --no-fund; Pop-Location }
if ($Rebuild -or -not (Test-Path (Join-Path $fe ".next\BUILD_ID"))) { Write-Host "Building the frontend..."; Push-Location $fe; npm run build; Pop-Location }

$env:PYTHONPATH = Join-Path $root "apps\backend\src"
$env:GEMINI_API_KEY = $null          # never inherited by the API or the frontend
$api = Start-Process -FilePath python -ArgumentList "-m", "replaysmith.workspace_api" -WorkingDirectory $root -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $logDir "demo_api.out.log") -RedirectStandardError (Join-Path $logDir "demo_api.err.log")
$web = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "npm run start" -WorkingDirectory $fe -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $logDir "demo_web.out.log") -RedirectStandardError (Join-Path $logDir "demo_web.err.log")
@{ api = $api.Id; web = $web.Id; api_started = $api.StartTime.ToString("o"); web_started = $web.StartTime.ToString("o"); started = (Get-Date).ToString("o") } |
  ConvertTo-Json | Set-Content $pidFile -Encoding ASCII

function Wait-Url($url, $name) {
  for ($i = 0; $i -lt 60; $i++) {
    try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 2 | Out-Null; Write-Host "$name ready: $url" -ForegroundColor Green; return $true } catch { Start-Sleep -Seconds 1 }
  }
  Write-Host "$name did not become ready in 60 s. See storage\demo\demo_*.log" -ForegroundColor Red
  return $false
}
$ok1 = Wait-Url "http://127.0.0.1:8100/api/ui/health" "Workspace API"
$ok2 = Wait-Url "http://127.0.0.1:3100/" "Frontend"
if ($ok1 -and $ok2) {
  Write-Host ""
  Write-Host "Open http://127.0.0.1:3100/demo   (stop with scripts\demo_stop.ps1)" -ForegroundColor Cyan
  Write-Host "Stored run needs nothing else. Live replay and mock need Docker Desktop. A paid run needs your key in the user environment, the typed word, and every budget guard."
} else {
  Write-Host "Startup failed. Run scripts\demo_stop.ps1 to clean up." -ForegroundColor Red
  exit 1
}
