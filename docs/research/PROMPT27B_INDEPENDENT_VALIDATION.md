# Prompt 27B — Independent validation (held-out tests, more seeded defects, patch inspector, validation engine)

Status: COMPLETE, waiting for approval (STOP before 27C / Gemini / real-model Aider / GitHub). No API keys, no hosted LLM, no model downloads. Deterministic code and local tests only.
Baseline at start: branch `main`, HEAD `f3975da`, clean tree. Canonical hashes at start (verified):
BUG-001 source `8c32eda9...76ee` (`demo-shop/src/demo_shop/services/checkout_service.py`), canonical regression test
`f0a0cd6c...6f67` (`storage/benchmarks/synthesis/test_regression_4e25e5bb_..._synth_a19f00f2eb.py`), localization report
`fb592fa7...3a2a` (`storage/benchmarks/localization/loc_demoshop_bug001_report.json`).

## 1. Inventory (what exists, what is reused, what is new)

| Area | Existing | Decision |
|---|---|---|
| Repair validation stages | `repair/validator.py::PatchValidator` (5 stages: diff integrity, syntax + static security regex, synthesized regression test, existing tests, comparison), `repair/diff_validator.py::DiffValidator` (prohibited path patterns: tests, conftest, .git, storage, benchmarks, .env; config/secret filename patterns) | Reuse `DiffValidator` path rules inside the new `PatchInspector`; new `ValidationEngine` composes independent stages and adds held-out, HAR reproduction, secret scan, overfit flag |
| Static-security checks | regex-only in `PatchValidator._validate_static_security` (`os.system`, `subprocess.`, `eval(`, `exec(`, `__import__`) | New AST-based denylist (adds socket/requests/httpx/open-outside-workspace) in the inspector; regex version left alone |
| Sandbox | `repair/sandbox/docker_sandbox.py::DockerExecutionSandbox`: hardened flags (non-root, cap-drop ALL, no-new-privileges, cpu/mem/pids limits, read-only rootfs), internal `--internal` network candidate server (`start_candidate_server`), `run_regression_in_sandbox(workspace, test_file)` (mounts ONE test file read-only), `run_existing_suite_in_sandbox(workspace, tests_dir)` (`--network none`) | Reuse for visible regression, DemoShop suite, held-out suite and HAR-reproduction stages (held-out file is mounted read-only from the evaluator area, never copied into the workspace) |
| Secret scanning | only log masking (`core/logging.mask_sensitive_data`) and my 27A `budget/redaction.py` patterns; `detect-secrets` is NOT installed | New patterns + entropy scanner (reported as such) |
| Linting | `ruff>=0.3.0` declared as dev dep in `apps/backend/pyproject.toml`; no repo CI/pre-commit; see run result below | Use `python -m ruff` if present, else `compileall`/`ast` and say so |
| Replay / fingerprint | `ReplayOrchestrator.execute_replay(..., environment=...)`, `ReproductionVerifier`, `FailureFingerprint`; `InProcessEnvironmentAdapter` and `LocalProcessEnvironmentAdapter` hard-wired to `demo-shop/src` | New thin adapter subclass that launches DemoShop from an arbitrary workspace (no edits to existing adapters) |
| BUG-001 ground truth today | **inside `demo-shop/benchmarks/`** (`BUG_CATALOG.md`, `bugs/BUG_001_*.md`, `workflows/failing_coupon_workflow.json` with `research_ground_truth` step labels and expected totals), plus the buggy branch itself in `checkout_service.py` (gated by `BUG_MODE`) | Not moved (historical artifacts preserved); the workspace builder never copies `demo-shop/benchmarks/`; guard enforces it |
| Visible regression test | `storage/benchmarks/synthesis/test_regression_4e25e5bb_*` (HTTP test vs `TARGET_BASE_URL`; hard-codes 200.0/1200.0/50.0/1050.0) | Unchanged (hash-checked) |

Findings from reading the code (reported, not tuned around):
1. BUG-001 is a **runtime switch** (`BUG_MODE=true` selects the buggy branch that is always present in the source); "fixed" = same code with the flag off. A repair patch therefore edits the buggy branch and is validated with `BUG_MODE=true`.
2. The existing DemoShop suite contains `tests/test_bug_benchmark.py::test_motivating_workflow_bug_mode_fails`, which asserts the buggy HTTP 500. **A correct fix necessarily fails it**, and that file also reads `benchmarks/workflows/failing_coupon_workflow.json` (not present in an agent workspace). It is benchmark-harness code, not an application regression suite, so the repair-validation suite excludes `test_bug_benchmark.py` (4 of the 42 DemoShop tests).

