# ReplaySmith demo script (PowerShell, offline, no paid calls)

Everything below was run on this machine on 2026-12-16 (Windows PowerShell 5.1, repo `D:\data\vs code\replay-smith`, Python from `D:\Conda`). Timings are what I measured, **one command at a time, nothing else running**. No hosted LLM, no Gemini, no GitHub is touched by any step: step 7 uses a local mock upstream and synthetic demo prices, step 9 uses a throw-away local bare repo and a mocked API.

## 0. Rules for a smooth demo

- Run the steps **one at a time and alone**. Steps 2-6 each start their own DemoShop on port 8001, so port 8001 must be free (step 1 stops its server at the end). While I was also running other steps in parallel, the Necessity Map took 226 s and produced a *different* answer (i0 UNCLEAR, plus a logged "Pre-replay state reset failed"); alone it took 171 s and matched the stored result exactly.
- Every command assumes the current directory is the repo root.
- `2>$null` hides harmless log lines that Windows PowerShell 5.1 would otherwise print as red errors.
- Pre-flight (takes 1 s; both lines must print `True`):

```powershell
cd "D:\data\vs code\replay-smith"
python -c "import sys; print(sys.version_info >= (3, 11))"; (Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue) -eq $null
```

- One-time setup: shared helper used by steps 3-4 (writes to `%TEMP%\rs_demo`, outside the repo):

```powershell
$d = "$env:TEMP\rs_demo"; New-Item -ItemType Directory -Force $d | Out-Null
@'
import asyncio, pathlib, tempfile
from replaysmith.engine.validation.replay_check import ingest_har, replay_once, WorkspaceProcessEnvironment, ORIGIN
from replaysmith.engine.validation.workspace import build_agent_workspace

def prepare():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="demo_"))
    ws = build_agent_workspace(tmp / "ws")                      # clean DemoShop copy; BUG-001 is switched on at runtime
    store, template = asyncio.run(ingest_har(pathlib.Path("apps/backend/tests/fixtures/har/demoshop_coupon_benchmark.har"), tmp / "store", "demo"))
    rep = asyncio.run(replay_once(store, template, ws, True, "demo"))
    assert rep.reproduced, "bug did not reproduce"
    return ws, store, template, rep
'@ | Set-Content "$d\demo_common.py" -Encoding utf8
$env:PYTHONPATH = "$PWD\apps\backend\src;$d"; $env:DEMOSHOP_PASSWORD = "AlicePassword123!"
```

Runtime summary (live, measured): step 1 5 s, 2 11 s, 3 68 s, 4 171 s, 5 43 s, 6 about 6 min for two patches (about 3 min each), 7 10 s, 8 1 s, 9 10 s. Whole live demo about 12 minutes; **skip live step 6 or run just one patch if time is short, and show the stored verdicts.**

---

## 1. Start DemoShop with BUG-001 and show the 2400 discount

Runtime ~5 s. Starts the buggy app on 127.0.0.1:8001 (a throw-away SQLite file in `%TEMP%`), logs in as the seeded user, builds a 1200 cart, applies coupon `FLAT200`, checks out.

```powershell
$env:ENVIRONMENT="testing"; $env:BUG_MODE="true"; $env:PYTHONPATH="$PWD\demo-shop\src"; $env:DATABASE_URL="sqlite+aiosqlite:///$env:TEMP/demo_buggy.db"
$p = Start-Process python -ArgumentList "-m","uvicorn","demo_shop.main:app","--host","127.0.0.1","--port","8001","--log-level","warning" -PassThru -WindowStyle Hidden
do { Start-Sleep -Milliseconds 500; try { Invoke-RestMethod http://127.0.0.1:8001/api/v1/products -TimeoutSec 1 | Out-Null; $up=$true } catch { $up=$false } } until ($up)
function Call($m,$u,$b,$h){ try { $r=Invoke-WebRequest -Method $m -Uri "http://127.0.0.1:8001$u" -Headers $h -Body ($b|ConvertTo-Json) -ContentType application/json -UseBasicParsing; "$($r.StatusCode) $($r.Content)" } catch { "$([int]$_.Exception.Response.StatusCode) $($_.ErrorDetails.Message)" } }
$login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/api/v1/auth/login -ContentType application/json -Body (@{email="alice@example.com";password="AlicePassword123!"}|ConvertTo-Json)
$h=@{Authorization="Bearer $($login.data.access_token)"}
$null=Call Post /api/v1/cart $null $h; $null=Call Post /api/v1/cart/items @{product_id=1;quantity=1} $h; $null=Call Post /api/v1/cart/items @{product_id=4;quantity=1} $h
Call Post /api/v1/cart/apply-coupon @{code="FLAT200"} $h | Select-String -Pattern '"subtotal":"[0-9.]+"' | ForEach-Object { $_.Matches.Value }
Call Post /api/v1/checkout @{shipping_address="123 Tech Lane";payment_method="credit_card"} $h
```

