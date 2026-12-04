# Prompt 26 — Benchmark recovery, storage fix, local-model baseline closure

Status: CLOSED. Local-model baseline closed as INCONCLUSIVE (see section 5). Task 6 was cancelled by the user.
Scope: local Ollama models only. No Gemini/Aider, no API keys, no hosted LLM.

## 1. Findings — why Episode 2 ran 2458 s under a 600 s timeout

### 1.1 How the 600 s timeout is applied (code)

- `runner_v22.run_suite` sets `timeout_seconds=600.0` → `_build_default_ollama_client` →
  `ProviderConfig.timeout_seconds` → `OllamaClient.timeout_seconds`.
- `OllamaClient.generate` (`provider/ollama_client.py`) uses
  `httpx.AsyncClient(timeout=self.timeout_seconds)` with `"stream": False`.
  A scalar `timeout=` in httpx sets connect/read/write/pool to 600 s **each**. It is not a total
  deadline: the read timeout is "max silence between socket reads". With `stream: False`, Ollama
  sends nothing until generation finishes, so in the absence of other effects the read timeout does
  fire after ~600 s of silence (this is why Episode 1 ended at 602.94 s).
- No retry loop exists in `generate`; the runner's `except (ProviderTimeoutError, ProviderError, Exception)`
  records `INFRASTRUCTURE_FAILURE` and moves on (so "retry loop" is ruled out).
- Evaluator time is not involved: on timeout no evaluation runs, only `verify_integrity_gate()` (hashing a few files).
- Streaming-chunk resets are ruled out (`stream: False`).

### 1.2 Evidence for the true cause: the machine went to sleep mid-request

Ollama server log (`%LOCALAPPDATA%\Ollama\server-5.log`, local time IST, UTC+5:30):

| Event | Time | Source |
|---|---|---|
| Ep1 (7B) `POST /api/chat` returned 500 after `10m0s` | 2026-11-13 23:37:35 | server-5.log line 443 |
| Ep2 (14B) request begins (model reload, 24/49 layers on GPU) | ~23:37:43 | server-5.log 458–636 |
| `Critical Battery Trigger Met` | 23:41:07 | Windows System log (Kernel-Power 524) |
| System entering sleep | 23:41:21 | Kernel-Power 42 |
| System resumed | 23:42:22 / 00:12:59 | Kernel-Power 107, Power-Troubleshooter 1 |
| **System time changed 18:12:22Z → 18:42:57Z (+1835.14 s)** | 00:12:57 | Kernel-General 1 |
| Ep2 `POST /api/chat` returned 500 after `40m30s` (2430 s) | 2026-11-14 00:18:14 | server-5.log line 858 |

Arithmetic (all from the table above): wall time of Ep2 ≈ 2431 s; wall-clock jump during sleep = 1835 s;
2431 − 1835 ≈ **596 s of awake/monotonic time ≈ the 600 s timeout**.

Conclusion: the timeout *did* fire at ~600 s of **monotonic** time. asyncio/httpx timers use the monotonic
clock, which did not advance while the laptop was suspended (battery-critical sleep), whereas wall-clock
did. So the "discrepancy" is a clock-domain issue: a read timeout is neither a wall-clock deadline nor
sleep-aware. This is an infrastructure artifact, not a model result.

Confidence: high for the mechanism (numbers reconcile to within ~4 s); the exact sub-second split is not
recoverable. The Ep1 7B request on the same hardware also hit the 600 s limit without sleeping, so
slowness (≈2.7–3.4 tok/s generation on a 6.9k-token context) is a separate, real infrastructure problem.

### 1.3 Ep3 and the restart

server-5.log shows `POST /api/chat` 500 at 00:18:56 after 37.5 s, after which the log ends (00:20:01);
the Ollama app log rotated afterwards (server-4/3…). Ep3 was cut by the server restart, consistent with
the report.

### 1.4 Current server state (commands run 2026-12-04)

```
ollama --version  -> ollama version is 0.40.19   (server-5.log was running 0.40.16 during the benchmark)
ollama list       -> qwen2.5-coder:14b-instruct-q4_K_M 9ec8897f747e 9.0 GB; qwen2.5-coder:7b-instruct dae161e27b0e 4.7 GB; deepseek-coder:6.7b-instruct
ollama ps         -> (empty: no model resident)
nvidia-smi        -> NVIDIA GeForce RTX 5060 Laptop GPU, 361 MiB used / 8151 MiB
```

Offload recorded in the benchmark-time server log: 7B `offloaded 29/29 layers to GPU`;
14B `offloaded 24/49 layers to GPU` (ctx 16384, KV cache 3072 MiB), generation ≈ 4 tok/s.
The server version differs between the benchmark (0.40.16) and now (0.40.19): runs before/after are not
strictly comparable and this is recorded in manifests going forward (Task 4).

## 2. Fixes

