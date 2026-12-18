# Second application (TaskBoard): generalization of the existing pipeline (2026-12-19)

The pipeline was **not tuned** on TaskBoard. TaskBoard is the held-out evaluation set for `PREREG_http_class_improvement.md`. Numbers below are computed from `storage/research/taskboard/run_v2/pipeline/*.json`
by `scripts/taskboard_summarize.py` (`storage/research/taskboard/pipeline_summary.json`, `pipeline_report.md`). Pipeline stages run end to end up to the evidence packages; **no repair step was run, no model was called.**

## The application and the bugs
`taskboard-app/` (FastAPI, 513 source lines, seeded users, tokens, projects, tasks, assignments, comments, quota of 5 tasks per user and project). 19 app tests pass clean and with each bug injected.

| bug | class | what fails | defect (evaluator-side) |
|---|---|---|---|
| TB-001 | wrong value with HTTP 200 (same class as BUG-001) | project summary counts disagree after archiving a task | `services.py` `project_summary()` line 54 |
| TB-002 | state dependent, multi-request set-up | reassigning after deleting the task's only comment corrupts the assignee history | `services.py` `reassign()` line 103 |
| TB-003 | HTTP class (4xx) | the 5th valid task creation is rejected (429) | `services.py` `create_task()` line 73 |

Evaluator-only ground truth (fix, held-out tests: 8/7/7, wrong patches 2/2/3) lives under `storage/benchmarks/ground_truth_taskboard/` (untracked, hashes in `taskboard_ground_truth_manifest.json`).
**The existing ValidationEngine is hard-wired to DemoShop** (workspace builder, runners, hashes), so it was *not* used on TaskBoard; `scripts/taskboard_validate.py` is a separate evaluator with the same logic (visible test, app suite, held-out suite).
Its 16-row matrix came out as expected: the clean app and each fix are accepted; **all 7 wrong patches pass the app suite and the visible test and fail the held-out suite** (rejected).
Generalising the ValidationEngine is listed under "Needs approval".

## Results, per bug and stage (10 seeded workloads per bug, recorded on the buggy app; lengths 11-21)
| stage | TB-001 | TB-002 | TB-003 |
|---|---|---|---|
| replay reproduces the failure | 10/10 | 10/10 | 10/10 |
| ReplayDD reduces; kept set equals the generator's essential set | 10/10 (15.3 -> 7.0 steps) | **3/10** (16.4 -> 8.3) | 10/10 (15.0 -> 6.0) |
| ReplayDD result 1-minimal (verified) | 10/10 | 8/10 | 10/10 |
| Necessity Map labels the ground-truth trigger TRIGGER | **0/10** | **0/10** | **0/10** |
| Necessity: noise recall / setup recall | 1.00 / 1.00 | 0.77 / 0.98 | 0.89 / 1.00 |
| regression synthesis: visible test discriminates buggy from fixed | **0/10** (`FALSE_FAILURE`) | **0/10** (`FALSE_FAILURE`) | **10/10** (`SUCCESS`) |
| localization (one scenario suite per bug): defect rank interval | [4, 11] | [13, 24] | [3, 16] |
| ... top-1 line / top tie group size | `services.py:13` / 3 | `api.py:163` / 12 | `services.py:9` / 2 |
| ... defect in the top tie group | no | no | no |
| C0/C1/C2 specs built, leak findings | 10/10, 0 | 10/10, 0 | 10/10, 0 |
| C1 names a file that contains the defect | 10/10 | 0/10 | 10/10 |
| **`evidence_contains_defect` for C1** (named function contains the defect) | **0/10** | **0/10** | **0/10** |
| C2 (oracle-localized) `evidence_contains_defect` | 10/10 | 10/10 | 10/10 |

Localization in plain words: the defect is never ranked first (best possible rank 4, 13, 3), it is never in the top tie group, and it is never inside the function the spec names. The best case is a top-5 hit *if* ties are broken in the defect's favour
(TB-001 and TB-003); no bug has a conservative top-5 hit. Localization used 6 generic passing scenarios and 2 failing variants per bug, written by me and not tuned afterwards.

