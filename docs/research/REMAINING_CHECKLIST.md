# Remaining checklist (state at the start of Prompt 31)

Written 2026-12-18 on branch `research-completion` (base: `experiment-runner`, HEAD `2f35560`). Marked from what exists in the repository, not from memory.
Labels: **DONE** (with evidence), **PARTIAL**, **NOT DONE**, **BLOCKED-ON-KEY** (needs the Gemini key/billing), **NEEDS-USER** (needs the user's GitHub repo/token).
Test baseline at start: backend 646 passed / 2 skipped / 0 failed (Docker running), DemoShop 42 passed. Canonical hashes verified in `storage/research/state_check.json`.

| Component | Status | Evidence / what is missing |
|---|---|---|
| HAR ingestion | DONE | `engine/ingestion/`, 11 HAR fixtures in `apps/backend/tests/fixtures/har/`, ingestion tests in the backend suite |
| Deterministic replay + fingerprints | DONE | `engine/replay/`; reproduction 3/3 on buggy and 0/3 on fixed for BUG-001/002/003 (`docs/research/PROMPT27B_INDEPENDENT_VALIDATION.md`); `docs/research/BASELINE_REPLAY_PROTOCOL.md` |
| ReplayDD | DONE (single-app) | `engine/minimization/algorithm/replaydd_engine.py`, `docs/research/REPLAYDD_EVALUATION.md`; BUG-001 9 -> 5 steps, certified 1-minimal. Evaluated on one canonical workflow plus the three bugs' HARs only |
| Baselines (ddmin, ProbDD, CDD) | PARTIAL | only `ddmin` exists (`engine/minimization/algorithm/ddmin_engine.py`), compared with ReplayDD on **one** workflow (`docs/research/docker_benchmark_summary.json`, `REPLAYDD_EVALUATION.md`). ProbDD and a dependency-aware CDD-style baseline are NOT implemented; no multi-workflow comparison, no statistics |
| Necessity Map | PARTIAL | implemented and run (`engine/necessity/`, `NECESSITY_MAP_EVALUATION.md`), but it identified **no TRIGGER step on any of the three bugs** (the failing step stays UNCLEAR); weak on HTTP-class failures (BUG-002/003) |
| Regression-test synthesis | DONE (weak oracle) | `engine/synthesis/`; visible tests discriminate buggy vs fixed for all three bugs after the 27D fixes (`docs/research/synthesis_27d_discrimination.json`); for HTTP-class failures the oracle is only "the reported failure must not recur" |
| Fault localization | PARTIAL | `engine/localization/`, `FAULT_LOCALIZATION_EVALUATION.md`; BUG-001 defect in a 15-way tie, BUG-002 13-way tie (rank 5-17), BUG-003 defect not ranked |
| Evidence package (C0/C1/C2) | DONE | `engine/repair/spec_builder.py`, `storage/benchmarks/ablation_specs_27d/` (9 hashed packages, leak-scanned); C1 for BUG-003 names the wrong file (measured in `evidence_validity_v2.json`) |
| Budget proxy | DONE | `engine/budget/` (ledger, manager, loopback proxy, breaker, verified-price refusal, Gemini adapter, price expiry); real upstream never called |
| Aider sandbox | PARTIAL | Aider 0.86.2 runs in a host venv with zero proxy-visible egress, shell commands off (`PROMPT27A_AIDER_COMPATIBILITY.md`); Docker isolation for Aider deliberately not adopted, so isolation is weaker than the Docker test sandbox |
| ValidationEngine + held-out tests | DONE | `engine/validation/`, 7 stages host and Docker, all 11 wrong patches rejected and 3 correct fixes accepted (`ground_truth/engine_results*.json`, evaluator-side) |
| Repair orchestrator | DONE (mock-rehearsed) | `engine/experiment/orchestrator.py`, 18-run mock rehearsal (`docs/research/PROMPT30_ORCHESTRATOR_AND_RUNNER.md`); **real-model use is BLOCKED-ON-KEY** |
| Experiment runner | DONE (mock-rehearsed) | `engine/experiment/runner.py`, policy v4 (primary single-shot + exploratory secondary), sealed freeze `ablation_freeze_2026-12-18_v4.json`; **the real run is BLOCKED-ON-KEY** |
| PR adapter | DONE (local only) | `engine/delivery/github_pr.py`: dry-run default, local bare remote, mocked API; never used against GitHub |
| CI template + monitor | DONE (never run on GitHub) | `demo-shop/.github/workflows/ci.yml`, `engine/delivery/ci_status.py` (mocked client) |
| Real PR/CI run | NEEDS-USER | needs the user's throwaway GitHub repo and a fine-grained token |
| Second application | NOT DONE | no second app exists; every result so far is from DemoShop |
| Results/figures tooling | PARTIAL | `engine/experiment/reporter.py` (repair results, Wilson intervals); no cross-experiment report builder, no figures, no LaTeX tables |
| Paper | NOT DONE | no `paper/` directory; no claims-to-evidence map |
| Reproducibility script | NOT DONE | only `scripts/preflight_real_run.ps1`, `scripts/rehearsal_driver.py`; no key-free one-command reproduction |

## Known weak points carried into the paper (stated plainly)
Single application; Necessity Map finds no trigger; localization ties; the synthesized visible test is a weak negative oracle; Aider isolation weaker than Docker; no baseline comparison beyond one ddmin run; no real-model repair result; price expires 2026-12-31; held-out tests written by the same team.
