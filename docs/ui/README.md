# ReplaySmith UI (branch `ui-v2`)

Local, loopback-only workspace for ReplaySmith. Two processes: the **workspace API** (`replaysmith.workspace_api`, FastAPI, `127.0.0.1:8100`) and the **frontend** (Next.js 14, `127.0.0.1:3100`).

```powershell
scripts\ui.ps1          # builds the frontend if needed, starts both, waits for health, prints the URL
scripts\ui-stop.ps1     # stops ONLY the PIDs ui.ps1 recorded (storage\ui_runs\ui_pids.json)
```

`ui.ps1 -Dev` runs `next dev` instead of the production build; `-Rebuild` forces a rebuild. The launcher starts no DemoShop, no budget proxy and no model client, and clears `GEMINI_API_KEY` from the environment it passes on.

## Data modes
| Mode | How | What it shows |
|---|---|---|
| live (default) | API running | Real runs you start (ingestion stages) plus stored analyses. Badges: LIVE RUN / STORED RESULT. |
| snapshot | `python scripts\build_ui_snapshot.py`, then `$env:NEXT_PUBLIC_DATA_MODE="snapshot"; $env:NEXT_DIST_DIR=".next-snapshot"; npm run build` in `frontend` | No backend. Everything is a STORED RESULT and nothing can be started. Output is a static site (`frontend/.next-snapshot`). Not deployed. |

## Tests
```powershell
python -m pytest apps/backend/tests/test_workspace_api.py -q     # API contracts, events, lifecycle, redaction, traversal, leak checks
cd frontend; npm test; npm run typecheck; npm run lint; npm run build
node e2e\e2e.mjs                                                  # real Edge against the running UI and API (needs ui.ps1 running)
node e2e\snapshot.mjs                                             # backend-less snapshot build (needs the snapshot build)
```
On this machine Windows Application Control blocks the native rollup binary, so `package.json` overrides `rollup` with `@rollup/wasm-node` (vitest only).

## API (prefix `/api/ui`, GET/POST only)
`health`, `capabilities`, `research-status`, `settings`, `budget`, `har/validate`, `repo/validate`, `analyses` (list, create), `analyses/stored[/{bug}]`, `analyses/{id}` (+ `/events?after=N`, `/stream` SSE with `Last-Event-ID`, `/cancel`), `runner`.
Runs live in `storage/ui_runs/<id>/` (`run.json` + append-only `events.jsonl`, gitignored). Only a redacted copy of an uploaded HAR is ever stored.
