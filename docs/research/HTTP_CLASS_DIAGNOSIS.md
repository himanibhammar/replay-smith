# Why the Necessity Map and localization fail on HTTP-class defects (BUG-002 / BUG-003): diagnosis

Written 2026-12-18, **before** any improvement was designed or evaluated. Evidence is from stored 27D pipeline results, code reading with line references,
and one new measurement (`scripts/http_class_diagnosis.py` -> `storage/research/http_class_improvement/diagnosis_spectra.json`, tuning bugs only).
Statements below are limited to what that evidence demonstrates; open questions are listed at the end.

## Part A. Necessity Map: why no TRIGGER is ever produced

**Finding A1 (demonstrated). The TRIGGER branch cannot fire in the way the pipeline runs the stage, on any bug, including BUG-001. This is not specific to HTTP-class failures.**

1. A TRIGGER label requires `EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE` (`necessity/analysis/role_classifier.py:145-147`).
2. That evidence only comes from trigger-isolation experiments. The planner runs one only if the *caller* supplied mutations for the interaction:
   `mutations = self.config.custom_input_mutations.get(iid)` / `if mutations:` (`necessity/experiments/experiment_planner.py:144-145`). Nothing in the engine generates mutations.
3. The pipeline runner configures the stage "default config; no hand-written state injections or mutations" (`validation/pipeline_runner.py:79`), so `custom_input_mutations` is empty.
4. The stored experiment counts match exactly baseline + one deletion per interaction + one symptom experiment, i.e. zero trigger-isolation experiments:

| bug | interactions | stored experiments | = 1 baseline + n deletions + 1 symptom |
|---|---|---|---|
| BUG-001 | 9 | 11 | 1 + 9 + 1 |
| BUG-002 | 5 | 7 | 1 + 5 + 1 |
| BUG-003 | 7 | 9 | 1 + 7 + 1 |

   State-injection experiments are also disabled in that configuration (`enable_state_injection=False`), so SETUP labels come only from the weaker
   "deletion loses the failure" fallback score (`evidence_collector.py`, DELETION_FAILURE_LOST supports SETUP and TRIGGER both at weight 0.50).

**Finding A2 (demonstrated). The terminal failing request is labelled UNCLEAR by design when it is a mutating method.**
`role_classifier.py:150-157`: if symptom-isolation shows the failure at the endpoint and the method is POST/PUT/PATCH/DELETE, the primary role is `UNCLEAR` with SYMPTOM as secondary
("epistemic ambiguity"). BUG-002's failing request is `POST /cart/items` (i4 -> UNCLEAR) and BUG-003's is `POST /cart/items` (i6 -> UNCLEAR): both match the stored roles.

**Finding A3 (demonstrated by code, effect not yet measured). The evidence collector discards client-error outcomes of a mutated run.**
`evidence_collector.py:238-257`: if the mutated run does not reproduce H* and returns any 4xx, it is recorded as `INPUT_MUTATION_PRESERVES_FAILURE ... CONTRADICTS TRIGGER`
("invalid alternative input"). For a 4xx-class defect almost any careless mutation yields another 4xx (validation error, 404 for a changed id), so even if mutations were supplied
the stage would tend to contradict the trigger instead of supporting it. A mutation only isolates the trigger when the whole workflow then succeeds.

**Consequence.** Adding BUG-002/003-specific rules would be wrong: the stage needs a generic source of input mutations and a status-class-aware prevention rule. Whether
the labels then match ground truth is an empirical question (BUG-003's failing request is the *symptom*; its defect executes at checkout, i4).

## Part B. Localization: why Ochiai does not isolate the defect

Setup (unchanged from 27D): 2 failing scenarios, 6 passing scenarios, statement coverage of the buggy app, Ochiai; 261 distinct lines covered in the services and API modules.

| bug | defect line | ef | ep | Ochiai | rank among all covered lines | top-ranked lines (ef, ep, score) |
|---|---|---|---|---|---|---|
| BUG-002 | `cart_service.py:78` (the stock predicate) | 2 | 4 | 0.577 | 19 | `cart_service.py:79,80,82` (2, 1, 0.816) |
| BUG-003 | `checkout_service.py:188` (stock written at checkout) | 2 | 3 | 0.632 | 74 | `cart_service.py:79,80,82` (2, 0, 1.000) |

(The 27D report gave rank interval 5-17 for BUG-002 under its file filter; the 19 here counts all covered lines including API modules. Both say: not top.)

**Finding B1 (demonstrated, BUG-002). A predicate defect is executed by passing runs too; its consequence is what the spectrum isolates.**
Line 78 (the comparison) runs in every scenario that adds an item to a cart: ef = 2 of 2 failing but ep = 4 of 6 passing. The statements that run only when the comparison is true
(79, 80, 82: building and raising the 400) are covered by both failing scenarios and a single passing scenario (`overask`, a correct rejection), so they score higher (0.816 vs 0.577).
Spectrum-based localization ranks the *effect* of a wrong predicate above the predicate. The defect line is in a 13-way tie group at a lower score, adjacent to the top.

**Finding B2 (demonstrated, BUG-003). The failure site and the defect site are in different requests and different files.**
The failing 400 is raised in `cart_service.py:79-82` (ef = 2, ep = 0, score 1.0: lines only the failure executes). The defect is the stock write at checkout (`checkout_service.py:188`), executed by both
failing scenarios *and* by three passing scenarios that also check out (ep = 3), so it scores 0.632 and is ranked 74th. Coverage records *what ran*, not which earlier request corrupted the state that
the failing request reads; no coverage-only ranking can recover that.

**Finding B3 (consequence for evidence).** For BUG-002 the top-ranked line is adjacent to the defect inside the same function (`add_item_to_cart`), so a C1 package that names the top line contains the
defective *function*. For BUG-003 it names the wrong file (the symptom site). This matches the evidence-validity table (27D: BUG-002 `evidence_contains_defect=true`, BUG-003 `false`).

## What the evidence does NOT show (open questions)
- It does not show that the `custom_input_mutations`-less default is a deliberate design; it may simply be unfinished.
- It does not show the labels would be correct once mutations exist (that is what the evaluation measures).
- Only two failing and six passing scenarios were used; more scenarios might change the scores, but B1 and B2 are structural (which lines run in which tests), not sampling noise.
- A call-stack-proximity weighting (one of the candidate ideas) would move weight *toward the failing handler* and therefore *away* from BUG-003's defect (B2); the diagnosis argues against it.
- Request-level state diffing (a DB snapshot around each request) would address B2 and BUG-003's Necessity labels, but needs target-side instrumentation; it is out of scope here and is listed as future work.

## Improvements the diagnosis supports (to be pre-registered)
1. **Necessity (A1, A3): generic, deterministic input mutations plus a status-class-aware prevention rule.** Generate single-field neighbour mutations of integer/id fields of each necessary interaction's request;
   count a mutation as preventing the failure only when the mutated workflow completes without any >= 400 response. No endpoint names, no bug knowledge.
2. **Localization (B1): control-dependence propagation.** A statement guarding a block whose statements are failure-biased inherits the block's score, so a predicate is ranked with its own consequences
   (standard predicate/branch reasoning; deterministic; AST-only).
B2 has no coverage-only remedy; the plan is to state that plainly rather than force an improvement.
