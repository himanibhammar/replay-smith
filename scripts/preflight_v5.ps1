<#
.SYNOPSIS  GO / NO-GO before a v5 phase (pilot = v5a, main = v5b). Sends NO model request, makes no network call, never prints a secret.
.DESCRIPTION
  Checks: branch not main and clean tree; the phase's freeze file exists and verifies (verify_freeze_v5a / v5b); price and FX entries VERIFIED and unexpired;
  Docker daemon up; port 8001 free; GEMINI_API_KEY present (a boolean and a length only, never the value); plan fit (pilot: worst-case reservation per attempt
  against the remaining usable budget; main: the E8 plan check from pilot-measured cost); the usage logger is writable and enabled; power settings reminder.
  Exit code 0 = GO, 1 = NO-GO. PowerShell 5.1 compatible (no && and no ternary).
.EXAMPLE   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight_v5.ps1 -Phase pilot
#>
param(
  [ValidateSet("pilot", "main")][string]$Phase = "pilot",
  [string]$Model = "gemini-3.8-flash",
  [string]$FreezeFile = "",
  [string]$SelectionFile = "docs\research\v5_selection_record.json",
  [string]$PilotFreezeFile = "",
  [string]$PilotResultsDir = "",
  [int]$K = 5
)
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$reasons = New-Object System.Collections.ArrayList
$warnings = New-Object System.Collections.ArrayList
function Ok($m)   { Write-Host "  [ OK ] $m" -ForegroundColor Green }
function Bad($m)  { Write-Host "  [FAIL] $m" -ForegroundColor Red; [void]$reasons.Add($m) }
function Warn($m) { Write-Host "  [WARN] $m" -ForegroundColor Yellow; [void]$warnings.Add($m) }
function Py($code) { $env:PYTHONPATH = Join-Path $root "apps\backend\src"; $out = $code | python - 2>$null; Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue; return ($out -join "`n") }

Write-Host "== ReplaySmith v5 pre-flight, phase '$Phase' (no model request will be sent) ==" -ForegroundColor Cyan
Write-Host "   model=$Model  billing_mode=paid"

# 1. git
$branch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
$dirtyLines = @(git status --porcelain 2>$null)
if ($branch -in @("main", "master", "HEAD", "")) { Bad "branch is '$branch' (must be a dedicated, non-main branch)" } else { Ok "branch '$branch'" }
if ($dirtyLines.Count -gt 0) { Bad ("git working tree is dirty ($($dirtyLines.Count) path(s)): " + (($dirtyLines | Select-Object -First 3) -join "; ")) } else { Ok "git working tree clean (results/ and storage/ are excluded or ignored)" }

# 2. freeze file present and verified
$today = (Get-Date).ToString("yyyy-MM-dd")
$suffix = "v5a"; if ($Phase -eq "main") { $suffix = "v5b" }
if (-not $FreezeFile) {
  $cand = @(Get-ChildItem (Join-Path $root "docs\research") -Filter "ablation_freeze_*_$suffix.json" -ErrorAction SilentlyContinue | Sort-Object Name)
  if ($cand.Count -gt 0) { $FreezeFile = $cand[-1].FullName }
}
if (-not $FreezeFile -or -not (Test-Path $FreezeFile)) {
  Bad "no $suffix freeze file found in docs\research (create it with scripts\freeze_v5.py --phase $Phase --write, owner-confirmed)"
} else {
  $ff = $FreezeFile -replace '\\', '/'
  $sel = $SelectionFile -replace '\\', '/'; $pf = $PilotFreezeFile -replace '\\', '/'
  $vr = Py @"
import json
from pathlib import Path
from replaysmith.engine.experiment import freeze_v5 as FZ
st = json.load(open(r'$ff', encoding='utf-8'))
try:
    if '$Phase' == 'pilot':
        diff = FZ.verify_freeze_v5a(st)
    else:
        diff = FZ.verify_freeze_v5b(st, None, Path(r'$sel'), Path(r'$pf') if r'$pf' else None)
    print(json.dumps({'diff': diff, 'version': st['freeze_version'], 'study': st['study']}))
except Exception as e:
    print(json.dumps({'error': type(e).__name__ + ': ' + str(e)[:160]}))
"@
  try { $v = $vr | ConvertFrom-Json } catch { $v = $null }
  if (-not $v) { Bad "could not evaluate the freeze (python error)" }
  elseif ($v.error) { Bad "freeze check failed: $($v.error)" }
  elseif (@($v.diff).Count -eq 0) { Ok "freeze $($v.version) verified (code, specs, bugs, Aider, engine, price, FX, plan lock)" }
  else { Bad ("frozen-hash mismatch: " + ((@($v.diff) | Select-Object -First 4) -join ", ")) }
}

