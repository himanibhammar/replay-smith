# Prompt 28 — Gemini API setup, price verification and one metered smoke test

Status: IN PROGRESS (Tasks 1-3 done; Task 4 is a user gate). Retrieval date for every web fact below: **2026-12-05**. No paid request has been made. No key exists on this machine (checked without printing: user-level, machine-level and process `GEMINI_API_KEY` all unset).

## 1. Inspection (Task 1, no network)

- Earlier direct client: `repair/provider/gemini_client.py` (google-genai SDK; installed `google-genai` 3.0.0). Its health check reported `BLOCKED` on `403 PERMISSION_DENIED` (project billing/API access), recorded in `docs/research/AUTOMATED_PROGRAM_REPAIR.md`; no paid call was forced and nothing was fabricated.
- Proxy upstream stub: `engine/budget/upstreams.py::GeminiUpstreamStub` (same `Upstream.chat(payload, timeout)` interface as the OpenAI-compatible/mock upstreams; refuses unless the key is set and price + FX are VERIFIED; `chat` raises, never calls out).
- **Finding and fix (commit `6d2a8e4`)**: `GEMINI_API_KEY` was also read outside the proxy by the legacy provider factory (`client.py`) and `GeminiClient`, and a live-probe test would have made an *unmetered direct call* as soon as the key existed. Those reads were removed (the probe now needs an explicit opt-in variable) and `test_gemini_key_isolation.py` statically asserts that only `engine/budget/upstreams.py` reads the variable. `AiderAdapter` already strips provider keys from Aider's environment (existing test).
- Budget config (`budget/config.py`): `project_cap_inr=200`, `safety_margin_fraction=0.10`, allocations smoke 10 / initial_repair 30 / iterative 60 / final_demo 50 / reserve 50 (INR), `prices[model]` = `ModelPrice(input/output/thinking USD per 1M, price_source_url, verified_on, status)`, `fx` = `FxRate(usd_to_inr, source_url, verified_on, status)`; anything not `VERIFIED` is refused.

## 2. Verified facts (Task 2) — official pages only

Google moved the docs: `ai.google.dev/gemini-api/docs/*` now 301-redirects to `aistudio.google.com/docs/*`. Facts were read by sub-agents fetching those official pages; items marked [V] were read verbatim, [S] came from a tool-side summary and are less certain.

| Fact | Value | Source | Notes |
|---|---|---|---|
| Model id | `gemini-3.8-flash`, status Stable, latest update Sept 2026 | aistudio.google.com/docs/models and /docs/models/gemini-3.8-flash | [V] |
| Context | input 1,048,576 tokens; output 65,536 | model page | [V] |
| Paid price, Standard tier | input **$0.75**, output **$3.75** per 1M tokens through **2026-12-31**; input **$1.50**, output **$7.50** from **2027-01-01** | aistudio.google.com/docs/pricing | [V]. Output price is labelled "including thinking tokens": no separate thinking price |
| Free tier | covers `gemini-3.8-flash` ("Free of charge"), but free-tier content is "used to improve our products" (paid: No) | pricing page | [V]. **Not to be used for experiments** unless you agree |
| Thinking | cannot be turned off for Gemini 3.x ("Reasoning cannot be turned off for Gemini 3 or Gemini 4 models"); 3.8 Flash levels low/medium/high, default medium; `minimal` "is not supported and returns an error" → lowest setting is **`low`** | /docs/openai, /docs/thinking, model page | [V]. Thinking is billed as output |
| OpenAI-compatible endpoint | `https://generativelanguage.googleapis.com/v1beta/openai/` + `chat/completions`; thinking via `reasoning_effort` (for Gemini 3 Flash it maps to `thinking_level`: low/medium/high); native alternative `extra_body.google.thinking_config`; the two cannot be combined | /docs/openai | [V]; page examples are inconsistent (see gaps) |
| Billing model | Prepay or Postpay; new users default to **Prepay** (effective 2026-03-23); some accounts are assigned Postpay or offered a choice; prepay unavailable for invoiced accounts | aistudio.google.com/docs/billing | [V]. No India-specific rule on the page |
| Minimum prepaid purchase | **$5** ("minimum purchase is $5", "or equivalent in other currencies"; page says the UI shows the regional minimum) | billing page | [V]. INR amount **not stated**; at the FX rate below $5 ≈ INR 465.2 before any tax or card fee |
| Expiry / refund | credits expire 12 months after purchase; **no refunds** for Prepay except when switching to Postpay (then refunded); closing the account forfeits them | billing page | [V] |
| Zero balance | all keys on that billing account stop; requests fail with **HTTP 402**; not downgraded to free; ~10 min billing latency can overshoot; negative balance is deducted from the next purchase | billing page | [V] |
| Project monthly spend cap | AI Studio → **Spend** page → Monthly spend cap → Edit spend cap (needs editor/owner/admin). Labelled **experimental**; billing data can lag ~10 min so overages beyond the cap are possible; **minimum value not stated** | billing page | [V] |
| Tiers | Tier 1 = active linked billing account (billing-tier cap $250); Tier 2 = $100 paid + 3 days; Tier 3 = $1,000 + 30 days | billing + rate-limits pages | [V] |
| Rate limits | per-project limits for text Flash models are **not listed** on the page (view at aistudio.google.com/rate-limit); Tier 1 spend limit $10 per rolling 10 minutes | aistudio.google.com/docs/rate-limits | [V]. The one Flash model with a table (`gemini-omni-1.2-flash`) is a different model: Tier 1 8 RPM, 40 RPD |
| USD→INR | **93.0431** INR per USD, "as at 1.00pm of December 04, 2026", source FBIL via RBI homepage | https://www.rbi.org.in/ | [V]; homepage display, not an archive permalink |

