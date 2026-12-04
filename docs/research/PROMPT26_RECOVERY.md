# Prompt 26 — Benchmark recovery, storage fix, local-model baseline closure

Status: IN PROGRESS (Tasks 1–5 only; Task 6 is blocked on explicit approval).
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
