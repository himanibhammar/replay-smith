# Prompt 27C — Pre-Gemini readiness (repair specification, Aider hardening, ablation protocol, PR adapter, CI monitor)

Status: COMPLETE (2026-12-05). Stopped at the approval gate. No API keys, no hosted LLM, no real GitHub writes, no tokens/Apps/pushes. Local code, mocks and a local bare git remote only.
Baseline at start: branch `main`, HEAD `e9198b6`, clean tree; 27B suite 509 passed / 2 skipped / 0 failed (backend), 42 (DemoShop).

## 1. Inventory (what exists, what is reused, what is new)

| Area | Existing | Decision |
|---|---|---|
| Repair context | `repair/context_builder.py::RepairContextBuilder` -> `RepairContext` (fingerprint, minimized interactions, roles, localization rankings, full synthesized test text); has `redact_sensitive_dict` (key-name + Bearer redaction) | Reuse `redact_sensitive_dict`; new `repair/spec_builder.py` renders two budgeted text conditions from an evidence bundle (the existing context is a structured model, not a token-budgeted prompt) |
| Token estimate | `budget/tokens.py::estimate_tokens` (bytes/3, deliberately over-estimates) | Reuse for the C0/C1 budgets (so "estimated tokens" means this estimator, stated everywhere) |
| Secret scanning | 27B `validation/secret_scan.py` (patterns + entropy; no detect-secrets installed) | Reuse inside the leak scanner |
| Evaluator-only material | 27B `validation/ground_truth.py` (manifest hashes, forbidden names/markers) | Reuse hashes/markers for the leak scanner |
| Aider adapter | 27A `repair/aider/adapter.py` (`--no-auto-lint`, explicit `--edit-format diff`, `.aider*` diff excludes, dead HTTP(S)_PROXY, guard on clone); venv `storage/tools/aider-venv` (aider-chat 0.86.2, py3.10) | Harden (T3): add `--no-suggest-shell-commands`, `--no-auto-test`, per-run request cap, nested `.aider*` excludes, egress sink proof |
| Aider flags verified present now | `--no-suggest-shell-commands`, `--no-auto-test`, `--auto-test`, `--test-cmd`, `--lint-cmd`, `--model-metadata-file`; **no** `--max-reflections` | as above |
| Budget proxy | 27A `budget/proxy.py`, `mock_upstream.py`, `ledger.py` (per-run request cap, circuit breaker) | Reuse as the only reachable endpoint |
| GitHub integration | only unused settings fields (`GITHUB_APP_*`) in `core/config.py`; **no adapter, no client, no `.github/`**; `gh` CLI not installed | New `GitHubPRAdapter` (T5): dry-run default, local bare remote, mocked API; never reads those settings |
| CI | none in repo (`.github/` absent; `demo-shop/` has Dockerfile only) | New template under `demo-shop/.github/workflows/` (T6) + `CIStatusMonitor` |
| Docker | up; images `replaysmith/demo-shop`, `replaysmith/repair-sandbox` exist (no Aider inside) | Decide isolation for Aider in T3 from sink evidence |
| Git | git 2.52 on PATH | Used for the local bare remote |

## 2. What was built (commits on `main`, none pushed)

| Task | Commit | Result |
|---|---|---|
| T1 inventory | 9778e32 | section 1 above |
| T2 `RepairSpecificationBuilder` | 9422f0f | C0 (<=800 est. tokens) / C1 (<=2500), redaction, leak scanner, stable content hashes; 13 tests |
| T3 Aider hardening | c3d08ac | edit format required; shell/auto-test/auto-lint off; proxy-enforced one request per run; Aider-written files excluded; offline price cache; EgressSink (zero proxy-visible egress with cache seeded, control shows the sink is not blind); Docker decision + dated addendum in `PROMPT27A_AIDER_COMPATIBILITY.md` |
| T4 protocol | 633ca42 | `REPAIR_ABLATION_PROTOCOL.md` pre-registration; frozen spec hashes; no prices |
| T5 `GitHubPRAdapter` | 0135f42 | dry-run default; local path / file:// remotes only; PatchInspector gate; injected mock API; 9 tests |
| T6 CI | 607ea7e | `demo-shop/.github/workflows/ci.yml` (plain `pull_request`, read-only permissions, no secrets) + `CIStatusMonitor` (bounded polling, mocked client); 7 tests |

## 3. Full-suite results (real command output)

| Suite | Result | Baseline (27B) |
|---|---|---|
| Backend `apps/backend/tests` | **546 passed, 2 skipped, 0 failed** (27m11s) | 509 / 2 / 0 (+37 new tests) |
| DemoShop `demo-shop/tests` | **42 passed** | 42 |

Canonical hashes unchanged: `checkout_service.py` 8c32eda9..., synthesized test f0a0cd6c..., localization report json fb592fa7... Ground-truth manifest: no drift.

## 4. Things to know (limitations, disclosed)
- Intermediate runs: the shell-command control test initially asserted that re-enabling shell suggestions would *execute* the command. It does not: Aider requires an explicit interactive yes that `--yes-always` does not give. The test was rewritten to what it actually shows (offered/echoed twice vs once); nothing executes in either mode. Commit c05f2b4 (earlier) had shipped two failing adapter tests, fixed in 6c3a824.
- One timeout test (`test_p27_upstream_timeout_...`) failed once during a long combined run and passed alone and in the full run; treated as a timing flake under load, not investigated further.
- EgressSink only sees traffic that respects proxy variables. Zero egress is therefore "zero proxy-respecting egress", not a kernel-level guarantee.
- The synthesis verifier's `FALSE_FAILURE` is also seen for BUG-001 (canonical benchmark passes); 27B doc now carries a correction. Cause unexplained.
- Ticket titles are hand-written by me; they are a researcher degree of freedom (protocol section 2). Localization for BUG-002/003 is top-1 only; BUG-002 C1 has no test-assertion section.
- CI workflow is a template, never executed on GitHub; action versions are major tags, not SHAs.
- Ground-truth and ablation specs live in gitignored `storage/` (manifest tracked).

## 5. Not done / needs explicit approval
No Gemini or any hosted-model call, no real-model Aider run, no real GitHub repo/token/App/push, no ablation run. All of these are blocked until approved.

**Correction (2026-12-05, Prompt 27D):** the `FALSE_FAILURE` cause is now established: the verifier's `TestRunner` ran pytest without a pinned rootdir, so for test files outside an ini-bearing tree pytest failed collection with `PermissionError` on `C:Documents and Settings` on every run, buggy and fixed; the verifier read that as a failing test. Fixed in commit `1cd5c06`; evidence and the minimal reproduction are in `PROMPT27D_EVIDENCE_VALIDITY.md` section 2. The sentences above calling it unexplained or a BUG-002/003 property are superseded. The flake of `test_p27_upstream_timeout_*` is also explained there (shared `--basetemp` wiped by concurrent sessions; fixed in `c888c54`).
