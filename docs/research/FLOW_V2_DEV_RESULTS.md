# Flow v2 on development data: results (Prompt 32, Task C)

Pre-registration `docs/research/PREREG_method_v2.md` (commit `785f6b1`, committed before the run). Method commit `44ae2cb`. Development data only: 21 workflows (20 seeded DemoShop BUG-001 workflows plus the canonical 9-request one), sequential ids. Full tables: `storage/research/flow_comparison_dev/summary.md`; raw records `results.jsonl` (sha256 in summary.json). Evaluation cap 300; one workflow/variant (`w11_seed31011_long` / ReplayDD v1) hit the cap and is reported as censored.

## Headline (medians, N = 21 workflows, same oracle for every variant)
| variant | evaluations | dependency-violating | final size | 1-minimal verified |
|---|---|---|---|---|
| ReplayDD v1 | 78 | 25 | 10 | 20/21 |
| ReplayDD v2 | 28 | 0 | 15 | 8/21 |
| ddmin | 108 | 58 | 8 | 19/21 |
| ddmin, failing request pinned | 105 | 56 | 8 | 18/21 |
| ProbDD (median of 2 reps) | 56 | 23 | 12 | 10/21 |
| cdd_lite, v1 graph | 74 | 18 | 7 | 21/21 |
| cdd_lite, v2 graph | 41 | 0 | 5 | 21/21 |

Flow recovery against the generator's declared id flows (pooled): v1 recall 0/192, v2 recall 184/192 = 0.96, precision 184/193 = 0.95. This is a fit on development data (the v2 rules were written after the earlier trace analysis), not a test.

## Decision rule (pre-registered): v2 is NOT adopted
1. Median evaluations lower than v1: yes (28 vs 78; 20 of 21 workflows lower, Wilcoxon p = 0.0001, r = -1.00).
2. Final size not larger: **no** (15 vs 10; v2 larger in 12 of 21 workflows).
3. 1-minimality rate at least as high: **no** (8/21 vs 20/21).
The rule needs all three, so ReplayDD v2 is not recommended. What v2 does deliver is zero dependency-violating candidates and far fewer evaluations; what it loses is minimality.

## What the data support
* **The id-flow graph, not the search, drives the gain.** cdd_lite with the v2 graph beats cdd_lite with the v1 graph on evaluations (41 vs 74, p = 0.0003), dependency-violating candidates (0 vs 18) and final size (5 vs 7), and it is 1-minimal in 21/21 workflows. ReplayDD v2 uses fewer evaluations than cdd_lite v2 (-11, p = 0.0004) but ends 10 interactions larger (median), so it is not better at the actual task.
* **ReplayDD v1 vs the pinned control:** v1 has fewer dependency-violating candidates (-31, p = 0.0006) and a smaller invalid-by-outcome count, but the evaluation difference is not distinguishable (-16, p = 0.18) and v1's final size is larger (+2, p = 0.039). Pinning the failing request alone does not help ddmin (evaluations p = 0.49).
* **ProbDD** uses fewer evaluations than ReplayDD v1 but is 1-minimal only in 10/21.
* No p-value is corrected for multiple comparisons; N is small; all of this is development data.

## Post-hoc observation (not pre-registered, not verified by an experiment)
ReplayDD v2 leaves add/delete noise pairs in its result (for example `add_n3, del_n3` in `w00_seed31000_short`). `DependencyGrouper.partition_into_dependency_groups` (`minimization/dependency/dependency_grouper.py:104`) partitions into "leaves" and "non-leaves", not into connected components, so a net-zero pair is not guaranteed to land in one partition and be removed as a unit; the engine's static validator rejected 183 candidates in that run. Fixing this would change the minimizer (not just the graph), so I did not do it; it belongs to a follow-up that would need its own pre-registration. cdd_lite, which removes dependency-closed units, does not show the problem.

## Consequence for the paper's claim
The supportable claim is the measured one: a structural id-flow graph removes dependency-violating candidates and, in a dependency-aware search, reduces evaluations and final size; ReplayDD's own search does not (yet) turn that graph into smaller results than a simple dependency-closed search. ReplayDD (v1 or v2) is not shown to beat the baselines overall.
