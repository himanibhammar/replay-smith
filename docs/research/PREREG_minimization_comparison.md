# Pre-registration: ReplayDD vs ddmin, ProbDD and CDD-lite on DemoShop BUG-001 workloads

Written and committed **before** the evaluation run, 2026-12-18. Code under test: commit `34a7571f28dbb989e525bc4bd9fb1edeebe92e0a` (the runner refuses to start on a dirty code tree and records the commit it ran). The commit that contains this document is passed to the runner as `--prereg-commit` and stored in `storage/research/minimization_comparison/meta.json` and in the report.

## 1. Question and hypotheses
RQ: does dependency- and state-aware minimization (ReplayDD) need fewer oracle evaluations and execute fewer invalid candidates than generic delta debugging on the same oracle and the same inputs?

* **H1 (primary)** ReplayDD uses fewer oracle evaluations than ddmin and than ProbDD on workflows that contain request dependencies.
* **H2 (secondary)** ReplayDD executes fewer *dependency-violating* candidates (and fewer `invalid_by_outcome`) than ddmin and ProbDD.
* **No claim** about final size unless the data shows a difference; final size, 1-minimality rate and wall-clock are reported descriptively.
* `cdd_lite` is reported as a fourth algorithm with no directional hypothesis.
* Hypotheses are one-directional for ReplayDD (fewer) but the report states the observed direction whatever it is. **A negative or mixed result will be reported as such.**

## 2. Algorithms and honest provenance
| name | what it is | provenance |
|---|---|---|
| `replaydd` | the repository's `ReplayDDEngine` (dependency grouping, probability ranking, invalid-candidate memory, static pre-validation including "the failing request must be retained"), run exactly as configured in the existing DemoShop benchmark, with its internal 1-minimality verification switched **off** so every algorithm gets the identical independent verification pass (section 4) | existing code |
| `ddmin` | textbook Zeller-Hildebrandt: subsets, complements, granularity doubling | new implementation (`baselines/algorithms.py`), unit-tested on toy oracles |
| `probdd` | **my re-implementation** of the idea of Wang et al., "Probabilistic Delta Debugging" (ESEC/FSE 2021), from my understanding, NOT the authors' code. Elements carry a probability of being needed (initial 0.1, my recollection of the default, unverified); each round removes the prefix maximising expected removed elements; Bayesian update after a failed removal; terminates when every element has probability 1. Ties are broken by a seeded shuffle, the only randomness | new implementation; deviations in the docstring |
| `cdd_lite` | dependency-aware, state-unaware ddmin: every proposed candidate is repaired to be closed under the explicit producer relation (tokens/ids extracted from earlier responses, taken from the same value graph ReplayDD uses); never executes a dependency-violating candidate | new; inspired by dependency-guided reduction, **not the published CDD tool** |

**Known confound, stated up front.** ReplayDD's static pre-validation pins the failing request (derived from the observed failure) and uses a request-method ranking; `ddmin`, `probdd` and `cdd_lite` receive neither. Any ReplayDD advantage may come from that prior knowledge rather than from dependency/state awareness. A "ddmin with the failing step pinned" control is NOT part of this registration; it is listed as a limitation and may be run afterwards as clearly labelled exploratory work.

## 3. Workloads
* Generator `baselines/workload.py`, seeds fixed: evaluation seeds start at **31000** and increase by one per attempted workload; length bands cycle short (15-29), medium (30-44), long (45-60) requests.
* Every workload is **executed against a live buggy DemoShop**, so every response in the HAR is genuine. It contains the BUG-001 trigger (login, add items worth at least 1000, apply `FLAT200`, checkout) at randomized positions plus: read requests, coupon validations, a replaced coupon (`WELCOME10` before `FLAT200`), add-then-delete item pairs and add/patch/delete chains (item ids flow between requests). The failure hash includes the cart subtotal, so essential items are never padded.
* A workload is accepted only if replaying it against the buggy app reproduces the failure at the final request. Rejected seeds are logged in `workloads.json` (`discarded`) and the next seed is used.
* Plus the original 9-request canonical workflow (`demoshop_coupon_benchmark.har`, target hash `d5e46f99...9ab3`).
* The target failure hash of each workload is the structural hash observed when the unreduced workload is replayed, exactly as the existing pipeline does.

