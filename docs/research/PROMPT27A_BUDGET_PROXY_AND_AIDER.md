# Prompt 27A — Budget-enforcing LLM proxy and zero-spend Aider plumbing

Status: COMPLETE, AWAITING APPROVAL (gate). No API keys, no hosted-LLM calls. Upstreams are a local mock server (and local Ollama) only.

## 0. Pre-step: Docker re-verification (2026-12-05)

`docker info` -> Server Version 29.8.2 (Docker Desktop). Re-run with the daemon up:
`test_localization_demoshop_benchmark.py`, `test_repair_experiments.py::test_experiment_runner_e1_baseline_mock`,
`test_repair_agent_sandbox.py` (5 tests, none skipped): **7 passed in 34.33 s**. The Prompt 26 attribution of those
two failures and two skips to the stopped Docker daemon is now confirmed.

## 1. Inventory of existing modules (`apps/backend/src/replaysmith/engine/repair`)

Python 3.13.11; Docker working (above).

| Module | Public interface | Relevance |
|---|---|---|
| `provider/client.py` | `LLMClient` ABC (`generate`, `generate_structured`, `request_tool_calls`, `health_check`), `MockLLMClient`, `OpenAICompatibleClient`, `ProviderFactory`; errors `ProviderError/TimeoutError/RateLimitError/NotConfiguredError`, `InfrastructureError/Timeout` | Reuse error types; proxy upstream adapters are a different layer (HTTP-level), not `LLMClient`s |
| `provider/models.py` | `ProviderConfig`, `LLMMessage`, `LLMResponse`, `TokenUsage(prompt/completion/total)` | Reuse `TokenUsage` shape; ledger adds reasoning tokens |
| `provider/gemini_client.py`, `ollama_client.py` | Concrete clients (Ollama now has total deadline, seed) | Untouched; Gemini not used in this prompt |
| `generator.py` | `PatchGenerator` ABC: `is_configured()`, `generate_candidates(RepairContext, RepairConfiguration) -> List[PatchCandidate]` | **Host for `AiderAdapter`** (implements this interface, no new interface needed) |
| `models.py` | `PatchCandidate` (unified_diff, files_changed, generation_provider, model_metadata, ...) | Adapter output type |
| `sandbox/docker_sandbox.py` | `DockerExecutionSandbox`, hardened flags (`--user`, `--cap-drop`, `no-new-privileges`, `--cpus`, `--memory`, internal network) | Candidate for Aider isolation (see Task 5 decision) |
| `agent/repair_agent.py`, `service.py` | `AutonomousRepairAgent`, `RepairService` | Not modified |
| `experiments/metrics.py:106-109` | Hard-coded cost estimate `prompt*7.5e-8 + completion*3e-7` | **Only existing cost tracking**; unverified hardcoded price, not a budget control. Left untouched; to be superseded by the new pricing table in later work |
| `core/config.py` | `Settings.workflow_storage_dir` (`./storage/workflows`) | Standard storage location; budget ledger goes under `storage/budget/` anchored to repo root |

Gaps (nothing existing to reuse): no budget/ledger, no usage persistence, no proxy, no file lock dependency (none declared in `pyproject.toml`; I will implement locking with stdlib `msvcrt`/`fcntl`), no Aider integration.

Reuse decisions: `PatchGenerator` hosts `AiderAdapter`; `TokenUsage` and the `Provider*Error` family are reused; new package `replaysmith/engine/budget/` (ledger, manager, proxy) and `replaysmith/engine/repair/aider/` (adapter).

## 2. Budget ledger and manager (`engine/budget/`, commit 9924696)
- `BudgetLedger`: append-only `storage/budget/ledger.jsonl`, atomic derived `total.json`, cross-process file lock (msvcrt/fcntl + thread lock). State is always rebuilt by replaying the ledger; a truncated last line or corrupt total cannot lose or invent spend; open reservations after a crash stay reserved.
- `BudgetManager`: worst-case reservation = est. input x input price + (max_output + thinking budget) x output/thinking price, converted at the configured USD->INR; denied if reserve > remaining - 10% x cap; per-purpose soft caps (10/30/60/50/50); reconcile with actual usage; timeouts/transport failures are charged at the full reservation (provider may still bill); explicit upstream HTTP errors cost 0.
- Config is data: cap INR 200, pricing table (`price_source_url`, `verified_on`, `status`), FX rate with `verified_on`. Shipped default has NO usable prices; every paid call is refused while price or FX is `UNVERIFIED`. All prices used in tests are synthetic `TEST-ONLY`.
- Ledger fields: ts, kind, request/correlation id, provider, model, input/output/thinking tokens, cost USD/INR, cumulative INR, outcome, purpose, usage_estimated, prompt SHA-256 (never prompt text), plumbing_only.

