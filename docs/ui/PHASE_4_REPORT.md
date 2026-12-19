# Phase 4 report: Workflow reconstruction

Branch `ui-v2`. Zero model calls, `GEMINI_API_KEY` never read, nothing pushed or merged. No sealed file, default or stored output changed. New backend code is one additive module.

## What was built
- `workspace_api/workflow_view.py` and `GET /api/ui/analyses/{id}/workflow`. Nodes are the engine's reconstructed interactions. Edges are the engine's own `ValueDependency` records (producer step and location, consumer step and location, matching method, classification, confirmed flag, engine confidence score, evidence strings, rebinding placeholder) plus recorded order. Nothing is added by the UI.
- Live runs read the engine store the run already wrote. Stored benchmark analyses have no stored dependency graph, so the fixture HAR is redacted and passed through the same engine ingestion and v1 value analyzer on first request, cached in the run folder and **badged "COMPUTED NOW (FIXTURE HAR)"**, never "STORED RESULT".
- Workflow page: interactive SVG graph (no new dependency), edge-type toggles, three views of one workflow state (graph, requests table, dependencies table), an inspector for a selected step or edge, and an unresolved-references table. Keyboard operable (focusable nodes and edges, Enter or Space).
- Edge inspector shows: plain-language description, classification, confirmed or "inferred, not confirmed", extracted value, source and consumer location, matching method, rebinding operation, engine confidence score, matching evidence.
- Step inspector shows values produced and consumed (each linking to its edge), replay outcome per mode, rebinding placeholders and the recorded request and response.
- Credential reuse edges (9 of 12 on the canonical HAR) are hidden by default because one login token appears in nearly every request. Their values are never shown, in the API or the UI.

## What the real data says (canonical DemoShop HAR, v1)
12 engine edges: 9 credential, 1 inferred data edge (step 6 `FLAT200` coupon code to step 7 apply-coupon, HIGH_CONFIDENCE_INFERRED, **not confirmed**, score 0.67), 2 ambiguous candidates (steps 4 and 5 both could produce the 1200.00 value used at step 6). 24 unresolved references, almost all constant path words. The UI states this plainly; it does not present the inferred edge as confirmed.

## Evidence (all run in this phase)
- Backend workspace-API tests 34 (was 31), including live-run edge counts, credential hiding, cache label survival and a no-ground-truth check. Frontend vitest 46 (was 39). tsc, lint, build clean.
- Real-browser e2e 82/82 against the live API (graph nodes, edge kinds, selection, credential toggle, stored workflow label); snapshot-mode check passes with no backend.
- Screenshots in `docs/ui/screenshots/phase_4/`.

## Gaps (honest)
- Dynamic-value "animation" is not built; edge selection is the interaction. Algorithm-level dependency inference playback belongs to the Algorithm Lab (phase 5) and needs a recorder.
- The v2 value graph is reachable only by choosing it at analysis start; its workflow carries the synthesis-incompatibility note.
- Edges are inferences from matching values, not causal proofs; the engine's confidence scores are shown as computed.
- Workflow view for TaskBoard runs is not wired (live runs there stop at ingestion for the UI).
