# Prompt 27D — Evidence-validity check and pre-registration freeze

Date: 2026-12-05. Key-free: no hosted LLM call, no real GitHub write, no model download. Starting HEAD `4d5fa3d`.
All numbers below come from real command output (JSON files named in each section). Evaluator-side artifacts live under gitignored `storage/`; tracked outputs are under `docs/research/`.

## 1. Evidence validity (Task 1)

Computed by `engine/validation/evidence_validity.py` (tests: `test_evidence_validity.py`), tracked outputs `docs/research/evidence_validity.json` (27C specs) and `docs/research/evidence_validity_v2.json` (v2 specs incl. C2). Defect location comes from the stored fix patch (BUG-002/003) or the canonical localization benchmark (BUG-001, a runtime flag with no patch); the comparison is evaluator-side and none of it is placed in any package.

Defect truth: BUG-001 `checkout_service.py::process_checkout` line 134; BUG-002 `cart_service.py::add_item_to_cart` line 78; BUG-003 `checkout_service.py::process_checkout` line 188. The defect file is inside the editable pool (`src/demo_shop/services/*.py`, same pool in every arm) for all three bugs.

| Bug | Arm | Locations named in the spec | Named file has defect | Named function has defect | Named line = defect line | Defect file in editable scope | Failing-test section | `evidence_contains_defect` |
|---|---|---|---|---|---|---|---|---|
| BUG-001 | C0 | - | no | no | no | yes | no | no |
| BUG-001 | C1 | checkout_service.py:134, :135, :136 | yes | yes | **yes** | yes | yes | **yes** |
| BUG-001 | C2 | checkout_service.py::process_checkout() | yes | yes | no | yes | yes | yes |
| BUG-002 | C0 | - | no | no | no | yes | no | no |
| BUG-002 | C1 | cart_service.py:79 | yes | yes | no | yes | yes | **yes** |
| BUG-002 | C2 | cart_service.py::add_item_to_cart() | yes | yes | no | yes | yes | yes |
| BUG-003 | C0 | - | no | no | no | yes | no | no |
| BUG-003 | C1 | cart_service.py:79 | **no** | **no** | no | yes | yes | **no** |
| BUG-003 | C2 | checkout_service.py::process_checkout() | yes | yes | no | yes | yes | yes |

Defect position in the localization output C1 used: BUG-001 rank interval 1-15, tie group 15 (defect inside the top tie group); BUG-002 rank interval 5-17, 13-way tie, **not** in the top tie group; BUG-003 **not ranked at all** (executed by passing checkouts too).

Visible test discrimination (visible test run on the buggy and the fixed application, real targets): BUG-001 canonical test: buggy 0 passed/1 failed, fixed 1 passed/0 failed (discriminates). BUG-002/003 original synthesized tests (27C, `evidence_validity.json`): pass on both (do **not** discriminate). BUG-002/003 re-synthesized tests (Task 3, `visible_synth_27d.py`): buggy 0/1 failed, fixed 1/0 (discriminate).

Findings, stated plainly:
- **C1 misses the defect for BUG-003**: its localization section names `cart_service.py`, the defect is in `checkout_service.py`. A C0-vs-C1 comparison on BUG-003 would measure the pipeline's localization failure, not whether evidence helps. This is the risk named in the task and it is real.
- BUG-002 C1 "hits" the defect function only because the named top-1 line (79) sits next to the defect line (78) inside the same function; the defect itself is in a 13-way tie outside the top group. Function-level is also a coarse criterion (`process_checkout` is a long function).
- BUG-001 C1 hits exactly (line 134), but inside a 15-way tie; the three named lines are all inside the defect block.
- In v1 (27C) BUG-002 C1 had no failing-test section (no extractable assertion) and the BUG-002/003 tests did not discriminate; both are fixed in v2 (Tasks 2-3).
- Consequence for the protocol (Task 5): the covariate `evidence_contains_defect` and the oracle arm C2 exist so the paid run can separate repair ability from localization quality.

## 2. Why the verifier reported FALSE_FAILURE (Task 2)

(a) **Meaning in code**: `synthesis/verification/buggy_fixed_verifier.py:115-117`: `FALSE_FAILURE` when the test failed (non-zero pytest exit) on **every** buggy run **and** did not pass on every fixed run. "Passed" is just `exit_code == 0` (`test_runner.py`); there is no check that a failure was an assertion rather than a pytest/infrastructure error (the code comment at verifier line 101 says it should check this; it does not).

