# ReplaySmith: System Architecture Overview

**Document ID:** ARCH-001  
**Status:** Confirmed Architecture & Engineering Specification  
**Implementation Stage:** Planned / Under Active Foundation Setup (Phase 1)  

---

## 1. Architectural Philosophy and Core Principles

ReplaySmith is engineered as an **application-independent, research-grade platform** for state-aware API workflow minimization, causal explanation, and verified regression test synthesis. The architecture is governed by five non-negotiable principles:

1. **Application Independence**: Core reduction and inference algorithms must operate over generalized HTTP semantics, dynamic value flows, and observable state transitions without hardcoding domain schemas, routes, or application logic.
2. **Strict Isolation & Defense-in-Depth**: Untrusted target application code, user scripts, and replayed requests must execute inside hardened, disposable sandboxes with zero access to platform credentials or host resources.
3. **Evidence-Driven Analysis**: Every edge in a dependency graph and every label in a Necessity Map must link directly to reproducible replay experiments, protocol schemas, or database instrumentation traces.
4. **Honest Reporting of Uncertainty**: The platform explicitly reports inconclusive or non-deterministic outcomes rather than making unfounded causal claims or accepting unverified repairs.
5. **Human-in-the-Loop Governance**: While analysis, reduction, and test synthesis are automated, sensitive operations (such as creating branches or submitting pull requests) require explicit user authorization. Auto-merging is strictly prohibited.

---

## 2. Multi-Plane System Architecture

ReplaySmith is structured into four distinct planes with rigorous trust boundaries.

```
+-------------------------------------------------------------------------+
|                           PRESENTATION PLANE                            |
|        Next.js 14 / TypeScript / Tailwind CSS / SSE Progress Stream     |
+-------------------------------------------------------------------------+
                                     │  HTTPS (REST + SSE)
                                     ▼
+-------------------------------------------------------------------------+
|                           CONTROL PLANE                                 |
|  FastAPI Orchestrator | PostgreSQL 16 (Metadata) | Redis Task Broker   |
|  GitHub App Credential Broker | Retention & Deletion Watchdog           |
+-------------------------------------------------------------------------+
                                     │  Ephemeral Task Dispatch (No Secrets)
                                     ▼
+-------------------------------------------------------------------------+
|                        WORKER SANDBOX PLANE                             |
|  Isolated Disposable Docker Containers / microVMs                       |
|  Playwright Headless | Baseline Replay | Value Rebinding Runtime        |
|  DB Reset & Snapshot Manager | Coverage & Spectrum Localization Engine  |
+-------------------------------------------------------------------------+
                                     │  Sanitized Artifacts Only
                                     ▼
+-------------------------------------------------------------------------+
|                           RESULTS & STORAGE                             |
|  PostgreSQL Metadata Store | Encrypted Local/S3 Object Artifact Store   |
+-------------------------------------------------------------------------+
```

### 2.1 Presentation Plane (Frontend)
- **Technology**: Next.js 14 (App Router), React, TypeScript, Tailwind CSS, Lucide Icons.
- **Responsibilities**:
  - Interactive project setup, execution-mode selection, and GitHub App binding.
  - Guided browser recording UI using Playwright-streamed sessions.
  - HAR drag-and-drop validation, entry inspection, and target failure selection.
  - Real-time job progress tracking via Server-Sent Events (SSE) or polling.
  - Interactive DAG visualization for dependency graphs and ReplayDD step progression.
  - Necessity Map visualization (Trigger, Setup, Noise, Symptom, Unclear).
  - Test inspection, unified diff viewer for candidate patches, and PR dispatch controls.
- **Security Boundary**: The frontend never handles the GitHub App private key, does not execute target code, and interacts exclusively with the Control Plane via authenticated REST endpoints.

