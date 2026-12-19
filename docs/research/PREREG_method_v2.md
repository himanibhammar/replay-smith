# Pre-registration: method v2 (Prompt 32), development stage

Written 2026-12-19, branch `method-v2`, **before** the development comparison below was run. Code under test is the commit named in each results file. The final-test-set part is appended as a dated addendum before that evaluation runs.

## Things already seen before this document (declared)
* Development data = every workload that existed before commit `5af7c30` (DemoShop `storage/research/minimization_comparison/workloads`, TaskBoard `storage/research/taskboard/workloads`). All of it has been seen, including the Prompt 31 results.
* While building the structural flow mode (v2) I computed its flow recall/precision on the development set (`storage/research/flow_v2_dev/flow_scores.json`: recall 1.00 on 184/32/69/23 declared flows, precision 0.95 on DemoShop). **v2 was shaped by the structure of this data, so those numbers are a fit, not a test.** The generalisation test is the final set.
* Null-safe synthesis was seen to flip TB-001 workloads 0 -> 1 in the first two development runs of `scripts/null_safe_eval.py`; the full development numbers are reported as a measurement, not as evidence for the final set.

## Task B, development measurement (descriptive, no threshold)
Per bug, fraction of development workloads whose synthesized visible test discriminates buggy from fixed (library dual verification, 5 repetitions, full un-minimised workflow), flag off vs on. Expectation: TB-001/TB-002 rise from 0/10; TB-003 and DemoShop do not fall. If a case falls, it is reported.

## Task C, flow recall/precision and the seven-variant comparison (development)
* **Variants:** `replaydd_v1`, `replaydd_v2`, `ddmin`, `ddmin_pinned` (ddmin with the failing request always kept), `probdd`, `cdd_lite_v1`, `cdd_lite_v2`. v1/v2 name the value graph the variant may search with. `cdd_lite` is reported twice so a graph effect is not credited to ReplayDD's search.
* **Oracle:** identical for all variants: the replay template is built with v2 flows (needed to rebind opaque ids at all), real replays, the same fingerprint match; counting rules exactly as `PREREG_minimization_comparison.md` (evaluation = real replay, cache hits and static rejections do not count; `dependency_violating` and `invalid_by_outcome` as defined there; independent 1-minimality pass counted separately; cap 300 evaluations). Changes against Prompt 31: `probdd` runs 2 repetitions instead of 3 (compute); results are not reused from the earlier run.
* **Data:** the 21 DemoShop development workflows (20 generated + canonical), sequential ids only.
* **Metrics:** evaluations, dependency-violating candidates, final size, 1-minimality rate, flow recall/precision against the generator's declared flows (a precision lower bound: undeclared but real flows count as false positives).
* **Tests:** paired two-sided Wilcoxon signed-rank on per-workflow values (probdd = median of its reps), N and rank-biserial effect size, for: replaydd_v2 vs replaydd_v1; replaydd_v2 vs cdd_lite_v2; cdd_lite_v2 vs cdd_lite_v1; replaydd_v1 vs ddmin_pinned; ddmin_pinned vs ddmin; replaydd_v2 vs probdd. Descriptive only, no multiplicity correction, N = 21.
* **Decision rule (adopt v2 as the recommended mode):** on development data ALL of: median per-workflow evaluations of `replaydd_v2` < `replaydd_v1`; median final size of `replaydd_v2` <= `replaydd_v1`; 1-minimality rate of `replaydd_v2` >= `replaydd_v1`. Otherwise the report says v2 did not help. Passing on development data is only a recommendation to run the final test, not a result.
* If ReplayDD v2 does not beat `cdd_lite_v2` or `ddmin_pinned`, the paper claim becomes the measured one and the report says so.

## Task D, Necessity TRIGGER
Decision recorded in `docs/research/NECESSITY_TRIGGER_DECISION.md` after reading the code and stored data (option (b) unless the stored data show a TRIGGER definition that is not a position heuristic). No change to default labels either way.

## What will be reported if hypotheses fail
Everything, with N, including regressions and anything that only held on development data.
