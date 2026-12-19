# Phase 3 report: Request Replay Viewer

Branch `ui-v2`. Zero model calls, `GEMINI_API_KEY` never read, nothing pushed or merged. No sealed file, default or stored output changed.

## What was built
- **Real replay in the run pipeline** (`workspace_api/replay_job.py`, new module). After ingestion of a DemoShop HAR the runner replays the recorded workflow with the engine's `ReplayOrchestrator` against the local DemoShop app, twice: seeded bug switch ON, then OFF as a control. It uses the sealed `WorkspaceProcessEnvironment` by import only. Sequential, port 8001 checked free first, the target process is stopped afterwards, cancel and timeout apply. One event per replayed step (`replay_started`, `replay_step`, `replay_finished`), results in `replay.json`.
- **Replay view API** `GET /api/ui/analyses/{id}/replay`: the recorded session (from the redacted HAR, or the repository fixture HAR for stored analyses), the live replay results, the stored fingerprint, and the list of what is not captured.
- **Request Replay Viewer** (`/analyses/{id}/replay`): source switch (recorded / buggy replay / fixed control), horizontal step timeline, play, pause, step, restart, speed, jump to failure, network table with filter and failures-only, request / response / extracted-values detail, buggy-versus-fixed counterpart for the same step, failure fingerprint card with an explicit match statement, replay log from the event stream. Playback moves through recorded results and says so; it never re-sends requests.
- **Browser view tab: UNAVAILABLE** with the reason. No screenshot, fullscreen or DOM controls exist. Console and state panels say "NOT CAPTURED".
- Advanced option "Request replay" on New Analysis (default on, DemoShop only). TaskBoard runs show the replay stage as unavailable (not wired).

## A bug found and fixed on the way
HAR redaction used a different pseudonym for `Bearer <token>` in an Authorization header than for the same token in a login response body, so replay could not rebind the credential and the replay stopped at step 1 (`UNRESOLVED_REFERENCE secret.authorization`). Redaction now keeps the scheme and pseudonymises only the token, so equal tokens stay equal. Covered by a test.

## Evidence (all run in this phase)
- Real replay of the canonical DemoShop HAR (redacted copy): buggy app `REPRODUCED`, HTTP 500 at step 8 `/api/v1/checkout`, error "computed discount 2400.00 exceeds cart subtotal 1200.00", structural hash `d5e46f99564b…`; fixed control: 0 failing steps. Matches the stored BUG-001 fingerprint.
- Backend new tests 31 (was 27), including a live-engine test; frontend vitest 39 (was 28); tsc, lint, build clean; real-browser e2e 71/71; snapshot-mode check passes with no backend.
- Screenshots: `docs/ui/screenshots/phase_3/`.

## Gaps (honest)
- No browser pixels exist anywhere in the engine; this is a request-level viewer by design.
- Replay results keep only the engine's summaries of request bodies and a clipped response preview (the engine does not retain more).
- Live replay is wired for DemoShop only; the seeded bug switch is BUG-001, so a HAR recorded against another defect may report NOT_REPRODUCED, which the UI states.
- Per-step timing in the recorded session is the HAR's own; replay timing is measured by the engine.
- State snapshots are not captured.