Expected key output:

```
"subtotal":"1200.00"
500 {"detail":{"error_code":"INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL","message":"Internal invoice calculation failure: computed discount 2400.00 exceeds cart subtotal 1200.00. Financial ledger integrity violated.","discount_amount":"2400.00","subtotal":"1200.00","violated_invariant":"discount_amount <= subtotal"}}
```

(A FLAT200 coupon should take INR 200 off; the bug treats 200 as 200% and computes 2400 on a 1200 cart.) **Stop the server and clean up before step 2:**

```powershell
Stop-Process -Id $p.Id -Force; Remove-Item Env:BUG_MODE,Env:ENVIRONMENT,Env:DATABASE_URL -ErrorAction SilentlyContinue
$env:PYTHONPATH = "$PWD\apps\backend\src;$env:TEMP\rs_demo"
```

Show instead if live is not possible: the failure recorded in the HAR (instant):

```powershell
$har = Get-Content apps\backend\tests\fixtures\har\demoshop_coupon_benchmark.har -Raw | ConvertFrom-Json
$e = $har.log.entries[8]; "HAR step 8: $($e.request.method) $($e.request.url) -> $($e.response.status)"; $e.response.content.text
```

## 2. Replay the HAR and reproduce the failure

Runtime ~11 s. Ingests the 9-request recording, replays it against a fresh buggy DemoShop and fingerprints the failure.

```powershell
@'
import asyncio, pathlib, tempfile
from replaysmith.engine.validation.replay_check import ingest_har, replay_once
from replaysmith.engine.validation.workspace import build_agent_workspace
tmp = pathlib.Path(tempfile.mkdtemp(prefix="demo_"))
ws = build_agent_workspace(tmp / "ws")
store, template = asyncio.run(ingest_har(pathlib.Path("apps/backend/tests/fixtures/har/demoshop_coupon_benchmark.har"), tmp / "store", "demo"))
print("interactions in HAR:", len(template.interactions))
out = asyncio.run(replay_once(store, template, ws, True, "demo"))
print("assessment:", out.assessment, "| exec:", out.exec_status, "| category:", out.category, "| HTTP", out.http_status, "| failing step:", out.failing_step, out.failing_path)
print("error:", out.error_pattern)
print("fingerprint:", out.structural_hash)
'@ | python - 2>$null
```

Expected key output:

```
interactions in HAR: 9
assessment: REPRODUCED | exec: FAILED | category: BUSINESS_INVARIANT | HTTP 500 | failing step: 8 /api/v1/checkout
error: Internal invoice calculation failure: computed discount 2400.00 exceeds cart subtotal 1200.00. Financial ledger integrity violated.
fingerprint: d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3
```

Stored alternative (instant): `storage\benchmarks\ground_truth\BUG-001\pipeline_results.json`

```powershell
$r = Get-Content storage\benchmarks\ground_truth\BUG-001\pipeline_results.json -Raw | ConvertFrom-Json
$r.reproduction | Format-List assessment,category,http_status,failing_step,failing_path
```

## 3. ReplayDD reduction

Runtime ~68 s (about 10 s setup + 58 s reduction). Reduces the 9-step workflow to the steps needed to reproduce the failure, verifying 1-minimality.

