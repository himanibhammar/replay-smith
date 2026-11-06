# ReplayDD: Dependency-Aware, State-Aware Workflow Minimization

## 1. Overview and Problem Statement

A core research challenge in automated defect analysis is **workflow minimization**: given a failing multi-step execution trace $W = \langle i_0, i_1, \dots, i_{n-1} \rangle$, find a minimal sub-sequence $W^* \subseteq W$ that preserves the identical target software defect.

In static input minimization (such as compiler delta debugging), Zeller's classical $ddmin$ algorithm partitions inputs and evaluates whether subsets reproduce the failure. However, when applied directly to stateful, dynamic HTTP workflows, standard $ddmin$ fails fundamentally due to three domain-specific barriers:

1. **Invalid Candidate Explosion**: Arbitrarily removing requests creates orphan consumers with broken dynamic dependencies (e.g., using an auth token without login, or checking out before cart creation). Naive $ddmin$ wastes up to 80% of its execution budget on candidates doomed to fail before reaching the defect.
2. **Failure Slippage**: A reduced candidate may fail for an unintended reason (e.g., HTTP 401 Unauthorized or 404 Not Found). A naive oracle checking only `exit_code != 0` or `status_code >= 400` incorrectly accepts unrelated failures, diverging from the target bug.
3. **State Contamination**: Without deterministic state resets between candidate replays, database side-effects from previous iterations corrupt candidate outcomes, leading to non-deterministic flakiness.

**ReplayDD** solves these challenges by combining:
- **Dependency-aware candidate grouping** via the `WorkflowValueGraph` producer-consumer closures.
- **Static pre-execution validation** filtering orphan consumers and unreachable target defects.
- **Strict invariant failure fingerprinting** guaranteeing exact defect preservation.
- **Probability-guided candidate ordering** evaluating high-probability noise first.
- **Formal 1-minimality verification** certifying that no single retained interaction can be eliminated.

---

## 2. Mathematical Formalization

Let a workflow $W$ be an ordered sequence of HTTP interactions:
$$W = \langle i_0, i_1, \dots, i_{m-1} \rangle$$
where each interaction $i_k$ pairs a request $r_k$ with an observed response $s_k$.

### 2.1 Candidate Workflows
A candidate workflow $c \subseteq W$ is an ordered sub-sequence retaining a non-empty subset of interaction IDs $I_c \subseteq \{i_0, \dots, i_{m-1}\}$ preserving original relative sequence order:
$$\forall i_a, i_b \in c, \quad \text{index}(i_a, W) < \text{index}(i_b, W) \iff \text{index}(i_a, c) < \text{index}(i_b, c)$$

Every candidate is assigned a deterministic SHA-256 fingerprint:
$$H(c) = \text{SHA-256}\left(\bigoplus_{i \in c} \text{ID}(i)\right)$$

### 2.2 Dynamic Value Dependency Closures
Let $G = (V, E)$ be the `WorkflowValueGraph`, where directed edge $(i_p \to i_c) \in E$ denotes that interaction $i_c$ consumes a dynamic value produced by interaction $i_p$ ($p < c$).

> [!IMPORTANT]
> **Dependency Evidence Discrimination**: ReplayDD distinguishes between *confirmed* dependencies (e.g. session tokens, entity IDs actively bound into template placeholders) and *unconfirmed / ambiguous candidates* (e.g. heuristic substring matches). Only confirmed dependencies establish mandatory producer-consumer constraints in $G$. Unconfirmed candidates and self-dependencies are not treated as hard constraints, ensuring that independent interactions are not artificially locked into the minimized trace.

- **Forward Closure (Transitive Consumers)**:
  $$\text{Consumers}^*(i_p) = \{ i_c \in W \mid i_p \rightsquigarrow i_c \text{ in } G \}$$
- **Backward Closure (Prerequisites)**:
  $$\text{Producers}^*(i_c) = \{ i_p \in W \mid i_p \rightsquigarrow i_c \text{ in } G \}$$

### 2.3 Dependency-Aware Removal Set Expansion
When ReplayDD proposes removing a partition $\Delta \subset W$, it applies forward closure expansion to remove all downstream consumers:
$$\text{CloseRemoval}(\Delta) = \Delta \cup \bigcup_{i \in \Delta} \text{Consumers}^*(i)$$
The complement candidate $\nabla = c \setminus \text{CloseRemoval}(\Delta)$ is therefore guaranteed to be free of orphan consumer references.

---

## 3. Algorithm Specification

ReplayDD implements generalized delta debugging with domain-specific pre-validation, ranking, and verification.

```mermaid
flowchart TD
    Start(["Input: Workflow W, Target Hash H*"]) --> Init["Init: c = W, n = 2, Reset Budget"]
    Init --> BaseCheck{"Evaluate Baseline c"}
    BaseCheck -- "H(c) != H*" --> Abort["Warn: Baseline does not reproduce H*"]
    BaseCheck -- "H(c) == H*" --> PartitionLoop{"n <= |c| and Budget OK?"}
    
    PartitionLoop -- Yes --> Grouping["Partition c into n groups (DependencyGrouper)"]
    Grouping --> TestSubsets["Test Subsets Delta_1 .. Delta_n (Pre-validated & Ranked)"]
    TestSubsets -- "Success: Delta_i preserves H*" --> ReduceSub["c = Delta_i, n = 2"]
    ReduceSub --> PartitionLoop
    
    TestSubsets -- "All Fail" --> TestComplements["Test Complements nabla_i = c \ Delta_i (Closed)"]
    TestComplements -- "Success: nabla_i preserves H*" --> ReduceComp["c = nabla_i, n = max(n-1, 2)"]
    ReduceComp --> PartitionLoop
    
    TestComplements -- "All Fail" --> IncreaseGran["Increase Granularity: n = min(2n, |c|)"]
    IncreaseGran --> PartitionLoop
    
    PartitionLoop -- No --> Verifier["Formal 1-Minimality Verification Pass"]
    Verifier --> Report(["Output: Certified MinimizationReport"])
```

