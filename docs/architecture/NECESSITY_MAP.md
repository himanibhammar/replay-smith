# Necessity Map: Counterfactual Interaction Role Classification

## 1. System Overview

**Necessity Map** is the causal and functional analysis subsystem of ReplaySmith. While **ReplayDD** determines *what* subset of interactions can be retained while preserving a target defect ($1$-minimality), **Necessity Map** investigates *why* each interaction matters and *how* it causally relates to the defect.

In modern multi-step web and microservice architectures, deleting an HTTP interaction and observing that a defect disappears does **not** prove that the interaction triggered the defect. Deleting authentication breaks authorization prerequisites; deleting cart creation breaks session identifiers; deleting resource setup violates state prerequisites.

Necessity Map replaces deletion heuristics with **controlled counterfactual interventions**, experimentally isolating:
1. Which interaction activates the defect (`TRIGGER`).
2. Which interactions establish prerequisite state (`SETUP`).
3. Which interactions are completely unnecessary (`NOISE`).
4. Which interaction merely surfaces the error (`SYMPTOM`).
5. Which interactions remain ambiguous or undetermined (`UNCLEAR`).

---

## 2. Theoretical Foundation & Role Taxonomy

Given a failing HTTP workflow $W = \langle i_0, i_1, \dots, i_{n-1} \rangle$ reproducing target failure fingerprint $H^*$:

```
                      +-----------------------------------+
                      |   Interaction Role Taxonomy       |
                      +-----------------------------------+
                                        |
         +----------------+-------------+-------------+---------------+
         |                |             |             |               |
     [TRIGGER]         [SETUP]       [NOISE]      [SYMPTOM]       [UNCLEAR]
    Direct Causal    Prerequisite  Unnecessary   Observation     Ambiguous /
     Activation         State         Trace       Site Only     Contradictory
```

### 2.1 The Five Interaction Roles

| Role | Formal Definition | Empirical Proof Criteria |
| :--- | :--- | :--- |
| `TRIGGER` | The interaction that directly introduces or supplies the parameter activating the faulty logic. | Mutating target input parameters while retaining all prerequisite state prevents the defect ($H^* \to \text{Success}$ or different outcome), while reintroducing original inputs restores $H^*$. Alternative input must be valid and applicable. |
| `SETUP` | An interaction that establishes necessary application state, entities, or session credentials. | Deleting the request breaks the workflow. Direct state injection (e.g. injecting auth tokens or pre-seeding database records) restoring $H^*$ yields `CONFIRMED` status; failure-path necessity without direct state injection yields `PROVISIONAL` status (confidence $\le 0.65$). |
| `NOISE` | An extraneous interaction whose omission has no causal impact on the defect. | Single-interaction deletion preserves the exact failure fingerprint $H^*$, or substitution with a no-op/cached response preserves $H^*$. |
| `SYMPTOM` | An interaction that purely observes or surfaces a pre-existing server-side defect. | Omitting this step prevents observing the client-side error, and server-side state verification confirms the fault pre-existed before the request was dispatched (e.g. a read-only query like `GET /order/{id}`). |
| `UNCLEAR` | An interaction whose causal role exhibits epistemic ambiguity, contradiction, or incomplete evidence. | Experimental results contradict one another, an interaction couples defect calculation with symptom observation (e.g. `POST /checkout`), state injection was unverified, or baseline reproduction failed. |

> [!IMPORTANT]
> **Defect Execution Site vs. Pure Observation Point**:
> When a failure occurs during a transactional or state-modifying request (e.g., `POST /checkout`), that interaction is the **defect execution site** where internal business calculations are performed and ledger constraints are checked. It is not merely a passive `SYMPTOM` probe. Because HTTP interfaces cannot decouple executing the calculation from receiving the error response, the interaction exhibits causal ambiguity and is classified as `UNCLEAR` (with secondary role `SYMPTOM` and status `INCONCLUSIVE`). Honest epistemic uncertainty is a core scientific property of Necessity Map.

---