**Gaps / unverified (not guessed):**
1. Which field caps output on the OpenAI endpoint (`max_tokens` vs `max_completion_tokens`) and whether thinking tokens count toward it: not stated on the OpenAI page. The native API says `max_output_tokens` includes thought tokens and thinking is still billed when truncated. Will be settled by building the adapter request from the mock-tested shape and confirming with the single smoke call, not assumed.
2. The OpenAI-compatible usage object (e.g. a reasoning-token field) is not documented; the smoke test will record exactly what comes back.
3. Whether this account is Prepay or Postpay, its tier, and the **INR amount Google shows at checkout**: only visible to you in AI Studio.
4. Minimum allowed project spend cap: not stated.
5. Preview of full pricing page: only the first ~40K characters of ~112K were read verbatim; the 3.8 Flash rows are in the verbatim part.

**Price-date risk:** the intro prices end **2026-12-31**; from 2027-01-01 input and output double. Today is 2026-12-05, so experiments should run before 2026-12-31.

## 3. Cost feasibility (Task 3) — computed

Inputs: prices above (intro); FX 93.0431; request sizes are **estimates** (no real token counts exist yet): Aider fixed overhead 3,625 est. tokens (27A, `diff` format, map-tokens 0, measured on the mock; bytes/3, over-estimates), five editable service files = 27,040 bytes = 9,013 est. tokens (bytes/3; about 6,760 at bytes/4), spec 239-861 est. tokens (v2 manifest; max across arms C0 319, C1 861, C2 789).

Per attempt (one request, `max_requests=1`):
- Worst-case input = 3,625 + 861 + 9,013 = **13,499** est. tokens.
- Worst-case output = the proxy ceiling (output + thinking are billed together as output). Cost = (T_in x 0.75 + T_out x 3.75) / 1,000,000 USD:
  - ceiling 2,048: $0.01780 = **INR 1.66**
  - ceiling 4,096: $0.02548 = **INR 2.37**
  - ceiling 8,192: $0.04084 = **INR 3.80**
- Typical (real tokenization ~bytes/4 → T_in ≈ 10,885; patch ≈ 300 tokens) with thinking tokens added to output: thinking 0 → INR 0.86; 500 → INR 1.04; 1,500 → INR 1.39; 4,000 → INR 2.26. At the 2027-01-01 prices these double (INR 1.73 / 2.08 / 2.78 / 4.52).
- **Sensitivity to thinking:** output (incl. thinking) is 5x the input price per token, so thinking dominates the variable part: going from 0 to 4,000 thinking tokens multiplies typical cost by ~2.6. Because 3.8 Flash cannot turn thinking off and `minimal` errors, the lowest setting is `low`; the actual thinking-token count at `low` is unknown until measured.

Envelope: cap INR 200 − smoke 10 − reserve 50 = **INR 140** for the ablation (allocations); if the manager's 10% safety margin (INR 20) is also deducted, **INR 120**.
- Maximum attempts at the worst case (ceiling 4,096, INR 2.37): 140 / 2.37 = **59**; 120 / 2.37 = **50**. At ceiling 8,192 (INR 3.80): 36 and 31. At typical cost (~INR 1.4): ~100 and ~85.
- Planned attempts = 9K (3 bugs x C0/C1/C2 x K). **Recommended K = 5** (45 attempts): worst case 45 x 2.37 = INR 106.7 (inside both envelopes, with room for a few charged ambiguous failures); typical ≈ INR 40-65. K = 6 (54) fits only the INR 140 envelope. Set the proxy output ceiling to 4,096 or lower.
- **Out-of-pocket vs application cap (important):** the INR 200 consumption cap is enforced by the application, but the documented minimum prepay is **$5 ≈ INR 465.2** at the rate above, which is above your stated maximum of INR 400 before taxes. If the amount Google shows at checkout is above INR 400, do not buy; the options are a Postpay plan (if offered) with a low project spend cap, or stopping here.

## 4. Open items
See the final report; Tasks 4-7 pending.
