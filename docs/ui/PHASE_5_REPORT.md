# Phase 5 report: Algorithm Lab, minimization playback, comparison, Necessity Map, synthesis caveats

Branch `ui-v2`. Phases 5 to 8 were executed together at the user's request.

## What was built
- **Recorder** `scripts/record_lab_traces.py` (additive, outside every sealed file): imports the comparison harness helpers and records, for the canonical 9-request DemoShop workflow, every candidate of ReplayDD (v1 graph), ddmin, ProbDD (seed 1000) and cdd_lite (v1 graph), using the same counting oracle as the stored experiment. Output `storage/research/lab_traces/canonical/`. No algorithm module was edited and no default changed.
  Determinism cross-check: replaydd 10 search + 2 verification evaluations, ddmin 31, probdd 14 + 4, cdd_lite 17 + 1; the search counts equal the stored `results.jsonl` canonical rows (asserted by a backend test); all four reach final workflow [0, 3, 4, 7, 8], verified 1-minimal.
- **API** `workspace_api/lab_views.py`: `GET /api/ui/lab/minimization`, `/api/ui/lab/trace/{alg}` (allow-listed algorithm ids), `/api/ui/analyses/{id}/algorithms`.
- **Algorithm Lab page** and the analysis **Algorithm Execution** screen: comparison charts (evaluations, dependency-violating candidates, final size; medians with interquartile range, N = 21, source file and hashes shown), and a candidate-by-candidate **player** (step back/forward, play/pause with speed, restart, clickable timeline). Each candidate shows the kept and removed requests, replay result, whether the target failure persisted, whether dependencies stayed valid, duration, and a plain-language reason composed only from recorded fields; the final minimality verification is a separate phase.
- **Necessity Map** table: Essential / Noise / Unclear only (engine SETUP shown as Essential). The retired TRIGGER label never appears. Per-experiment records were not stored, and the screen says so.
- Research caveats are read at run time from `paper/CLAIMS_TO_EVIDENCE.md` and listed on the screen with their source file.

## Honesty rules applied
- No algorithm is labelled best; ReplayDD v2 is stated as not adopted; cdd_lite is experimental, our own re-implementation, not the published CDD tool.
- Traces exist only for the canonical workflow. Other analyses show "Trace not recorded".
- ReplayDD pins the failing request and the baselines do not (declared confound), shown in the comparison notes.

## Gaps
- No candidate trace for generated workflows, ReplayDD v2 or cdd_lite v2 (not recorded, so not shown).
- Necessity per-experiment evidence is unavailable (not stored).