### 2.2 Control Plane (API & Orchestrator)
- **Technology**: Python 3.11+, FastAPI, SQLAlchemy 2.0 (asyncio), Pydantic v2, Redis 7 (job queue), PostgreSQL 16.
- **Responsibilities**:
  - User authentication, project authorization, and workspace binding.
  - Managing GitHub App credentials; minting short-lived (1-hour), installation-scoped access tokens via a secure GitHub Broker.
  - Ingestion, validation, and schema checking of uploaded HAR files.
  - Job scheduling, worker concurrency quotas, and cancellation watchdogs.
  - Maintaining relational job metadata and dispatching tasks to worker queues.
- **Security Boundary**: The Control Plane **never** executes untrusted target code, repository build scripts, or user test commands.

### 2.3 Worker Sandbox Plane (Execution & Replay)
- **Technology**: Docker Engine, Linux cgroups, disposable container runtimes, Playwright (Chromium), Python replay runtime.
- **Responsibilities**:
  - Cloning repository snapshots at immutable commit SHAs into ephemeral directories.
  - Building and booting target applications (FastAPI reference demo or user applications).
  - Managing database initialization, deterministic fixture seeding, and snapshot resets.
  - Executing baseline replay, failure signature extraction, and stability verification.
  - Constructing multi-layer dependency graphs (value flow, HTTP semantics, database tracing).
  - Executing ReplayDD iterations and candidate evaluations against replay oracles.
  - Running counterfactual database state injection for the Necessity Map.
  - Synthesizing pytest regression/control test suites and collecting coverage differentials.
  - Validating candidate repair patches across existing tests, generated tests, and build gates.
- **Security Boundary**: Disposable workers run with non-root privileges, strict memory/CPU quotas, read-only root filesystems, deny-by-default outbound networking (metadata endpoints blocked), and **zero** access to GitHub App private keys or control plane databases.

### 2.4 Results and Storage Plane
- **Technology**: PostgreSQL 16 (relational entities), Encrypted Local Directory / S3-compatible Object Storage.
- **Responsibilities**:
  - Storing structured metadata: jobs, steps, dependency edges, candidate experiment logs.
  - Storing sanitized artifacts: normalized workflows (`workflow.json`), test suites (`test_regression.py`), candidate patch diffs (`patch.diff`), coverage matrices, and execution logs.
  - Enforcing automatic retention schedules and complete project data deletion upon request.

---

## 3. Trust Boundaries and Credential Isolation

ReplaySmith enforces strict defense-in-depth boundaries between trust domains:

| Component | Allowed Capabilities | Explicitly Prohibited Capabilities |
|---|---|---|
| **Frontend** | Render UI, dispatch user commands, display sanitized traces | Direct access to workers, GitHub App private key, database direct connections |
| **Control Plane** | Authenticate users, store metadata, mint short-lived tokens, dispatch jobs | Executing target repository code, running build scripts, running pytest suites |
| **GitHub Broker** | Create installation access tokens, query PR status, open branches/PRs | Executing target code, exposing persistent user tokens |
| **Worker Sandbox** | Execute target code in isolation, record network/db, run tests, produce diffs | Access to GitHub App private keys, access to host Docker socket, outbound internet without allowlist |

---

## 4. Analysis Job State Machine

Every ReplaySmith analysis execution follows a formal, observable state machine:

```
[CREATED] ──► [AUTHORIZED] ──► [SOURCE_READY] ──► [ENVIRONMENT_BUILDING]
                                                          │
                                                          ▼
[BASELINE_REPLAY] ◄── [ENVIRONMENT_READY] ◄───────────────┘
       │
       ├─► (Unreproducible) ──► [INCONCLUSIVE]
       ▼
[DEPENDENCY_ANALYSIS] ──► [MINIMIZING (ReplayDD)] ──► [NECESSITY_ANALYSIS]
                                                             │
                                                             ▼
[COMPLETED] ◄── [DELIVERY (PR)] ◄── [VALIDATION] ◄── [TEST_GENERATION]
```

