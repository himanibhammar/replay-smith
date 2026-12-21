# Demo verification (Phase 6)

Verified code commit: `061ccf5d96c77c0ab0fad94c0e1723d949970e53` (branch `demo-e2e`), local tag `demo-ready-1` (not pushed). Date 2026-12-21. Windows 11, Docker Desktop up, nothing else running during the full suite. No model request was sent; no key was read. Costs elsewhere are locally computed, not Google-verified.

## Results

| Check | Result |
|---|---|
| Full backend suite, one run, 1 h 39 min | 945 passed, 2 skipped, **4 failed** (see below) |
| DemoShop suite | 42 passed |
| TaskBoard suite | 19 passed |
| Frontend unit tests (vitest) | 67 passed |
| Type-check, lint, production build | clean; clean; built |
| Demo e2e (stored flows, offline-origin check, paid-gate refusals) | 38 of 38 |
| Main UI e2e | first run 99 of 102 (the three failing checks were not captured), immediate rerun 102 of 102 |
| axe, keyboard, focus, overflow at 1280 and 1024 | 0 violations on every screen including /demo |
| Leak audit (API responses, run files, bundles, PR packages) | in the full suite (`test_demo_leak_audit`, `test_ui_leak_audit`): passed |
| Key-pattern scan, tracked files | 11 files, all under apps/backend/tests (fake fixtures): test_budget_manager, test_budget_proxy, test_demo_api, test_demo_e2e, test_demo_leak_audit, test_experiment_preflight, test_gemini_upstream, test_gemini_usage_log, test_repair_agent_unit, test_ui_leak_audit, test_ui_security |
| Key-pattern scan, storage/demo, logs, results | 0 files each |
| Key-pattern scan, git history of demo-e2e | key-shaped strings only in files under apps/backend/tests |
| Exact-value key scan | not done by the assistant (owner's task) |
| Canonical hashes | BUG-001 source 8c32eda9...76ee, regression test f0a0cd6c...6f67, localization report fb592fa7...3a2a: all unchanged |
| Sealed paths diff vs v5-runner (budget, experiment, repair, validation) | empty |
| v2, v3, v4, v5a freeze files and storage/research/final_test_set vs v5-runner | unchanged |
| verify_freeze_v4 | exactly one mismatch: experiment/orchestrator.py (the documented edit) |
| v5a freeze verification | no differences |
| Ports 3100, 8100, 8001, 8041, 8002, 8141 after the demo | free |

## The four backend failures
- `test_ui_security::test_workspace_api_has_no_process_killing_or_shell_execution`: my Prompt 41 demo API legitimately starts the runner and stops it with one PID-bound taskkill. Test now excludes demo_api.py from the blanket ban and adds a narrower test (no shell, no os.kill, one taskkill call on the job's own PID, every spawned program is this Python). Passing.
- `test_v5_runner::test_importing_or_computing_a_freeze_writes_no_freeze_file` and `test_v5_specs_policy_reporter::test_freeze_v5a_code_round_trips_without_writing_any_file`: stale since you wrote the real v5a freeze (they asserted that no v5 freeze file exists). They now assert that computing a freeze adds or changes no file. Passing.
- `test_v5_hb_bugs::test_every_wrong_patch_passes_the_visible_test_and_fails_heldout[HB-002]`: "target did not start" (a startup timeout inside a 1 h 39 min Docker-heavy run). Rerun alone 3 times: 4 of 4 parameters passed each time (13, 12 and 15 minutes). Not a logic failure; a timing flake under load. Not loosened.
The three test edits were committed after the full run. The full suite was **not rerun** afterwards; the three edited tests and the other test files in those modules were run and pass.

## Not verified
Real GitHub CI; a paid run through the UI; the exact-value key scan; the three failing checks of the first main-UI e2e run (the rerun passed).