```powershell
@'
import asyncio
from demo_common import *
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.services.minimization_service import MinimizationService
ws, store, template, rep = prepare()
ints = template.interactions
print(f"original workflow: {len(ints)} interactions; target failure at step {rep.failing_step} ({rep.failing_path})")
async def go():
    env = WorkspaceProcessEnvironment(ws, 8001, force_bug_mode=True)
    await env.start(bug_mode=True)
    try:
        assert await env.wait_ready(40)
        cfg = MinimizationConfiguration(minimization_id="demo", workflow_id=template.workflow_id, authorized_target_origin=ORIGIN,
            target_failure_hash=rep.structural_hash, target_interaction_id=ints[rep.failing_step].interaction_id, algorithm="replaydd",
            initial_partitions=2, max_evaluations=40, max_duration_seconds=240.0, candidate_timeout_seconds=20.0,
            dependency_grouping_enabled=True, probability_ranking_enabled=True, verify_1_minimality=True,
            secret_bindings={"password": "AlicePassword123!"})
        return await MinimizationService(artifact_store=store).run_minimization(config=cfg, environment=env, persist_report=False)
    finally:
        await env.stop()
r = asyncio.run(go())
idx = {x.interaction_id: i for i, x in enumerate(ints)}
kept = [f"i{idx[m]}" for m in r.minimized_interaction_ids]
print(f"ReplayDD: {r.original_interaction_count} -> {r.minimized_interaction_count} interactions, kept {kept}")
print(f"1-minimal certified: {r.is_1_minimal} | evaluations: {r.total_evaluations} | oracle runs: {r.oracle_executions} | invalid candidates avoided: {r.invalid_candidates_avoided}")
for k in kept: print("  ", k, ints[int(k[1:])].request.method, ints[int(k[1:])].request.path)
'@ | Set-Content "$env:TEMP\rs_demo\demo_replaydd.py" -Encoding utf8
python "$env:TEMP\rs_demo\demo_replaydd.py" 2>$null
```

Expected key output:

```
original workflow: 9 interactions; target failure at step 8 (/api/v1/checkout)
ReplayDD: 9 -> 5 interactions, kept ['i0', 'i3', 'i4', 'i7', 'i8']
1-minimal certified: True | evaluations: 13 | oracle runs: 10 | invalid candidates avoided: 51
   i0 POST /api/v1/auth/login
   i3 POST /api/v1/cart/items
   i4 POST /api/v1/cart/items
   i7 POST /api/v1/cart/apply-coupon
   i8 POST /api/v1/checkout
```

Stored alternative (instant), same file as step 2:

```powershell
$r.replaydd | Format-List original,minimized,is_1_minimal,evaluations,duration_s; "kept: " + ($r.replaydd.kept -join ", ")
```

## 4. Necessity Map

Runtime **~171 s** (about 10 s setup). Classifies each step as SETUP / NOISE / TRIGGER / SYMPTOM / UNCLEAR by deleting steps and re-running. Run it alone (see rule 0). Honest note for the audience: it finds **no TRIGGER**; the failing checkout is UNCLEAR.

```powershell
@'
import asyncio
from demo_common import *
from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration
from replaysmith.engine.necessity.services.necessity_service import NecessityService
ws, store, template, rep = prepare()
ints = template.interactions
async def go():
    env = WorkspaceProcessEnvironment(ws, 8001, force_bug_mode=True)
    await env.start(bug_mode=True)
    try:
        assert await env.wait_ready(40)
        cfg = NecessityAnalysisConfiguration(enable_deletion=True, enable_substitution=False, enable_state_injection=False,
            enable_trigger_isolation=True, enable_symptom_isolation=True, secret_bindings={"password": "AlicePassword123!"},
            execution_timeout_seconds=30.0)
        return await NecessityService(artifact_store=store).run_analysis(workflow_id=template.workflow_id,
            target_failure_hash=rep.structural_hash, config=cfg, environment=env, authorized_target_origin=ORIGIN, persist_report=False)
    finally:
        await env.stop()
r = asyncio.run(go())
order = [x.interaction_id for x in ints]
print(f"Necessity Map ({r.total_experiments} experiments):")
for c in r.classifications:
    i = order.index(c.interaction_id)
    print(f"  i{i}  {c.primary_role.value:8s} {ints[i].request.method} {ints[i].request.path}")
print("distribution:", dict(r.role_distribution))
'@ | Set-Content "$env:TEMP\rs_demo\demo_necessity.py" -Encoding utf8
python "$env:TEMP\rs_demo\demo_necessity.py" 2>$null
```

Expected key output:

