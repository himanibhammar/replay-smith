# Phase 1 report: design system, shell, Overview, New Analysis, API foundation

Branch `ui-v2` (base `method-v2`). Commits: `47163ce` (workspace API), `385a7dd` (budget panel), `ad3317c` (frontend phase 1). Verified together with phase 2 (see `PHASE_2_REPORT.md` for the full counts).

## Screens
| Screen | Status | Data source |
|---|---|---|
| Overview (tagline, New Analysis action, statistics, recent analyses, 12-stage pipeline with tooltips and detail) | DONE | statistics and recent analyses: persisted runs (LIVE RUN / STORED RESULT per row); pipeline: capability inventory (STORED RESULT) |
| New Analysis (HAR drop + validation, repository validation, issue text, advanced config, target-compatibility, Start Analysis) | DONE | HAR/repo validation: live API; run start: LIVE RUN |
| Analysis History (all runs, import of stored BUG-001/002/003) | DONE | persisted runs; stored import from allow-listed keys of `pipeline_results*.json` |
| Algorithm Lab | PARTIAL: status page only, playback is phase 5 | capability inventory + claims file (STORED RESULT) |
| Research status | DONE | `paper/CLAIMS_TO_EVIDENCE.md` read at run time, with path, mtime and sha256 |
| Settings (environment presence, Budget and Experiment panel) | DONE | env presence flags only; budget from `docs/research/ablation_freeze_2026-12-18_v4.json` and the protocol table (STORED RESULT); rehearsal labelled MOCK |

## What is real
* HAR validation: size (50 MB), entry (20 000) and JSON depth (64) limits, malformed-file reasons, redaction of cookies, Authorization, Set-Cookie, tokens, passwords and API keys in headers, URLs, query strings, JSON/form bodies and free text before anything is stored. Pseudonyms are stable so value-flow inference still works. No remote content is ever fetched.
* Target compatibility from HAR paths (DemoShop / TaskBoard). A HAR for anything else is "validated, but not analysable by the current engine"; a run record is written with every stage `unavailable` and nothing is executed.
* Repository validation is offline by default (URL syntax, credentials-in-URL rejected, access "not checked"). The only repositories the engine can analyse are the two reference apps ("local:demoshop", "local:taskboard"). An unauthenticated public-metadata lookup exists but is OFF unless `REPLAYSMITH_UI_GITHUB_READ=1`; it never sends a token.

## Gaps and deviations (honest list)
1. **No browser replay.** The spec's Live Browser Replay is replaced by a Request Replay Viewer (phase 3); the UI states "No browser view" on Overview and in the replay section. No Playwright exists in the repo.
2. **Upload progress** is an indeterminate "Validating…" state, not a percentage: `fetch` offers no upload progress and a fake bar is forbidden. The file is small enough that this is instantaneous in practice.
3. **Repository branch list** is only the default branch (local fixtures) or empty (offline GitHub URL); there is no branch enumeration without a network call.
4. **Algorithm Lab** is a status page, not the playback workspace (phase 5, needs an additive trace recorder).
5. **Issue text** is stored and displayed; the engine does not use it yet (said on the form).
6. Tests run on Windows with `@rollup/wasm-node` because Application Control blocks the native rollup binary.
7. The old `frontend/src/lib/{pages.ts,snapshot.tsx}` leftovers from `demo-ui` are gitignored and excluded from type-check/lint; nothing from `demo-ui` was merged. The `demo-ui` frontend itself was not carried over (dark presenter style, different purpose).

## Verification
See the phase 2 report for the combined results (backend, frontend unit tests, type-check, lint, build, real-browser e2e, snapshot e2e, hashes). Screenshots: `docs/ui/screenshots/phase_1/`.