# 3. price, FX, plan fit
$pb = Py @"
import json
from datetime import date
from replaysmith.engine.budget import BudgetLedger
from replaysmith.engine.budget.config import gemini_budget_config
from replaysmith.engine.experiment import plan_v5 as PL, policy_v5 as P
from replaysmith.engine.validation.ground_truth import repo_root_from
root = repo_root_from(); cfg = gemini_budget_config(); m = "$Model"
p = cfg.price_for(m)
out = {"has_price": p is not None}
if p is not None:
    st = BudgetLedger(root / "storage/budget/ledger").state()
    usable = P.usable_budget_inr(st.spent_inr + st.reserved_inr)
    meas = PL.load_measured_inputs(root / PL.MEASUREMENT_REL)
    pr = (p.input_usd_per_mtok, p.output_usd_per_mtok)
    out.update(status=p.status, verified_on=p.verified_on, valid_until=p.valid_until, usable_today=p.is_usable(date.today()), fx_usable=cfg.fx.is_usable(), fx_on=cfg.fx.verified_on,
               days_left=(date.fromisoformat(p.valid_until) - date.today()).days if p.valid_until else None, spent=round(st.spent_inr, 4), usable=round(usable, 2))
    # pilot: worst-case reservation of one attempt = the largest measured C0 request estimate (no calibration) + the 4096-token output ceiling, x 16 attempts
    worst_in = max(v for (bug, arm), v in meas.items() if arm == "C0")
    out["pilot_worst_attempt_inr"] = round(P.attempt_cost_inr(worst_in, 4096, pr[0], pr[1], cfg.fx.usd_to_inr), 3)
    out["pilot_worst_plan_inr"] = round(out["pilot_worst_attempt_inr"] * 16, 2)
print(json.dumps(out))
"@
try { $b = $pb | ConvertFrom-Json } catch { $b = $null }
if (-not $b) { Bad "could not evaluate price/budget (python error)" }
elseif (-not $b.has_price) { Bad "no price entry for model '$Model' (UNVERIFIED models are refused by the budget manager)" }
else {
  if ($b.status -ne "VERIFIED") { Bad "price entry for '$Model' is $($b.status), not VERIFIED" }
  elseif (-not $b.usable_today) { Bad "price entry for '$Model' is EXPIRED (valid until $($b.valid_until)); re-verify the price page and create a new dated freeze" }
  else { Ok "price VERIFIED on $($b.verified_on), valid until $($b.valid_until) ($($b.days_left) day(s) left)" }
  if ($b.days_left -ne $null -and $b.days_left -ge 0 -and $b.days_left -lt 5) { Warn "price validity ends in $($b.days_left) day(s): a run crossing 2026-12-31 would be refused by the proxy" }
  if ($b.fx_usable) { Ok "USD->INR rate VERIFIED ($($b.fx_on))" } else { Bad "USD->INR rate is not verified" }
  Write-Host ("         ledger spent INR {0}; usable budget (cap 250, 10% margin) INR {1}" -f $b.spent, $b.usable) -ForegroundColor Gray
  if ($Phase -eq "pilot") {
    Write-Host ("         pilot worst case (reservation at max output): INR {0} per attempt, INR {1} for 16 attempts" -f $b.pilot_worst_attempt_inr, $b.pilot_worst_plan_inr) -ForegroundColor Gray
    if ($b.usable -ge $b.pilot_worst_plan_inr) { Ok "pilot worst-case plan fits the usable budget" } else { Bad "pilot worst-case plan INR $($b.pilot_worst_plan_inr) exceeds usable budget INR $($b.usable)" }
  } else {
    $pr = $PilotResultsDir -replace '\\', '/'
    $e8 = Py @"
import json
from pathlib import Path
from replaysmith.engine.budget import BudgetLedger
from replaysmith.engine.budget.config import gemini_budget_config
from replaysmith.engine.experiment import plan_v5 as PL, policy_v5 as P
from replaysmith.engine.validation.ground_truth import repo_root_from
root = repo_root_from(); cfg = gemini_budget_config(); p = cfg.price_for("$Model")
try:
    recs = [json.loads(f.read_text(encoding='utf-8')) for f in Path(r'$pr').glob('runs/*.json')]
    c = [float(r.get('ledger_inr') or 0) for r in recs if r.get('failure_category') != 'INFRA_FAILURE' and not r.get('plumbing_only')]
    sel = json.load(open(r'$($SelectionFile -replace '\\','/')', encoding='utf-8'))
    st = BudgetLedger(root / 'storage/budget/ledger').state()
    meas = PL.load_measured_inputs(root / PL.MEASUREMENT_REL)
    m = PL.e8_main_plan(sum(c) / len(c), meas, sel['selected'], $K, P.usable_budget_inr(st.spent_inr + st.reserved_inr), (p.input_usd_per_mtok, p.output_usd_per_mtok), cfg.fx.usd_to_inr)
    print(json.dumps({'fits': m['fits'], 'cost': round(m['plan_cost_inr'], 2), 'usable': round(m['usable_after_pilot_inr'], 2), 'n': len(c)}))
except Exception as e:
    print(json.dumps({'error': type(e).__name__ + ': ' + str(e)[:140]}))
"@
    try { $e = $e8 | ConvertFrom-Json } catch { $e = $null }
    if (-not $e -or $e.error) { Bad "E8 plan check could not run (needs -PilotResultsDir with pilot records and the selection record): $($e.error)" }
    elseif ($e.fits) { Ok "E8 plan check: pilot-measured mean x 1.5 x attempts = INR $($e.cost) fits usable INR $($e.usable) (n=$($e.n) pilot attempts, K=$K)" }
    else { Bad "E8 plan check: INR $($e.cost) does not fit usable INR $($e.usable)" }
  }
}

