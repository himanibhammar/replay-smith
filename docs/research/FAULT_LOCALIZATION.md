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
7. **EXAM Score**:
   $$\text{EXAM}_{expected} = \frac{r_{expected}}{\text{Evaluation Denominator}} \times 100\%$$
   $$\text{EXAM}_{conservative} = \frac{r_{max}}{\text{Evaluation Denominator}} \times 100\%$$
   Where the evaluation denominator is the count of eligible executable statements within the target scope.

---

## 5. Evidence Calibration & Scientific Integrity

A central research commitment of ReplaySmith is to avoid fabricating artificially confident rankings when evidence is structurally flawed or insufficient:

### 5.1 Strict Single-Revision Enforcement
Line numbers are only semantically meaningful within the **identical source code revision**. When test executions span multiple Git commits or Docker image builds:
- ReplaySmith identifies the dominant revision from failing executions.
- Incompatible executions from disparate revisions are **automatically excluded** from the Ochiai spectrum.
- Any cross-revision analysis is performed as comparative diff mapping ([`RevisionComparator`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/localization/analysis/revision_comparator.py)), never by silently conflating line numbers across revisions.

### 5.2 Calibrated Evidence Quality Rubric
ReplaySmith separates total execution counts from distinct test cases and distinct failure scenarios:
- **`HIGH`**: $\ge 2$ distinct failing scenarios ($N_{fail\_scenarios} \ge 2$), $\ge 3$ distinct passing test scenarios, single revision, and zero partial coverage extractions.
  *Rationale*: Multiple distinct failure scenarios provide diversity to decouple execution paths, while passing tests provide contrast.
- **`MEDIUM`**: Single failing scenario ($N_{fail\_scenarios} = 1$) with strong passing contrast ($\ge 2$ passing tests) on a single revision.
  *Rationale*: Actionable, but mathematically bounded because statements in the executed failure slice cannot be decoupled.
- **`LOW`**: Disparate revisions, partial coverage extractions, or sparse test counts.
- **`INSUFFICIENT`**: $N_f = 0$ or $N_p = 0$.

### 5.3 Test Diversity Metric
The engine evaluates execution diversity across distinct test names and categories:

$$\text{DiversityScore} = \min\left(1.0, \, \frac{|\text{Unique Test Names}|}{N} \cdot 0.7 + \frac{|\text{Unique Test Types}|}{3} \cdot 0.3\right)$$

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
