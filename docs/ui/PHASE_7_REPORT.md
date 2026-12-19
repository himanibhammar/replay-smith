# Phase 7 report: repair and sandbox workspace (deferred)

## What was built
- `GET /api/ui/analyses/{id}/repair`; **Repair & Sandbox** screen.
- Repair is shown as DEFERRED: no model configured, provider and model "none", no attempts, no model output, no patch (the patch pane states why). The frozen Aider version and edit format are read from the v4 freeze.
- "Where code runs" shows the two isolation levels side by side: the ValidationEngine's Docker container (isolated) and Aider's host virtual environment with proxy-only egress, stated as weaker and explicitly not containerized. Sandbox monitoring fields (CPU, memory, container lifecycle) read "not collected".
- The six-step independent verification pipeline is listed as not started, with the rule that a model's output alone never counts as success.
- Read-only budget and experiment panel: v4 freeze, primary plan 45 attempts worst case INR 130.63 against 140, secondary 3 attempts INR 26.13 against 30, model calls made 0, key never displayed.

## Gaps
- No live container metrics exist in the engine, so none are shown.
- No patch comparison data exists until a repair runs.