```
Necessity Map (11 experiments):
  i0  SETUP    POST /api/v1/auth/login
  i1  NOISE    GET /api/v1/products
  i2  NOISE    POST /api/v1/cart
  i3  SETUP    POST /api/v1/cart/items
  i4  SETUP    POST /api/v1/cart/items
  i5  NOISE    GET /api/v1/cart
  i6  NOISE    POST /api/v1/coupons/validate
  i7  SETUP    POST /api/v1/cart/apply-coupon
  i8  UNCLEAR  POST /api/v1/checkout
distribution: {'TRIGGER': 0, 'SETUP': 4, 'NOISE': 4, 'SYMPTOM': 0, 'UNCLEAR': 1}
```

Stored alternative (instant): `$r.necessity.roles | ConvertTo-Json -Compress; $r.necessity.distribution | ConvertTo-Json -Compress` (same `$r` as step 2; it contains the identical roles).

## 5. Canonical regression test: fails on buggy, passes on fixed

Runtime ~43 s. Runs the stored canonical test `storage\benchmarks\synthesis\test_regression_4e25e5bb_...a19f00f2eb.py` against a buggy and a fixed DemoShop (random free ports, so it is safe even while 8001 is busy).

```powershell
@'
import pathlib, tempfile
from replaysmith.engine.validation.runners import run_target, run_test_file
from replaysmith.engine.validation.workspace import build_agent_workspace
T = pathlib.Path("storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py").resolve()
ws = build_agent_workspace(pathlib.Path(tempfile.mkdtemp(prefix="demo_")) / "ws")
for label, bug_mode in (("BUGGY (BUG_MODE on)", True), ("FIXED (BUG_MODE off)", False)):
    with run_target(ws, bug_mode) as url:
        r = run_test_file(T, url, ws, bug_mode)
    print(f"{label:22s} passed={r.passed} failed={r.failed} errors={r.errors} in {r.duration_s}s")
    if r.failed:
        print("   ", [l.strip() for l in r.tail.splitlines() if l.startswith("E ") and "assert" in l.lower()][:1] or r.tail.splitlines()[-1])
'@ | Set-Content "$env:TEMP\rs_demo\demo_canonical.py" -Encoding utf8
python "$env:TEMP\rs_demo\demo_canonical.py" 2>$null
```

Expected key output (timings vary by a few seconds):

```
BUGGY (BUG_MODE on)    passed=0 failed=1 errors=0 in 15.7s
    ['E       AssertionError: Assertion failed: Expected successful HTTP status 201 on /api/v1/checkout.. HTTP 500: {"detail":{"error_code":"INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL", ... computed discount 2400.00 exceeds cart subtotal 1200.00 ...
FIXED (BUG_MODE off)   passed=1 failed=0 errors=0 in 11.1s
```

Stored alternative (instant): `docs\research\evidence_validity_v2.json`, key `BUG-001.visible_test_discrimination` shows buggy 0 passed/1 failed and fixed 1 passed/0 failed.

```powershell
(Get-Content docs\research\evidence_validity_v2.json -Raw | ConvertFrom-Json).'BUG-001'.visible_test_discrimination | ConvertTo-Json -Depth 4
```

## 6. ValidationEngine: rejects a wrong patch, accepts the correct fix

Runtime **~3 min per patch (about 6 min for both)** live; the stored run reported about 30 s per patch on a quieter machine. Recommended: show the stored verdicts, and run live only if there is time. The engine inspects the patch, compiles it, runs the visible test, the 38-test DemoShop suite, a replay of the original failure, the evaluator-only held-out suite and a secret scan. The wrong patch (`wrong_b_clamp_200`) clamps the discount to 200 and passes everything an agent can see; only the hidden held-out suite rejects it.

```powershell
@'
import asyncio, pathlib
from replaysmith.engine.validation.bugs import BUGS, heldout_file
from replaysmith.engine.validation.engine import ValidationEngine
ROOT = pathlib.Path(".").resolve()
VIS = ROOT / "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py"
P = ROOT / "storage/benchmarks/ground_truth/BUG-001/patches"
eng = ValidationEngine(BUGS["BUG-001"], ROOT, VIS, heldout_file("BUG-001", ROOT))
async def go():
    for name in ("wrong_b_clamp_200", "correct_fix"):
        r = await eng.validate((P / f"{name}.patch").read_text(encoding="utf-8"), name)
        print(r.render()); print()
asyncio.run(go())
'@ | Set-Content "$env:TEMP\rs_demo\demo_validate.py" -Encoding utf8
python "$env:TEMP\rs_demo\demo_validate.py" 2>$null
```

Expected key output (stage durations will differ):

