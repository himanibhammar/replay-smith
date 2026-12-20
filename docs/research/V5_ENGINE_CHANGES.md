# v5 engine changes (Prompt 38): what changed, what is sealed, what is not frozen

No freeze file was created. `verify_freeze_v5a` exists as code (`engine/repair/ablation_freeze_v5.py`, unit-tested) and was **not** executed as a freeze.

## Edits to files sealed by the v4 freeze

| file | change | why | v4 behaviour for BUG-001..003 |
|---|---|---|---|
| `engine/experiment/orchestrator.py` (only sealed file edited) | bug id selects the registry (`V5_BUGS` vs `BUGS`); v5 bugs use `build_v5_workspace` (runtime leak scan raises before any request), record `baseline_tree_hash`, the patch SHA-256 and an evaluator-side patch copy (`OrchestratorDeps.patch_store`), score with `V5ValidationEngine`, check agent-visible stages with `V5AgentVisibleChecker`, accept an edit at ANY of a multi-file defect's locations, and register experiment/bug/arm with the usage logger for the attempt (`OrchestratorDeps.experiment_id`) | E1/E2/E3, E5-attribution, E6, E7 | unchanged: all new branches are guarded by `v5_hooks.is_v5(bug)` or `experiment_id is not None`; the v4 tests are in the full suite |

`verify_freeze_v4` therefore reports exactly one mismatch: `experiment_code_sha256.experiment/orchestrator.py`. The v2/v3/v4 freeze files, the policy hash, the `final_test_set` manifest and the BUG-001..003 ground truth are unchanged. v4 results stay reproducible from the tag `v4-primary-study` (commit `7c6c76c2`).

## New modules (additive)

`validation/v5_registry.py`, `v5_workspace.py`, `v5_leakscan.py`, `v5_engine.py`; `repair/spec_builder_v5.py` (C0, C0R, C1; C2 stays in the v4 builder, not in the v5 plan), `repair/ablation_freeze_v5.py`; `experiment/policy_v5.py` (PROPOSAL, see the cost plan), `pilot_v5.py`, `reporter_v5.py`, `v5_hooks.py`. Reference app: `demo-shop-l/` (`demo-shop/` untouched).

## Items from the prompt and their status

| item | status |
|---|---|
| E1/E2/E3 register HB bugs + v5 workspace via the orchestrator call site | done (orchestrator edit above) |
| E5 counts-only raw upstream usage per attempt | **already provided by the usage logger** (`logs/gemini_usage/api_usage.jsonl`, counts only); v5 attempts are attributed through the new registration, no duplicate logging added |
| attribution wiring | done in the orchestrator (`v5_hooks.attributed`); a unit test checks register/clear. A live attributed row has not been produced (no model call allowed) |
| E6 baseline tree hash + patch hash | done (`baseline_tree_hash`, `final_patch_sha256`, patch text in `patch_store`, which must be a git-ignored directory) |
| E7 pre-attempt leak scan | done (`build_v5_workspace` runs it; planted-leak tests abort) |
| E8 v5 policy object | **proposal** in `policy_v5.py`, awaiting owner approval |
| E9 pilot mode + selection record + reporter | `pilot_v5.py` (plan, selection, `write_selection_record`) and `reporter_v5.py` (arms, Wilson, Newcombe, strata, no p-values, mock records refused). **Not yet wired into `ExperimentRunner`** (sealed; the runner itself was not edited): the pilot/main runner entry point is still to be built in the freeze step |
| `verify_freeze_v5a` | code only, not run as a freeze |

## Known limitations

- The runner (`experiment/runner.py`, sealed) still enumerates v4 studies; running the v5 pilot needs a v5 runner entry point (new module) that calls the orchestrator with `experiment_id` set. That is a pre-freeze task, listed in the approval request.
- `evidence_contains_defect` is False for all four candidates (see `V5_BUG_VALIDATION.md`).
