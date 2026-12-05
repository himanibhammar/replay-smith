# Prompt 27A — Aider compatibility (verified, zero model spend)

All runs used a LOCAL mock upstream behind the budget proxy; no API key, no hosted LLM. Toy repo only
(`calc.py` with `add(a,b)` returning `a - b`, plus one pytest). Mock "repairs" prove plumbing only (`plumbing_only=true`).

## Installation (isolated)
- Project env is Python 3.13.11; on 3.13 pip only offers aider-chat 0.16.0 (obsolete). Used `py -3.10 -m venv storage/tools/aider-venv`
  (gitignored) and `pip install aider-chat==0.86.2`. Nothing was added to the backend dependencies.
- Versions (pip freeze in that venv): `aider-chat==0.86.2`, `litellm==1.81.10`, `openai==2.20.0`. `python -m aider --version` -> `0.86.2`.
- Run as `storage/tools/aider-venv/Scripts/python.exe -m aider ...` (the `aider.exe` shim was not used).

## Flags verified present in `aider --help` (0.86.2)
| Need | Flag (verified) |
|---|---|
| OpenAI-compatible base URL / key | `--openai-api-base`, `--openai-api-key` |
| Model | `--model`, `--weak-model`, `--editor-model` |
| No auto-commits / no dirty-commits | `--no-auto-commits`, `--no-dirty-commits` (also `--no-git`, `--no-attribute-author/committer`, `--no-git-commit-verify`) |
| Non-interactive single message | `--message/-m`, `--message-file/-f` |
| Yes to all prompts | `--yes-always` |
| No streaming | `--no-stream` |
| Edit format | `--edit-format` (`--chat-mode`) |
| Repo-map size | `--map-tokens` (0 disables), `--map-refresh` |
| Analytics / update checks | `--no-analytics`, `--analytics-disable`, `--no-check-update`, `--no-show-release-notes` |
| History/log files | `--input-history-file`, `--chat-history-file`, `--llm-history-file`, `--no-restore-chat-history` |
| Editable vs read-only files | `--file`, `--read` |
| Test/lint hooks | `--test-cmd`, `--auto-test`, `--lint-cmd`, `--auto-lint/--no-auto-lint` |
| Timeout | `--timeout` (seconds, API calls) |
| Other used | `--no-pretty`, `--no-fancy-input`, `--no-detect-urls`, `--no-gitignore`, `--no-show-model-warnings`, `--no-verify-ssl` exists |
| NOT present | any `--max-reflections` flag |

Only the flags used in the commands below were exercised; `--read`, `--test-cmd`, `--auto-test`, `--no-git` were verified to exist in `--help` but not run.

## Working incantation (exact command, token redacted)
```
<venv>/python.exe -m aider --model openai/test-model --openai-api-base http://127.0.0.1:<port>/v1 --openai-api-key <proxy-token> \
  --edit-format diff --no-auto-lint --weak-model openai/test-model --no-auto-commits --no-dirty-commits --no-stream --yes-always \
  --no-analytics --no-check-update --no-show-release-notes --no-show-model-warnings --no-restore-chat-history --no-pretty \
  --no-fancy-input --no-detect-urls --no-gitignore --no-attribute-author --no-attribute-committer \
  --input-history-file <tmp>/in.hist --chat-history-file <tmp>/chat.md --llm-history-file <tmp>/llm.log \
  --message-file <tmp>/msg.txt --file calc.py --timeout 60
```
env: `HOME`/`USERPROFILE` = empty temp dir, provider keys removed, `LITELLM_LOCAL_MODEL_COST_MAP=True`,
`HTTP_PROXY=HTTPS_PROXY=http://127.0.0.1:9` (dead) with `NO_PROXY=127.0.0.1,localhost`.

Observed (real output):
- Custom base URL honoured for an unrecognised model name: the proxy's upstream received `model: "test-model"` (the `openai/` litellm routing prefix is stripped), `stream: false`.
- Exit 0 in ~6 s; `Applied edit to calc.py`; `git diff` shows `- return a - b` / `+ return a + b`; commit count stayed 1 (no commit made).
- **Default edit format for an unknown model is `whole`, not `diff`**: in the first run (no `--edit-format`) a SEARCH/REPLACE reply was written verbatim into `calc.py`. Always pass `--edit-format` explicitly.
- **Reflection loop burns requests**: with auto-lint on, that bad file triggered 3 reflections: 5 upstream requests for one `--message`. `--no-auto-lint` removed this (1 request). With no `--max-reflections` flag, the proxy's `max_requests` and budget are the backstops.
- **Egress attempt observed**: Aider tries `GET https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json`
  at startup (despite `LITELLM_LOCAL_MODEL_COST_MAP`). With the dead `HTTPS_PROXY` it failed non-fatally (message printed, run continued). So Aider is NOT network-silent; containment of such calls relies on proxy env / sandbox network rules.