(b) **Cause (established, with a minimal reproduction)**: the verifier's `TestRunner` invoked `pytest <file>` with no `--rootdir`/`--confcutdir`. For a test file that is not under a directory with an ini file, pytest 8 on this Windows machine chose a drive root and failed *collection* with `PermissionError: [WinError 5] Access is denied: 'C:\Documents and Settings'` (a protected junction). Every run, buggy and fixed, exited 2 before any HTTP request, which the verifier read as "fails on buggy" and "fails on fixed". The pipeline harness writes the synthesized file to a temp directory (no ini above it); the canonical benchmark test lives inside the repo tree (ini found), so it always worked. Not a credential, port, persist-flag, working-directory-of-the-target or fixture difference.
  - Minimal reproduction: copy the **canonical BUG-001 test, unchanged**, to a temp folder and run `BuggyFixedVerifier` with the same two environments: `FALSE_FAILURE`, buggy/fixed `[False, False]/[False, False]`, stdout shows the `PermissionError`. The same file in the repo tree: `SUCCESS`.
  - After pinning `--rootdir`/`--confcutdir` to the test's folder (commit `1cd5c06`): the temp-folder copy gives `SUCCESS`.

(c) **Same cause for BUG-002/003: yes.** The three pipeline-generated tests from 27C (BUG-001/002/003, still on disk) each gave `FALSE_FAILURE` with the same `PermissionError`; after the fix each gives **`FALSE_PASS`** (passes on buggy and on fixed), which is what my hand runs had shown in 27B. So two separate facts: the verifier misclassification (fixed) and the tests really being non-discriminating (Task 3).

27B/27C wording corrected: the 27B doc's note and the 27C readiness doc described FALSE_FAILURE as a mystery or as a BUG-002/003 property; it was an infrastructure fault in the verifier, independent of the bug. (A second verifier weakness remains and is not changed: any non-zero exit, including a collection error, counts as a test failure.)

## 3. Discriminating visible test for HTTP-class failures (Task 3)

Why no assertion existed: `synthesis/analysis/contract_extractor.py:127-134` deliberately sets the expected status to unknown when the baseline response is >= 400 ("never invent an expected status"), and `oracle_selector.py` only emits a status assertion for a known status. The failing step is exactly such a step, so it got no assertion.

Considered and rejected: "assert the status class/shape the **fixed** application returns". It needs a fixed application, which does not exist when repairing a real bug, and using one would copy the fix's behaviour into the package (ground-truth leakage into C1).

Implemented instead (commit `14fad37`, small and generic, no bug-specific rule): for a >= 400 baseline, assert that **the reported failure does not recur**: `not (status == <observed> and <observed error text> in response.text)`, using only the recorded symptom. It is a negative oracle and is labelled low-confidence in the model (`confidence 0.6`, `unresolved_limitations`: any response other than the reported failure passes, including a different wrong one). Tests: `test_synthesis_failure_must_not_recur.py` (3), existing synthesis tests unchanged and passing.

Result, re-synthesis of all three bugs (new files, historical `pipeline_results.json` untouched; `pipeline_results_27d.json`, `visible_synth_27d.py`):
- Verifier (N=5 each): BUG-001, BUG-002, BUG-003 all `SUCCESS`, buggy failed 5/5, fixed passed 5/5.
- Independent check with my own runners (`docs/research/synthesis_27d_discrimination.json`): all three buggy 0 passed/1 failed, fixed 1 passed/0 failed.
- Canonical BUG-001 regression test and its hash are unchanged (BUG-001 C0/C1 spec hashes are also identical to 27C because BUG-001 keeps the canonical test).

Consequence and limit: the tests now detect the reported failure, but a wrong patch that changes the response in any other way would still pass the visible test; that is why held-out suites and `PatchInspector` stay the judges of correctness, not the visible test.

## 4. Timeout-test flake (Task 4)

