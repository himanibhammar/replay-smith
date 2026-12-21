<#
.SYNOPSIS  GO / NO-GO before the real (hosted-model) ablation run. Sends NO model request and never prints a secret.
.DESCRIPTION
  Study-aware (policy v4). Checks: branch not main + clean tree; frozen v4 hashes (spec packages, held-out suites, engine, Aider version and
  flags, orchestrator/runner code, policy); protocol addendum v4; fast tests; GEMINI_API_KEY set (only "set" and its length are printed);
  verified, unexpired price; worst-case cost of BOTH studies against their allocations and the remaining cap; for the secondary
  (iterative, exploratory) study: a complete primary result set (or an explicit override flag) and enough budget left; Docker; port 8001.
.EXAMPLE   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight_real_run.ps1 -Study primary -Model gemini-3.8-flash -BillingMode paid
#>
param(
  [ValidateSet("primary", "secondary")][string]$Study = "primary",
  [string]$Model = "gemini-3.8-flash",
  [ValidateSet("paid", "free_tier_shadow")][string]$BillingMode = "paid",
  [string]$PrimaryResultsDir = "",
  [switch]$AllowSecondaryWithoutPrimary,
  [switch]$SkipTests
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

Write-Host "== ReplaySmith real-run pre-flight (no model request will be sent) ==" -ForegroundColor Cyan
Write-Host "   study=$Study  model=$Model  billing_mode=$BillingMode"

# 1. git
$branch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
$dirty = (git status --porcelain 2>$null | Measure-Object).Count
if ($branch -in @("main", "master", "HEAD", "")) { Bad "branch is '$branch' (must be a dedicated, non-main branch)" } else { Ok "branch '$branch'" }
if ($dirty -gt 0) { Bad "git working tree is dirty ($dirty path(s) changed)" } else { Ok "git working tree clean" }

# 2. protocol addendum v4
$proto = Get-Content (Join-Path $root "docs\research\REPAIR_ABLATION_PROTOCOL.md") -Raw -ErrorAction SilentlyContinue
if ($proto -match "Addendum v4 \(2026-12-18") { Ok "protocol addendum v4 present (single-shot primary study)" } else { Bad "protocol addendum v4 is missing" }

# 3. frozen hashes + study definition
$fz = Py @'
import json
from replaysmith.engine.repair.ablation_freeze import verify_freeze_v4
st = json.load(open("docs/research/ablation_freeze_2026-12-18_v4.json", encoding="utf-8"))
try:
    print(json.dumps({"sealed": bool(st.get("experiment_code_sealed")), "diff": verify_freeze_v4(st), "studies": st["studies"], "version": st["freeze_version"]}))
except Exception as e:
    print(json.dumps({"error": f"{type(e).__name__}: {str(e)[:160]}"}))
'@
try { $r = $fz | ConvertFrom-Json } catch { $r = $null }
if (-not $r) { Bad "could not evaluate the freeze (python/import error)" }
elseif ($r.error) { Bad "freeze check failed: $($r.error)" }
else {
  if ($r.diff.Count -eq 0) { Ok "frozen $($r.version) hashes match (specs, held-out, engine, Aider version+flags, policy)" } else { Bad ("frozen hash mismatch: " + (($r.diff | Select-Object -First 4) -join ", ")) }
  if ($r.sealed) { Ok "orchestrator/runner/reporter code sealed in the freeze" } else { Bad "experiment code hashes are not sealed in the freeze yet" }
  $sc = $r.studies.$Study
  Write-Host "         study '$Study' = $($sc.label): max iterations $($sc.max_iterations), feedback $($sc.feedback), arms $($sc.arms -join '/'), K $($sc.k) per (bug,arm), purpose '$($sc.purpose_tag)'" -ForegroundColor Gray
}

# 4. fast tests
if ($SkipTests) { Warn "tests skipped (-SkipTests)" } else {
  Write-Host "  ... running the fast test subset (about 1 minute)" -ForegroundColor Gray
  $tests = @("apps/backend/tests/test_budget_proxy.py", "apps/backend/tests/test_gemini_upstream.py", "apps/backend/tests/test_experiment_runner.py",
             "apps/backend/tests/test_experiment_reporter.py", "apps/backend/tests/test_experiment_policy.py", "apps/backend/tests/test_experiment_rehearsal.py")
  $out = & python -m pytest @tests -q -p no:cacheprovider -c apps/backend/pyproject.toml --rootdir=apps/backend -x 2>&1 | Select-Object -Last 3
  $line = ($out | Where-Object { $_ -match "passed|failed|error" } | Select-Object -Last 1)
  if ($line -match "passed" -and $line -notmatch "failed|error") { Ok "fast tests: $line" } else { Bad "fast tests did not pass: $line" }
}

# 5. API key: only presence and length, never the value (PowerShell names are case-insensitive: never reuse a parameter name here)
$apiKeyValue = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Process"); if ((-not $apiKeyValue) -and ($env:REPLAYSMITH_PREFLIGHT_NO_USER_ENV -ne "1")) { $apiKeyValue = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User") }
if ($apiKeyValue) { Ok "GEMINI_API_KEY is set (length $($apiKeyValue.Length))" } else { Bad "GEMINI_API_KEY is not set (required for billing_mode '$BillingMode')" }
$apiKeyValue = $null

