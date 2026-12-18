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