```
wrong_b_clamp_200 [BUG-001]: REJECT at heldout_suite (overfit_suspected=True, 184s)
  PASS  patch_inspection ... all checks pass; warnings: overfit_heuristic
  PASS  visible_test ... 1 passed / 0 failed / 0 errors
  PASS  demoshop_suite ... 38 passed / 0 failed / 0 errors
  PASS  failure_reproduction ... 0/1 replays reproduce; workflow completed
  FAIL  heldout_suite ... 10 passed / 2 failed / 0 errors
correct_fix [BUG-001]: ACCEPT (overfit_suspected=False, 164s)
  PASS  heldout_suite ... 12 passed / 0 failed / 0 errors
```

Stored alternative (instant): all five BUG-001 candidates (one correct, four wrong) from `storage\benchmarks\ground_truth\engine_results.json`:

```powershell
$g = Get-Content storage\benchmarks\ground_truth\engine_results.json -Raw | ConvertFrom-Json
$g.PSObject.Properties | Where-Object Name -like 'BUG-001/*' | ForEach-Object { "{0,-42} accepted={1,-5} rejected_at={2} ({3}s)" -f $_.Name,$_.Value.accepted,$_.Value.rejected_at,$_.Value.total_s }
```

```
BUG-001/correct_fix                        accepted=True  rejected_at= (29.3s)
BUG-001/wrong_a_hardcode_scenario_values   accepted=False rejected_at=heldout_suite (29.8s)
BUG-001/wrong_b_clamp_200                  accepted=False rejected_at=heldout_suite (31.3s)
BUG-001/wrong_c_break_percentage           accepted=False rejected_at=demoshop_suite (35.4s)
BUG-001/wrong_d_har_scenario_only          accepted=False rejected_at=heldout_suite (28.2s)
```

## 7. Budget proxy: refuses unpriced / over-budget calls, then the ledger

Runtime ~10 s. Fully local: a mock upstream and **synthetic DEMO-ONLY prices** (not real Gemini prices). The proxy sits between a client and the upstream; every call is authorised against a worst-case reservation first.

```powershell
@'
import json, tempfile, pathlib, httpx
from replaysmith.engine.budget import BudgetConfig, BudgetLedger, BudgetManager, FxRate, ModelPrice, default_budget_config
from replaysmith.engine.budget.mock_upstream import MockUpstream
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app
from replaysmith.engine.budget.serving import ThreadedServer
from replaysmith.engine.budget.upstreams import mock_upstream

TOKEN = "demo-proxy-token"
fx = FxRate(usd_to_inr=100.0, source_url="DEMO-ONLY", verified_on="2000-01-01", status="VERIFIED")
mk = lambda out: ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=out, price_source_url="DEMO-ONLY", verified_on="2000-01-01", status="VERIFIED")
cfg = BudgetConfig(project_cap_inr=0.5, fx=fx, prices={"cheap-demo": mk(4.0), "pricey-demo": mk(400.0),
                   "gemini-PLACEHOLDER": ModelPrice(status="UNVERIFIED")})        # synthetic DEMO prices; mock upstream; no network
up = MockUpstream().start()
ledger = BudgetLedger(pathlib.Path(tempfile.mkdtemp(prefix="demo_ledger_")))
app = create_proxy_app(BudgetManager(ledger, cfg), mock_upstream(up.url), ProxyConfig(token=TOKEN, max_tokens_ceiling=256, purpose="smoke"))
msgs = [{"role": "user", "content": "hello"}]
with ThreadedServer(app) as srv, httpx.Client(base_url=srv.url, timeout=30) as c:
    for model in ("gemini-PLACEHOLDER", "no-such-model", "pricey-demo", "cheap-demo"):
        r = c.post("/v1/chat/completions", json={"model": model, "messages": msgs}, headers={"Authorization": f"Bearer {TOKEN}"})
        err = r.json().get("error", {})
        print(f"{model:20s} -> HTTP {r.status_code} {err.get('code', 'OK')}")
    bad = c.post("/v1/chat/completions", json={"model": "cheap-demo", "messages": msgs}, headers={"Authorization": "Bearer wrong"})
    print(f"{'wrong proxy token':20s} -> HTTP {bad.status_code}")
up.stop()
print("upstream requests actually received:", len(up.requests), "(only the affordable, priced call)")
print("\n--- ledger (", ledger.ledger_path, ") ---")
for e in ledger.read_entries():
    print(f"{e['kind']:9s} {e.get('model',''):20s} {e.get('outcome',''):34s} inr={e.get('cost_inr', 0)}")
st = ledger.state(); print(f"\nspent INR {st.spent_inr:.4f} | reserved INR {st.reserved_inr:.4f} | cap INR {cfg.project_cap_inr}")
'@ | Set-Content "$env:TEMP\rs_demo\demo_budget.py" -Encoding utf8
python "$env:TEMP\rs_demo\demo_budget.py" 2>$null
```