## 3. Counterfactual Experimental Framework

To classify each interaction without domain-specific hardcoding, the engine plans and executes a campaign of targeted counterfactual experiments:

```mermaid
flowchart TD
    A["Baseline Reproduction Check (H*)"] --> B{"H* Reproduced?"}
    B -- No --> C["Abort: Non-Deterministic Environment"]
    B -- Yes --> D["Phase 1: Single-Deletion Sweep"]
    
    D --> E{"Deletion Preserves H*?"}
    E -- Yes --> F["Candidate Role: NOISE"]
    E -- No --> G["Candidate Role: Necessary (SETUP / TRIGGER / SYMPTOM)"]
    
    F --> H["Phase 2: Substitution Experiment"]
    H --> I["Confirmed NOISE"]
    
    G --> J["Phase 3: State Injection Experiment"]
    J --> K{"State Injection Restores H*?"}
    K -- Yes --> L["Confirmed SETUP (Request Bypassed)"]
    K -- No --> M["Phase 4: Trigger Isolation (Input Mutations)"]
    
    M --> N{"Mutation Prevents H*?"}
    N -- Yes --> O["Confirmed TRIGGER (Input-Sensitive)"]
    N -- No --> P["Phase 5: Symptom Evaluation at Terminal Site"]
    P --> Q{"Terminal Request Type?"}
    Q -- "Pure Query (GET/HEAD)" --> R["Confirmed SYMPTOM (Passive Observation)"]
    Q -- "Transactional (POST/PUT)" --> S["UNCLEAR (Defect Execution Site Ambiguity)"]
```

### 3.1 Intervention Types

1. **Baseline Reproduction (`BASELINE_REPRODUCTION`)**:
   Replays the unmodified workflow on a clean slate to ensure target failure $H^*$ is active and reproducible.
2. **Single-Interaction Deletion (`SINGLE_DELETION`)**:
   Omits interaction $i_k$ from the sequence $W \setminus \{i_k\}$. If $H^*$ still occurs, $i_k$ is candidate `NOISE`. If $H^*$ is lost, $i_k$ is necessary for failure manifestation.
3. **State Injection (`STATE_INJECTION`)**:
   Bypasses interaction $i_k$ while injecting its resulting state effect directly into the runtime environment (e.g. injecting Bearer tokens into request headers, pre-seeding session state). If the remaining workflow reproduces $H^*$, it proves that the HTTP request was purely prerequisite `SETUP`.
4. **Trigger Isolation (`TRIGGER_ISOLATION`)**:
   Retains all prerequisite setup intact, but mutates candidate input parameters of $i_k$ (e.g. changing coupon code `FLAT200` to percentage coupon `WELCOME10`). If input variation eliminates the defect, $i_k$ is certified as `TRIGGER`.
5. **Symptom Identification (`SYMPTOM_IDENTIFICATION`)**:
   Evaluates terminal observation points where HTTP 500 errors surface, verifying whether the underlying corrupt state existed before the call executed.
6. **Substitution (`SUBSTITUTION`)**:
   Replaces interaction $i_k$ with a dummy 200 OK or cached response, verifying that downstream requests do not depend on its execution.

---

## 4. Evidence Aggregation & Confidence Estimation

### 4.1 Evidence Polarity and Weighting

Every completed experiment produces atomic, typed [`EvidenceRecord`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/necessity/models/evidence.py) entries:
- **`SUPPORTS`**: Bolsters a specific role hypothesis (e.g. state injection restoring failure supports `SETUP` with weight 0.95).
- **`CONTRADICTS`**: Refutes a role hypothesis (e.g. state injection restoring failure contradicts `TRIGGER` with weight 0.90 because the request execution itself was not needed).
- **`INCONCLUSIVE`**: Indicates ambiguous execution.

### 4.2 Multi-Evidence Confidence Scoring

