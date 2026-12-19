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

---

# Addendum 2026-12-19 (b): final evaluation (Task F), written before any final-set run

Development outcomes already known when this is written: ReplayDD v2 did NOT meet the adoption rule (`docs/research/FLOW_V2_DEV_RESULTS.md`); null-safe synthesis lifted TaskBoard development workflows 0/30 -> 30/30 and DemoShop BUG-001 0/6 -> 3/6; the TRIGGER claim is retired (`NECESSITY_TRIGGER_DECISION.md`). A development-time finding changes how synthesis is evaluated: **synthesis is run with the v1 ingest only**, because with the v2 value graph the synthesizer emits unresolved `{{value.<id>.response.body#/data/id}}` placeholders in request URLs (seen in a generated TB-001 test; 9 of 9 v2-ingested TB-001 development workloads were FALSE_FAILURE with null-safe on). That is a pipeline gap, reported as such and listed under needs-approval; it was found on development data.

**Method commit:** the HEAD at run time with a clean tree, written into every output by `scripts/final_evaluation.py`. **Pre-registration commit:** the commit containing this addendum.

**Compute decision (made now, not after seeing results):** DemoShop minimization uses the first 8 workloads per regime (seven variants; development took 3.7 h for 21), i.e. 16 workloads; synthesis uses 10 DemoShop workloads per regime and all 60 TaskBoard workloads; stage table uses the first 4 workloads per bug and regime (24 per flag setting).

**Final analyses (each once; descriptive; no multiplicity correction):**
1. *Minimization*, per id regime, the seven variants and the same metrics, summaries and paired tests as development (`scripts/summarize_flow_comparison.py`). **Replication check:** the development adoption rule is evaluated per regime on the final data and reported (holds / does not hold) without changing the development decision. A workflow whose full recording does not reproduce under the oracle is `not_evaluable` and counted in the denominator as such, never dropped.
2. *Synthesis:* fraction of workloads whose synthesized visible test discriminates buggy from fixed, null-safe off vs on, per bug and regime (v1 ingest). In the **opaque** regime the v1 ingest cannot rebind recorded ids, so a low rate there is expected and is reported as the measured behaviour of the unmodified pipeline, not as a null-safe failure.
3. *Flow recall/precision:* TaskBoard final workloads (60) v1 vs v2 against declared flows; DemoShop from the minimization step.
4. *Stage table:* the existing pipeline stages on 4 TaskBoard workloads per bug and regime, flags off vs `nullsafe` (null-safe synthesis + control-dependence localization, v1 ingest): reproduction, ReplayDD, Necessity, synthesis (discriminating), C1 `evidence_contains_defect`, leak scan. The control-dependence flag is NOT retuned; its development regression on BUG-001 stays on record.

**If a hypothesis fails:** reported as failed, with N, next to the development value. No second run. A defect in the evaluation *code* found afterwards is reported, the first run kept and marked invalid, then rerun.