- Task 2 (`4139f2f`): store anchored to `storage/workflows` via settings; runner raises on out-of-dir writes.
  Misplaced manifests copied (not moved) to `.../diagnostic_experiments/_misplaced_prompt25_aborted/`;
  originals left with `MOVED_README.txt`. SHA-256 identical before/after:
  `diag_v22_01_ea4e3006.json` 958cd357395b267d8fd19b6cd8ec14c3ad16382e8dcc7e3aa5b44fca83dd5d3c,
  `diag_v22_02_ed01f5b2.json` 89babfc32b52e2a56a5b24ce967931c5b785a9d1dc090fa9d57432d3be4fcbad.
- Task 3 (`d3f06d7`): streaming + total wall/monotonic deadline, `InfrastructureTimeout`, no retry, partial output recorded.
- Task 4: `seed` was previously NOT sent. Now sent in Ollama `options`; manifests record sampling seed
  (schedule seed + attempt number), options actually sent, model digest, Ollama server version.

### Determinism check (real 7B, 2026-12-04)
`qwen2.5-coder:7b-instruct`, temperature 0, seed 1234, num_ctx 4096, num_predict 96, same prompt, two runs:
both 96 tokens, output sha256 prefix `527b453ba5d88d38` for both -> byte-identical. Run 1 took 141.8 s
(includes model load), run 2 13.9 s (~6.9 tok/s warm). One prompt, one pair of runs, same process and
hardware: this shows no divergence in this case, not general determinism (and not across the 14B / CPU offload).

## 3. Bounded preflight (Task 5, run once, 2026-12-04; manifests preserved, not deleted)

Infrastructure vs reasoning failures are reported separately. Both episodes used the v2.2 runner with the new deadline, sampling seed 20261126 (schedule seed + attempt 1), Ollama 0.40.19.

| Model | Manifest | Outcome | Class | Wall | Detail |
|---|---|---|---|---|---|
| qwen2.5-coder:7b-instruct | diag_v22_01_221dab1a | INVALID_OUTPUT (MALFORMED_JSON) | model-output (not infrastructure) | 332.2 s | 5296 prompt tok, 2048 completion tok (= the max_output_tokens cap), ~6.2 tok/s. Output hit the token cap; truncation as the cause of the malformed JSON is plausible but was not verified. |
| qwen2.5-coder:14b-instruct-q4_K_M | diag_v22_02_f44aaf48 | INFRASTRUCTURE_FAILURE | INFRASTRUCTURE_TIMEOUT | 900.06 s (monotonic 900.06 s, no suspend) | Total deadline fired at the 900 s cap; 6713 chars of partial output recorded; no retry; no usable response. |

The deadline fix behaved as designed (900.058 s against a 900 s cap). No repeat runs were made.

## 4. Test results (2026-12-05, nothing else using the GPU)

| Suite | Result now | Baseline (Prompt 25) |
|---|---|---|
| Backend (`apps/backend/tests`, includes localization) | 387 passed, 4 skipped, 2 failed | 377 passed, 2 skipped |
| DemoShop (`demo-shop/tests`) | 42 passed | 42 passed |
| Localization benchmark | FAILED (included in backend run above) | 1 passed |

Difference explained:
- +14 new tests were added in this prompt (4 storage-path, 10 deadline/seed), all passing.
- 2 failures, both environmental: Docker Desktop's daemon is not running (`docker info` shows only the client).
  - `test_demoshop_fault_localization_benchmark` falls back to a local process and found nothing listening on 127.0.0.1:8041 (WinError 10061); it passed in Prompt 25 (16.70 s).
  - `test_experiment_runner_e1_baseline_mock` reports `SANDBOX_UNAVAILABLE: Docker daemon, sandbox images, or --internal network isolation unavailable` and 0 tokens consumed.
- 2 extra skips (4 vs 2): the two Docker-gated sandbox tests in `test_repair_agent_sandbox.py` ("Docker daemon not available"). The other 2 skips are provider-key gated (no keys used).
- Arithmetic: 387 − 14 new = 373 passed; 373 + 2 failed + 2 extra skips = 377, matching the baseline.
- I did NOT re-run these two failing tests with Docker running, so the attribution to Docker is from their error output, not from a confirmed pass. I did not modify any code these tests exercise beyond the provider/runner changes listed above; no failure message points at them.

## 5. Conclusion: local-model baseline CLOSED AS INCONCLUSIVE

- The planned 10-episode 7B/14B comparison was never completed.
- The 14B model is infeasible for repeated evaluation on this hardware (RTX 5060 Laptop 8 GB, heavy CPU offload; the single bounded 14B episode ended in a 900 s infrastructure timeout).
- Local-model results from earlier prompts may be affected by a possible `num_ctx` / prompt-length mismatch (prompt ~5.3k tokens against configured contexts) that was not investigated.
- The 7B determinism result (section 2) is one prompt, one pair of runs, one process; it is not evidence of general determinism.
- This is a single-benchmark (DemoShop), single-defect (BUG-001) local setting; no capability or model-comparison claim is made.
- The infrastructure defects found (storage path, non-binding timeout, unsent seed) are fixed and tested, which makes any future run trustworthy, but no new scientific result is claimed from this prompt.
