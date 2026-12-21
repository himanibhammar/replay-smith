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

---

# Close-out addendum (2026-12-21, after the first record above)

Each result below says which commit it belongs to. The first record above belongs to `061ccf5` (tag `demo-ready-1`, unchanged). The close-out results belong to `acc2c789aa8504d64f888683bd81d9e7ba45dc07` (tag `demo-ready-2`).

## The four backend failures of the full run (commit `7acb951`, 1 h 39 min, 945 passed, 2 skipped, 4 failed)
| Failure | Fix | Re-verification |
|---|---|---|
| `test_ui_security`: no process killing in the workspace API | test now excludes `demo_api.py` and a narrower test pins what it may do (one taskkill on the job's own PID, no shell, every spawned program is this Python) | `test_ui_security.py`: 15 passed, at `061ccf5` and again at `acc2c78` |
| `test_v5_runner`: no v5 freeze file exists | now asserts that computing a freeze adds or changes no file | `test_v5_runner.py`: 32 passed |
| `test_v5_specs_policy_reporter`: same assumption | same change | `test_v5_specs_policy_reporter.py`: 15 passed |
| `test_v5_hb_bugs` wrong-patch test, HB-002: "target did not start" | none; a startup timeout under load in a long Docker-heavy run; assertions not loosened | rerun alone 3 times at `061ccf5`: 4 of 4 parameters passed each time (13, 12 and 15 minutes). Not rerun at `acc2c78` (13 minutes; not asked for) |

The full backend suite was **not rerun** after these fixes. Re-run at `acc2c78`, one module at a time: test_v5_runner, test_v5_specs_policy_reporter, test_ui_security, test_demo_scripts; and together with test_demo_api and test_demo_leak_audit: 104 passed (2 min).

## The main UI e2e flake: found, reproduced, cause, fix
- Symptom: 3 of 102 checks failed on the first page ("overview pipeline has 12 stages", "states there is no browser view", "repair is deferred") in about 3 of 12 runs, always right after a run of the demo e2e; later also once with "seven validation stages" plus an unwritable screenshot.
- Reproduced by running the demo e2e and then the main e2e (98 or 99 of 102).
- **Cause 1 (a real product bug, found by measuring):** `GET /api/ui/demo/preflight` (about 6 s: it runs the runner's preflight in a subprocess, which calls Docker) and the run start/stop handlers were `async def` and blocked the whole API event loop. A call made 0.5 s after a preflight took 5.0 s. In the room the page could freeze for seconds while the preflight panel loaded.
- **Fix 1 (commit "fix(demo): run preflight and run start/stop in the thread pool"):** those four handlers are now plain `def` (FastAPI runs them in its thread pool). Measured again: a call during a preflight took 0.019 s. A regression test asserts none of the four is a coroutine function.
- **Cause 2 (test race):** fixed 1.5 s and 1.2 s sleeps before reading the first page and the Validation tab, and a screenshot file write that can fail on a Windows file lock. **Fix 2:** the tests now wait for the 12 pipeline stages, for the deferred-repair text and for the last validation stage; screenshot writes retry and a persistent lock prints a note instead of aborting. The assertions are unchanged.
- Result after both fixes, three rounds of (demo e2e, main e2e): 38 of 38 and 102 of 102 each time; plus one more run of the demo e2e three times in a row (38 of 38 each) and axe on every screen: pass.
- Remaining environment noise: the API log shows an occasional `PermissionError` opening a run's `run.json` (a Windows file lock, probably antivirus). It did not fail any check.

## Other checks at `acc2c78`
- `scripts\demo_preflight.ps1`: **GO**, no warnings (output in the report).
- Canonical hashes unchanged (8c32eda9...76ee, f0a0cd6c...6f67, fb592fa7...3a2a); sealed-path and freeze-file diff vs `v5-runner`: empty.
- Frontend unit tests, type-check, lint and build were not touched by these commits (only e2e scripts and one backend file changed); they were last run at `7acb951`.

---

# Addendum 2 (2026-12-21): concurrency and locked files; results belong to commit `604d13365196191f92b0730a0ca909c08f45a22a` (tag `demo-ready-3`)

- **Concurrency.** The demo API already did its check-and-start under one lock (`start`, `stop` and `resume` all hold `jobs.lock`), so no start-up fix was needed. New tests prove it with a stub runner (no model, no Docker): two simultaneous mock starts accept exactly one (201 and 409), repeated 3 times; four simultaneous paid starts with one confirmation launch exactly one runner with one `--i-have-approval`; a start, a resume and a second start fired together against a running job are all refused (409), and after a stop exactly one of two simultaneous starts is accepted.
- **One real gap found and fixed.** `refresh()` (run on every status poll) settled a finished job and wrote its metadata without the lock, so a poll could in principle overwrite what a resume had just written. It now takes the job lock without waiting and leaves the run unsettled until the next poll if start, stop or resume holds it. A test holds the lock and checks that the poll does not settle the run, then settles it once the lock is free.
- **Locked run files.** New `workspace_api/fsretry.py`: reads retry on PermissionError (5 tries over about 250 ms); if the file stays locked it raises `FileLocked`, which the API answers as **503 with a Retry-After header**, never a partial, empty or stale substitute. Used for `run.json` and `events.jsonl` in the analysis run store (where the earlier PermissionError was logged) and for every run-file read in the demo API. A locked manifest is no longer reported as "no manifest". Tests: clears after 3 failures; stays locked raises; run store get and list; the API's 503 and its recovery.
- **Results at this commit.** test_demo_api 38 passed; test_workspace_api, test_ui_security, test_ui_leak_audit, test_demo_leak_audit, test_demo_scripts 76 passed (run separately); demo e2e 38 of 38; main e2e 102 of 102; demo preflight GO. Canonical hashes unchanged; sealed-path diff vs `v5-runner` empty. The full backend suite and the HB-002 wrong-patch test were not rerun.