# 6. price, FX, worst-case cost per study, budget
$pb = Py @"
import json
from datetime import date
from replaysmith.engine.budget import BudgetLedger
from replaysmith.engine.experiment.config import ablation_budget_config, cost_table
from replaysmith.engine.validation.ground_truth import repo_root_from
root = repo_root_from(); cfg = ablation_budget_config(); m = "$Model"
p = cfg.price_for(m)
out = {"has_price": p is not None}
if p is not None:
    st = BudgetLedger(root / "storage/budget/ledger").state()
    out.update(status=p.status, verified_on=p.verified_on, valid_until=p.valid_until, usable_today=p.is_usable(date.today()), fx_usable=cfg.fx.is_usable(), fx_on=cfg.fx.verified_on,
               days_left=(date.fromisoformat(p.valid_until) - date.today()).days if p.valid_until else None,
               spent=st.spent_inr, reserved=st.reserved_inr, cap=cfg.project_cap_inr, margin=cfg.safety_margin_fraction * cfg.project_cap_inr,
               remaining=round(cfg.project_cap_inr - st.spent_inr - st.reserved_inr, 2), table=cost_table(cfg, m, 1024))
print(json.dumps(out))
"@
try { $b = $pb | ConvertFrom-Json } catch { $b = $null }
if (-not $b) { Bad "could not evaluate price/budget (python error)" }
elseif (-not $b.has_price) { Bad "no price entry for model '$Model' (UNVERIFIED models are refused by the budget manager)" }
else {
  if ($b.status -ne "VERIFIED") { Bad "price entry for '$Model' is $($b.status), not VERIFIED" }
  elseif (-not $b.usable_today) { Bad "price entry for '$Model' is EXPIRED (valid until $($b.valid_until)); re-verify the price page before running" }
  else { Ok "price VERIFIED on $($b.verified_on), valid until $($b.valid_until) ($($b.days_left) day(s) left)" }
  if ($b.days_left -ne $null -and $b.days_left -ge 0 -and $b.days_left -lt 3) { Warn "price validity ends in $($b.days_left) day(s): the run may cross the price change" }
  if ($b.fx_usable) { Ok "USD->INR rate VERIFIED ($($b.fx_on))" } else { Bad "USD->INR rate is not verified" }
  Write-Host "         worst-case plan cost (verified price, thinking reserve 1024 tokens per request):" -ForegroundColor Gray
  foreach ($n in @("primary", "secondary")) {
    $t = $b.table.$n
    Write-Host ("           {0,-10} {1,-24} {2,3} attempts x INR {3,7} = INR {4,7}   allocation INR {5}" -f $n, $t.label, $t.attempts, $t.per_attempt_inr, $t.plan_worst_inr, $t.allocation_inr) -ForegroundColor Gray
    if (-not $t.fits_allocation) { if ($n -eq $Study) { Bad "worst-case plan INR $($t.plan_worst_inr) for the $n study exceeds its INR $($t.allocation_inr) allocation" } else { Warn "$n study worst case exceeds its allocation" } }
  }
  Write-Host ("           both studies: INR {0}; remaining cap INR {1}; margin INR {2}" -f $b.table._total.plan_worst_inr, $b.remaining, $b.margin) -ForegroundColor Gray
  $mine = $b.table.$Study
  if ($b.remaining -ge ($mine.plan_worst_inr + $b.margin)) { Ok "remaining budget covers the $Study study's worst case plus margin" } else { Bad "remaining budget INR $($b.remaining) < $Study worst case INR $($mine.plan_worst_inr) + margin INR $($b.margin)" }
  if ($mine.fits_allocation) { Ok "$Study worst case INR $($mine.plan_worst_inr) fits its INR $($mine.allocation_inr) allocation" }
}

# 7. secondary-study prerequisite
if ($Study -eq "secondary") {
  $have = $false
  if ($PrimaryResultsDir -and (Test-Path (Join-Path $PrimaryResultsDir "plan.json"))) {
    $pl = Get-Content (Join-Path $PrimaryResultsDir "plan.json") -Raw | ConvertFrom-Json
    $n = @(Get-ChildItem (Join-Path $PrimaryResultsDir "runs") -Filter *.json -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch "rerun" }).Count
    $have = ($pl.study -eq "primary") -and ($n -ge $pl.n_runs)
  }
  if ($have) { Ok "complete primary result set found ($PrimaryResultsDir)" }
  elseif ($AllowSecondaryWithoutPrimary) { Warn "secondary study without a complete primary result set (explicit override)" }
  else { Bad "secondary (iterative, exploratory) study refused: no complete primary result set (-PrimaryResultsDir), or pass -AllowSecondaryWithoutPrimary" }
}

# 8. Docker daemon
$dj = Start-Job { docker info --format '{{.ServerVersion}}' 2>$null }
if (Wait-Job $dj -Timeout 10) { $dv = Receive-Job $dj } else { $dv = $null; Stop-Job $dj }
Remove-Job $dj -Force -ErrorAction SilentlyContinue
if ($dv) { Ok "Docker daemon up ($dv)" } else { Bad "Docker daemon is not reachable (start Docker Desktop and wait until it is idle)" }

# 9. ports
if (Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue) { Bad "port 8001 is in use (replay engine authorized origin)" } else { Ok "port 8001 free" }
Ok "budget proxy uses an ephemeral loopback port per attempt (no fixed port to collide)"

# 10. reminders
Warn "keep the laptop on the charger and disable sleep for the whole run (Settings > System > Power); a sleep mid-run leaves an INCOMPLETE record"

Write-Host ""
if ($reasons.Count -eq 0) {
  Write-Host "GO" -ForegroundColor Green
  Write-Host "Run (needs the owner's explicit approval first):  python -m replaysmith.engine.experiment.runner --study $Study --experiment <name> --model $Model --billing-mode $BillingMode --i-have-approval"
  exit 0
} else {
  Write-Host "NO-GO ($($reasons.Count) blocking reason(s)):" -ForegroundColor Red
  $reasons | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
  exit 1
}
