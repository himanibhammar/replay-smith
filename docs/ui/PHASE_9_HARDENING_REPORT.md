# Prompt 34: UI hardening, leak audit and handover (branch `ui-v2`)

Note: the Prompt 34 text was truncated inside item 7 (handover docs). Items 1-6 were done as written; item 7 was inferred (`docs/DEMO_RUNBOOK.md`, `docs/ui/README.md`, this report).

## Results (all measured in this session)
| Check | Result |
|---|---|
| Backend suite | 778 passed, 2 skipped, 0 failed (baseline 758; +20 = 3 leak-audit, 14 security, 1 write retry, 2 annotation tests) |
| DemoShop / TaskBoard | 42 passed / 19 passed |
| Frontend unit / tsc / lint / build | 60 passed / clean / clean / compiled |
| Live e2e (real Edge, real API) | 102/102 |
| Snapshot e2e (no backend) | passed |
| axe-core (wcag2a/aa, 21a/aa, best-practice), 15 screens | 0 violations after fixes |
| Overflow at 1280 and 1024 | 0 of 15 screens |
| Keyboard-only workflow | 8/8; visible focus on all tab stops of 7 key screens |
| Canonical hashes | BUG-001 source 8c32eda9..., regression test f0a0cd6c..., localization report fb592fa7... unchanged |
| v2/v3/v4 freezes, final_test_set | no diff against `method-v2` |
| Ports 3100/8100/8001/8041/8002 | all free at the end; only recorded PIDs were stopped |

## Leak audit (`test_ui_leak_audit.py`, run with `-s` for the table)
Patterns are derived at test time from the ground-truth directories: fix-patch added lines, held-out file/test/assertion names, seeded-bug annotation comments, credential values from the fixture, key/token regexes, host paths. Scanned: 60 API responses (every GET route for 4 analyses, md and JSON reports, validators), 40 snapshot data files, 143 built-site files. Final findings: 0. An anti-vacuity test proves each class would be detected.
Found and fixed: the served canonical test source contained two password literals (`/tests`). They are now redacted in the served copy only; the file and its hash are untouched.
Policy decision to review: fix-patch lines that already exist verbatim in the agent-visible app source are not counted as leaks (the BUG-001 localization view must show that source, including the `bug_mode` switch).

## Security tests (`test_ui_security.py`, 14)
Loopback binding (config, launchers, replay origin), CORS allow-list, traversal on every route with a path parameter, artifact readers confined, HAR limits (entries, depth, binary, non-HAR), HAR validation opens no network connection, one run at a time, cancel kills nothing, no process-killing code, no key/token/password field in OpenAPI, posted secrets ignored and never echoed, settings presence-only, API never reads `GEMINI_API_KEY`.
Real weaknesses found: FastAPI's default 422 body echoed the submitted input, so a key posted by mistake came straight back. Fixed with a validation handler that returns location and message only. Also fixed: Windows `PermissionError` on atomic run-file replace (retry with unique temp name).

## Accessibility (`frontend/e2e/a11y.mjs`)
First pass found 6 serious/critical issues and 6 moderate ones. Fixed: scrollable regions without keyboard access (8), graph node names not containing their visible text (9 nodes), heading order (h4 under h2), a table and long values causing overflow on the Tests and Localization screens. Contrast: no failures reported.
Open: none from the automated pass. Not covered by automation: screen-reader announcement quality, zoom/reflow beyond 1024 px, tablet touch targets.

## Needs approval / decisions
- axe-core pinned as a devDependency (already present transitively; no new download).
- Whether to hide the `bug_mode` switch from the BUG-001 localization source view.
- Nothing touched sealed files, defaults or frozen artifacts. No push, no merge, no deploy.
