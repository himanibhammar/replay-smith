# Prompt 27A — Budget-enforcing LLM proxy and zero-spend Aider plumbing

Status: IN PROGRESS. No API keys, no hosted-LLM calls. Upstreams are a local mock server (and local Ollama) only.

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
