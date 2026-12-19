# ReplaySmith UI: presenter and reviewer runbook (branch `ui-v2`)

Everything runs on this laptop, on loopback only. No internet, no API key, no model call. The UI never reads `GEMINI_API_KEY` or any GitHub token; Settings only says whether an environment variable is set.

> Provenance note: the hardening prompt this runbook answers (Prompt 34) was cut off in the middle of its item 7 (handover docs). This file, the `docs/ui/README.md` additions and `docs/ui/PHASE_9_HARDENING_REPORT.md` are what was inferred from the items before it. Say so if you wanted a different set of handover documents.

## Before the room
1. Plug the laptop in and stop it sleeping (see below). Close anything on ports 3100 and 8100.
2. Docker Desktop is only needed for the stored validation evidence's "ran in docker" rows; nothing in the UI starts Docker.

```powershell
powercfg /change standby-timeout-ac 0
powercfg /change monitor-timeout-ac 0
```
Restore afterwards with `powercfg /change standby-timeout-ac 30` and `powercfg /change monitor-timeout-ac 15`.

## Start and stop
```powershell
scripts\ui.ps1
```
Prints `http://127.0.0.1:3100`. It records the two PIDs it started in `storage\ui_runs\ui_pids.json`.
```powershell
scripts\ui-stop.ps1
```
Stops only those PIDs. If `ui.ps1` says the UI is already started but nothing is running, the PID file is stale: delete `storage\ui_runs\ui_pids.json`.

## Fallback with no backend
```powershell
python scripts\build_ui_snapshot.py
cd frontend
$env:NEXT_PUBLIC_DATA_MODE="snapshot"; $env:NEXT_DIST_DIR=".next-snapshot"; npm run build
```
The static site in `frontend\.next-snapshot` shows every panel as STORED RESULT and cannot start anything. Not deployed anywhere; do not push or deploy without an explicit go.

## Ten-minute click path (live mode)
| Min | Screen | What to show | Badge |
|---|---|---|---|
| 0-1 | Overview | The 12-stage pipeline; repair, PR and CI stages are DEFERRED / DRY-RUN | STORED / DEFERRED |
| 1-3 | New Analysis | Drop `apps/backend/tests/fixtures/har/demoshop_coupon_benchmark.har`, repo URL, issue text. Target check says DemoShop, supported. Start | LIVE RUN |
| 3-5 | Request Replay | Buggy replay reproduces the checkout 500 (1 failing step); fixed control is clean; step through, compare buggy vs fixed | LIVE RUN |
| 5-6 | Workflow | Dependency graph; credential edges show no value; click an edge for the evidence | LIVE RUN |
| 6-8 | Algorithm Lab | Open `ST-BUG001`; step through recorded candidates for ReplayDD, ddmin, ProbDD, cdd_lite; read the research caveats (ReplayDD v2 not adopted, TRIGGER retired) | STORED RESULT |
| 8-9 | Tests, Localization | Canonical regression test (buggy fails, fixed passes); ranked statements with ties shown honestly | STORED RESULT |
| 9-10 | Repair, Delivery, Report | Repair is DEFERRED (no key, billing undecided); budget plan 45 attempts INR 130.63 of 140; PR/CI are DRY-RUN/MOCK; export the report | DEFERRED / MOCK |

## What each badge means
LIVE RUN: executed just now by this machine. STORED RESULT: read from a stored artifact (path, time and short hash shown). FIXTURE: labelled demo input. MOCK: mock upstream or mocked adapter, plumbing only. DEFERRED: needs a key or access that does not exist yet.

## If something fails
| Symptom | Action |
|---|---|
| `ui.ps1` says a port is in use | `Get-NetTCPConnection -State Listen -LocalPort 3100,8100`, stop only a process you started |
| Replay stage says port 8001 busy | Another DemoShop is running; stop it, or re-run with "skip replay" |
| Build missing | `scripts\ui.ps1 -Rebuild` |
| Anything else | Use the snapshot build above; every number there is stored |

## Known limits to say out loud
- Only DemoShop is analysable end to end; TaskBoard shows stored results; any other target is "validated but not analysable".
- No browser pixels exist: the viewer is a request replay, and the Browser view tab says why it is unavailable.
- Aider (when it runs) uses a host virtual environment with proxy-only egress, which is weaker than the Docker validation sandbox.
- The localization source view for BUG-001 shows the reference app's own source, including its `bug_mode` switch (the same code a repair agent's workspace has); only the benchmark's annotation comments are hidden. Decision for the owner: keep, or hide the switch too.
- C1 evidence contained the defect for BUG-001 and BUG-002, not BUG-003, and 0/24 on TaskBoard; N is small, apps are synthetic.
