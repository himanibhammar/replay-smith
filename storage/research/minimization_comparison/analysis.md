# Minimization comparison: reading of the results (2026-12-19)

Setup, counting rules and hypotheses are fixed in `docs/research/PREREG_minimization_comparison.md` (commit `e6dbb4c`). 21 workflows (20 seeded + the canonical 9-request one), 126 runs, 0 errors,
1 censored run (w11, ReplayDD hit the 300-evaluation cap; counted at 300). The code tested is `34a7571` (baselines and runner); the working tree was clean for every record (`code_dirty=false`).
Numbers are in `summary.md`; this file interprets them. Section "Trace analysis" is **post-hoc and exploratory** (`scripts/analyze_minimization_traces.py`), not pre-registered.

## Verdict on the pre-registered hypotheses
| hypothesis | result |
|---|---|
| H1a ReplayDD uses fewer evaluations than ddmin | **Not supported.** Median difference -3 (ReplayDD lower in 13/21, higher in 8/21), Wilcoxon p = 0.58. Means are 96.9 vs 92.6. No detectable difference. |
| H1b ReplayDD uses fewer evaluations than ProbDD | **Not supported; reversed.** ProbDD uses fewer in 17/21 workflows, median difference +18 for ReplayDD, p = 0.0003. |
| H2a fewer dependency-violating candidates than ddmin | **Supported.** Median -32 (lower in 20/21), p = 0.0005, rank-biserial -0.87. |
| H2b fewer dependency-violating candidates than ProbDD | **Not supported.** Median -3, p = 0.31 (lower in 14, higher in 6). |
| (not pre-registered as a hypothesis) vs the dependency-aware baseline cdd_lite | cdd_lite is **better** than ReplayDD on evaluations (median +13 for ReplayDD, p = 0.046), dependency-violating (+9, p = 0.013) and final length (ReplayDD larger by 4, p = 0.0001). |
| final size (no claim was made) | ReplayDD leaves more steps than ddmin (median 10 vs 7, p = 0.0004) and cdd_lite (10 vs 6); equal to ProbDD (10 vs 10). |

With N = 21 and no multiplicity correction these are descriptive. The only comparison where ReplayDD is clearly ahead is the **canonical 9-request workflow** (10 evaluations vs 31 for ddmin, 14 for ProbDD, 17 for cdd_lite; N = 1, not evidence of a rate).

**Honest bottom line:** on this workload family ReplayDD avoids many more invalid (dependency-violating) executions than plain ddmin, but it does not need fewer evaluations than ddmin, it needs more than ProbDD, and
it ends with larger workflows than ddmin and than the simple dependency-aware baseline. The central claim "dependency/state-aware minimization needs fewer evaluations than generic delta debugging" is **not supported by this experiment**.
(ProbDD is cheap but not minimal: its result was verified 1-minimal in only 8 of 21 workflows, against 20/21 for ReplayDD and ddmin and 21/21 for cdd_lite.)

## Trace analysis (post-hoc, exploratory): why ReplayDD ends larger and where the evaluations go
1. **What is left behind.** Per run, the number of irrelevant steps remaining in the final workflow is ReplayDD 7.7, ProbDD 7.5, ddmin 2.9, cdd_lite 1.7. Every irrelevant step ReplayDD leaves belongs to an add-item/patch/delete unit that
   it keeps *intact* (76 intact units; 2 other). Those units are individually necessary (removing only the add breaks the delete; removing only the delete changes the cart and hence the failure fingerprint) but jointly removable. ReplayDD's
   final result is 1-minimal for single-step removal (20/21 verified) and still contains removable *pairs*.
2. **Why it does not find those pairs: the value graph is blind to them.** The generator knows 184 true id flows (add -> patch, add -> delete). ReplayDD's value graph recovers **0 of 184**. All 686 edges it did find originate at login (677),
   a read (7) or the welcome-coupon step (2). In these workflows the cart-item ids are small sequential integers (`1`), which collide with the other small integers in the responses, so the id flow is not attributed to the add. Without the edge, the
   pair is two unrelated singleton groups, and removing either alone fails; the pair is never tried as a unit. ddmin, ProbDD and cdd_lite search arbitrary subsets, so they find these pairs by chance (more often for ddmin/cdd_lite than ProbDD).
3. **What this does and does not say.** It is a measured limitation of the *current value-flow analysis on small-integer ids*, which is a DemoShop property (fresh database, sequential ids), not a proof about the ReplayDD idea. The 9-request canonical
   workflow (ids that the analysis does recover) is where ReplayDD wins. The finding also means these 21 workflows mostly test ReplayDD *without* its dependency information, so H2a's strong result (fewer dependency-violating executions than ddmin) is
   driven by its login/dependency handling and static pruning (267 invalid candidates avoided statically in the first workflow alone), not by the add/delete pairs.
4. **Why cdd_lite wins here.** It is ddmin plus "never run a candidate that drops a known producer". The only producer edges available are the login edges, which is exactly the information that matters most in these workflows, so it skips the
   candidates ddmin wastes (dependency-violating 16 vs 63) and still searches subsets.
5. **Evaluations vs workflow length.** ReplayDD's cost grows fastest with length (medians 44 -> 86 -> 180 for short/medium/long), overtaking ddmin on the long band (130) and ProbDD (68). The long-band gap comes from group testing over many unlinked singleton steps.

## Caveats that apply to every statement above
- Workloads come from my generator (add/patch/delete units, reads, validation and welcome noise); a different noise mix could change the ranking. The generator and its seeds are stored.
- ReplayDD pins the failing request while the baselines do not (declared confound); this helps ReplayDD slightly, so it does not explain its losses.
- ProbDD is my own re-implementation, not the reference code; cdd_lite is not the published CDD.
- A 3-workflow pilot (seeds 20260-20262) was run and seen before pre-registration and is excluded.
- Wall-clock is secondary and was perturbed by concurrent (light) tooling on the same machine; evaluation counts are the primary measure.
- No change was made to ReplayDD or to any baseline after seeing results.