The [`ConfidenceScorer`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/necessity/analysis/confidence.py) computes an evidence-derived score $S \in [0.0, 1.0]$ based on:
1. Base score derived from net positive evidence weight.
2. Multi-experiment diversity bonus (+0.05 for 2 experiments, +0.10 for 3+ distinct experiments).
3. Penalty for contradictory evidence (-0.30).
4. **Epistemic Ceilings**:
   - Classifying an interaction as `SETUP` without direct state injection proof caps confidence at `MEDIUM` ($S \le 0.65$), preventing mere deletion loss from masquerading as setup.
   - Classifying an interaction as `TRIGGER` without input mutation proof caps confidence at `MEDIUM` ($S \le 0.65$).
   - A single-deletion experiment preserving $H^*$ achieves `HIGH` confidence for `NOISE` ($S \ge 0.85$).

```
Score S >= 0.85  -->  HIGH Confidence (CONFIRMED)
Score S >= 0.60  -->  MEDIUM Confidence (PROVISIONAL)
Score S >= 0.35  -->  LOW Confidence (INCONCLUSIVE)
Score S <  0.35  -->  VERY_LOW Confidence (INCONCLUSIVE)
```

---

## 5. Architectural Subsystems

```
apps/backend/src/replaysmith/engine/necessity/
├── models/
│   ├── necessity.py            # InteractionRole, ConfidenceLevel, NecessityClassification
│   ├── experiment.py           # ExperimentType, ExperimentValidity, CounterfactualExperiment
│   ├── evidence.py             # EvidenceType, EvidencePolarity, EvidenceRecord
│   ├── report.py               # NecessityAnalysisConfiguration, NecessityMapReport
│   └── __init__.py
├── evidence/
│   ├── evidence_collector.py   # Translates experiments to atomic EvidenceRecords
│   ├── evidence_aggregator.py  # Aggregates scores & detects empirical contradictions
│   ├── evidence_validator.py   # Validates baseline control & evidence stability
│   └── __init__.py
├── experiments/
│   ├── counterfactual_executor.py # Replays candidate workflows with state/mutations
│   ├── deletion_experiment.py     # Executes single deletions
│   ├── state_injection_experiment.py # Executes state bypass injections
│   ├── trigger_isolation_experiment.py # Executes parameter mutations
│   ├── symptom_experiment.py      # Evaluates terminal symptom sites
│   ├── substitution_experiment.py # Evaluates cached/mock substitutions
│   ├── experiment_planner.py      # Orchestrates full multi-phase campaign
│   └── __init__.py
├── analysis/
│   ├── confidence.py           # Computes evidence-derived confidence scores & levels
│   ├── role_classifier.py      # Assigns primary/secondary roles & narratives
│   ├── necessity_analyzer.py   # High-level end-to-end analysis engine
│   └── __init__.py
└── services/
    ├── necessity_service.py    # Integrates storage, oracle execution, and persistence
    └── __init__.py
```

---

## 6. API Endpoints

Necessity Map capabilities are exposed via versioned FastAPI endpoints under `/api/v1`:

### 6.1 `POST /api/v1/workflows/{workflow_id}/necessity/analyze`
Initiates counterfactual necessity analysis on a failing workflow.
- **Request Body**: [`WorkflowNecessityAnalyzeRequest`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/schemas/necessity.py)
  - `target_failure_hash`: Target structural hash $H^*$.
  - `candidate_interaction_ids`: Optional subset of interaction IDs (e.g. from a minimized workflow).
  - `custom_state_injections`: Optional pre-configured state specifications.
  - `custom_input_mutations`: Optional candidate mutation values.
- **Response**: [`APIResponse[NecessityMapReport]`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/necessity/models/report.py)

### 6.2 `GET /api/v1/necessity/{analysis_id}`
Retrieves a complete stored `NecessityMapReport` artifact by unique analysis ID.

### 6.3 `GET /api/v1/necessity/{analysis_id}/report`
Retrieves a formatted structured summary of interaction role classifications, role distribution, and execution metrics.

### 6.4 `GET /api/v1/workflows/{workflow_id}/necessity`
Lists summary descriptors for all prior necessity analyses performed on the specified workflow.

