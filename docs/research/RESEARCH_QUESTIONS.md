# ReplaySmith: Research Questions and Hypotheses

**Document ID:** RES-002  
**Status:** Working Research Specification  
**Current Phase:** Phase 1 Foundation & Experimental Formalization  

---

## 1. Overview of Research Inquiries

The evaluation of ReplaySmith is structured around eight foundational research questions (RQs). Each question addresses a distinct theoretical or empirical dimension: reduction efficiency, minimality preservation, causal categorization accuracy, component ablation, test reliability, fault-localization utility, automated repair guidance, and system robustness.

---

## 2. Research Questions and Formal Hypotheses

### RQ1: Reduction Efficiency
> **Question:** Does ReplayDD require significantly fewer replay executions and less elapsed wall-clock time to minimize stateful API workflows compared to established reduction baselines?

- **Null Hypothesis ($H_{0,1}$):** There is no significant difference in total replay executions between ReplayDD and baseline reducers (`ddmin`, ProbDD, CDD) augmented with basic rebinding.
- **Alternative Hypothesis ($H_{1,1}$):** ReplayDD achieves a statistically significant reduction in total replay attempts ($p < 0.01$) by combining backward dependency slicing, probability-guided removal, and invalid-run learning.
- **Key Metrics:** Total replay count, wall-clock reduction time (seconds), cache hit rate, snapshot acceleration speedup.

---

### RQ2: Minimality and Failure Preservation
> **Question:** Does ReplayDD reliably preserve the target failure signature while achieving verified 1-minimal workflows across diverse failure categories?

