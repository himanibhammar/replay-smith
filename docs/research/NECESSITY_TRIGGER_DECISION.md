# Necessity Map: what to do about TRIGGER (Prompt 32, Task D)

Written 2026-12-19, development data only (the final test set was not used). Default labels are unchanged.

## 1. Why TRIGGER never fires (checked in the code, not taken from the earlier report)
* `necessity/analysis/role_classifier.py:145-147`: TRIGGER is returned only if the evidence type `INPUT_MUTATION_PREVENTS_FAILURE` is present. Lines 136-142 show TRIGGER can appear only as a *secondary* role.
* That evidence comes only from the TRIGGER_ISOLATION experiments, which `experiments/experiment_planner.py:160` plans only for interactions that have entries in `config.custom_input_mutations`. The pipeline never supplies any (`NecessityAnalysisConfiguration.custom_input_mutations` defaults to empty), so the evidence cannot exist and **TRIGGER is unreachable by construction**, whatever the application does.
* My Prompt 31 opt-in variant (neighbour mutations, `http_class_aware`) supplied mutations and did find no additional true trigger; its one TRIGGER label was false (BUG-003 `i3`).
* A terminal state-changing symptom is labelled UNCLEAR by design (`role_classifier.py:152-156`), so the failing step of POST-ending workflows is never a candidate either.

## 2. Decision: option (b), retire the TRIGGER claim; keep ESSENTIAL vs NOISE
Stored TaskBoard results (`storage/research/necessity_trigger_dev.json`, N = 10 workloads per bug, development data):

| bug | essential recall | essential precision | TRIGGER labels emitted |
|---|---|---|---|
| TB-001 | 1.00 | 1.00 | 0 |
| TB-002 | 0.99 | 0.77 | 0 |
| TB-003 | 1.00 | 0.86 | 0 |

(essential = label other than NOISE; truth = generator role login/essential/trigger/symptom.) The labels that do work are NOISE vs not-NOISE, with high recall (nothing essential is discarded) and imperfect precision (some noise is kept as SETUP).

Option (a) was evaluated as a post-hoc diagnostic on the same data ("last state-changing, not-NOISE interaction before the failing step"): it names the declared trigger in 10/10 (TB-001) and 8/10 (TB-002) workloads, against 3/10 and 8/10 for the same rule without the Necessity labels. I am **not** adopting it: it is a position rule over generator-built workloads in which the trigger is placed shortly before the symptom, it has no causal evidence behind it, TB-003 has no declared trigger (the defect is a quota; the symptom is itself a creation), and with N = 20 it would be tuned on the development set. The 3/10 vs 10/10 difference does show that the NOISE labels carry information a position rule does not.

## 3. Consequences for the write-up
* Say "the Necessity Map separates essential interactions from noise"; do **not** claim it identifies trigger steps. Remove the TRIGGER claim from `paper/CLAIMS_TO_EVIDENCE.md`.
* The evidence package already uses roles only through the localization and spec builder; nothing sealed by the v4 freeze depends on TRIGGER.
