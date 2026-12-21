# Demo pre-flight: prints GO or NO-GO with reasons. Windows PowerShell 5.1. Sends NO model request and NEVER reads the key:
# whether a key exists comes from the runner's own preflight subcommand, which reports only yes or no. Changes nothing except a throwaway smoke-test folder it removes again.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:PYTHONPATH = Join-Path $root "apps\backend\src"
$env:GEMINI_API_KEY = $null
$script:fails = @(); $script:warns = @()
function Check([string]$level, [string]$name, [string]$detail) {
  $tag = @{ PASS = "[ OK ]"; WARN = "[WARN]"; FAIL = "[FAIL]"; INFO = "[info]" }[$level]
  $col = @{ PASS = "Green"; WARN = "Yellow"; FAIL = "Red"; INFO = "Gray" }[$level]
  Write-Host ("{0} {1,-34} {2}" -f $tag, $name, $detail) -ForegroundColor $col
  if ($level -eq "FAIL") { $script:fails += "${name}: ${detail}" }
  if ($level -eq "WARN") { $script:warns += "${name}: ${detail}" }
}
function Json-From([string[]]$lines) { try { return (($lines -join "`n") | ConvertFrom-Json) } catch { return $null } }
Write-Host "ReplaySmith demo pre-flight  ($(Get-Date -Format 'yyyy-MM-dd HH:mm'))"
Write-Host "No model request is sent and no key is read by this script.`n"

# ---- repository ----------------------------------------------------------------------------------------------------
$branch = (& git rev-parse --abbrev-ref HEAD 2>$null); $sha = (& git rev-parse --short HEAD 2>$null)
Check "INFO" "branch and commit" "$branch @ $sha"
if ($branch -eq "main") { Check "FAIL" "branch" "the demo must not run from main" }
$tracked = @(& git status --porcelain --untracked-files=no 2>$null)
if ($tracked.Count -eq 0) { Check "PASS" "working tree" "no modified tracked files" } else { Check "FAIL" "working tree" "$($tracked.Count) modified tracked file(s); commit or revert them first" }
$tag = (& git tag --points-at HEAD 2>$null) -join ","
if ($tag) { Check "INFO" "tags on this commit" $tag }

# ---- golden bundles and canonical hashes (python, read-only) ---------------------------------------------------------
$sc = Json-From (& python -m replaysmith.demo.selfcheck 2>$null)
if (-not $sc) { Check "FAIL" "golden bundles" "could not read them (python or PYTHONPATH problem)" }
else {
  if ($sc.all_bundles_ok -and $sc.real_bundle_for_every_scenario) { Check "PASS" "golden bundles" (($sc.bundles | ForEach-Object { "$($_.scenario)/$($_.origin) $($_.sha256_short)" }) -join "; ") }
  else { Check "FAIL" "golden bundles" "a bundle is missing or fails its integrity hash" }
  $sc2 = $sc.private_patch_sidecar
  if ($sc2.hb002 -and $sc2.hb004) { Check "PASS" "patch sidecars (local only)" "present for hb002 and hb004" } else { Check "WARN" "patch sidecars (local only)" "missing: the Patch tab will say the diff is not available" }
  if ($sc.canonical_ok) { Check "PASS" "canonical hashes" "BUG-001 source, regression test and localization report unchanged" } else { Check "FAIL" "canonical hashes" "a canonical file differs from its recorded hash" }
}

# ---- frontend -----------------------------------------------------------------------------------------------------
$bid = Join-Path $root "frontend\.next\BUILD_ID"
if (Test-Path $bid) {
  $built = (Get-Item $bid).LastWriteTime
  $newest = Get-ChildItem (Join-Path $root "frontend\src") -Recurse -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
  if ($newest -and $newest.LastWriteTime -gt $built) { Check "WARN" "built frontend" "older than frontend\src; run scripts\demo_start.ps1 -Rebuild" } else { Check "PASS" "built frontend" "built $($built.ToString('yyyy-MM-dd HH:mm'))" }
} else { Check "FAIL" "built frontend" "frontend\.next is missing; run scripts\demo_start.ps1 -Rebuild" }

# ---- ports ----------------------------------------------------------------------------------------------------------
$pidFile = Join-Path $root "storage\demo\demo_pids.json"
$running = Test-Path $pidFile
foreach ($port in 3100, 8100) {
  $n = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue).Count
  if ($n -eq 0) { Check "PASS" "port $port" "free" }
  elseif ($running) { Check "INFO" "port $port" "in use by the demo started with demo_start.ps1" }
  else { Check "FAIL" "port $port" "in use by something else" }
}
foreach ($port in 8001, 8041, 8002) {
  $n = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue).Count
  if ($n -eq 0) { Check "PASS" "port $port" "free" } else { Check "WARN" "port $port" "in use; live replay, mock and paid runs may fail (stored run is unaffected)" }
}

# ---- Docker ----------------------------------------------------------------------------------------------------------
& docker info *> $null
if ($LASTEXITCODE -eq 0) { Check "PASS" "Docker" "daemon is up" } else { Check "WARN" "Docker" "not running: only the Stored run works; live replay, mock and paid modes need it" }

