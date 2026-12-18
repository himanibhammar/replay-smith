# Related work: topics to look up (NOT verified, NOT citations)

Nothing in this file is a citation. Each line names a topic and well-known works the author *remembers*; a human must look every one up,
check authors/venue/year/claims, and only then write a BibTeX entry. Do not copy a title from here into the paper unchecked.

| Topic | Works to look up and verify | What the paper needs from it |
|---|---|---|
| Delta debugging | Zeller and Hildebrandt, "Simplifying and isolating failure-inducing input" (ddmin) | Definition of ddmin, 1-minimality, complexity; our baseline follows the classic subsets/complements form |
| Probabilistic delta debugging | Wang et al., ProbDD (ICSE 2021) | The update rule; our `probdd` is an own re-implementation and must be described as such |
| Dependency-aware / coverage-guided reduction | Coverage-guided delta debugging (CDD); hierarchical delta debugging | Our `cdd_lite` is *inspired by*, not the published tool |
| HAR and record-replay for web | HAR 1.2 specification (W3C draft); browser/proxy record-replay tools | Input format and prior replay approaches |
| Spectrum-based fault localization | Ochiai (Abreu et al.); surveys of SBFL (Wong et al.) | Formula, known tie behavior, evaluation metrics (EXAM, MRR) |
| Repair benchmarks | SWE-bench and variants; Defects4J-style benchmarks | How we differ: seeded bugs in small apps, evidence-conditioned arms |
| Agentic coding tools | Aider (the tool and its edit formats) | Version 0.86.2 and flags are frozen in the protocol |
| Overfitting in program repair | Smith et al. on overfitting; Qi et al. on plausible patches; held-out-test practice | Justifies independent held-out validation and the "wrong patch passes visible test" demonstration |
| LLM-based repair | Surveys and empirical studies of LLM program repair | Positioning; what is known about the effect of added context |
| Test generation from recordings | Regression-test synthesis from traces/sessions | Our synthesized visible test is weak and circular; compare honestly |

Verification checklist per entry: (1) the work exists as described; (2) the venue/year is right; (3) it supports the specific sentence it is cited for;
(4) quote nothing verbatim without permission; (5) record the DOI/URL in the .bib entry.