Test: `test_p27_upstream_timeout_no_patch_bounded_attempts_and_charged`.
- Alone, 20 consecutive runs: **19 passed, 1 failed (5%)**. The failing run overlapped a pytest session I started myself (a 0.6 s unit-test run); I report it rather than discard it.
- Failure signature: `FileNotFoundError: ...\test_p27_upstream_timeout_no_p0\rig0\ledger\ledger.lock` raised inside the proxy while Aider retried, so no `UPSTREAM_TIMEOUT` outcome was recorded.
- **Cause: neither the test's timing tolerance nor the proxy/circuit-breaker logic.** `apps/backend/pyproject.toml` set one shared `--basetemp=d:/data/tmp_pytest`, and pytest wipes that directory when a session starts, so any second pytest session deletes a running session's `tmp_path` files. This also explains the 27C failure (several suites were running at once).
- Deterministic reproduction (before the fix): start the test, start a 0.6 s second session 12 s later: the test failed with the same `FileNotFoundError`. After the fix (per-session basetemp `d:/data/tmp_pytest/s<pid>` in `tests/conftest.py`, pyproject `addopts` removed; commit `c888c54`), the identical scenario passed (1 passed, 46.6 s).
- The full backend suite ran with DemoShop sessions running concurrently at its start (see section 6); this is a weaker load test than the dedicated one above.

## 5. Protocol changes (Task 5)

Appended as "Addendum v2" to `docs/research/REPAIR_ABLATION_PROTOCOL.md` (v1 text untouched; commit `d73ecdf`): covariate `evidence_contains_defect` with stratified reporting; arm C2 "oracle-localized" (C1 with the evaluator-supplied defect file and function, never the fix; explicitly not deployable); hash freeze (`docs/research/ablation_freeze_2026-12-05.json`, generated and verified by `repair/ablation_freeze.py`, covered by `test_ablation_freeze.py`) of the nine spec packages, held-out suite hashes, ValidationEngine policy and source hashes, Aider version/flags/edit format/max requests (1 per attempt), spec-builder hash and run-order seed (270512); planned runs N = 3 bugs x 3 arms x K = 9K (<= 18K with one retry per infra failure), cost as a formula with price placeholders.

v2 spec hashes (full values in the freeze file): BUG-001 C0 `444e2c67`, C1 `6ac578ea` (both identical to v1), C2 `e4ba12fc`; BUG-002 C0 `56ff3e5e` (identical), C1 `ec934b12` (changed), C2 `7ffeb855`; BUG-003 C0 `4c76ad27` (identical), C1 `15225c41` (changed), C2 `e4d49cc6`.

Not frozen (needs your approval): model name and temperature, K, prices. A model-bound freeze must be written and verified before the first call. The v1 hashes were never used in a run and are superseded.

## 6. Test counts and hashes

| Suite | Result | 27C baseline |
|---|---|---|
| Backend `apps/backend/tests` | **560 passed, 2 skipped, 0 failed** (25m04s) | 546 / 2 / 0 |
| DemoShop `demo-shop/tests` | **42 passed** (three runs: before, and twice concurrently with the backend run) | 42 |

Difference explained: +14 backend tests, all added in 27D: evidence validity 4 (3 + 1 C2 parser), verifier runner rootdir 2, failure-must-not-recur 3, ablation freeze 3, C2 spec builder 2. No existing test changed except one in `test_spec_builder.py` that used `"C2"` as its example of an invalid condition (now `"C9"`, since C2 is a valid arm). The 2 skips are the same as before. `test_p27_upstream_timeout_*` passed in this run.

Hash check (all unchanged): `checkout_service.py` `8c32eda9...76ee`; canonical regression test `f0a0cd6c...6f67`; localization report json `fb592fa7...3a2a`. The three historical `pipeline_results.json` files are untouched (re-synthesis wrote `pipeline_results_27d.json`). Ground-truth manifest: no drift. Freeze file vs recompute: no drift (`verify_freeze` returned an empty list).

## 7. Limitations

- Three bugs, one application: no generalisation claim. Function-level "contains the defect" is coarse. The covariate has strata of size 2 and 1.
- The negative-oracle visible test is weak by construction (section 3); it makes the C1 test section informative about the reported symptom only.
- C1 for BUG-003 still points at the wrong file in v2. I did not tune localization to the bugs (the instruction was not to); C2 exists to measure around it.
- BUG-002/003 localization uses stored top-1 only (not the full ranking).
- Ticket titles remain hand-written. Max 1 request per attempt and seed 270512 are my pre-registration choices.
- The freeze covers file hashes of the sources named; it does not freeze the Python/OS environment.
- Flake rate is 1/20 alone with the one failure coinciding with my own concurrent session; the cause was then reproduced deterministically and fixed, but the post-fix rate was verified on one dedicated concurrent-session run and the full suite, not another 20 runs.
- Time boxes: Task 2 and Task 4 each finished well inside ~60 minutes of effort.

## 8. Blocked on approval

No Gemini or other hosted-model setup, no real-model Aider run, no GitHub activity, no ablation run, no model-bound freeze until you approve.