# ---- budget, price, caps (runner subprocess: booleans and numbers only) --------------------------------------------------
$pf = Json-From (& python -m replaysmith.demo.e2e preflight 2>$null)
if (-not $pf) { Check "FAIL" "runner pre-flight" "no answer from the runner" }
else {
  $today = [datetime]::Parse($pf.today)
  if ($pf.price_valid_until) {
    $left = ([datetime]::Parse($pf.price_valid_until) - $today).Days
    if ($left -lt 0) { Check "FAIL" "price entry" "expired on $($pf.price_valid_until); paid runs are refused" }
    elseif ($left -le 3) { Check "WARN" "price entry" "valid until $($pf.price_valid_until) ($left days left)" }
    else { Check "PASS" "price entry" "valid until $($pf.price_valid_until) ($left days left)" }
  } else { Check "WARN" "price entry" "no verified price entry; paid runs are refused" }
  if ($pf.usable_remaining_inr -ge $pf.worst_case_inr_per_request) { Check "PASS" "budget" "INR $($pf.usable_remaining_inr) usable; worst case per request INR $($pf.worst_case_inr_per_request)" }
  else { Check "WARN" "budget" "INR $($pf.usable_remaining_inr) usable is below the worst case INR $($pf.worst_case_inr_per_request): paid runs are refused" }
  $capLeft = $pf.demo_cap_inr - $pf.demo_spent_inr
  if ($capLeft -ge $pf.worst_case_inr_per_request -and $pf.demo_requests -lt $pf.demo_max_requests) { Check "PASS" "demo cap" "INR $([math]::Round($capLeft,2)) and $($pf.demo_max_requests - $pf.demo_requests) request(s) left" }
  else { Check "WARN" "demo cap" "no room for another paid demo request (spent INR $($pf.demo_spent_inr) of $($pf.demo_cap_inr), $($pf.demo_requests) of $($pf.demo_max_requests))" }
  Check "INFO" "model key in user environment" $(if ($pf.key_present) { "present (value never read here)" } else { "absent: paid mode is unavailable, everything else works" })
}

# ---- power -----------------------------------------------------------------------------------------------------------
function Power-Idx([string]$sub, [string]$setting) {
  $o = (& powercfg /query SCHEME_CURRENT $sub $setting 2>$null) -join "`n"
  $ac = [regex]::Match($o, "AC Power Setting Index:\s*(0x[0-9a-fA-F]+)"); $dc = [regex]::Match($o, "DC Power Setting Index:\s*(0x[0-9a-fA-F]+)")
  if (-not $ac.Success -or -not $dc.Success) { return $null }
  return @([Convert]::ToInt64($ac.Groups[1].Value, 16), [Convert]::ToInt64($dc.Groups[1].Value, 16))
}
$sleep = Power-Idx "SUB_SLEEP" "STANDBYIDLE"; $hib = Power-Idx "SUB_SLEEP" "HIBERNATEIDLE"
if ($null -eq $sleep) { Check "WARN" "sleep settings" "could not be read; set 'never sleep' on AC and battery yourself" }
elseif ($sleep[0] -eq 0 -and $sleep[1] -eq 0 -and ($null -eq $hib -or (($hib[0] -eq 0 -or $hib[0] -ge 10800) -and ($hib[1] -eq 0 -or $hib[1] -ge 10800)))) { Check "PASS" "sleep settings" "never sleeps on AC and battery (hibernate: $(if ($hib) { "$($hib[0])/$($hib[1])" } else { "n/a" }) s, 0 = never; 3 hours or more is fine for a demo)" }
else { Check "WARN" "sleep settings" "the laptop can still sleep or hibernate (standby AC/battery $($sleep[0])/$($sleep[1]) s; hibernate AC/battery $(if ($hib) { "$($hib[0])/$($hib[1])" } else { 'unknown' }) s; 0 = never). Commands are in docs\DEMO_RECORDING_CHECKLIST.md" }
$bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue
if ($bat) { $ac = (Get-CimInstance -Namespace root\wmi -ClassName BatteryStatus -ErrorAction SilentlyContinue | Select-Object -First 1); Check "INFO" "battery" "$($bat.EstimatedChargeRemaining) percent; keep the charger plugged in" }

# ---- disk -----------------------------------------------------------------------------------------------------------
try { $free = (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($root))).AvailableFreeSpace / 1GB
  if ($free -ge 5) { Check "PASS" "disk space" "$([math]::Round($free,1)) GB free" } else { Check "WARN" "disk space" "only $([math]::Round($free,1)) GB free" } } catch { Check "WARN" "disk space" "could not be read" }

# ---- 1-second stored-run smoke test ---------------------------------------------------------------------------------------
$smoke = Join-Path $root ("storage\demo\preflight_smoke_" + (Get-Date -Format "HHmmss"))
$t0 = Get-Date
& python -m replaysmith.demo.e2e run --scenario hb002 --repair stored --analysis stored --offline --out $smoke *> $null
$code = $LASTEXITCODE
$secs = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
$st = Json-From (& python -m replaysmith.demo.e2e status --out $smoke 2>$null)
if ($code -eq 0 -and $st -and $st.final_state -eq "AWAITING_HUMAN_APPROVAL") { Check "PASS" "stored-run smoke test" "hb002 reached AWAITING_HUMAN_APPROVAL in $secs s including process start (offline, no model, no Docker)" }
else { Check "FAIL" "stored-run smoke test" "exit $code; final state: $(if ($st) { $st.final_state } else { 'unknown' })" }
if (Test-Path $smoke) { Remove-Item -LiteralPath $smoke -Recurse -Force -ErrorAction SilentlyContinue }

# ---- verdict --------------------------------------------------------------------------------------------------------------
Write-Host ""
if ($fails.Count -gt 0) {
  Write-Host "DEMO PREFLIGHT: NO-GO" -ForegroundColor Red
  $fails | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
  exit 1
}
if ($warns.Count -gt 0) {
  Write-Host "DEMO PREFLIGHT: GO (with $($warns.Count) warning(s))" -ForegroundColor Yellow
  $warns | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
} else { Write-Host "DEMO PREFLIGHT: GO" -ForegroundColor Green }
Write-Host "Start with scripts\demo_start.ps1, open http://127.0.0.1:3100/demo"
exit 0
