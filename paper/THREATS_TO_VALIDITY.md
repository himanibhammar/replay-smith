# Threats to validity (internal draft, 2026-12-18)

## Internal validity
- **Seeded defects and authorship.** The same team wrote the applications, the injected defects, the visible tests and the held-out tests. A patch the authors did not
  anticipate may be judged wrongly either way. Wrong patches stored for evaluation were chosen by the authors; the BUG-003 held-out suite was extended after a wrong patch got
  through (documented in `docs/research/PROMPT27B_INDEPENDENT_VALIDATION.md`), which is evidence that held-out coverage is not complete.
- **Circular visible test.** The synthesized regression test is generated from the failing recording, so it reproduces the symptom (and, for HTTP-class bugs, often asserts only a status
  code). It is a necessary but weak check; the held-out suite carries the discriminating load.
- **Pipeline developed against DemoShop.** BUG-001..003 informed design choices. TaskBoard (TB-001..003) was built afterwards and the pipeline was not tuned on it; results there are
  the honest generalization measure. The HTTP-class improvement (if any) was tuned on BUG-002/003 only, with the evaluation set fixed in advance (`PREREG_http_class_improvement.md`).
- **Minimization pre-registration.** A three-workflow pilot (seeds 20260-20262) was run and seen before the pre-registration; it is excluded from the evaluation. ReplayDD pins the
  failing request while ddmin/ProbDD/CDD-lite do not: this advantage is a design confound, declared in advance and not controlled in this study.
- **Detector blind spot.** The failure detector only flags status codes >= 400. TB-001 and TB-002 surface only via integrity-check 500s; a silent wrong-200 defect would not be reproduced at all.
- **Timing.** Wall-clock numbers depend on one machine (Windows, Python 3.13, localhost IPv4 client) and on contention; evaluation counts are the primary measure.

## External validity
- Two small FastAPI applications, six seeded defects, one HTTP style, synthetic workflows. No production traffic, no real incident, no other languages or frameworks.
- One repair model family is planned (not yet run); results would not transfer to other models or to different prompts/tools.

## Construct validity
- "Accepted" = passed inspection, visible checks, the application suite, replay and held-out tests. It is not human-verified correctness.
- `evidence_contains_defect` is computed against our own ground truth at file+function granularity.
- **Leakage scanning** compares agent-visible packages with ground-truth text and flags exact or near-exact overlap. It cannot rule out paraphrased hints or model memorization of public repositories (these apps are authored by us and not public, which reduces but does not remove this).
- The C2 arm injects the true defect location and is diagnostic only; it is not a deployable condition.

## Conclusion validity
- N is small (21 minimization workflows; at most K per bug-arm cell in the ablation). Tests are descriptive; no multiplicity correction is claimed.
- Hosted-model nondeterminism, no controlled temperature, provider rate limits (a 429 is an infrastructure failure, not retried) and price changes (introductory price ends 2026-12-31)
  affect repeatability.
- The Aider agent runs from a host virtual environment (weaker isolation than the Docker validation sandbox); egress is limited to the loopback proxy, which is a proxy-respecting guarantee, not a kernel-level one.

---

## Additions after Prompt 32 (2026-12-19)

**Internal validity**
- **Generator-induced noise pairs may favour pair-aware methods.** The seeded DemoShop workloads contain add/delete cart-item noise pairs that the generator inserts. A method that recognises net-zero create/delete pairs (value-flow v2, cdd_lite with the v2 graph) benefits from a structure the generator itself produced; real traffic need not contain it, and no real recorded session was evaluated.
- **Development data was seen before the final set was frozen.** All 21 DemoShop and 30 TaskBoard development workloads were examined while the methods were designed. The final set (`storage/research/final_test_set`) was generated with fresh seeds and frozen by hash before any method code, and was evaluated once; the development numbers are fits, the final numbers are the test. Several design choices (the live-creator rule, the null-safe synthesis rule) were motivated by traces from development data.
- **cdd_lite is our own re-implementation** inspired by dependency-guided reduction; it is not the published CDD tool and no claim is made about that tool. ProbDD was implemented from the published algorithm description by us, not from the authors' code.
- **TB-001/TB-002 surface as HTTP 500 integrity errors**, because the replay failure detector only recognises status >= 400. Silent wrong-value 200 responses are not detected at all, so the TaskBoard bugs were built to be detectable; a method evaluated on undetectable defects would score zero for every variant.
- **ReplayDD's search is a design confound:** it pins the failing request and partitions into leaves/non-leaves rather than connected components; ddmin-with-pinned-request was added as a control and did not change ddmin's evaluation count (p = 0.49 on development data).
- **Synthesis is evaluated with the v1 ingest.** The synthesizer cannot consume the v2 value graph (unresolved `{{value...}}` placeholders in URLs), so the v2 graph helps minimization but not test synthesis in the current pipeline.

**External validity**
- Two synthetic FastAPI applications written by the authors, six seeded defects, three of one HTTP class. Recorded ids are small sequential integers (the "sequential" regime) or large non-colliding integers (the "opaque" regime); the opaque regime is produced by a recording-time wrapper and uses integers, **not** UUIDs, so UUID-like or hashed ids remain untested.
- The replayed target is always the normal application; real systems with external state, time or randomness would break the determinism these results rely on.

**Construct validity**
- "Dependency-violating candidate" is defined by a static check on declared flows plus an outcome check; both are our definitions. Flow precision is a lower bound because undeclared but genuine flows are counted as false positives.
- The Necessity Map's TRIGGER label is unreachable by construction and the claim is retired (`docs/research/NECESSITY_TRIGGER_DECISION.md`); only ESSENTIAL vs NOISE is claimed, scored against generator roles.

**Conclusion validity**
- N = 8 DemoShop workloads per id regime in the final minimization comparison (a compute decision recorded before the run) and 10 per bug and regime for TaskBoard. P-values are descriptive, uncorrected, and not used for claims. Medians over such small samples can move with one workload.
- Several development-time comparisons were exploratory or post hoc and are marked as such in `docs/research/FLOW_V2_DEV_RESULTS.md`.
