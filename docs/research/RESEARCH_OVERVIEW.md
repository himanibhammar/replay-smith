# ReplaySmith: Research Overview

**Document ID:** RES-001  
**Status:** Working Research Specification  
**Current Phase:** Phase 1 Foundation & Literature Formalization  

---

## 1. Executive Summary and Research Thesis

The central thesis of **ReplaySmith** is that:
> *Stateful API failure recordings can be systematically minimized, causally decomposed into trigger versus prerequisite state, and synthesized into reliable regression tests through dependency-informed delta debugging, dynamic runtime rebinding, and counterfactual database state injection.*

Modern software engineering heavily relies on recording tools (browser network tabs, HAR exports, reverse proxies) to capture unexpected production and staging incidents. However, these recordings are noisy, large, and tightly coupled to ephemeral runtime tokens. Developers spend hours manually isolating the minimal request sequence that repros the bug, determining which steps are prerequisites versus triggers, and translating the findings into CI-ready automated tests.

ReplaySmith addresses this problem as a foundational research inquiry, unifying program analysis, automated test generation, and state-aware minimization.

---

## 2. Core Research Pillars

```
+---------------------------------------------------------------------------------+
|                                 REPLAYSMITH                                     |
+---------------------------------------------------------------------------------+
          │                                                       │
          ▼                                                       ▼
+─────────────────────────────────+     +─────────────────────────────────────────+
|           PILLAR 1:             |     |                PILLAR 2:                |
|           ReplayDD              |     |              Necessity Map              |
| State-Aware Workflow Reduction  |     |   Counterfactual Causal Decomposition   |
+─────────────────────────────────+     +─────────────────────────────────────────+
          │                                                       │
          ▼                                                       ▼
+─────────────────────────────────+     +─────────────────────────────────────────+
|           PILLAR 3:             |     |                PILLAR 4:                |
|     Regression Test Synthesis   |     |      Spectrum-Based Localization        |
|    & Expected-Behavior Oracle   |     |      & Validated Candidate Repair       |
+─────────────────────────────────+     +─────────────────────────────────────────+
```

### Pillar 1: ReplayDD (Dependency-Informed & Rebinding-Aware Reducer)
- Adapts delta debugging to stateful API workflows where requests cannot be treated as independent items.
- Leverages a three-tier dependency graph (value flow, protocol heuristics, internal database read/write tracking) to prune irrelevant search spaces.
- Employs dynamic value rebinding to continuously substitute fresh session tokens, primary keys, and transaction identifiers generated during replay.
- Guarantees **1-minimality** over defined atomic removal groups under the tested environment and reset assumptions.

### Pillar 2: The Necessity Map & Counterfactual State Analysis
- Solves the ambiguity of request retention: Does a request remain in the minimized workflow because its execution triggers the bug, or merely because it seeds necessary database state?
- Uses counterfactual state injection in white-box environments to replace the execution of setup requests with direct database updates.
- Categorizes each step into a rigorous taxonomy: **Trigger**, **Setup**, **Noise**, **Symptom**, or **Unclear**.
- Identifies and evaluates a **Passing Look-Alike** workflow to establish clear behavioural boundaries.

### Pillar 3: Regression Test Synthesis & The Oracle Problem
- Transforms ephemeral replay evidence into permanent, portable software artifacts.
- Synthesizes declarative JSON workflow specifications and executable `pytest` test suites.
- Formally resolves the expected-behaviour oracle problem through a prioritized hierarchy: user-specified assertions, API contracts, fixed-version differential assertions, and validated candidate invariants.

### Pillar 4: Fault Localization & Multi-Stage Patch Validation
- Leverages statement-level coverage traces of the minimized failing workflow alongside passing executions (e.g. passing look-alikes or baseline test suites) to compute spectrum-based fault localization (SBFL) suspiciousness rankings using the Ochiai metric.
- Implements deterministic tie-breaking hierarchy (`-score`, `-ef`, `ep`, `file_path`, `line_number`) and path-traversal-defended source context extraction.
- Enforces evidence sufficiency checks (requiring both passing and failing executions) and multi-revision consistency checks before ranking.
- Verified on DemoShop BUG-001 achieving Rank 1 / MRR 1.0000 on the root discount arithmetic defect.
- Feeds minimized context, localization rankings, and Necessity Maps to code repair modules (planned Prompt 11).

---

## 3. Epistemic Status and Integrity Guidelines

To preserve academic and engineering rigor throughout development, ReplaySmith documentation and reporting strictly enforce the following distinctions:

| Classification | Definition | Application in ReplaySmith |
|---|---|---|
| **Confirmed Decision** | Architecturally fixed and verified baseline choice. | Non-root Docker execution, FastAPI control plane, GitHub App token broker, 1-minimality objective. |
| **Proposed Contribution** | Novel algorithmic or system design introduced by this research. | ReplayDD algorithm, Necessity Map counterfactual state injection, dynamic rebinding graph. |
| **Research Hypothesis** | Theoretical claim requiring experimental substantiation against baselines. | "ReplayDD reduces replay count by >40% compared to classical ddmin with rebinding." |
| **Planned Functionality** | Feature scheduled for implementation in a future development phase. | Automated patch synthesis, GraphQL scenario adapter, full multi-framework support. |
| **Unimplemented / Out of Scope** | Explicitly acknowledged system limitations and deferred capabilities. | Distributed microservice race condition debugging, gRPC protocol support, unverified auto-merging. |

> [!IMPORTANT]
> ReplaySmith never invents experimental results, never reports simulated outcomes as measured facts, and never claims an automated patch is correct without passing all empirical validation gates.
