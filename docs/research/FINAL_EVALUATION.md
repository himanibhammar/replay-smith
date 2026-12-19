# Final evaluation (Prompt 32, Task F): one run on the frozen final test set

Run once on 2026-12-19. Method commit `039ef5c21b5b2647d3b49172032651bbb1cf4b07`, clean tree; pre-registration `docs/research/PREREG_method_v2.md` (addendum "b", same commit). Final-set manifest sha256 `d2271f1c4014f2c8563b6d326835414cc1635602410f2db0520f63c4ad694203` (`storage/research/final_test_set/manifest.json`, frozen at `5af7c30`, before any method code). Raw records and tables: `storage/research/final_evaluation/` (`minimization/summary.md`, `final_tables.md`, `run.log`). The final set was not read by any development script (guard test `test_final_test_set_guard.py`). No second run was made. All sub-runs exited 0; no workload was discarded or marked not-evaluable.

Compute decision declared before the run: 8 DemoShop workloads per regime for minimization (16), 10 per regime for DemoShop synthesis (20), all 60 TaskBoard workloads for synthesis and flow scores, first 4 per bug and regime (24) for the stage table. Descriptive statistics only; N is small; there is no multiplicity correction.

## 1. Minimization, seven variants (DemoShop BUG-001; medians; N = 8 per regime)
| variant | regime | evaluations | dep-violating | final size | 1-minimal |
|---|---|---|---|---|---|
| ReplayDD v1 | sequential | 69 | 22 | 11.5 | 7/8 |
| ReplayDD v2 | sequential | 24.5 | 0 | 15.5 | 3/8 |
| ddmin | sequential | 114.5 | 66 | 6 | 7/8 |
| ddmin, request pinned | sequential | 99.5 | 60.5 | 6.5 | 7/8 |
| ProbDD | sequential | 53 | 22.8 | 10.3 | 4/8 |
| cdd_lite v1 graph | sequential | 85 | 26 | 8.5 | 8/8 |
| cdd_lite v2 graph | sequential | 40 | 0 | 4 | 8/8 |
| ReplayDD v1 | opaque | 79 | 0 | 10.5 | 5/8 |
| ReplayDD v2 | opaque | 33.5 | 0 | 14 | 4/8 |
| ddmin | opaque | 105.5 | 60.5 | 7 | 6/8 |
| ddmin, request pinned | opaque | 113 | 68.5 | 9 | 5/8 |
| ProbDD | opaque | 54.3 | 22.5 | 11.5 | 2/8 |
| cdd_lite v1 graph | opaque | 62 | 1.5 | 5 | 8/8 |
| cdd_lite v2 graph | opaque | 49 | 0 | 5 | 8/8 |

**Replication of the development result:** the pre-registered adoption rule for ReplayDD v2 does not hold in either regime (evaluations lower: yes; final size not larger: no; 1-minimality not lower: no), as in development. ReplayDD v2 uses fewer evaluations than ReplayDD v1 in 8/8 workloads in both regimes (p = 0.0078), and than every other variant, but leaves larger results than cdd_lite v2 in 8/8 (median +10 sequential, +10 opaque) and than ddmin. cdd_lite with the v2 graph is the best variant on every measure in both regimes: it beats cdd_lite v1 on evaluations (p = 0.016 in both regimes) and, in the sequential regime, on final size (4 vs 8.5, p = 0.031). Pinning the failing request does not change ddmin (p = 0.97 opaque, 0.98 sequential). Full paired tests: `storage/research/final_evaluation/minimization/summary.md`.

**Flow recovery (DemoShop, pooled):** sequential ids: v1 0/68, v2 68/68 (precision 0.96); opaque ids: v1 51/64 (0.80), v2 64/64 (precision 0.97).

**What did not replicate / what is new:** nothing in the development decision reversed. The opaque regime shows the earlier diagnosis is specific to colliding ids: with large non-colliding ids the v1 graph already recovers 80% of flows and ReplayDD v1 executes 0 dependency-violating candidates (22 with sequential ids). That ReplayDD v1 evaluates fewer candidates with opaque ids is a post-hoc observation; I did not test why beyond this.

## 2. Visible-test discrimination, null-safe off vs on (v1 ingest, full un-minimised workflows)
| bug | sequential off -> on | opaque off -> on |
|---|---|---|
| TB-001 | 0/10 -> 10/10 | 0/10 -> 0/10 |
| TB-002 | 0/10 -> 10/10 | 0/10 -> 0/10 |
| TB-003 | 0/10 -> 10/10 | 0/10 -> 0/10 |
| BUG-001 (DemoShop) | 0/10 -> 5/10 | 0/10 -> 0/10 |

The null-safe fix replicates on TaskBoard in the sequential regime. The opaque zeros are expected and pre-registered: the v1 ingest cannot rebind recorded ids, so the synthesized tests replay ids that do not exist on a fresh application (a limitation of the unmodified pipeline, not of null-safe). The remaining BUG-001 sequential failures (5/10 on; 3/6 in development) are unexplained. **Two measurements disagree:** the pipeline stage table below (synthesis from the *minimized* workflow) shows TB-003 discriminating in 4/4 sequential and 3/4 opaque with flags off, while this dual-verification measurement on full workflows shows 0/10 off. I did not investigate the difference; the likely cause is the workflow the test is synthesized from, but that is unverified.

## 3. Flow recall/precision on TaskBoard (declared flows; precision is a lower bound)
Sequential: v1 0/127 recall, v2 127/127 (precision 1.00). Opaque: v1 106/137 = 0.77 (precision 1.00), v2 137/137 (precision 1.00). Per bug in `final_tables.md`. Both v2 numbers are now measured on data it was not designed on; the generators declare the flows, so the same-team caveat applies.

## 4. Pipeline stage table, TaskBoard (4 workloads per bug and regime)
All stages ran on all 24 workloads in both flag settings (reproduced 24/24, ReplayDD OK 24/24, Necessity OK 24/24, 0 leaks). Synthesis discriminating: flags off 7/24 (TB-001 0/8, TB-002 0/8, TB-003 7/8); `nullsafe` 15/24 (TB-001 4/8 (sequential only), TB-002 4/8 (sequential only), TB-003 7/8). **`evidence_contains_defect` for C1 is 0/24 in both settings**, and the control-dependence flag did not change it; C1 names the defect's *file* in 4/4 for TB-001 and TB-003 and 0/4 for TB-002. The fix to the synthesizer therefore does not improve what C1 points at.

## 5. Observations that were not hypotheses
* The final set confirms the headline of the whole study: the value graph, not ReplayDD's search, is what matters (cdd_lite v2 vs v1), and ReplayDD's search turns a perfect graph into larger results than a plain dependency-closed search.
* The synthesizer cannot use the v2 graph (unresolved `{{value...}}` placeholders in URLs), found on development data and honoured in the pre-registration.
* The Necessity Map reached OK on 24/24 but its TRIGGER label is retired (see `NECESSITY_TRIGGER_DECISION.md`).

## 6. Limitations
DemoShop minimization uses one bug and 8 workloads per regime; TaskBoard minimization was not part of the final comparison; ids in the opaque regime are large integers, not UUIDs; the generators produce add/delete noise pairs (see `paper/THREATS_TO_VALIDITY.md`); every number comes from one machine; the declared flows are the generator authors' own.
