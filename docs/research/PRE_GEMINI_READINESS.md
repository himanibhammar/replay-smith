# Prompt 27C — Pre-Gemini readiness (repair specification, Aider hardening, ablation protocol, PR adapter, CI monitor)

Status: IN PROGRESS. No API keys, no hosted LLM, no real GitHub writes, no tokens/Apps/pushes. Local code, mocks and a local bare git remote only.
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