### 3.1 Partition Reduction Phase
At granularity $n$, active interactions $c$ are partitioned into $n$ subsets $\Delta_1, \dots, \Delta_n$:
1. **Subset Testing**: For each $\Delta_i$, if static validation passes, evaluate via execution oracle under clean state reset. If $\Delta_i$ reproduces $H^*$, set $c \leftarrow \Delta_i$, reset $n \leftarrow 2$, and restart.
2. **Complement Testing**: If all subsets fail, test complements $\nabla_i = c \setminus \text{CloseRemoval}(\Delta_i)$. If $\nabla_i$ reproduces $H^*$, set $c \leftarrow \nabla_i$, reduce $n \leftarrow \max(n - 1, 2)$, and restart.
3. **Granularity Increase**: If both fail, increase $n \leftarrow \min(2n, |c|)$. If $n = |c|$, partitioning cannot reduce further.

### 3.2 Probability-Guided Candidate Ordering
Rather than evaluating partitions in arbitrary index order, `CandidateRanker` prioritizes candidates that remove high-probability noise:
- **Leaf Bonus**: Interactions with 0 consumers receive a $+3.0$ noise priority bonus.
- **Centrality Penalty**: Interactions producing values used by $k$ downstream consumers receive a $-1.5 \times k$ priority penalty.
- **Target Defect Protection**: The failing trigger request receives a $-100.0$ penalty (never prioritized for removal).
- **Distance from Trigger**: Requests further upstream from the defect receive priority for early elimination.
- **Idempotent Read Bonus**: Safe `GET` / `HEAD` queries receive a $+1.5$ noise bonus.

### 3.3 Static Candidate Pre-Validation
Before executing expensive replay runs, `CandidateValidator` fast-rejects invalid candidates without consuming budget:
- **Empty Check**: Rejects candidates with 0 interactions.
- **Failure Reachability**: Fast-rejects candidates missing the terminal defect interaction.
- **Dependency Closure**: Fast-rejects candidates with orphan consumers whose required producers are absent.

### 3.4 Strict Invariant Failure Oracle & Slippage Detection
To prevent failure slippage, `CandidateExecutionOracle` compares the structural hash:
$$H_{\text{observed}} = \text{SHA-256}(\text{status} \mid \text{method} \mid \text{path} \mid \text{error\_pattern})$$
Only when $H_{\text{observed}} = H^*$ is the candidate accepted as defect-preserving. Any different hash, different status code, or earlier step failure is classified as `DIFFERENT_FAILURE` (slippage) and rejected.

### 3.5 Formal 1-Minimality Verification
When partitioning terminates, `MinimalityVerifier` tests the deletion of every single retained interaction one at a time:
$$\forall i \in c, \quad \text{test } c \setminus \{i\}$$
If any single-interaction deletion still reproduces $H^*$, the smaller candidate is adopted and the verification loop restarts. The workflow is formally certified 1-minimal if and only if **every** single-interaction removal loses the target defect.

### 3.6 Scoped Evaluation Caching
To prevent candidate cross-contamination across disparate configurations, target environments, or distinct defect signatures, `EvaluationCache` keys are scoped:
$$\text{Key}(c) = \langle H^*, \text{TargetOrigin}, H(c) \rangle$$
This guarantees safe evaluation reuse while maintaining absolute isolation between runs.

---

## 4. Subsystem Layout

```
apps/backend/src/replaysmith/engine/minimization/
├── models/
│   ├── configuration.py      # MinimizationConfiguration
│   ├── candidate.py          # CandidateWorkflow & candidate hashing
│   ├── evaluation.py         # EvaluationOutcome & CandidateEvaluation
│   ├── step.py               # MinimizationStep audit record
│   └── report.py             # MinimizationReport canonical artifact
├── construction/
│   └── candidate_builder.py  # Builds CandidateWorkflow preserving order & provenance
├── oracle/
│   ├── candidate_oracle.py   # CandidateExecutionOracle wrapping ReplayOrchestrator
│   └── slippage_detector.py  # Detects failure slippage and learns doomed patterns
├── dependency/
│   └── dependency_grouper.py # Traverses WorkflowValueGraph for dependency closures
├── validation/
│   └── candidate_validator.py# Static pre-execution checks (reachability, orphan refs)
├── ranking/
│   └── candidate_ranker.py   # Probability-guided noise ranking heuristics
├── algorithm/
│   ├── replaydd_engine.py    # Core ReplayDD algorithm
│   ├── ddmin_engine.py       # Baseline standard ddmin comparator
│   └── minimality_verifier.py# Formal 1-minimality verification pass
├── execution/
│   ├── budget_manager.py     # Evaluation budget & time limit enforcer
│   └── evaluation_cache.py   # Deterministic candidate hash evaluation cache
└── services/
    └── minimization_service.py # Orchestrates end-to-end minimization & artifact storage
```

