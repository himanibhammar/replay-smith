# Phase 2 report: run lifecycle, event contracts, live state, workspace shell

Commits: `47163ce` (API: runs, events, SSE, runner, stored analyses), `c233cd7` (frontend workspace, snapshot mode, launcher, e2e). Branch `ui-v2`, base `method-v2` (`0294f2f`). Nothing pushed or merged.

## Run model and events (new, additive: `replaysmith.workspace_api`)
* One durable run per folder: `storage/ui_runs/<RS-nnnn | ST-BUGnnn>/run.json` (atomic replace) and `events.jsonl` (append-only, fsync, monotonic `seq`). A torn last line is ignored, never fabricated. The engine's own artifact store is untouched; a run only points at it.
* Event shape: `{run_id, seq, ts, stage, kind, source: live|stored|fixture|none, payload}`. Kinds: run_created/queued/started/completed/failed/cancelled, stage_started/completed/failed/status, har_validated, workflow_ingested, dependencies_inferred, stored_import, log.
* Ordering rule that makes streaming safe: the terminal event is appended **before** the run status flips, and the SSE reader reads the status first, then the events, so it can never end the stream with a missed event.
* Transport: SSE (`/analyses/{id}/stream`, `Last-Event-ID` or `?after=`), plus plain `GET /events?after=N` for refresh and history. The hook (`useRunEvents`) loads history first, streams from the last **contiguous** seq (a gap triggers a refetch), de-duplicates by seq, reconnects with exponential back-off, does not open a stream for finished or snapshot runs, and reports `offline` distinctly from `closed`.
* Runner: one job at a time with a visible FIFO queue and `queue_position`; cancel removes a queued run or flags the running one (cooperative, the runner starts no subprocess so there is nothing else to kill); per-run timeout (30 to 900 s, default 300).
* What a live run executes for real: HAR ingestion (engine `WorkflowIngestionService`), workflow reconstruction and value-flow dependency inference (`WorkflowValueAnalyzer`, v1 default, v2 opt-in/experimental) on the **redacted** HAR. Replay, minimization, necessity, synthesis and localization are **not** started by this build; repair is `deferred`; sandbox, GitHub PR and CI are `blocked`. The run's `scope` (`ingestion_only`) is shown in a banner.
* Stored analyses (BUG-001/002/003): materialised from allow-listed keys (`reproduction`, `replaydd`, `necessity`, `synthesis`, `localization` counts and statuses) of `storage/benchmarks/ground_truth/BUG-00x/pipeline_results*.json`; each stage carries artifact path, mtime and short sha256. `known_defect`, tie-aware defect data and everything else in that directory is never read or served (test asserts none of those words appear).

## Workspace UI
Persistent execution header (analysis id, status, source badge, repository, branch, current stage, stage status, start/elapsed that ticks only while active, connection state, cancel), nine section tabs with real stage dots, overview with inputs, honest scope banner, stage table (status chip, source badge, notes, summaries, artifact hashes) and the searchable/filterable event timeline. Sections whose phases are not built show what is recorded for them and say which phase builds them. Replay shows "Browser view: UNAVAILABLE" with the reason. No fake percentages anywhere.

## Verification (all run on this machine, 2026-12-19)
| Check | Result |
|---|---|
| Backend, full suite `python -m pytest apps/backend/tests` (Docker up) | first full run: 741 passed, 2 skipped, 1 failed. The failure was a real catch by the existing guard `test_final_test_set_guard`: my `config.py` named the final-test-set directory in an unused constant. Removed (commit after `c233cd7`). The guard file and the new API tests re-run: 31 passed. Expected full count 742 passed / 2 skipped / 0 failed (715 baseline + 27 new); **the full suite was not re-run after the one-line fix** |
| New backend tests `test_workspace_api.py` | 27 passed (contracts, HAR limits/redaction, repository states, lifecycle with the real engine, SSE resume, queue and cancel, failure scrubbing, unsupported target, input validation, id traversal, ground-truth words absent, budget panel, no key/env leakage, no model-client imports) |
| DemoShop suite | 42 passed (baseline 42) |
| TaskBoard suite | 19 passed (baseline 19) |
| Frontend unit tests (vitest, 4 files) | 28 passed |
| `tsc --noEmit`, `next lint`, `next build` | clean, 0 warnings, 36 static pages |
| Real-browser e2e `node frontend/e2e/e2e.mjs` against the production build and the live API | 54/54 checks passed (new analysis with the real HAR fixture -> real ingestion run -> workspace -> refresh reconstructs events -> unsupported HAR -> invalid file -> stored BUG-001 -> settings/budget -> research -> tablet width -> skip link) |
| Snapshot build with no backend `node frontend/e2e/snapshot.mjs` | all checks passed (stored results only, upload refused, Start disabled) |
| Canonical hashes | BUG-001 source `8c32eda9...76ee`, canonical regression test `f0a0cd6c...6f67`, localization report `fb592fa7...3a2a`: unchanged |
| Freeze files | `verify_freeze_v4(...)` returns `[]`; v2/v3/v4 freeze files and `storage/research/final_test_set` identical to `method-v2` (git diff empty) |
| Default-behaviour identity | `git diff --name-only method-v2 ui-v2` touches no engine, research, paper, storage, demo-shop or taskboard path (only `frontend/`, `docs/ui/`, `workspace_api/`, one test file, three scripts, `.gitignore`), so no stored output can differ |
| Security checks | no endpoint accepts a key or token; settings report GITHUB_TOKEN presence only and never look at GEMINI_API_KEY (tested with fake values set: absent from every response); API binds 127.0.0.1, CORS limited to the frontend origin, GET/POST only; run ids and upload ids are pattern-checked (traversal tests); only a redacted HAR is stored; secrets absent from run folders (tested); ground-truth words absent from API responses (tested); the API never writes to sealed, frozen, final_test_set, ground-truth or held-out paths (runs go to the gitignored `storage/ui_runs`) |


## Gaps (carried forward)
1. Live runs stop after ingestion + dependency inference; the remaining engine stages are not wired to the job runner yet (feasible but out of scope for phases 1-2).
2. The "dependency graph" for stored analyses is `unavailable` (not stored); it can be recomputed from the HAR in phase 4.
3. Cancel on a running ingestion is cooperative and takes effect at the next stage boundary; ingestion takes about a second so this is rarely visible.
4. Docker/sandbox CPU and memory are "not collected" (no data exists).
5. Screenshots show the production build served by `next start`; there is no Playwright in the repo, so e2e drives the installed Edge over the DevTools protocol (`frontend/e2e/e2e.mjs`).

## Needs approval
Nothing in this phase touched a sealed file or a default. (`git diff --name-only method-v2 ui-v2` lists only `frontend/`, `docs/ui/`, `apps/backend/src/replaysmith/workspace_api/`, one test file, three scripts and `.gitignore`.)