- Aider writes a `.aider.tags.cache.v4/` directory in the repo (repo-map cache) -> adapter must exclude `.aider*` when collecting the diff.

## Default per-call overhead on the toy repo (bytes from the request body the proxy actually received)
Single `--message` ("Fix add() ..."), `calc.py` added, 1 request, `--no-auto-lint`:

| Config | system bytes | other message bytes | body bytes | proxy conservative est. input tokens (bytes/3) |
|---|---|---|---|---|
| `--edit-format diff`, default repo map | 5340 | 5230 | 11386 | 3766 |
| `--edit-format diff`, `--map-tokens 0` | 5340 | 4889 | 10947 | 3625 |
| `--edit-format whole`, `--map-tokens 0` | 1203 | 1647 | 3324 | 1084 |

Repo map on this tiny repo costs only ~341 bytes; the fixed overhead is Aider's system prompt + few-shot examples (diff format ~5.3 KB system, ~4.9 KB examples).
The mock reported fake usage (1/1), so these are request sizes, not real model token counts. Worst-case output reservation is dominated by the proxy
`max_tokens` ceiling (4096 in these runs), which should be set per experiment.

---

## Addendum 2026-12-05 (Prompt 27C, T3): hardening, verified against real Aider 0.86.2 with a mock upstream

All results below come from `apps/backend/tests/test_aider_adapter_plumbing.py` (real Aider subprocess, mock upstream, no hosted model).

| Concern | Mechanism | Evidence |
|---|---|---|
| Shell commands | `--no-suggest-shell-commands` always passed. | Command-line test. Control run with the flag re-enabled: Aider *offers* the model's shell block (appears in its output); hardened run never mentions it. **Nothing executes in either mode**: Aider's shell handler calls `confirm_ask(explicit_yes_required=True)`, which `--yes-always` does not satisfy. The flag is defence in depth, not the only barrier. |
| Auto test / lint | `--no-auto-test`, `--no-auto-lint`, no `--test-cmd`/`--lint-cmd`. | Command-line test. |
| Edit format | `AiderRunConfig.edit_format` is **required** (`diff`/`whole`/`udiff`/`diff-fenced`), always passed as `--edit-format`. Aider's default for unknown models is `whole`, so leaving it implicit would change behaviour silently. | Validation test. |
| One request per iteration | Aider 0.86.2 has no `--max-reflections`. Enforced at the proxy: `ProxyConfig.max_requests` (default 1 via `hardened_proxy_config`) returns HTTP 429 `max_requests_per_run` on the second request. | Malformed-edit test: exactly one request reaches the upstream, no patch, `exceeded_request_cap` False/recorded as designed. |
| Aider-written files in patch | Glob excludes `.aider*`, `__pycache__`, `*.pyc`, `.pytest_cache`. | Stub-command test. |
| Egress | Aider's only observed outbound attempt is the litellm model-price-map fetch from `raw.githubusercontent.com`. The adapter seeds a fresh, non-empty offline price cache in the isolated `HOME`. | `EgressSink` (loopback proxy that records `CONNECT`/`GET` lines): **zero attempts** with the seeded cache; control without the seed shows the sink recording `githubusercontent`. |

### Docker isolation decision
**Not adopted for the pre-registered ablation; revisit before any run with real credentials.**
- Evidence for sufficiency: every egress path Aider was observed to use respects `HTTP(S)_PROXY`, and the sink recorded none once the cache is seeded. Per-run request cap and budget ledger are enforced at the proxy, outside Aider.
- Limitation, stated plainly: the sink cannot observe a process that ignores proxy variables (raw sockets), so "zero egress" means *zero proxy-respecting egress*, not a kernel-level guarantee.
- Cost: existing Docker images contain no Aider; building one needs pip downloads and a model-free but network-dependent build, which this phase forbids.
- Residual risk is low because the repaired repo is a copy in a temp directory, shell commands are not run, and the patch is inspected by `PatchInspector` before anything is applied. If the project later wants a hard guarantee, run Aider in a container with `--network` restricted to the proxy.