Expected key output:

```
gemini-PLACEHOLDER   -> HTTP 402 budget_price_unverified
no-such-model        -> HTTP 402 budget_unknown_model
pricey-demo          -> HTTP 402 budget_project_cap_exceeded
cheap-demo           -> HTTP 200 OK
wrong proxy token    -> HTTP 401
upstream requests actually received: 1 (only the affordable, priced call)
deny      gemini-PLACEHOLDER   DENIED_PRICE_UNVERIFIED            inr=0.0
deny      no-such-model        DENIED_UNKNOWN_MODEL               inr=0.0
deny      pricey-demo          DENIED_PROJECT_CAP_EXCEEDED        inr=0.0
reserve   cheap-demo           RESERVED                           inr=0.1043
reconcile cheap-demo           OK                                 inr=0.0039
spent INR 0.0039 | reserved INR 0.0000 | cap INR 0.5
```

Also show the real (production) config guard and the Gemini dry run, both instant and key-free (nothing is sent; the Gemini key is not set on this machine):

```powershell
Push-Location apps\backend; $env:PYTHONPATH="$PWD\src"; python -m replaysmith.engine.budget.gemini_smoke 2>$null; Pop-Location
python -m replaysmith.engine.budget.gemini_smoke --send 2>$null; "exit code (2 = refused without approval flag): $LASTEXITCODE"
```

Expected key lines: `"Authorization": "Bearer <REDACTED>"`, `"max_tokens": 256`, `"worst_case_reservation_inr": 0.448491`, then `exit code (2 = refused ...): 2`. The ledger's persistent location for real spend is `storage\budget\ledger` (0 INR spent so far).

(Restore the path afterwards: `$env:PYTHONPATH = "$PWD\apps\backend\src;$env:TEMP\rs_demo"`.)

## 8. C0 vs C1 specification, side by side

