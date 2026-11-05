# ReplaySmith: Architectural Decisions Record (ADR)

**Document ID:** DEC-001  
**Status:** Confirmed Architectural Decisions  
**Current Phase:** Phase 1 Foundation Setup  

---

## 1. Context and Scope

This document formally records the fundamental architectural, operational, and algorithmic design decisions for the ReplaySmith platform. These decisions govern both the research foundation and the production engineering implementation.

---

## 2. Architectural Decisions

### ADR-01: Multi-Modal Ingestion Methods
- **Decision:** ReplaySmith supports three primary input modalities:
  1. **Deployed Application URL**: For guided browser capture using Playwright or authorized black-box/gray-box observation.
  2. **GitHub Repository**: For white-box local containerized execution, ground-truth database tracing, test harness generation, fault localization, and pull-request delivery.
  3. **HAR File Upload**: For offline ingestion of pre-recorded network sessions from developer tools, QA runs, or synthetic proxies.
- **Rationale:** Ensures the platform accommodates both interactive bug investigation (developer reproducing an issue) and asynchronous issue reporting (ingesting a recorded HAR from a remote tester).
- **Status:** Confirmed.

---

### ADR-02: Isolated Application Execution Architecture
- **Decision:** Target applications under investigation must be executed in isolated environments:
  - Single-container applications run in non-root Docker containers.
  - Multi-service applications (API + Database + Cache) run under isolated Docker Compose configurations.
  - Architecture is designed for future extension to Kubernetes / microVM sandboxes for multi-tenant scalability where justified.
- **Rationale:** Prevents untrusted target code from executing with host privileges or interfering with platform services.
- **Status:** Confirmed.

---

### ADR-03: Multi-Scheme Authentication & Credential Redaction
- **Decision:** Support diverse web authentication schemes while enforcing strict redaction:
  - Browser-based session authentication (cookies, session IDs).
  - Token-based authentication (JWTs, Bearer headers, API keys).
  - Configurable authentication hooks to inject fresh, scoped test credentials during replay.
  - Automatic cryptographic pseudonymization: volatile credentials in traces are replaced with consistent pseudo-tokens (e.g., `TOKEN_REF_<hash>`) to preserve value-flow graphs without persisting real secrets.
- **Rationale:** Modern applications use heterogeneous auth mechanisms; failure to re-authenticate or rebind credentials invalidates replay immediately.
- **Status:** Confirmed.

---

### ADR-04: Hybrid Execution Autonomy
- **Decision:** Implement a hybrid autonomy model:
  - **Autonomous Operations:** Workflow parsing, baseline replay, dependency graph inference, ReplayDD minimization, Necessity Map counterfactual state injection, test synthesis, and fault localization run autonomously within bounded computational budgets.
  - **Human Review & Approval Required:** Creating remote Git branches, modifying CI workflows, submitting pull requests, and triggering state-changing operations against external environments require explicit human authorization.
- **Rationale:** Protects production codebases and external infrastructure from unintended automated actions while removing manual toil from analysis.
- **Status:** Confirmed.

---

### ADR-05: Comprehensive Failure Categorization
- **Decision:** The analysis engine classifies failures into six distinct categories:
  1. **Runtime Exceptions:** Unhandled server crashes (HTTP 5xx, stack traces, unhandled rejections).
  2. **Functional Violations:** Expected-behavior oracle mismatches, schema/contract non-compliance.
  3. **State-Related Deficiencies:** Missing preconditions, database concurrency conflicts, race conditions.
  4. **Authentication / Authorization Failures:** Expired sessions, permission denials, invalid tokens.
  5. **Performance Degradation:** Timeouts, unacceptably high latencies.
  6. **Integration / External Failures:** Upstream dependency timeouts, third-party API rejections.
- **Rationale:** Differentiating failure categories prevents the reducer from minimizing toward unrelated infrastructure errors (failure slippage).
- **Status:** Confirmed.

---

### ADR-06: Dual-Mode Verified Code Repair
- **Decision:** Code repair is provided as an optional downstream stage with two operating modes:
  1. **Automatic Repair:** Generates candidate patches using localized context and verifies them through multi-gate automated test validation.
  2. **Developer-Approved Repair:** Presents candidate diffs and verification scorecards to developers for review prior to branch creation.
  - Both modes strictly require empirical verification: running generated regression tests, original test suites, build gates, and stability checks. Unvalidated AI patches are never delivered.
- **Rationale:** Ensures AI-suggested code fixes maintain software reliability and prevent silent regressions.
- **Status:** Confirmed.

---

### ADR-07: Least-Privilege GitHub CI/CD Integration
- **Decision:** Interface with GitHub via a registered GitHub App:
  - Scoped repository permissions (contents, pull requests, checks).
  - Short-lived installation access tokens (1-hour expiration) generated via Control Plane broker.
  - Automatic PR generation containing:
    - Detailed incident analysis.
    - Minimized declarative workflow (`workflow.json`).
    - Synthesized `pytest` regression and control tests.
    - Necessity Map causal explanation.
    - Optional verified code patch.
  - **Strict Policy:** ReplaySmith will **never** automatically merge a pull request or push directly to protected default branches.
- **Rationale:** Aligns with enterprise DevSecOps standards and keeps repository maintainers in full control of their codebase.
- **Status:** Confirmed.

---

### ADR-08: Core Research Components
- **Decision:** The core scientific research contribution is formalized into seven interrelated components:
  1. **ReplayDD:** Dependency-informed, rebinding-aware 1-minimal workflow reducer.
  2. **Necessity Map:** Counterfactual state-injection technique separating Triggers from Setup.
  3. **Dynamic Dependency Inference:** Three-tier graph model combining differential value flow, HTTP semantics, and internal database read/write tracking.
  4. **Dynamic Value Rebinding:** Runtime substitution of ephemeral tokens and identifiers.
  5. **Regression Test Synthesis:** Automated extraction of portable pytest and declarative test suites with oracle verification.
  6. **Spectrum-Based Fault Localization:** Contrastive coverage analysis between minimized failing and passing look-alike workflows.
  7. **Empirically Verified Code Repair:** Multi-stage validation of candidate code repairs against test suites.
- **Rationale:** Defines the academic boundary and innovation core of the ReplaySmith research program.
- **Status:** Confirmed.