# 4. key: presence and length only, never the value (PowerShell names are case-insensitive: never reuse a parameter name here)
$apiKeyValue = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Process"); if ((-not $apiKeyValue) -and ($env:REPLAYSMITH_PREFLIGHT_NO_USER_ENV -ne "1")) { $apiKeyValue = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User") }
if ($apiKeyValue) { Ok "GEMINI_API_KEY is set (length $($apiKeyValue.Length))" } else { Bad "GEMINI_API_KEY is not set" }
$apiKeyValue = $null

# 5. usage logger
$ul = Py @"
import json
from replaysmith.engine.budget import usage_log
print(json.dumps({'ok': hasattr(usage_log, 'register_run') and hasattr(usage_log, 'clear_run')}))
"@
try { $u = $ul | ConvertFrom-Json } catch { $u = $null }
$logDir = Join-Path $root "logs\gemini_usage"
if ($u -and $u.ok) {
  try { New-Item -ItemType Directory -Force -Path $logDir | Out-Null; $probe = Join-Path $logDir ".write_probe"; Set-Content -Path $probe -Value "x"; Remove-Item $probe -Force; Ok "usage logger present and logs\gemini_usage is writable" }
  catch { Bad "logs\gemini_usage is not writable" }
} else { Bad "usage logger module is missing the attribution hooks" }

# 6. Docker daemon
$dj = Start-Job { docker info --format '{{.ServerVersion}}' 2>$null }
if (Wait-Job $dj -Timeout 10) { $dv = Receive-Job $dj } else { $dv = $null; Stop-Job $dj }
Remove-Job $dj -Force -ErrorAction SilentlyContinue
if ($dv) { Ok "Docker daemon up ($dv)" } else { Bad "Docker daemon is not reachable (start Docker Desktop and wait until it is idle)" }

# 7. ports
if (Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue) { Bad "port 8001 is in use (the replay engine's authorized origin); stop whatever listens there" } else { Ok "port 8001 free" }
Ok "budget proxy uses an ephemeral loopback port per attempt (no fixed port to collide)"

# 8. power
$pw = (powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE 2>$null) -join " "
if ($pw -match "Current AC Power Setting Index:\s*0x0+\b" -and $pw -match "Current DC Power Setting Index:\s*0x0+\b") { Ok "sleep timeout is 'never' on AC and battery" }
else { Warn "sleep may trigger mid-run: set the standby timeout to never (see docs\research\V5_RUNBOOK.md); a sleep leaves an INCOMPLETE record" }
Warn "keep the laptop on the charger for the whole run"

Write-Host ""
if ($reasons.Count -eq 0) { Write-Host "GO ($Phase)" -ForegroundColor Green; exit 0 }
else {
  Write-Host "NO-GO ($Phase): $($reasons.Count) blocking reason(s):" -ForegroundColor Red
  foreach ($r in $reasons) { Write-Host "  - $r" -ForegroundColor Red }
  exit 1
}