## Failure analysis, stage by stage
1. **Necessity Map: 0/30 triggers, a stage-wide failure.** This is the same cause as on BUG-001/002/003 (`HTTP_CLASS_DIAGNOSIS.md`): the role classifier can only call an interaction TRIGGER from `INPUT_MUTATION_PREVENTS_FAILURE`, which exists only for trigger-isolation experiments,
   and those only run when the caller supplies `custom_input_mutations`; the pipeline supplies none. The trigger steps (archive, reassign, 5th creation) come out as SETUP. Noise recall is perfect on TB-001 and high elsewhere; the misses are listed next.
   In TB-002, 21 of the noise steps ("other task" and "comment on the other task") are labelled SETUP, in TB-003 10 ("second project" steps), and TB-002 once marks an essential task creation as NOISE.
2. **ReplayDD on TB-002 (3/10 exact).** All 7 inexact runs keep an irrelevant "other task" step, 5 of them together with a comment on that task; one of the 7 also drops an essential step (the task creation) and keeps a noise step instead. Two of the 7 were reported not 1-minimal (the other 5 were verified 1-minimal).
   The measured cause is the same as in Task 1: **the value graph recovers none of the 124 true id flows in the 30 TaskBoard workloads** (0/32, 0/69, 0/23; every edge it finds starts at login), because the ids are small sequential integers. Without those edges an add-then-use pair is two unrelated steps that cannot be removed one at a time.
   That the missing edges are *why* TB-002 keeps the extra steps is a plausible reading that I did not isolate by an intervention: TB-001 and TB-003 have the same missing edges and still reduce exactly, so the missing edges are not sufficient to explain TB-002 alone.
3. **Regression synthesis, TB-001/TB-002 (`FALSE_FAILURE` 20/20).** I traced this on one workload per bug (not all 20): the generated test asserts `'data' in response` for a step whose real response is `{"status": "success", "message": "...", "data": null}`; the test fails identically on buggy and fixed, so the verdict is correct and the test is broken.
   It is a limit of the generator (assertion on a null `data` field), not of the verifier. On TB-003 the visible test asserts that the reported failure (HTTP 429) must not recur; it fails on buggy and passes on fixed, **10/10 discriminating** (the Prompt 27D generic assertion works across applications for an HTTP-class failure).
   I did not change the generator (that would be tuning on the held-out set).
4. **Replay detector blind spot.** The replay failure detector only recognises HTTP status >= 400. TB-001 and TB-002 are wrong-value/state bugs that return 200; they surface only because the workload ends with a request whose server-side integrity check returns 500. A purely silent wrong value would not be detected. This is a limitation of the platform, shared with BUG-001.
5. **Evidence.** C1 contains the defect's function in 0/30 workloads (its localization points to a different function), so a later paid C0-vs-C1 comparison on TaskBoard would measure localization failure, as warned in Prompt 27D. C2 contains it by construction.
   The `evidence_contains_defect` covariate and the C2 arm exist for exactly this.

## What went wrong in my own harness (kept for the record)
The first full run (`storage/research/taskboard/run/`, marked `INVALID_SYNTHESIS_STAGE.md`) reported `FALSE_FAILURE` for all 30 workloads because my glue did not set `DEMOSHOP_PASSWORD`, which the generated tests read; the test runner then defaulted it to DemoShop's password and TaskBoard logins failed on both variants.
I found it because the verdict was identical on a bug (TB-003) whose test I could show discriminating by hand, fixed the glue (commit `0468f27`, glue only) and re-ran everything into `run_v2/`. The other stages of the first run are unaffected and agree with `run_v2`.

## Limitations
One more application written by the same team in the same style; 3 bugs; workloads and the localization scenario suites are mine; the generator's essential-set ground truth is my own labelling; localization is one suite per bug (so the 10 workloads do not give 10 independent localization samples);
TB-001/TB-002 visible tests are broken, so their `evidence` sections contain no discriminating test assertion; hand-written ticket titles (a researcher degree of freedom listed in the protocol).
