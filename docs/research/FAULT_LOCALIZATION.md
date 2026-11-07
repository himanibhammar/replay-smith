# ReplaySmith Fault Localization Engine: Mathematical Formulation & Architecture

## 1. Executive Summary

The **Fault Localization Engine** in ReplaySmith implements an application-independent, spectrum-based fault localization (SBFL) subsystem that automatically pinpoints candidate defect statements in target application source code responsible for a reproduced production failure.

Rather than relying on heuristics or language-specific debuggers, ReplaySmith collects exact runtime line execution coverage across **failing** test executions (derived from minimized counterfactual failure workflows) and a diverse suite of **passing** test executions. By computing the **Ochiai suspiciousness coefficient** with deterministic tie-breaking and rigorous revision comparability validation, the engine produces ranked suspicious statements, accompanied by source code context windows, natural-language explanations, and empirical ground truth evaluation metrics.

---

## 2. Mathematical Formulation: Ochiai Coefficient

For each executable source code statement $s$ evaluated across the compatible test execution suite, we construct the execution spectrum vector $(ef, ep, nf, np)$:

- **$ef(s)$**: Number of **failing** test executions that executed statement $s$.
- **$ep(s)$**: Number of **passing** test executions that executed statement $s$.
- **$nf(s)$**: Number of **failing** test executions that did **not** execute statement $s$.
- **$np(s)$**: Number of **passing** test executions that did **not** execute statement $s$.

The **Ochiai coefficient** for statement $s$ is defined as:

$$
Ochiai(s) = \frac{ef(s)}{\sqrt{\big(ef(s) + nf(s)\big) \cdot \big(ef(s) + ep(s)\big)}}
$$

### Mathematical Properties:
1. **Range**: $Ochiai(s) \in [0.0, 1.0]$.
2. **Zero Denominator Handling**: If $ef(s) = 0$, or if the denominator product is zero, $Ochiai(s) = 0.0$.
3. **Maximal Suspiciousness**: $Ochiai(s) = 1.0$ if and only if statement $s$ is executed in **all** failing executions ($nf(s) = 0$) and in **zero** passing executions ($ep(s) = 0$).
4. **Contrast Discrimination**: Statements executed frequently in passing test executions are systematically penalized via the $(ef + ep)$ term in the denominator.

---

## 3. Deterministic Display Hierarchy vs. Algorithmic Discrimination

In spectrum-based fault localization, statements within the same straight-line basic block share identical execution counts $(ef, ep, nf, np)$, producing identical Ochiai scores. 

### 3.1 Deterministic Display Hierarchy
To guarantee reproducible, stable scientific display across executions, ReplaySmith enforces a deterministic 5-level ordering hierarchy:

1. **Ochiai Suspiciousness Score** ($\downarrow$, descending)
2. **Failing Execution Count $ef$** ($\downarrow$, descending)
3. **Passing Execution Count $ep$** ($\uparrow$, ascending)
4. **Normalized File Path** ($\uparrow$, lexicographical ascending)
5. **1-Based Line Number** ($\uparrow$, numerical ascending)

$$\text{SortKey}(s) = \Big( -Ochiai(s),\, -ef(s),\, ep(s),\, \text{file\_path}(s),\, \text{line\_number}(s) \Big)$$

### 3.2 Methodological Distinction: Display Rank vs. Causal Discrimination
> [!IMPORTANT]
> Secondary tie-breaking keys (such as ascending line number or alphabetical file paths) are **arbitrary display conventions**. They provide zero causal evidence that an earlier line is more buggy than a later line in the same basic block. 
> 
> When multiple statements share the highest suspiciousness score, reporting an unadjusted Top-1 hit or an unadjusted MRR of 1.0000 merely because the defect happens to have a smaller line number represents a methodological artifact. ReplaySmith distinguishes:
> 1. **Deterministic Display Rank ($r_{display}$)**: The arbitrary 1-based index in the deterministically sorted output.
> 2. **Suspiciousness Score Rank ($r_{dense}$)**: The dense rank among distinct suspiciousness score values.
> 3. **Tie-Aware Benchmark Rank**: Calibrated metrics accounting for the entire tied equivalence group.

