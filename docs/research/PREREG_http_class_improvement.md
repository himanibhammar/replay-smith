# Pre-registration: HTTP-class improvements (Necessity Map and localization)

Committed 2026-12-18 **before any implementation and before any evaluation run**. Diagnosis: `HTTP_CLASS_DIAGNOSIS.md`.
Code under test will be committed after this document and its commit hash recorded in the results.

## Sets
- **Tuning set:** BUG-002, BUG-003 (DemoShop). May be inspected and used to debug the implementation.
- **Evaluation set (held out; never used for design):** TaskBoard TB-001, TB-002, TB-003 (workloads and old-mode pipeline results from the Task 2 run; the pipeline was not tuned on them) and BUG-001 (no-regression check).
- Rule: after this commit only **bugs in the implementation** may be fixed. The algorithm parameters below are fixed now. If results on the tuning set look poor they are reported as they are, not re-tuned. At most 3 implementation-fix attempts, then PARTIAL.

## Improvements (both behind a flag; the default keeps today's behaviour bit-for-bit)
Flag names: `NecessityAnalysisConfiguration.http_class_aware` and `LocalizationConfiguration.control_dependence_propagation`; CLI/script flag `--http-class-aware` enables both.

**A. Necessity: generic input mutations + status-class-aware prevention rule.**
1. For every interaction the planner would run trigger isolation on (the "necessary" set from the deletion sweep) that has no caller-supplied `custom_input_mutations`, generate mutation experiments from the
   recorded JSON request body: for each top-level key with an `int` value (booleans excluded), one experiment per neighbour `v-1` (only if `v-1 >= 1`) and `v+1`. At most 4 experiments per interaction, keys in body order.
   No endpoint, field-name or application knowledge is used.
2. Evidence rule: a mutation counts as **preventing** the failure only if the mutated workflow completes with no observed failure (no status >= 400). A mutated run that yields any other failure (4xx or 5xx, different fingerprint) is
   recorded as *not* isolating. (Old rule: only 4xx was excluded, so a different 5xx counted as prevention.) The interaction is TRIGGER-supported if at least one of its mutations prevents the failure.
3. Everything else (deletion sweep, symptom experiment, role hierarchy, the UNCLEAR rule for mutating terminal requests) is unchanged. Consequently an interaction can only become TRIGGER if its body has an integer field; this is a stated limitation.

**B. Localization: control-dependence propagation.**
After Ochiai scoring, for each Python `if`/`elif`/`while` node (within one function), the line of its test expression receives `max(own score, max score among lines of statements directly in the node's body)` (single pass, innermost
nodes first). Only lines already covered (present in the spectrum) are lifted; no new lines are added. Ranking, tie handling and thresholds are otherwise unchanged. AST-only and deterministic.
`else` bodies are not propagated to the test line (a guard is not blamed for its else branch).

## Metrics (computed by code, evaluator-side)
- **Necessity:** per workload: (N1) the ground-truth *trigger interaction* (the step that executes the defect: BUG-001 the failing checkout; BUG-002 the failing add; BUG-003 the checkout i4;
  TB-001 the archive step; TB-002 the reassign step; TB-003 the 5th creation) is labelled TRIGGER: yes/no; (N2) number of TRIGGER labels on interactions that are **not** the ground-truth trigger (false triggers).
  Reported per bug as counts over workloads (TaskBoard: 10 each) or a single workflow (DemoShop).
- **Localization:** (L1) rank interval [lo, hi] of the defect line over all covered lines; (L2) size of the top tie group and whether the defect is in it; (L3) whether the function containing the top-ranked line (and every
  line of the top tie group) contains the defect (`evidence_contains_defect`-style, evaluator-side). BUG-001 uses the benchmark scenario set (2 failing, 5 passing); TaskBoard uses the scenarios in `scripts/taskboard_pipeline.py`.
- **No regression on BUG-001** means all of: defect remains in the top tie group (L2); `hi` of the rank interval grows by at most 1; N1/N2 not worse than old mode. Anything else is reported as a regression.

## Predictions (written before looking at any new-mode result)
- B: raises BUG-002's predicate line into the top tie group (it inherits the consequence lines' score); **no effect on BUG-003** (cross-request defect; no guard relation). On BUG-001 the guard `if` joins the top tie group (tie size +1) or no change.
- A: BUG-002's failing add (integer `product_id`) becomes TRIGGER (a neighbour product succeeds); BUG-003's failing add also becomes TRIGGER, which is a **false trigger** (the ground-truth trigger is the earlier checkout); TB-001 (archive has no body) and TB-003
  (create task has no integer field) get no mutation and stay as before; TB-002's reassign mutations keep failing, so no trigger is isolated. I expect A to be at best weakly positive and to introduce false triggers; this is registered so that a null or negative result is not a surprise.

## Reporting
`storage/research/http_class_improvement/summary.md` and `summary.json`: old vs new tables for every set, including regressions and no-change cells; descriptive only (counts, no p-values: N is 1 per DemoShop bug, 10 workloads per TaskBoard bug but one localization per bug).