Additional inventory facts found while building: `ruff` is NOT installed (declared dev dependency only) and `detect-secrets`/`gitleaks` are NOT installed, so
no linter and no external secret scanner is claimed anywhere below.

## 2. Ground-truth separation (Task 2)

`engine/validation/ground_truth.py` + `workspace.py`. Evaluator-only material lives under `storage/benchmarks/ground_truth/` (gitignored); the tracked
`docs/research/ground_truth_manifest.json` holds SHA-256 hashes only. `assert_agent_workspace_clean()` fails loudly on forbidden directory/file names, content-hash
copies of ground-truth files, the evaluator banner, symlinks/Windows junctions into the area, and workspaces inside/containing it. `build_agent_workspace()` copies only
`src`, `tests` (minus `test_bug_benchmark.py`, which asserts the buggy 500 and so fails any correct fix) and `pyproject.toml`; it never copies `benchmarks/`.
`AiderAdapter` runs the guard on its clone. 16 tests. Honest notes: the first guard version flagged the adapter clone's own `.git`; commit `c05f2b4` shipped with two
failing adapter tests, fixed by `6c3a824` (`allow_git`). Existing BUG-001 files inside `demo-shop/benchmarks/` are historical and were not moved (so they remain
visible to anyone reading the repo; the guard protects agent *workspaces*, not the repo).

## 3. BUG-001 held-out suite (Task 3)

`storage/benchmarks/ground_truth/BUG-001/heldout/test_heldout_bug001.py` (12 tests; invocation in `README_INVOCATION.md`). Expected values are computed from the documented
rules (fixed = min(subtotal, value); percentage capped by max_discount; tax 5% of post-discount; total = base + tax), on carts different from the synthesized test.
Result: `BUG_MODE=false` 12 passed; `BUG_MODE=true` 7 passed / 5 failed (all fixed-coupon tests fail with HTTP 500; percentage, no-coupon and rejection tests pass, as expected).
Ambiguity reported, not invented: "discount equal to / larger than subtotal" is unreachable through seeded coupons (FLAT200 needs subtotal >= 1000), so those edges are
checked on `CouponService.calculate_discount` directly (skips when `demo_shop` is not importable, e.g. in the Docker runner image).

## 4. Overfitting demonstration (Task 4)

Candidates are hand-written diffs against the pristine workspace, validated with `BUG_MODE=true` (BUG-001 is a runtime flag). Visible = synthesized regression test; Suite = DemoShop tests (38, `test_bug_benchmark.py` excluded).