---

## 4. Tie-Aware Benchmark Evaluation Methodology

To evaluate fault localization rankings against known ground-truth defects without bias, ReplaySmith implements [`TieAwareEvaluator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/localization/analysis/tie_aware_evaluator.py):

### 4.1 Equivalence Groups and Rank Intervals
Statements sharing the same suspiciousness score are grouped into an equivalence class $T$ spanning an inclusive rank interval $[r_{min}, r_{max}]$ of size $|T| = r_{max} - r_{min} + 1$.

### 4.2 Tie-Aware Metric Formulations
1. **Expected Rank ($r_{expected}$)**: The average rank under uniform random inspection within the tied group:
   $$r_{expected} = \frac{r_{min} + r_{max}}{2}$$
2. **Conservative Rank ($r_{conservative}$)**: The worst-case rank in the tied group:
   $$r_{conservative} = r_{max}$$
3. **Optimistic Rank ($r_{optimistic}$)**: The best-case rank in the tied group:
   $$r_{optimistic} = r_{min}$$
4. **Expected Reciprocal Rank ($\text{MRR}_{expected}$)**: The mathematical expectation of reciprocal rank under uniform random ordering within the tied group:
   $$\text{MRR}_{expected} = \frac{1}{|T|} \sum_{r = r_{min}}^{r_{max}} \frac{1}{r}$$
5. **Conservative Reciprocal Rank ($\text{MRR}_{conservative}$)**:
   $$\text{MRR}_{conservative} = \frac{1}{r_{max}}$$
6. **Conservative Top-$K$ Accuracy**:
   $$\text{Top-}K_{conservative} = (r_{max} \le K)$$
   *Note: True ONLY if all statements in the tied group fit within Top-$K$.*
7. **Expected Top-$K$ Probabilities ($P(\text{rank} \le K)$)**:
   For an arbitrary tie group spanning $[r_{min}, r_{max}]$ where the defect is uniformly distributed:
   $$P(\text{rank} \le K) = \begin{cases} 0.0 & \text{if } K < r_{min} \\ 1.0 & \text{if } K \ge r_{max} \\ \frac{K - r_{min} + 1}{r_{max} - r_{min} + 1} & \text{if } r_{min} \le K < r_{max} \end{cases}$$
   For DemoShop BUG-001 ($r_{min} = 1, r_{max} = 15, |T| = 15$):
   - **Expected Top-1 Probability**: $\frac{1 - 1 + 1}{15} = \frac{1}{15} \approx \mathbf{6.67\%}$
   - **Expected Top-3 Probability**: $\frac{3 - 1 + 1}{15} = \frac{3}{15} = \mathbf{20.00\%}$
   - **Expected Top-5 Probability**: $\frac{5 - 1 + 1}{15} = \frac{5}{15} \approx \mathbf{33.33\%}$
8. **EXAM Score**:
   $$\text{EXAM}_{expected} = \frac{r_{expected}}{\text{Evaluation Denominator}} \times 100\%$$
   $$\text{EXAM}_{conservative} = \frac{r_{max}}{\text{Evaluation Denominator}} \times 100\%$$
   Where the evaluation denominator is the count of eligible executable statements within the target scope.

---

## 5. Separation of Evidence Dimensions: Adequacy vs. Discrimination

A critical research principle in ReplaySmith is to decouple execution adequacy from localization discrimination:

> [!IMPORTANT]
> A benchmark suite may have ample test executions, diverse passing contrast, and clean single-revision execution—yielding **HIGH Spectrum Adequacy**.
> However, if the target defect resides in an unbreakable straight-line basic block of 15 statements, those 15 statements execute unconditionally together in every failure and never in passing runs, receiving identical Ochiai scores.
> Describing the overall localization outcome as "HIGH" based purely on execution counts conflates data collection volume with causal localization resolution. ReplaySmith independently reports two orthogonal dimensions without inventing a blended score.

### 5.1 Dimension A: Spectrum Adequacy
Measures whether the collected spectra are suitable and reliable for analysis:
- Execution count ($N_{total}$, $N_{fail}$, $N_{pass}$)
- Distinct failing scenario count ($N_{distinct\_fail} \ge 2$ required for `HIGH`)
- Distinct passing test-case count ($N_{distinct\_pass} \ge 3$ required for `HIGH`)
- Source revision consistency (strict single revision)
- Coverage completeness (zero failed/partial extractions)
- Coverage diversity score

**Spectrum Adequacy Rubric:**
- **`HIGH`**: $\ge 2$ distinct failing scenarios, $\ge 3$ distinct passing test scenarios, single revision, and complete coverage.
- **`MEDIUM`**: 1 failing scenario with strong passing contrast ($\ge 2$ passing tests) on a single revision.
- **`LOW`**: Disparate revisions, partial coverage extractions, or sparse test counts.
- **`INSUFFICIENT`**: $N_f = 0$ or $N_p = 0$.

### 5.2 Dimension B: Localization Discrimination
Measures the ability of the localization output to isolate the defect to a small set of statements:
- Unique suspiciousness score count
- Size of the highest-scoring equivalence group ($|T_{top}|$)
- Whether the known defect is uniquely distinguishable from surrounding statements ($|T| == 1$)
- Tie-aware expected rank ($r_{expected}$) and expected MRR ($\text{MRR}_{expected}$)
- Expected Top-1, Top-3, and Top-5 probabilities ($P(r \le K)$)

**Localization Discrimination Rubric (7 Canonical Cases):**
1. **Case 1: Unique defect at rank 1** ($|T| = 1, r_{min} = 1$):
   - Grade: **`HIGH`**.
   - Defect is uniquely isolated without ties at the top of the spectrum ($P(\text{rank} \le 1) = 100.0\%$).
2. **Case 2: Unique defect below rank 1** ($|T| = 1, r_{min} > 1$):
   - Grade: **`MEDIUM`** (if $r_{min} \le 3$), **`LIMITED`** (if $r_{min} \le 5$), or **`LOW`** (if $r_{min} > 5$).
   - *Rule*: Never awards `HIGH` solely because a score is unique if the defect is not ranked first ($P(\text{rank} \le 1) = 0.0\%$).
3. **Case 3: Small tie group at the top** ($2 \le |T| \le 4, r_{min} = 1$):
   - Grade: **`MEDIUM`**.
   - Defect is bounded to a small cluster of 2–4 statements at the top ($P(\text{rank} \le 1) \ge 25.0\%$, $P(\text{rank} \le 3) \ge 75.0\%$).
4. **Case 4: Small tie group at a lower rank** ($2 \le |T| \le 4, r_{min} > 1$):
   - Grade: **`LIMITED`** (if $r_{max} \le 5$) or **`LOW`** (if $r_{max} > 5$).
   - Tied statements submerged below rank 1 offer bounded discrimination.
5. **Case 5: Large tie group** ($|T| \ge 5$):
   - Grade: **`LIMITED`** (if $5 \le |T| \le 20$ and $r_{min} = 1$; e.g. DemoShop BUG-001 with $|T|=15$) or **`LOW`** (if $|T| > 20$ or $r_{min} > 1$).
   - Reflects straight-line basic block execution where the defect statement cannot be decoupled from adjacent statements via spectrum contrast alone.
6. **Case 6: Defect not present in rankings**:
   - Grade: **`INSUFFICIENT`**.
   - Ground truth defect statement was not executed in failing runs or was filtered out.
7. **Case 7: Inadequate spectra**:
   - Handled orthogonally by Dimension A (Spectrum Adequacy = `INSUFFICIENT` or `LOW`).
   - Dimension B attaches an explicit caution notice: *"Localization rankings and discrimination grades are uncertified due to inadequate execution spectra."*
   - Spectrum Adequacy and Localization Discrimination remain completely independent.

### 5.3 Relationship Between Legacy `evidence_quality` and Independent Dimensions

In persisted reports and JSON benchmark artifacts:
- **`spectrum_adequacy`** (Dimension A) explicitly captures whether the execution spectra are sufficient, diverse, and revision-consistent for analysis.
- **`evidence_quality`** is maintained as a **backward-compatible alias** for `spectrum_adequacy` across the Pydantic data schemas (`EvidenceQualityGrade = SpectrumAdequacyGrade`).
- **`discrimination_grade`** (Dimension B) captures whether the suspiciousness ranking isolates the causal statement from surrounding code.

> [!CAUTION]
> **Semantic Clarification**:
> A rating of `evidence_quality: HIGH` (or `spectrum_adequacy: HIGH`) certifies ONLY that the input test traces are valid, diverse, and suitable for spectrum calculation.
> It does **NOT** mean that the defect was uniquely isolated, nor that localization discrimination is high.
> For DemoShop BUG-001, `evidence_quality` and `spectrum_adequacy` are both `HIGH` (reflecting 2 distinct failing scenarios and 5 passing contrast tests on a single revision), while `discrimination_grade` is explicitly **`LIMITED`** (due to the 15-statement tie).

---

## 6. Coverage Instrumentation Architecture & Limitations

Coverage collection is supported via two adapters:

### 6.1 Remote Container Instrumentation ([`TargetCoverageAdapter`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/localization/collector/execution_adapter.py))
- Authenticates using administrative credentials.
- Calls `/api/v1/admin/coverage/start` and `/api/v1/admin/coverage/stop` with explicit `session_id` tokens.
- Protected by concurrency locks and 60-second automatic session timeouts.
- **Python 3.11 Tracing Implementation**: Native statement tracing via `sys.settrace`, `threading.settrace`, and active frame binding (`sys._current_frames()`).

### 6.2 Known Limitations of Process-Wide Tracing
1. **Concurrency**: `sys.settrace` operates globally within the Python interpreter process. Concurrent requests to the same application process will share recorded statement spectra. Strict sequential execution is required for isolated benchmark measurements.
2. **Async Coroutine Boundary**: While active frame traversal resolves Python 3.11 CTracer coroutine line drops, asynchronous tasks scheduled across separate background worker threads outside the main event loop may require explicit thread attachment.

---

## 5. Subsystem Architecture

```
replaysmith/engine/localization/
├── models.py                     # Domain models (SpectrumLocation, SuspiciousLocation, FaultLocalizationReport)
├── collector/
│   ├── coverage_collector.py     # Path normalizer, third-party filter, coverage data parser
│   └── execution_adapter.py      # TargetCoverageAdapter (HTTP) & LocalCoverageAdapter (in-process/subprocess)
├── analysis/
│   ├── ochiai.py                 # Pure Ochiai formula calculator and deterministic ranker
│   ├── spectrum_builder.py       # Execution spectra aggregator and revision filter
│   ├── evidence_analyzer.py      # Scientific quality grader and diversity scorer
│   └── revision_comparator.py    # Git revision compatibility checker and diff analyzer
├── reporting/
│   └── report_generator.py       # Source code context extractor, natural-language explainer, markdown formatter
└── service/
    └── localization_service.py   # High-level coordinator, benchmark ground truth evaluator, artifact store
```

---

## 6. API Endpoints

The Fault Localization Engine exposes REST endpoints mounted under `/api/v1/localization`:

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/v1/localization/{workflow_id}/analyze` | Execute fault localization on passing/failing execution spectra |
| `GET` | `/api/v1/localization/{localization_id}` | Retrieve complete `FaultLocalizationReport` artifact |
| `GET` | `/api/v1/localization/{localization_id}/report` | Retrieve human-readable GitHub Flavored Markdown report |
| `GET` | `/api/v1/localization/{localization_id}/rankings` | Retrieve ranked list of suspicious source locations |
| `GET` | `/api/v1/localization/{localization_id}/executions` | Retrieve execution evidence audit summary and diversity score |
| `GET` | `/api/v1/localization` | List metadata descriptors of all stored localization reports |
