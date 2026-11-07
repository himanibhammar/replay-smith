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

## 3. Deterministic Multi-Level Tie-Breaking Hierarchy

In spectrum-based fault localization, statements within the same straight-line basic block share identical execution counts $(ef, ep, nf, np)$, producing identical Ochiai scores. To guarantee reproducible, stable scientific rankings across executions, ReplaySmith enforces a deterministic 5-level ordering hierarchy:

1. **Ochiai Suspiciousness Score** ($\downarrow$, descending)
2. **Failing Execution Count $ef$** ($\downarrow$, descending)
3. **Passing Execution Count $ep$** ($\uparrow$, ascending)
4. **Normalized File Path** ($\uparrow$, lexicographical ascending)
5. **1-Based Line Number** ($\uparrow$, numerical ascending)

$$\text{SortKey}(s) = \Big( -Ochiai(s),\, -ef(s),\, ep(s),\, \text{file\_path}(s),\, \text{line\_number}(s) \Big)$$

---

## 4. Evidence Comparability & Scientific Integrity

A central research commitment of ReplaySmith is to avoid fabricating artificially confident rankings when evidence is structurally flawed or insufficient:

### 4.1 Strict Single-Revision Enforcement
Line numbers are only semantically meaningful within the **identical source code revision**. When test executions span multiple Git commits or Docker image builds:
- ReplaySmith identifies the dominant revision from failing executions.
- Incompatible executions from disparate revisions are **automatically excluded** from the Ochiai spectrum.
- Any cross-revision analysis is performed as comparative diff mapping (`RevisionComparator`), never by silently conflating line numbers across revisions.

### 4.2 Honesty Under Insufficient Evidence
If $N_f = 0$ (no failing runs) or $N_p = 0$ (no passing runs):
- Ochiai cannot discriminate defect statements.
- Rather than fabricating an arbitrary ranking, the engine explicitly assigns `EvidenceQualityGrade.INSUFFICIENT`, returning diagnostic audit findings to the user and API consumers.

### 4.3 Test Diversity Metric
The engine evaluates passing execution diversity across endpoints and test categories:

$$\text{DiversityScore} = \min\left(1.0, \, \frac{|\text{Unique Test Names}|}{N} \cdot 0.7 + \frac{|\text{Unique Test Types}|}{3} \cdot 0.3\right)$$

Quality grades are assigned scientifically:
- **HIGH**: $N_f \ge 1, N_p \ge 3$, single revision, diversity $\ge 0.6$.
- **MEDIUM**: $N_f \ge 1, N_p \ge 1$, single revision.
- **LOW**: Disparate revisions, partial coverage, or minimal execution counts.
- **INSUFFICIENT**: $N_f = 0$ or $N_p = 0$.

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