## 4. Counting rules (identical for every algorithm)
* **evaluation** = one call that reaches `CandidateExecutionOracle.evaluate_candidate`, i.e. a real replay against the app (database reset by the orchestrator before each replay). Measured by a wrapper at the oracle, not by the algorithms' own accounting. Cache hits and statically rejected candidates never reach the oracle and do not count. The same cap applies to everyone: **300 evaluations or 1500 s per run**; a run that hits it is `budget_exhausted`, keeps the best failing candidate found, and is reported as censored (its evaluation count is a lower bound).
* **invalid_by_outcome** = executed candidates whose outcome is `DIFFERENT_FAILURE`, `UNRESOLVED_REFERENCE`, `INVALID_WORKFLOW` or `EXECUTION_ERROR`. (This also counts removals of essential items that change the failure hash; it is therefore reported but is the weaker invalidity measure.)
* **dependency_violating** = executed candidates that retain a request while a generator-known explicit producer of it (login token, item id returned by an earlier response) was removed. Evaluator-side ground truth from the generator; no algorithm sees it. For the canonical workflow only the login dependency is known.
* **final_length**, **is_1_minimal**: after the search every algorithm gets the same independent pass: remove each remaining element once and replay; 1-minimal iff none still reproduces the target failure. These verification replays are counted separately (`verification_evaluations`) and are not part of the search count. Candidates the search already tested are reused from the cache.
* **wall-clock** = search seconds.
* Repetitions: `probdd` is the only randomized algorithm (tie-breaks); it is run 3 times per workload with seeds 1000, 1001, 1002. `replaydd`, `ddmin` and `cdd_lite` are deterministic given the workload and are run once. The workload seed is the same for all algorithms.

## 5. Analysis plan (fixed now)
* Per algorithm: mean, median, IQR of evaluations, `invalid_by_outcome`, `dependency_violating`, final length, wall-clock; rate of 1-minimal results; number of budget-exhausted runs; all overall and stratified by length band. For `probdd` the per-workload value is the median of its 3 repetitions.
* Paired comparison on **evaluations**: Wilcoxon signed-rank test, ReplayDD versus each baseline across workloads, plus the median paired difference and the matched-pairs rank-biserial correlation as effect size. The same for `dependency_violating`. With N around 21 this is descriptive; no correction for multiplicity beyond reporting all six tests, and no claim from a single p-value.
* If ReplayDD is not better somewhere, the traces (which candidates were executed and why they failed) are read and the reason is reported; nothing is tuned on these results.

## 6. Compute estimate and reduction (stated before launch)
A 3-workload pilot (seeds 20260-20262, stored in `storage/research/minimization_pilot/`, **not part of the evaluation, run before this registration, and I did look at its numbers**: ReplayDD was not clearly better there) measured about 0.7-1.3 s per evaluation after the infrastructure fixes and about 9 minutes of runtime per workload for all four algorithms with three ProbDD repetitions. For the 30 workloads plus canonical originally planned, that is about 4.8 hours, above the 4-hour limit. **Reduced to 20 generated workloads plus the canonical workflow (21 workflows, 6 runs each = 126 runs), estimate about 3.3 hours.** The reduction is a compute decision made before launch, not a result-dependent one.

## 7. Infrastructure notes (what the pilot changed, all before this registration)
* Evaluations were taking about 7 s because a fresh HTTP client resolving `localhost` first tries IPv6 and waits about 2.4 s on this Windows machine (measured). The runner passes one shared IPv4-bound keep-alive client to the oracle for every evaluation of every algorithm. The requests, the responses and the orchestrator's database reset before each replay are unchanged.
* The pilot also exposed two generator defects (a noise delete removing an essential item that had merged with it; `WELCOME10` applied to an empty cart) that were fixed before the evaluation seeds were generated.

## 8. Limitations declared in advance
One application, one defect; synthetic workloads built by one team; the oracle matches a hash that includes cart totals so some noise (essential-item changes) is "invalid" by construction; `probdd` and `cdd_lite` are re-implementations; ReplayDD's pinning of the failing request is a confound; N is about 21 workflows; the dependency map the value graph recovers may miss id flows that the generator knows about (this is a finding, not a defect of the harness, and `dependency_violating` is measured against the generator's list on purpose).
