# ReplaySmith UI launcher (Windows PowerShell 5.1). Starts ONLY: the workspace API (127.0.0.1:8100) and the frontend (127.0.0.1:3100).
# It starts no DemoShop, no proxy, no model client, and never reads GEMINI_API_KEY. PIDs are recorded so ui-stop.ps1 stops only these.
param([switch]$Dev, [switch]$Rebuild)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root "storage\ui_runs\ui_pids.json"
New-Item -ItemType Directory -Force (Split-Path $pidFile) | Out-Null
if (Test-Path $pidFile) { Write-Host "UI already started (see $pidFile). Run scripts\ui-stop.ps1 first." -ForegroundColor Yellow; exit 1 }

foreach ($p in 8100, 3100) {
  if (Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue) { Write-Host "Port $p is already in use. Free it first." -ForegroundColor Red; exit 1 }
}
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { Write-Host "python not found on PATH" -ForegroundColor Red; exit 1 }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Write-Host "node not found on PATH" -ForegroundColor Red; exit 1 }
if ([int](node -v).TrimStart("v").Split(".")[0] -lt 18) { Write-Host "Node 18 or newer is required." -ForegroundColor Red; exit 1 }

$fe = Join-Path $root "frontend"
if (-not (Test-Path (Join-Path $fe "node_modules"))) { Write-Host "Installing frontend dependencies..."; Push-Location $fe; npm install --no-audit --no-fund; Pop-Location }
if (-not $Dev -and ($Rebuild -or -not (Test-Path (Join-Path $fe ".next\BUILD_ID")))) { Write-Host "Building the frontend..."; Push-Location $fe; npm run build; Pop-Location }

$env:PYTHONPATH = Join-Path $root "apps\backend\src"
$env:GEMINI_API_KEY = $null          # never inherited by the UI processes
$api = Start-Process -FilePath python -ArgumentList "-m", "replaysmith.workspace_api" -WorkingDirectory $root -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $root "storage\ui_runs\api.out.log") -RedirectStandardError (Join-Path $root "storage\ui_runs\api.err.log")
$script = if ($Dev) { "dev" } else { "start" }
$web = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "npm run $script" -WorkingDirectory $fe -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $root "storage\ui_runs\web.out.log") -RedirectStandardError (Join-Path $root "storage\ui_runs\web.err.log")
@{ api = $api.Id; web = $web.Id; started = (Get-Date).ToString("o") } | ConvertTo-Json | Set-Content $pidFile -Encoding ASCII

function Wait-Url($url, $name) {
  for ($i = 0; $i -lt 60; $i++) { try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 2 | Out-Null; Write-Host "$name ready: $url" -ForegroundColor Green; return $true } catch { Start-Sleep 1 } }
  Write-Host "$name did not become ready in 60 s. See storage\ui_runs\*.log" -ForegroundColor Red; return $false
}
$ok1 = Wait-Url "http://127.0.0.1:8100/api/ui/health" "Workspace API"
$ok2 = Wait-Url "http://127.0.0.1:3100/" "Frontend"
if ($ok1 -and $ok2) { Write-Host "`nOpen http://127.0.0.1:3100  (stop with scripts\ui-stop.ps1)" -ForegroundColor Cyan } else { Write-Host "Startup failed; run scripts\ui-stop.ps1" -ForegroundColor Red; exit 1 }
