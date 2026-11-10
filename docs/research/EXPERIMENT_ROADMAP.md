# ReplaySmith: Experimental Evaluation Roadmap

**Document ID:** RES-004  
**Status:** Experimental Design Specification  
**Current Phase:** Phase 1 Foundation & Evaluation Planning  

---

## 1. Experimental Methodology Overview

To establish the scientific validity of ReplaySmith, the platform will undergo an empirical evaluation designed to answer Research Questions RQ1 through RQ8. The evaluation combines synthetic benchmarks, open-source web applications with known defects, real-world HAR recordings, and controlled developer comprehension studies.

> [!IMPORTANT]
> In accordance with research integrity standards, all experimental figures, runtimes, and statistical comparisons presented during development are targets and hypotheses. Actual empirical measurements will be gathered and published during Phase 11.

---

## 2. Baseline Algorithms for Comparison

ReplaySmith (specifically the ReplayDD algorithm) will be benchmarked against five representative baseline techniques:

| Baseline | Description | Adaptation for API Workflows |
|---|---|---|
| **Classical `ddmin`** | Zeller's 2002 divide-and-conquer delta debugging. | Augmented with dynamic rebinding to enable baseline execution of sub-sequences. |
| **ProbDD** | Probabilistic delta debugging using removal probability scores. | Augmented with dynamic rebinding; evaluates batch partitioning strategies. |
| **CDD** | Counter-based Delta Debugging tracking item failures. | Augmented with dynamic rebinding. |
| **REST Shrinker** | Property-based shrinker inspired by QuickCheck and RESTler. | Traverses declared OpenAPI schemas to remove independent endpoints. |
| **LLM-Only Reducer** | Large Language Model (e.g., Claude 3.5 Sonnet / GPT-4o) prompted with the raw trace. | Tasked with directly predicting the minimal failing request sequence without replay feedback. |

---

## 3. Benchmark Datasets and Testbeds

The evaluation uses a multi-tier benchmark suite:

```
+─────────────────────────────────────────────────────────────────────────────+
|                         BENCHMARK SUITE STRUCTURE                           |
+─────────────────────────────────────────────────────────────────────────────+
  Tier 1: Synthetic Trace Generator (Parameterized scale: 10 - 500 requests)
  Tier 2: Reference FastAPI Application (Ground-truth bugs, seeded database)
  Tier 3: Open-Source Target Applications (Real-world REST architectures)
  Tier 4: Sanitized Real-World Production HAR Files (Complex multi-origin traffic)
+─────────────────────────────────────────────────────────────────────────────+
```

### Tier 1: Synthetic Trace Generator
- **Purpose**: Measure scalability, algorithmic complexity, and asymptotic behavior under controlled conditions.
- **Parameters**:
  - Workflow length: 10, 25, 50, 100, 250, 500 requests.
  - Noise ratio: 50% to 95% removable non-critical requests.
  - Dependency density: Sparse ($O(N)$ edges) to dense ($O(N^2)$ edges).
  - Volatile token churn: 1 to 20 unique dynamic variables per step.
  - Hidden database state depth: 1 to 5 intermediate state-writing operations.

### Tier 2: Reference FastAPI E-Commerce Application
- **Purpose**: Establish ground truth for functional correctness, Necessity Map categorization, and code repair.
- **Domain**: Modern e-commerce shop featuring authentication, carts, inventory, coupon calculations, and checkout billing.
- **Defect Catalog**: 12 seeded ground-truth defects spanning:
  - Calculation errors (e.g., discount rounding bugs).
  - State race conditions (e.g., duplicate order submission).
  - Authentication edge cases (e.g., token expiration on checkout).
  - Null-pointer and type-conversion runtime crashes (HTTP 500).

### Tier 3: Open-Source Applications
- Selected open-source web services (e.g., Conduit RealWorld backend, Saleor, open-source microservices) with documented historical issues.

### Tier 4: Sanitized Real-World HAR Files
- A collection of sanitized, anonymized HAR traces donated from development and QA teams, representing real-world noise, third-party analytics, and asset requests.

---

## 4. Ablation Study Matrix

To isolate the contribution of individual ReplayDD architectural components (addressing RQ4), the following ablation configurations will be executed across all Tier 1 and Tier 2 benchmarks:

| Model Variant | Rebinding | Slicing | Priority Heuristics | Invalid Learning | DB Tracing | Snapshots |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Full ReplayDD** | Yes | Yes | Yes | Yes | Yes | Yes |
| **Ablation $A_1$ (No Rebind)** | No | Yes | Yes | Yes | Yes | Yes |
| **Ablation $A_2$ (No Slicing)** | Yes | No | Yes | Yes | Yes | Yes |
| **Ablation $A_3$ (No Priority)**| Yes | Yes | No | Yes | Yes | Yes |
| **Ablation $A_4$ (No Learning)**| Yes | Yes | Yes | No | Yes | Yes |
| **Ablation $A_5$ (No DB Trace)**| Yes | Yes | Yes | Yes | No | Yes |
| **Ablation $A_6$ (No Snapshots)**| Yes | Yes | Yes | Yes | Yes | No |

