# Prompt 27B — Independent validation (held-out tests, more seeded defects, patch inspector, validation engine)

Status: IN PROGRESS. No API keys, no hosted LLM, no model downloads. Deterministic code and local tests only.
Baseline at start: branch `main`, HEAD `f3975da`, clean tree. Canonical hashes at start (verified):
BUG-001 source `8c32eda9...76ee` (`demo-shop/src/demo_shop/services/checkout_service.py`), canonical regression test
`f0a0cd6c...6f67` (`storage/benchmarks/synthesis/test_regression_4e25e5bb_..._synth_a19f00f2eb.py`), localization report
`fb592fa7...3a2a` (`storage/benchmarks/localization/loc_demoshop_bug001_report.json`).

## 1. Inventory (what exists, what is reused, what is new)

| Area | Existing | Decision |
|---|---|---|
| Repair validation stages | `repair/validator.py::PatchValidator` (5 stages: diff integrity, syntax + static security regex, synthesized regression test, existing tests, comparison), `repair/diff_validator.py::DiffValidator` (prohibited path patterns: tests, conftest, .git, storage, benchmarks, .env; config/secret filename patterns) | Reuse `DiffValidator` path rules inside the new `PatchInspector`; new `ValidationEngine` composes independent stages and adds held-out, HAR reproduction, secret scan, overfit flag |
| Static-security checks | regex-only in `PatchValidator._validate_static_security` (`os.system`, `subprocess.`, `eval(`, `exec(`, `__import__`) | New AST-based denylist (adds socket/requests/httpx/open-outside-workspace) in the inspector; regex version left alone |
| Sandbox | `repair/sandbox/docker_sandbox.py::DockerExecutionSandbox`: hardened flags (non-root, cap-drop ALL, no-new-privileges, cpu/mem/pids limits, read-only rootfs), internal `--internal` network candidate server (`start_candidate_server`), `run_regression_in_sandbox(workspace, test_file)` (mounts ONE test file read-only), `run_existing_suite_in_sandbox(workspace, tests_dir)` (`--network none`) | Reuse for visible regression, DemoShop suite, held-out suite and HAR-reproduction stages (held-out file is mounted read-only from the evaluator area, never copied into the workspace) |
| Secret scanning | only log masking (`core/logging.mask_sensitive_data`) and my 27A `budget/redaction.py` patterns; `detect-secrets` is NOT installed | New patterns + entropy scanner (reported as such) |
| Linting | `ruff>=0.3.0` declared as dev dep in `apps/backend/pyproject.toml`; no repo CI/pre-commit; see run result below | Use `python -m ruff` if present, else `compileall`/`ast` and say so |
| Replay / fingerprint | `ReplayOrchestrator.execute_replay(..., environment=...)`, `ReproductionVerifier`, `FailureFingerprint`; `InProcessEnvironmentAdapter` and `LocalProcessEnvironmentAdapter` hard-wired to `demo-shop/src` | New thin adapter subclass that launches DemoShop from an arbitrary workspace (no edits to existing adapters) |
| BUG-001 ground truth today | **inside `demo-shop/benchmarks/`** (`BUG_CATALOG.md`, `bugs/BUG_001_*.md`, `workflows/failing_coupon_workflow.json` with `research_ground_truth` step labels and expected totals), plus the buggy branch itself in `checkout_service.py` (gated by `BUG_MODE`) | Not moved (historical artifacts preserved); the workspace builder never copies `demo-shop/benchmarks/`; guard enforces it |
| Visible regression test | `storage/benchmarks/synthesis/test_regression_4e25e5bb_*` (HTTP test vs `TARGET_BASE_URL`; hard-codes 200.0/1200.0/50.0/1050.0) | Unchanged (hash-checked) |

Findings from reading the code (reported, not tuned around):
1. BUG-001 is a **runtime switch** (`BUG_MODE=true` selects the buggy branch that is always present in the source); "fixed" = same code with the flag off. A repair patch therefore edits the buggy branch and is validated with `BUG_MODE=true`.
2. The existing DemoShop suite contains `tests/test_bug_benchmark.py::test_motivating_workflow_bug_mode_fails`, which asserts the buggy HTTP 500. **A correct fix necessarily fails it**, and that file also reads `benchmarks/workflows/failing_coupon_workflow.json` (not present in an agent workspace). It is benchmark-harness code, not an application regression suite, so the repair-validation suite excludes `test_bug_benchmark.py` (4 of the 42 DemoShop tests).
