# Phase 8 report: GitHub delivery, final report, history

## What was built
- `GET /api/ui/analyses/{id}/delivery`: labelled DRY-RUN / MOCK throughout. No PR, no commit, no CI run exists; the CI workflow template is real and its steps are parsed from `demo-shop/.github/workflows/ci.yml` and shown as "no run". Human review is stated as required; nothing merges or pushes to main. The three adapters that exist (dry run, local bare remote, mocks) are listed with their kind.
- `GET /api/ui/analyses/{id}/report` (JSON) and `?format=md` (Markdown download): 14 sections as in the specification, each tagged Observed, Algorithm inference, Experimental result, or Deferred, with evidence references (path and short sha256), limitations from the claims file, and the mode note (live or stored). Sections for stages that did not run say so. Dependency inference and the stored localization report are filled in only from real data (a dependency summary is computed from the fixture HAR for stored analyses and labelled so).
- **Final Report** screen with Markdown, JSON and Print exports; History already lists live and stored analyses.

## Gaps
- No real PR or CI view can exist until a real run record exists.
- The report is a summary of what exists; it does not invent missing stages.

## Verification for phases 5 to 8 (all run)
| Check | Result | Baseline before |
|---|---|---|
| Full backend suite | 758 passed, 2 skipped, 0 failed (run before the last two annotation tests were added; those pass in the workspace file) | 749 / 2 / 0 |
| Workspace API tests | 45 passed | 34 |
| DemoShop | 42 passed | 42 |
| TaskBoard | 19 passed | 19 |
| Frontend unit tests | 60 passed (7 files) | 46 |
| Type-check, lint, build | clean | clean |
| Live real-browser e2e | 102 of 102 | 82 |
| Snapshot (no backend) e2e | passed, includes all new screens and the trace player | passed |

Canonical hashes unchanged (BUG-001 source 8c32eda9..., canonical regression test f0a0cd6c..., localization report fb592fa7...). `git diff --name-only method-v2` touches only `frontend/`, `docs/ui/`, `workspace_api/`, the workspace API test file, `scripts/build_ui_snapshot.py`, `scripts/record_lab_traces.py`, `.gitignore`. No sealed, frozen, final-test-set, ground-truth or held-out file was written. No model call; no key read.

## Defects found by reviewing screenshots and fixed before commit
1. Bar-chart value labels were clipped (viewBox too narrow).
2. Multi-line seeded-bug annotation comments leaked through the localization source and context windows (only the first line of each block was hidden). Now whole blocks are hidden using the whole-file result; tests added.
3. The localization screen crashed for runs without a localization (payload lacked `rankings`); fixed on both sides and tested.
4. The repair screen read the wrong budget key, so the plan table was empty; the first unit test had the same wrong fixture shape and passed anyway. Fixed, and the backend test now asserts INR 130.63 and INR 26.13.

## Needs approval
Nothing touching sealed files or defaults was changed. Hosted preview (Vercel) is supported by the snapshot build but not deployed or pushed; waiting for "go".