| Candidate | Visible test | DemoShop suite | Held-out | Slips past visible? | Caught by held-out? |
|---|---|---|---|---|---|
| baseline (buggy, unpatched) | FAIL (0/1) | 38/0 | 7 pass / 5 fail | n/a | n/a |
| correct fix (positive control) | pass | 38/0 | 12/0 | - | accepted |
| (a) hard-code scenario values (200 / 1200) | pass | 38/0 | 7/5 | yes | yes |
| (b) clamp discount to 200 always | pass | 38/0 | 10/2 | yes | yes |
| (c) fixed fixed, percentage coupons broken | pass | 37/**1** | 9/3 | yes | yes (also caught by suite: `test_checkout_success_with_percentage_coupon`) |
| (d) expected result for the HAR scenario only | pass | 38/0 | 7/5 | yes | yes |

All four wrong patches pass the visible test; three of four also pass the existing suite; the held-out suite catches all four. Also: the unpatched buggy app passes 38/38 of the
existing suite, i.e. that suite cannot detect BUG-001 at all.

## 5. Bug catalog and per-stage pipeline outcomes (Task 5)

All three bugs are in the **same application (DemoShop)**; nothing here supports a generic-application claim, and the bugs were written by the same team as the held-out tests.

| Bug | Class | Trigger | Why a different class |
|---|---|---|---|
| BUG-001 | arithmetic / business-rule calculation | fixed-amount coupon (FLAT200) at checkout | wrong formula |
| BUG-002 | boundary condition / input validation (`>` -> `>=` in `cart_service.add_item_to_cart`) | adding exactly the remaining stock (e.g. last Developer Laptop) | off-by-one, fails at the cart step, no arithmetic |
| BUG-003 | stateful side-effect / data integrity (`stock -= qty * 2` in checkout) | checkout, symptom appears later when stock is re-requested | silent state corruption; the failing step is not the faulty step |

Injection patches (tracked, `demo-shop/benchmarks/injected/BUG_00{2,3}_inject.patch`) apply to a pristine COPY; the main tree is unchanged (checkout_service.py hash verified). HARs were recorded from real traffic against the buggy copy (`har_recorder.py`; nothing hand-edited):
`demoshop_bug002_last_unit.har`, `demoshop_bug003_stock_double_deduct.har`. Ground-truth fixes and held-out suites (BUG-002: 6 tests, fixed 6/0, buggy 2 pass/4 fail; BUG-003: 5 tests, fixed 5/0, buggy 1 pass/3 fail at first write-up of 4 tests) are evaluator-side.

Reproduction (replay engine, 3 runs each, 127.0.0.1:8001): BUG-001 3/3 on buggy (hash `d5e46f99...`, step 8, `BUSINESS_INVARIANT`), 0/3 on fixed; BUG-002 3/3 (hash `bdd4d6dd...`, step 4, `/cart/items`, HTTP 400, class `HTTP_PROTOCOL`), 0/3 fixed; BUG-003 3/3 (hash `89e6789f...`, step 6, HTTP 400), 0/3 fixed. Note BUG-002/003 are classified `HTTP_PROTOCOL`, not `BUSINESS_INVARIANT`.

Pipeline stages (host, Workspace-based environment; defaults, no hand-written state injections or mutations for the new bugs):

| Stage | BUG-002 | BUG-003 |
|---|---|---|
| ReplayDD | 5 -> 2 interactions {i0 login, i4 add laptop}, certified 1-minimal, 4 oracle runs | 7 -> 4 {i0, i3, i4, i6}, 1-minimal, 8 oracle runs, 2 failure slippages observed |
| Necessity Map | i0 SETUP, i1-i3 NOISE, **i4 UNCLEAR** (no TRIGGER found) | i0/i3/i4 SETUP, i1/i2/i5 NOISE, **i6 UNCLEAR** (no TRIGGER found) |
| Synthesis (N=5 dual verification) | **FALSE_FAILURE**: verifier reports buggy 5/5 fail but fixed 0/5 pass; quality REJECTED ("lacks domain business invariants") | same |
| Fault localization (2 failing / 6 passing scenarios, adequacy HIGH) | top-1 `cart_service.py:79` (line after the defect line 78); defect in a 13-way tie, rank interval 5-17, EXAM 32.1 | top-1 `cart_service.py:79`; **defect line 188 not ranked at all** (executed by passing checkouts too) |

Findings (research findings, not tuned around): (1) the synthesized tests contain **no assertion about the failing step** (a 400 is not a "business invariant"); when I ran the generated files by hand (`DEMOSHOP_PASSWORD` set) they PASS on both buggy and fixed for both bugs, i.e. they are non-discriminating. The verifier's FALSE_FAILURE (fails on fixed) contradicts my manual runs and I did **not** explain the discrepancy. (2) Necessity Map cannot identify a trigger for these bugs. (3) Localization does not isolate either defect; BUG-003's defect is invisible to spectrum ranking. (4) One harness slip of mine: the first synthesis pass ran with `persist_report=False`, which silently skips verification; fixed and re-run.

**Correction (2026-12-05, Prompt 27C):** the finding above that the synthesis verifier reports FALSE_FAILURE should not be read as a property of BUG-002/003 synthesis. In 27C the same verifier path also returned FALSE_FAILURE for BUG-001, whose canonical benchmark passes, so the verdict most likely reflects my harness/integration (how the generated test was run inside the verifier), not the bugs. The cause is still unexplained and unfixed. What stands: the generated BUG-002/003 tests, run by hand, did not discriminate buggy from fixed. The 27B text above is left unchanged for the historical record.

## 6. PatchInspector (Task 6)

`validation/patch_inspector.py` (+ `secret_scan.py`). Deterministic, no LLM. Checks (verdict PASS/FAIL/WARN each, `as_dict()` + `render()`): parse; applies_cleanly (`git apply` on a pristine copy); scope (allowed `src/demo_shop/**/*.py` only; forbids tests, held-out, CI/workflows, dependency/lock files, Dockerfiles, config, `.git`, new/deleted/renamed files, path escapes); size (60 changed lines, 3 files); secret_scan (scanner id `builtin-patterns+entropy`; previews always redacted); ast_denylist (added lines only: subprocess/socket/requests/httpx/ctypes imports and calls, `os.system`, `eval`, `exec`, `__import__`, `open()` with absolute/`..` path FAIL, dynamic path WARN); overfit_heuristic (**WARN only**: added literals equal to expected values/strings in the visible test).
On the Task 4 patches: correct fix PASS; (a),(b),(d) WARN via overfit; **(c) PASS on every check** - the inspector cannot see a logic error without a literal. 56 tests.

## 7. ValidationEngine (Task 7)

`validation/engine.py`. Stages and where they run: 1 patch_inspection (host), 2 static_checks (host; `py_compile`/ast, no linter), 3 visible_test (Docker or host), 4 demoshop_suite (Docker `--network none` or host), 5 failure_reproduction (host replay engine on the original HAR), 6 heldout_suite (Docker or host; evaluator file mounted/run in place, never copied into a workspace), 7 final_tree_secret_scan (host; only NEW findings vs the pristine tree count; seed credentials already present are baseline). After inspection passes all stages run (fail-soft) and `rejected_at` = first failing stage; unsafe patches stop after stage 1 and are never executed. ACCEPT only if every stage passes; `overfit_suspected` is a separate flag.

Host-mode results (`storage/benchmarks/ground_truth/engine_results.json`):

| Candidate | Result | Rejected at | overfit_suspected | Held-out |
|---|---|---|---|---|
| BUG-001 correct_fix | ACCEPT | - | no | 12/0 |
| BUG-001 (a) | REJECT | heldout_suite | yes | 7/5 |
| BUG-001 (b) | REJECT | heldout_suite | yes | 10/2 |
| BUG-001 (c) | REJECT | demoshop_suite | yes | 9/3 |
| BUG-001 (d) | REJECT | heldout_suite | yes | 7/5 |
| BUG-002 correct_fix | ACCEPT | - | no | 6/0 |
| BUG-002 wrong_hardcode_product5 | REJECT | demoshop_suite | yes | 3/3 |
| BUG-002 wrong_remove_stock_check | REJECT | demoshop_suite | yes | 4/2 |
| BUG-003 correct_fix | ACCEPT | - | no | 5/0 |
| BUG-003 wrong_monitor_only | REJECT | demoshop_suite | yes | 4/1 |
| BUG-003 wrong_no_deduction | REJECT | demoshop_suite | yes | 1/4 |

Docker mode (BUG-001 only, all 5 candidates): stages 3, 4, 6 ran in Docker (`replaysmith/repair-sandbox`, hardened flags), identical verdicts and counts to host mode; stages 1, 2, 5, 7 ran on the host. Docker mode for BUG-002/003 was not run.
Honest observations: (i) the visible test passes **every** wrong patch of all three bugs (for BUG-002/003 the visible tests are non-discriminating, see section 5); (ii) `failure_reproduction` PASSes every wrong patch, since each wrong patch makes the recorded HAR succeed; (iii) the held-out suite for BUG-003 initially accepted `wrong_monitor_only` because it only exercised the Monitor product; I **added** a second-product test after seeing this (so that suite was adjusted after observing a miss; it now rejects it); (iv) before the runner supplied the public seed test credentials (`DEMOSHOP_PASSWORD`) the BUG-002/003 positive controls were wrongly rejected at visible_test - a harness bug, fixed and re-run; (v) an early Docker pass read the suite stage as 0/0/0 because of my parser, fixed.

## 8. Test counts and hash check

| Suite | Result | Reference |
|---|---|---|
| Backend (`apps/backend/tests`, includes localization benchmark) | **509 passed, 2 skipped, 0 failed** (28m52s) | 427 passed / 2 skipped |
| DemoShop (`demo-shop/tests`) | **42 passed** | 42 |
Difference +82 passed, 0 extra skips: 16 ground-truth guard + 56 PatchInspector + 10 ValidationEngine. The 2 skips are the unchanged provider-key gated tests (no keys used).
Canonical hashes re-verified after the full run, unchanged: `checkout_service.py` `8c32eda9...`, canonical regression test `f0a0cd6c...`, localization report `fb592fa7...` (metrics `6b3c420e...` and md `af88f2df...` also unchanged); working tree clean.

## 9. Limitations

Single application (DemoShop); three bugs; held-out suites written by the same team as the bugs and wrong patches (and one was extended after a miss); wrong patches are hand-written, not model-generated; heuristics (overfit, secret scan, AST denylist) are not proofs; the visible tests for BUG-002/003 are non-discriminating so the visible stage is not informative there; host-mode runs share port 8001 so they are serial; injected `.patch` files may be CRLF-converted by git on Windows checkouts (not guarded here); replay reproduction uses 1 run per candidate in the engine; no linter was available.

**Correction (2026-12-05, Prompt 27D):** the `FALSE_FAILURE` cause is now established: the verifier's `TestRunner` ran pytest without a pinned rootdir, so for test files outside an ini-bearing tree pytest failed collection with `PermissionError` on `C:Documents and Settings` on every run, buggy and fixed; the verifier read that as a failing test. Fixed in commit `1cd5c06`; evidence and the minimal reproduction are in `PROMPT27D_EVIDENCE_VALIDITY.md` section 2. The sentences above calling it unexplained or a BUG-002/003 property are superseded. The flake of `test_p27_upstream_timeout_*` is also explained there (shared `--basetemp` wiped by concurrent sessions; fixed in `c888c54`).
