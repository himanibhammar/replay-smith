# Gemini usage logging (additive, branch `usage-logging`)

ReplaySmith now records its own Gemini consumption at the upstream boundary, independent of the shared API key and of the budget ledger.

## Where it lives
| Piece | File | Sealed in v4? |
|---|---|---|
| Logger, attribution hook, cost estimate, summaries | `apps/backend/src/replaysmith/engine/budget/usage_log.py` (new) | no |
| Single instrumentation point | `GeminiUpstream.chat` in `engine/budget/upstreams.py` (14 lines: `_log` + calls) | not listed in the v4 freeze; `verify_freeze_v4` returned `[]` before and after |
| Report CLI | `python -m scripts.gemini_usage_report` | no |
| Controlled reasoning request | `engine/budget/usage_probe.py` (new, dry-run by default) | no |
| Output | `logs/gemini_usage/{api_usage.jsonl,usage_summary.json,usage_summary.csv}` (gitignored) | no |

There is no second Gemini client. Every request that reaches Google goes through `GeminiUpstream.chat`, so every request is logged once, including failures (`http_error`, `transport_error`, `invalid_response`). The adapter still makes exactly one attempt, so `retry_number` is always 0 unless a future caller sets it.

## What a record holds
Request id (uuid, unique, duplicates are dropped), UTC timestamp, model, endpoint type (`openai_compat/chat.completions`), the provider's `usage` object reduced to its **numeric leaves** and captured **before** normalisation, prompt / completion / thinking / total counts, `total - prompt - completion`, latency, status, HTTP status, retry number, error class, SHA-256 of the request messages, and a local cost estimate labelled `locally computed, not Google-verified`. Missing fields are `null`. No prompts, completions, headers or keys are stored; tests scan the generated files for key patterns and for the prompt and completion text.

Cost reuses `BudgetManager._cost_usd` and the frozen price and FX entry, so no price constant is duplicated. Output-class tokens are `max(completion, total - prompt)`; thinking tokens are priced as output and never added on top of the completion count, so reasoning already inside `completion_tokens` is not double counted and reasoning reported outside it is picked up through `total`.

## Attribution gap (v5 must wire it)
Experiment id, bug id and arm must come from the runner, never from model output. The v4 runner and orchestrator are sealed and do not register anything with the per-run proxy, so records written by a v4-style run carry `experiment_id = bug_id = arm = null` and `attribution = "unattributed"`. The hook exists and is tested:

```python
from replaysmith.engine.budget import usage_log
usage_log.register_run("<experiment_id>", "<bug_id>", "<arm>")   # before each attempt's requests
try:
    ...                                                          # run the attempt
finally:
    usage_log.clear_run()
```

It is one process-global slot, which is correct only because runs are sequential and the proxy runs in the runner's process. If v5 moves the proxy to another process the registration must travel with the per-run proxy token instead. Wiring it is a change to `orchestrator.py`, which is sealed, so it belongs in the v5 freeze.

## Historical separation
`scripts/gemini_usage_report.py` prints the old ledger totals in their own section labelled `pre-instrumentation; thinking tokens not recorded separately`. Nothing from the ledger is imported or reconstructed, and the ledger file is opened read-only.

## Limitations
- The OpenAI-compatible endpoint may not report thinking tokens separately or inside `total_tokens`. That is exactly what the unaccounted column and the first real record will show; until then `thinking_tokens` can be null.
- The costs are local arithmetic. Google's billing page remains the only authority.
- One global attribution slot (see above).
- Only the Gemini upstream is instrumented; the mock and local upstreams are not, by design.
