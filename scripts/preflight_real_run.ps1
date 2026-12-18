<#
.SYNOPSIS  GO / NO-GO check before the real (hosted-model) ablation run. Sends NO model request and never prints a secret.
.DESCRIPTION
  Checks: branch not main + clean tree; frozen v3 hashes (spec packages, held-out suites, engine, Aider version and flags, orchestrator/runner
  code); protocol addendum v3 present; fast proxy/orchestrator/runner/reporter tests; GEMINI_API_KEY set (only "set" and its length are printed);
  verified, unexpired price entry for the chosen model; remaining budget vs worst-case plan cost; Docker daemon; port 8001 free.
.EXAMPLE   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight_real_run.ps1 -K 2 -Model gemini-3.8-flash -BillingMode paid
#>
param(
  [int]$K = 2,
  [string]$Model = "gemini-3.8-flash",
  [ValidateSet("paid", "free_tier_shadow")][string]$BillingMode = "paid",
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
Write-Host "   K=$K  model=$Model  billing_mode=$BillingMode"

# 1. git
$branch = (git rev-parse --abbrev-ref HEAD 2>$null).Trim()
$dirty = (git status --porcelain 2>$null | Measure-Object).Count
if ($branch -in @("main", "master", "HEAD", "")) { Bad "branch is '$branch' (must be a dedicated, non-main branch)" } else { Ok "branch '$branch'" }
if ($dirty -gt 0) { Bad "git working tree is dirty ($dirty path(s) changed)" } else { Ok "git working tree clean" }

# 2. protocol addendum
$proto = Get-Content (Join-Path $root "docs\research\REPAIR_ABLATION_PROTOCOL.md") -Raw -ErrorAction SilentlyContinue
if ($proto -match "Addendum v3 \(2026-12-18") { Ok "protocol addendum v3 present" } else { Bad "protocol addendum v3 (iteration/feedback policy) is missing" }

# 3. frozen hashes (spec packages, held-out suites, engine, Aider version/flags, adapter, spec builder, policy, orchestrator/runner code)
$fz = Py @'
import json, sys
from replaysmith.engine.repair.ablation_freeze import verify_freeze_v3
st = json.load(open("docs/research/ablation_freeze_2026-12-18_v3.json", encoding="utf-8"))
try:
    d = verify_freeze_v3(st)
    print(json.dumps({"sealed": bool(st.get("experiment_code_sealed")), "diff": d}))
except Exception as e:
    print(json.dumps({"error": f"{type(e).__name__}: {str(e)[:160]}"}))
'@
try { $r = $fz | ConvertFrom-Json } catch { $r = $null }
if (-not $r) { Bad "could not evaluate the freeze (python/import error)" }
elseif ($r.error) { Bad "freeze check failed: $($r.error)" }
else {
  if ($r.diff.Count -eq 0) { Ok "frozen v3 hashes match (specs, held-out, engine, Aider version+flags, policy)" } else { Bad ("frozen hash mismatch: " + (($r.diff | Select-Object -First 4) -join ", ")) }
  if ($r.sealed) { Ok "orchestrator/runner/reporter code sealed in the freeze" } else { Bad "experiment code hashes are not sealed in the freeze yet" }
}

# 4. fast tests (proxy, Gemini adapter, orchestrator rules, runner, reporter, policy)
if ($SkipTests) { Warn "tests skipped (-SkipTests)" } else {
  Write-Host "  ... running the fast test subset (about 1 minute)" -ForegroundColor Gray
  $tests = @("apps/backend/tests/test_budget_proxy.py", "apps/backend/tests/test_gemini_upstream.py", "apps/backend/tests/test_experiment_runner.py",
             "apps/backend/tests/test_experiment_reporter.py", "apps/backend/tests/test_experiment_policy.py", "apps/backend/tests/test_experiment_rehearsal.py")
  $out = & python -m pytest @tests -q -p no:cacheprovider -c apps/backend/pyproject.toml --rootdir=apps/backend -x 2>&1 | Select-Object -Last 3
  $line = ($out | Where-Object { $_ -match "passed|failed|error" } | Select-Object -Last 1)
  if ($line -match "passed" -and $line -notmatch "failed|error") { Ok "fast tests: $line" } else { Bad "fast tests did not pass: $line" }
}

# 5. API key: only presence and length, never the value
# NOTE: PowerShell variable names are case-insensitive: never name this $k (it would overwrite the $K parameter)
$apiKeyValue = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Process"); if (-not $apiKeyValue) { $apiKeyValue = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User") }
if ($apiKeyValue) { Ok "GEMINI_API_KEY is set (length $($apiKeyValue.Length))" } else { Bad "GEMINI_API_KEY is not set (required for billing_mode '$BillingMode')" }
$apiKeyValue = $null

# 6. verified, unexpired price + FX; 7. remaining budget vs worst-case plan cost
$pb = Py @"
import json
from datetime import date
from replaysmith.engine.budget import BudgetLedger
from replaysmith.engine.experiment.config import ablation_budget_config, worst_case_attempt_inr
from replaysmith.engine.validation.ground_truth import repo_root_from
root = repo_root_from(); cfg = ablation_budget_config(); m = "$Model"
p = cfg.price_for(m)
out = {"has_price": p is not None}
if p is not None:
    out.update(status=p.status, verified_on=p.verified_on, valid_until=p.valid_until, usable_today=p.is_usable(date.today()), fx_usable=cfg.fx.is_usable(), fx_on=cfg.fx.verified_on,
               days_left=(date.fromisoformat(p.valid_until) - date.today()).days if p.valid_until else None)
    st = BudgetLedger(root / "storage/budget/ledger").state()
    per = worst_case_attempt_inr(cfg, m, 1024)
    plan = round(per * 9 * $K, 2)
    margin = cfg.safety_margin_fraction * cfg.project_cap_inr
    out.update(spent=st.spent_inr, reserved=st.reserved_inr, cap=cfg.project_cap_inr, margin=margin, per_attempt=per, plan_worst=plan, runs=9 * $K,
               ablation_alloc=cfg.allocations_inr.get("ablation"), remaining=round(cfg.project_cap_inr - st.spent_inr - st.reserved_inr, 2))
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
  Write-Host "         worst case: INR $($b.per_attempt) per attempt x $($b.runs) attempts = INR $($b.plan_worst); remaining cap INR $($b.remaining) (margin INR $($b.margin)); ablation allocation INR $($b.ablation_alloc)" -ForegroundColor Gray
  if ($b.remaining -ge ($b.plan_worst + $b.margin)) { Ok "remaining budget covers the worst-case plan plus margin" } else { Bad "remaining budget INR $($b.remaining) < worst-case plan INR $($b.plan_worst) + margin INR $($b.margin) (lower K or accept an early BUDGET_STOP)" }
  if ($b.plan_worst -gt $b.ablation_alloc) { Warn "worst-case plan INR $($b.plan_worst) exceeds the 'ablation' soft allocation INR $($b.ablation_alloc): the proxy may refuse late attempts (typical cost is far below worst case)" }
}

# 8. Docker daemon (agent-visible checks and scoring run in Docker in the frozen configuration)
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
  Write-Host "Run (needs the owner's explicit approval first):  python -m replaysmith.engine.experiment.runner --experiment <name> --k $K --model $Model --billing-mode $BillingMode --i-have-approval"
  exit 0
} else {
  Write-Host "NO-GO ($($reasons.Count) blocking reason(s)):" -ForegroundColor Red
  $reasons | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
  exit 1
}