## 3. Budget proxy (`engine/budget/proxy.py`, commits 9512fde, e25880e)
Architecture (text):
```
 Aider (subprocess, isolated clone, env: proxy token only)
    | HTTP, 127.0.0.1 only, Bearer <per-run token>
    v
 Budget proxy  --authorize--> BudgetManager --> ledger.jsonl (+ file lock)
    |  clamp max_tokens, force stream=false, body/request/time limits, circuit breaker, NO retries
    v
 Upstream adapter: mock (local fake server) | ollama (local) | gemini STUB (NotConfigured)
```
- Streaming is disabled (forced `stream=false`) so accounting is exact. Missing upstream `usage` -> conservative estimate (bytes/3) flagged `usage_estimated`.
- Refusals (bad token, budget, unverified price, circuit open) happen BEFORE the upstream is contacted; tests assert the mock upstream saw 0 requests.
- No retries on 500/429/timeout: tests assert exactly one upstream attempt. **Circuit breaker added after a real finding**: when the proxy returned 504s, Aider/litellm retried by themselves (13 upstream attempts in ~40 s, INR 9.21 charged in a synthetic-price run). The proxy now refuses everything after 2 consecutive upstream failures (`max_consecutive_failures`).
- Provider key: only the proxy process reads `GEMINI_API_KEY` (stub); never forwarded to child processes; scrubbing filter + scrubber tested against a fake key in logs, ledger and exceptions.

## 4. Aider (see PROMPT27A_AIDER_COMPATIBILITY.md; adapter `engine/repair/aider/adapter.py`, commit e25880e)
Verified flags, incantation and measured overhead are in the compatibility doc. Default overhead on the toy repo (request body bytes): diff format ~11.4 KB (est. 3766 input tokens), `--map-tokens 0` ~10.9 KB (3625), whole format ~3.3 KB (1084); mock usage was fake so these are request sizes, not model token counts.
`AiderAdapter` implements `PatchGenerator`, clones the repo (`git clone --no-hardlinks`, origin removed), runs Aider with a whitelisted env (no provider keys, no git credentials, `GIT_CONFIG_GLOBAL=devnull`, dead HTTP(S) proxy for non-loopback), kills the process tree on timeout, scrubs output, collects `git diff --cached` (excluding `.aider*`), checks that HEAD did not move, and returns usage totals from the ledger. Every result/ledger entry from these tests is `plumbing_only=true`. A mock "repair" on the toy repo is NOT a repair-success result.

## 5. Test results (2026-12-05)
New tests: budget manager 12, budget proxy 16, Aider adapter 8 (adapter tests skip if `storage/tools/aider-venv` is absent; they ran here), plus 14 from Prompt 26.

| Suite | Result | Baseline |
|---|---|---|
| Backend (`apps/backend/tests`, includes the localization benchmark) | **427 passed, 2 skipped, 0 failed** (720.7 s) | 377 passed, 2 skipped |
| DemoShop | **42 passed** | 42 passed |
| Localization (inside the backend run) | passed | 1 passed |

Difference: 427 - 377 = 50 new passing tests (14 from Prompt 26 + 36 from this prompt). The 2 skips are the same as the baseline (provider-key gated; no keys used). Docker was running.

Zero-hosted-LLM evidence: the only upstream objects used are `mock_upstream` (127.0.0.1 `MockUpstream`) in tests; `test_only_local_mock_upstreams_contacted` asserts ledger providers are a subset of {mock, ollama} and loopback URLs; the Gemini stub never makes a call; no API key was created, requested or read. Aider's startup attempt to fetch a litellm price file from GitHub was blocked by the dead proxy setting and is non-fatal.

## 6. Security gaps and isolation level
Isolation achieved: **weaker** (host venv process). Gaps:
1. No network sandbox: egress containment relies on proxy env vars; a process ignoring them could open sockets. Aider itself attempts a GitHub fetch at startup (blocked only because of the dead proxy setting).
2. Docker isolation not implemented: the existing sandbox supports `--network none` test runs, not "only the proxy port"; Aider would need a new image (Python 3.10 + aider) and host-port access rules.
3. Anyone who manually sets provider env vars / a direct key for Aider bypasses the proxy; the proxy cannot see traffic that does not pass through it.
4. The application cap is not provider-side billing: provider charges, free-tier rules and billing delays are separate; ledger costs are estimates from prices that are still UNVERIFIED.
5. Client-side retries (Aider/litellm) are not controllable; the proxy only bounds them (circuit breaker, max requests, ceiling).
6. `--max-reflections` does not exist in Aider 0.86.2; reflection requests are bounded only by proxy limits.
7. The proxy token is passed via the child's env (not argv) but is readable by same-user processes.
8. Mock usage is synthetic; real token overhead per call is unmeasured until a real model is used.

## 7. Blocked on approval
Gemini setup (key, verified prices/FX from official docs), any real-model Aider run, BUG-001 repair, Docker isolation work. Nothing further will be done until approved.