### State Definitions
- `CREATED`: Project metadata and input files (HAR or URL) registered.
- `AUTHORIZED`: Target URL ownership verified; repository access validated.
- `SOURCE_READY`: Target source archive cloned at immutable commit SHA into isolated workspace.
- `ENVIRONMENT_BUILDING`: Target dependencies and containerized services building.
- `ENVIRONMENT_READY`: Application and database health checks verified.
- `BASELINE_REPLAY`: Full recorded workflow executed; failure signature extracted and stability checked.
- `DEPENDENCY_ANALYSIS`: Multi-layer dependency inference (differential values, protocol, DB traces).
- `MINIMIZING`: ReplayDD executing backward slice, probability search, and 1-minimality verification.
- `NECESSITY_ANALYSIS`: Counterfactual database state injection isolating Trigger from Setup.
- `TEST_GENERATION`: Synthesizing declarative workflow and executable pytest regression/control suites.
- `VALIDATION`: Executing generated tests and candidate patches against buggy, clean, and existing suites.
- `DELIVERY`: Preparing branch, commit, and GitHub pull request awaiting user dispatch.
- `COMPLETED`: All artifacts finalized and stored in results repository.
- `INCONCLUSIVE` (Terminal): Original failure could not be reproduced within bounded budget.
- `FAILED` (Terminal): Infrastructure or internal runtime failure.
- `CANCELLED` (Terminal): User terminated the job.

---

## 5. Core Data Model Entities

The platform data model maps directly to relational entities in PostgreSQL:

1. **User**: User account, authentication identity, and session management.
2. **Project**: Configuration container binding an application URL, repository, and default execution mode.
3. **GitHubInstallation**: Metadata regarding authorized GitHub App installation and repository access.
4. **RepositoryBinding**: Repository identifier, full name, selected branch, permissions, and base commit SHA.
5. **Job**: Individual analysis execution record tracking state transitions, timestamps, and parameters.
6. **Capture**: Raw recorded session metadata (browser interaction or HAR file).
7. **Workflow**: Normalized sequence of HTTP requests, responses, and dynamic bindings.
8. **RequestGroup**: Atomic removal unit (derived from browser user actions or initiator clustering).
9. **Request**: Individual HTTP transaction record (method, path, headers, payload, response).
10. **DependencyEdge**: Directed link between request groups with type (`VALUE`, `ORDER`, `AUTH`, `STATE`, `HINT`), confidence, and evidence.
11. **ReplayExperiment**: Individual candidate evaluation log, recording candidate set, reset context, and classified outcome.
12. **Snapshot**: Recorded environment checkpoint/database state for search acceleration.
13. **NecessityLabel**: Classification for retained/removed groups (`Trigger`, `Setup`, `Noise`, `Symptom`, `Unclear`).
14. **TestArtifact**: Generated regression and control pytest scripts and declarative JSON specifications.
15. **PatchArtifact**: Candidate source code diff, localization ranking, and validation scorecard.
16. **GitHubDelivery**: Pull request, commit SHA, branch name, and CI check statuses.

---

## 6. Implementation Status Distinction

To maintain technical integrity, the architecture tracks subsystem implementation status:

- **Implemented Subsystems**:
  - FastAPI backend foundation, database session management, and configuration.
  - DemoShop reference e-commerce benchmark application with controlled BUG-001 defect.
  - Generic workflow representation, HAR ingestion, sensitive data redaction, and normalization.
  - Dynamic value extraction, producer-consumer correlation, and runtime value rebinding.
  - Deterministic replay engine, failure detection, and structural fingerprinting ($H^*$).
  - Target authorization and network policy guards with Docker and local process adapters.
  - ReplayDD dependency-aware, state-aware workflow minimization with 1-minimality verification.
  - Necessity Map counterfactual interaction role classification (Trigger, Setup, Noise, Symptom).
  - Automated regression test synthesis with financial business-invariant assertions and dual verification.
  - Spectrum-based fault localization engine (Ochiai SBFL) with runtime line coverage instrumentation, deterministic tie-breaking, and empirical benchmark evaluation.

- **Planned Functionality (Subsequent Milestones)**:
  - Automated candidate repair patch generation and validation gates (Prompt 11).
  - GitHub App scoped delivery and pull request automation.
  - Next.js presentation dashboard and interactive DAG visualizer.