- **Null Hypothesis ($H_{0,2}$):** ReplayDD experiences failure slippage (converging to an unrelated error) at a rate equivalent to or higher than unconstrained delta debugging.
- **Alternative Hypothesis ($H_{1,2}$):** ReplayDD maintains a failure preservation rate $>95\%$ without failure slippage, while guaranteeing 1-minimality over defined atomic removal groups.
- **Key Metrics:** Reduction ratio ($\frac{|W| - |W'|}{|W|}$), failure preservation rate, failure-slippage incidence, 1-minimality completion rate.

---

### RQ3: Causal Accuracy of the Necessity Map
> **Question:** How accurately does the Necessity Map's counterfactual state-injection technique classify workflow steps into Trigger versus Setup steps when evaluated against ground-truth and expert developer judgment?

- **Null Hypothesis ($H_{0,3}$):** Counterfactual state injection yields classification agreement no better than heuristic rules based solely on HTTP methods (e.g., classifying all POSTs as triggers).
- **Alternative Hypothesis ($H_{1,3}$):** Counterfactual state injection achieves high precision and recall ($>85\%$) in distinguishing direct Triggers from prerequisite Setup steps on benchmarked workflows with known ground truth.
- **Key Metrics:** Classification precision, recall, F1-score for Trigger and Setup labels; rate of unresolved Unclear labels.

---

### RQ4: Component Ablation Contributions
> **Question:** What is the individual contribution of each ReplayDD algorithmic component (backward slicing, probability hints, invalid-run learning, snapshot caching, and database read/write tracking) to overall minimization efficiency and accuracy?

- **Experimental Approach:** Systematically ablate one component at a time:
  1. $A_1$: Without Dynamic Rebinding
  2. $A_2$: Without Backward Dependency Slicing
  3. $A_3$: Without Probability-Guided Candidate Prioritization
  4. $A_4$: Without Invalid-Run Dependency Learning
  5. $A_5$: Without Database Read/Write State Tracking
  6. $A_6$: Without Request Prefix Snapshot Trees
- **Key Metrics:** Delta in total replay attempts, delta in search failures, rate of invalid candidate rejections.

---

### RQ5: Test Stability and Flakiness Invariance
> **Question:** Are regression test suites synthesized by ReplaySmith stable, repeatable, and deterministic across repeated executions in fresh sandbox environments?

- **Null Hypothesis ($H_{0,5}$):** Synthesized tests exhibit non-deterministic pass/fail outcomes across clean environment resets due to uncaptured temporal or randomness dependencies.
- **Alternative Hypothesis ($H_{1,5}$):** ReplaySmith synthesized tests exhibit zero flakiness ($<1\%$ failure variance across $N=50$ repeated runs) when dynamic rebinding and fixture seeding are applied.
- **Key Metrics:** Flakiness score across repeated runs, execution runtime per test, failure detection rate on buggy commits, pass rate on fixed commits.

---

### RQ6: Fault-Localization Utility
> **Question:** Does spectrum-based fault localization (SBFL) computed using the minimized failing workflow and synthesized passing look-alike achieve higher ranking accuracy than localization performed on raw, unminimized failure recordings?

- **Null Hypothesis ($H_{0,6}$):** Localization suspiciousness rankings computed from minimized workflows do not improve Top-1, Top-3, or Top-5 fault localization accuracy over unminimized traces.
- **Alternative Hypothesis ($H_{1,6}$):** Minimizing noise requests and contrasting execution traces with passing look-alikes significantly improves Top-$k$ hit rates and reduces EXAM scores (percentage of code inspected before reaching the fault).
- **Key Metrics:** Top-1, Top-3, Top-5 accuracy, Mean Reciprocal Rank (MRR), EXAM score.

---

### RQ7: Guidance for Automated Code Repair
> **Question:** Does conditioning code-repair models on minimized workflows, failure signatures, and Necessity Maps yield higher repair success rates and lower patch validation failure rates than providing raw failure traces?

- **Null Hypothesis ($H_{0,7}$):** Repair models produce verified patches at identical rates regardless of whether they receive raw traces or ReplaySmith minimized artifacts.
- **Alternative Hypothesis ($H_{1,7}$):** Providing the minimized workflow, exact failure signature, and causal Necessity Map significantly increases the generation of verified patches that pass all validation gates ($p < 0.05$).
- **Key Metrics:** First-attempt compilation rate, test pass rate on generated regression tests, pass rate on existing regression suites, patch validation gate clearance.
- **Empirical Findings (Prompt 11 Benchmark - Mock-Provider Validated Repair):**
  - Patch generation provenance: Evaluated via deterministic benchmark fixture (`MockPatchGenerator`) to validate multi-tier gates; live model APR remains unverified.
  - Synthesized regression test hash stability: 100% verified (`f0a0cd6c...`).
  - Candidate patch application in isolated workspace: 100% clean application (+1 / -27 lines in `checkout_service.py`).
  - Multi-gate validation clearance: Passed all 5 stages (Integrity -> Syntax -> Regression Invariants -> Existing Test Suite -> Behavioral Contrast).
  - Existing suite preservation: 42/42 tests passed (0 regressions).
  - Research repair outcome: `SUCCESS` with explicit tie group limitation notation (15 statements).
- **Empirical Findings (Prompt 12 - Autonomous LLM Repair Agent):**
  - Multi-turn investigation & failure reflection: Agent drives iterative hypothesis formation, AST inspections, Docker-sandboxed testing, and patch refinement.
  - Test tampering defense: Proactively blocks modification of synthesized tests or existing test assertions.
  - Isolation guarantees: Candidate execution performed inside restricted Docker containers with capability dropping (`ALL`), non-root user (`1000:1000`), `no-new-privileges`, and isolated bridge network.
  - Honest status reporting: Live DemoShop benchmark reports `BLOCKED` awaiting active API credentials, avoiding simulated or falsified model outputs.
- **Empirical Findings (Prompt 13 - Evidence-Grounded Multi-Model Framework):**
  - Multi-model provider architecture: Implemented native Gemini integration via official `google-genai` SDK and local Qwen 2.5 Coder integration via Ollama with uniform abstract interface.
  - Repository intelligence: Python AST analysis extracts symbols, call hierarchies, containing classes, and related models; token budget manager ensures high-priority evidence fits within context limits.
  - Evidence-grounded hypotheses: `RepairHypothesis` models explicitly distinguish `OBSERVED_FACT` from `MODEL_HYPOTHESIS`.
  - Independent patch review: Multi-criterion verification evaluates 9 research rules (root-cause resolution, minimality, test bypass prevention, security).
  - Deterministic candidate selection: Rubric ranks patches based on review approval, mandatory regression test pass, existing suite preservation, and code minimality.
  - Controlled research experiments (E1–E4): Standardized configurations isolate contributions of repository awareness, iterative test feedback, independent review, and candidate selection.
  - 14 evaluation metrics: Automated tracking of repair success, minimality, token consumption, cost, and latency.
  - Empirical verification: Probed real Gemini API (detected 403 project permissions/billing requirement, reported `BLOCKED` transparently) and real Ollama server (detected active server on `http://localhost:11434` with missing `qwen2.5-coder:7b-instruct`, reported `BLOCKED` safely without unauthorized downloads). All 61 offline unit/integration tests pass with 100% reliability.

---

### RQ8: System Robustness and Generalization
> **Question:** How robust is the ReplaySmith architecture when subjected to extreme workflow lengths (10 to 500 requests), high dependency densities, noisy environments, and incomplete documentation?

- **Key Metrics:** Graceful degradation curves, timeout and cancellation handling, behavior under incomplete API schemas, performance on third-party real-world HAR files.
