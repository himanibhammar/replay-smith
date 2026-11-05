# ReplaySmith: Research Gaps and Literature Review Framework

**Document ID:** RES-003  
**Status:** Working Research Specification & Review Agenda  
**Current Phase:** Phase 1 Foundation & Systematic Literature Review  

---

## 1. Overview and Review Methodology

This document outlines the theoretical context and identified research gaps that motivate ReplaySmith. Rather than asserting unverified claims, these gaps represent **preliminary findings and literature-backed hypotheses** to be systematically verified through comprehensive literature mapping across four primary domains:
1. Delta debugging and test-case reduction.
2. Web API testing and test generation.
3. Record-and-replay systems for distributed/web environments.
4. Spectrum-based fault localization and automated program repair.

---

## 2. Analysis of Existing Literature and Baselines

### 2.1 Classical Delta Debugging (`ddmin`)
- **Foundational Literature:** Zeller (2002) established delta debugging (`ddmin`) as a greedy, divide-and-conquer algorithm to isolate failure-inducing inputs for deterministic, stateless programs (e.g., compiler bug minimization).
- **Identified Gap / Limitation:** `ddmin` relies on the assumption of monotonicity and input independence. In stateful REST API workflows, requests are deeply interdependent: request $B$ requires a resource identifier, authentication token, or session state produced by request $A$. Deleting $A$ causes $B$ to fail with an uninformative 401 Unauthorized or 404 Not Found error rather than testing whether $A$ was causally related to the defect. Naive `ddmin` quickly prunes valid search branches or diverges into failure slippage.

### 2.2 Probabilistic and Counter-Based Reducers (ProbDD, CDD)
- **Foundational Literature:** Advanced reducers such as ProbDD (Groce et al.) and Counter-based Delta Debugging (CDD) introduce probability-guided step selection and counter-based tracking to reduce search complexity.
- **Identified Gap / Limitation:** While these algorithms improve search efficiency on structured data (such as ASTs or syntax trees), they do not model dynamic runtime value flow across client-server network boundaries, nor do they support multi-run differential value rebinding.

### 2.3 Property-Based Testing and REST Shrinkers (Restler, Schemathesis, QuickCheck)
- **Foundational Literature:** Tools like Microsoft RESTler (Atlidakis et al.) and Schemathesis dynamically infer producer-consumer dependencies from OpenAPI schemas to generate and shrink test cases.
- **Identified Gap / Limitation:**
  1. REST shrinkers operate exclusively on synthetically generated test cases; they cannot ingest raw browser recordings, noisy user interactions, or real-world HAR files containing third-party traffic.
  2. They rely strictly on declared API schemas. When dependencies are hidden in server-side database state (e.g., inventory decrements, background worker triggers), schema-based shrinkers remain blind to them.

### 2.4 Record-and-Replay Systems
- **Foundational Literature:** Extensive work exists on deterministic record-and-replay for browser interactions and distributed architectures.
- **Identified Gap / Limitation:** Record-and-replay frameworks focus primarily on high-fidelity playback of entire recordings. They lack mechanisms to minimize the recording into an atomic failure sequence, do not distinguish trigger actions from setup actions, and do not synthesize stand-alone regression tests that can be committed to a project repository.

### 2.5 LLM-Driven Failure Reproduction and Repair
- **Foundational Literature:** Recent work explores Large Language Models (LLMs) for automated bug reproduction and program repair from issue descriptions and crash dumps.
- **Identified Gap / Limitation:** LLMs supplied with raw, unminimized network recordings suffer from severe context degradation, hallucinate dynamic tokens, and frequently fail to produce replayable sequences. Without execution-backed verification, generated patches and repro scripts cannot be trusted.

---

## 3. Formulated Research Gaps

The preliminary review identifies five major open research challenges that ReplaySmith is designed to address:

```
+─────────────────────────────────────────────────────────────────────────────+
|                         IDENTIFIED RESEARCH GAPS                            |
+─────────────────────────────────────────────────────────────────────────────+
  Gap 1: Inadequacy of Stateless Reducers on Multi-Step Stateful API Traces
  Gap 2: Absence of Dynamic Value Extraction & Runtime Rebinding in Reducers
  Gap 3: Blindness to Hidden Server-Side Database Dependencies
  Gap 4: Lack of Causal Step Differentiation (Trigger vs. Setup Prerequisite)
  Gap 5: Disconnect Between Replay Diagnostics and Verifiable CI Regression Tests
+─────────────────────────────────────────────────────────────────────────────+
```

### Gap 1: Inadequacy of Stateless Reducers on Stateful API Traces
Stateless algorithms lack the ability to group requests by user interaction or session boundary, leading to astronomical candidate rejection rates when evaluating API sequences.  
*Hypothesis:* Grouping requests by interaction context and checking dependency closure prior to execution will dramatically improve reduction efficiency.

### Gap 2: Dynamic Value Flow and Runtime Rebinding
Replaying recorded API requests with static literals fails because modern web frameworks enforce short-lived cryptographic tokens, CSRF tokens, and unique primary keys.  
*Hypothesis:* Dynamic value extraction across differential replay runs enables deterministic replay of historical recordings without manual test authoring.

### Gap 3: Uncovering Hidden Server-Side Database Dependencies
Existing API reducers treat web applications as pure black boxes, missing dependencies where request $A$ writes a row that request $B$ reads without returning the identifier to the client.  
*Hypothesis:* Instrumenting database read/write queries during white-box baseline replay provides critical dependency edges that prevent invalid candidate generation.

### Gap 4: Causal Step Differentiation (The Necessity Map)
When a minimized workflow contains three requests (e.g., Login, Add Coupon, Request Invoice), developers cannot determine whether adding the coupon directly triggers the calculation error, or if any coupon state pre-existing in the database would cause the invoice route to fail.  
*Hypothesis:* Counterfactual database state injection can rigorously separate requests whose HTTP execution is required (Triggers) from requests whose side-effects are merely preconditions (Setup).

### Gap 5: Automated Translation into Verifiable CI Regression Tests
Even when an incident is manually diagnosed, converting the finding into a permanent, non-flaky test suite that protects against regression requires substantial manual effort.  
*Hypothesis:* Declarative workflows combined with synthesized framework test wrappers (e.g., pytest) bridge the gap from production failure capture to automated CI/CD gating.

---

## 4. Next Steps for Literature Review

To advance from working hypotheses to a formalized academic literature review:
1. Conduct systematic keyword mapping across IEEE Xplore, ACM Digital Library, and Google Scholar (`delta debugging`, `API workflow reduction`, `fault localization web API`, `counterfactual program analysis`).
2. Document baseline algorithm implementations and establish precise mathematical formulations for comparative evaluation.
3. Publish findings in `docs/research/LITERATURE_REVIEW.md` prior to concluding Phase 11.