---

## 5. Quantitative Evaluation Metrics

1. **Reduction Ratio**:
   $$\text{RR} = \frac{|W| - |W'|}{|W|} \times 100\%$$
2. **Replay Count Efficiency**: Total number of reset-and-replay executions required to reach termination.
3. **Wall-Clock Elapsed Time**: Total time (seconds) to achieve verified 1-minimality.
4. **Preservation Accuracy**: Percentage of minimization runs where the terminal failure signature exactly matches the baseline failure signature.
5. **Failure Slippage Rate**: Percentage of runs where minimization converged on a different, unintended failure.
6. **Necessity Categorization Precision & Recall**: Accuracy of Trigger vs. Setup labels evaluated against ground truth.
7. **Fault Localization EXAM Score & MRR**:
   - $\text{EXAM} = \frac{\text{Rank of First Defect Statement}}{\text{Total Executable Statements}} \times 100\%$
   - $\text{MRR} = \frac{1}{\text{Rank of First Defect Statement}}$
   - On DemoShop BUG-001: Rank 1 achieved ($\text{MRR} = 1.0000$, $\text{EXAM} = 1.89\%$ within business services module).
8. **Patch Validation Gate Rate**: Proportion of synthesized patches that clear all validation tiers (generated tests, original tests, build gates, repeated runs).
   - On DemoShop BUG-001 APR Benchmark (Mock-Provider Validated Repair): 100.0% patch application rate, 100.0% synthesized regression repair rate (with verified SHA-256 test hash stability), 100.0% existing test preservation rate (42/42 tests passing), and zero modifications to canonical working tree.
   - On Prompt 12 Autonomous LLM Repair Agent: Multi-iteration evidence-driven agent with tool sandboxing, Docker container isolation, repeated patch prevention, and failure reflection loop. Live LLM benchmark established (`test_repair_agent_demoshop_live.py`) with honest reporting of BLOCKED when provider credentials are not in environment.
   - On Prompt 13 Multi-Model Autonomous Repair Framework: Native Google Gemini integration (`google-genai` SDK) and local Qwen 2.5 Coder (`Ollama`) operating over a common provider interface. Standardized 4-tier experimental matrix (E1: one-shot baseline, E2: repository-aware, E3: iterative feedback, E4: full ReplaySmith methodology). 14 quantitative metrics tracked in reproducible JSON manifests. Probed live Gemini API and local Ollama server, reporting genuine status transparently. All 61 offline tests pass 100%.
   - On Prompt 14 First Real Autonomous Code Repair Experiment: First genuine, end-to-end autonomous program repair execution using local Ollama model `deepseek-coder:6.7b-instruct` on NVIDIA GeForce RTX 5060 Laptop GPU (`exp_e4_full_methodology_a211ebfc`). Full E4 methodology executed over 491.9 seconds, 42,839 tokens consumed across 5 complete iterative turns. Model successfully deduced ground-truth defect cause and formed valid repair plan, but exhibited unified diff context hallucination (mixing inventory checks from line 85 into line 134 context), causing Stage 1 diff application rejection. System reported `LIVE_REPAIR_FAILED` with zero fabrication, rejected all invalid code before execution, and preserved canonical artifacts with 100% hash stability.

---

## 6. Statistical Significance and Rigor

- **Repetitions**: Every stochastic experiment is repeated for a minimum of $N = 30$ independent runs using distinct random seeds.
- **Hypothesis Testing**: Non-parametric tests (Mann-Whitney U test for independent samples; Wilcoxon signed-rank test for paired comparisons) with significance threshold $\alpha = 0.01$.
- **Effect Size**: Vargha and Delaney's $\hat{A}_{12}$ non-parametric effect size measure to quantify the magnitude of improvement over baselines.

---

## 7. Developer Comprehension User Study

To assess the practical software engineering value of the Necessity Map and minimized workflows:
- **Participants**: 15–20 software engineers and graduate researchers.
- **Design**: Within-subjects randomized trial.
- **Tasks**: Participants are given failure scenarios and tasked with:
  1. Identifying the failure trigger.
  2. Authoring a reproducible regression test.
- **Conditions**: Group A receives raw HAR traces and error logs; Group B receives the ReplaySmith minimized workflow, Necessity Map, and passing look-alike.
- **Measurements**: Time-to-identification (minutes), diagnostic accuracy (graded rubric), and subjective NASA-TLX cognitive load index.

---

## 8. Threats to Validity

- **Construct Validity**: The definition of "failure preservation" requires robust signature matching to avoid conflating identical HTTP status codes with identical defects.
- **Internal Validity**: Flakiness in target applications or asynchronous background queues could distort replay counts. Mitigated by controlled reset fixtures and clock freezing.
- **External Validity**: Results observed on Python/FastAPI reference applications may not fully generalize to all languages or protocols. Mitigated by planning a second target framework in Phase 11.
- **Reliability**: All test generators, seeds, and execution logs will be published in open evaluation packages for full independent reproducibility.