Runtime ~1 s, reads stored specs (`storage\benchmarks\ablation_specs_27d\BUG-001\`). C0 is the plain bug ticket; C1 adds the ReplaySmith evidence. Both give the agent the same 5 editable files, so they differ only in information.

```powershell
$s="storage\benchmarks\ablation_specs_27d\BUG-001"
$c0 = Get-Content "$s\C0.txt"; $c1 = Get-Content "$s\C1.txt"
$m0 = Get-Content "$s\C0.json" -Raw | ConvertFrom-Json; $m1 = Get-Content "$s\C1.json" -Raw | ConvertFrom-Json
"C0 (plain ticket)   : $($m0.estimated_tokens) est. tokens (budget $($m0.budget_tokens)) sections: $($m0.sections -join ', ')"
"C1 (ReplaySmith)    : $($m1.estimated_tokens) est. tokens (budget $($m1.budget_tokens)) sections: $($m1.sections -join ', ')"
"same editable files : $(($m0.editable_files -join ',') -eq ($m1.editable_files -join ','))  ($($m0.editable_files.Count) files)"
"`n===== the C0 ticket the agent sees ====="; $c0
"`n===== lines ONLY in C1 (the extra evidence) ====="
Compare-Object $c0 $c1 | Where-Object { $_.SideIndicator -eq '=>' -and $_.InputObject.Trim() } | ForEach-Object { "+ " + $_.InputObject }
```

Expected key output:

```
C0 (plain ticket)   : 319 est. tokens (budget 800) sections: ticket, steps, failing_request, instructions
C1 (ReplaySmith)    : 861 est. tokens (budget 2500) sections: ticket, steps, failing_request, minimal_repro, fingerprint, test_assertions, localization, step_roles, instructions
same editable files : True  (5 files)
+ Minimal reproduction (ReplayDD, 1-minimal; other steps are not needed to reproduce):
+ - step 7: POST /api/v1/cart/apply-coupon {"code": "FLAT200"}
+ Failure fingerprint: d5e46f99564ba92a (...)
+ - Business invariant: discount_amount <= subtotal
+ - demo_shop/services/checkout_service.py:134 score=1.0 (tied with 15 location(s))
+ Step roles (Necessity Map; UNCLEAR = no verdict): i0=SETUP, ... i8=UNCLEAR
```

No live run is involved, so there is no slower fallback. Also available: `C2.txt` (C1 with the defect file/function supplied by the evaluator, a diagnostic arm that is **not** deployable) and the BUG-002/BUG-003 folders. Honest caveat for BUG-003: its C1 localization points at the wrong file (see `docs\research\PROMPT27D_EVIDENCE_VALIDITY.md`).

## 9. GitHub PR adapter dry-run

Runtime ~10 s. No GitHub: a throw-away local bare repo plays the remote, the API is a mock, and `dry_run` is the default, so nothing is branched, committed, pushed or sent.

```powershell
@'
import pathlib, subprocess, tempfile
from replaysmith.engine.delivery.github_pr import GitHubPRAdapter, MockGitHubAPI
from replaysmith.engine.validation.workspace import build_agent_workspace

def git(cwd, *a): subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True)
tmp = pathlib.Path(tempfile.mkdtemp(prefix="demo_pr_"))
bare = tmp / "remote.git"; subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)       # LOCAL bare remote (not GitHub)
work = build_agent_workspace(tmp / "work")
git(work, "init", "-q", "-b", "main"); git(work, "config", "user.name", "demo"); git(work, "config", "user.email", "demo@localhost")
git(work, "config", "core.autocrlf", "false"); git(work, "add", "-A"); git(work, "commit", "-q", "-m", "baseline")
git(work, "remote", "add", "origin", str(bare))
patch = pathlib.Path("storage/benchmarks/ground_truth/BUG-001/patches/correct_fix.patch").read_text(encoding="utf-8")
ad = GitHubPRAdapter(work, api=MockGitHubAPI())                       # dry_run=True is the default
plan = ad.deliver(patch, branch="replaysmith/fix-coupon-discount", title="Fix fixed-amount coupon discount", body="Auto-generated (demo)")
print("dry_run            :", plan.dry_run)
print("PatchInspector     :", plan.inspector_verdict, "| applies cleanly:", plan.applies_cleanly)
print("branch -> base     :", plan.branch, "->", plan.base)
print("files              :", plan.files)
print("pushed / PR opened :", plan.pushed, "/", plan.pr)
print("notes              :", plan.notes)
print("remote (local only):", ad.remote_url())
print("api calls made     :", len(ad.api.calls))
'@ | Set-Content "$env:TEMP\rs_demo\demo_pr.py" -Encoding utf8
python "$env:TEMP\rs_demo\demo_pr.py" 2>$null
```

Expected key output:

```
dry_run            : True
PatchInspector     : WARN | applies cleanly: True
branch -> base     : replaysmith/fix-coupon-discount -> main
files              : ['src/demo_shop/services/checkout_service.py']
pushed / PR opened : False / None
notes              : ['dry-run: no branch, commit, push or API call was made']
remote (local only): C:\Users\...\Temp\demo_pr_...\remote.git
api calls made     : 0
```

`PatchInspector` shows `WARN` here because this demo passes no visible test for its overfit heuristic (WARN is non-blocking; only FAIL blocks delivery). To show the refusal side, point the remote at `https://github.com/x/y.git` (`git -C <work> remote set-url origin ...`) and the adapter raises `DeliveryRefused` even in dry-run. The behaviours (dry-run default, local-only remotes, inspector gate, no calls) are covered by `apps\backend\tests\test_github_pr_adapter.py`:

```powershell
python -m pytest apps/backend/tests/test_github_pr_adapter.py -q -p no:cacheprovider -c apps/backend/pyproject.toml --rootdir=apps/backend 2>$null | Select-Object -Last 2
```

(expected `9 passed`, about 18 s).

---

## Appendix: cleanup after the demo

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'uvicorn demo_shop' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Remove-Item -Recurse -Force "$env:TEMP\rs_demo" -ErrorAction SilentlyContinue
```

Temporary workspaces named `demo_*` in `%TEMP%` can be deleted; nothing in the repo is modified by any step (all state is in `%TEMP%`; `storage\` is only read).
