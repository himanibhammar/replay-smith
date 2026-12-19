# ReplaySmith

**State-Aware Minimization and Verified Regression Testing for Failing API Workflows**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python: 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Frontend-Next.js%2014-black.svg)](https://nextjs.org/)
[![Docker](https://img.shields.io/badge/Environment-Docker%20Isolation-2496ED.svg)](https://www.docker.com/)
[![Status](https://img.shields.io/badge/Status-Phase%201%20Foundation%20Under%20Active%20Development-orange.svg)](#current-implementation-status)

---

## 1. Project Overview

**ReplaySmith** is an application-independent research and engineering platform designed to ingest noisy, multi-step production failure recordings (captured via interactive browser sessions or imported HTTP Archive [HAR] files) and automatically transform them into minimal, reproducible API workflows, verified regression test suites, fault-localization rankings, and safe, developer-approved code repairs.

Rather than treating recorded traffic as static text or independent HTTP calls, ReplaySmith models workflows as stateful, ordered dependency graphs. It executes candidate workflows inside isolated, sandboxed environments, dynamically extracting and rebinding transient runtime identifiers (e.g., session cookies, CSRF tokens, cart IDs, order UUIDs). Through controlled replay experiments and database state injection, it isolates the true failure trigger and establishes reliable regression protection for modern web applications.

---

## 2. Problem Statement & Motivation

Modern web applications are distributed, asynchronous, and deeply stateful. When production or staging failures occur, engineers typically obtain:
- Lengthy browser recordings or HAR files with hundreds of irrelevant network requests (analytics, assets, polling, tracking).
- Dynamic runtime values (database primary keys, timestamps, cryptographic tokens) that fail upon direct replay.
- Interdependent multi-step sequences where later requests depend on hidden server-side state created by earlier steps.
- Inconclusive bug reports that require days of manual trial-and-error to isolate the minimal repro sequence.

Existing test-minimization techniques (such as classic delta debugging `ddmin`) assume independent, stateless inputs and fail when applied to stateful API workflows where removing a setup step causes catastrophic syntactic or semantic invalidation (e.g., missing authentication or nonexistent resource IDs). Furthermore, developers lack automated methods to distinguish between requests that **trigger** a failure versus requests that merely **set up** prerequisite state.

ReplaySmith addresses this gap by combining dynamic dependency inference, state-aware delta debugging, counterfactual state injection, and automated test synthesis into a cohesive, mathematically grounded platform.

---

## 3. Main Objectives

1. **Application-Independent Workflow Ingestion**: Ingest network activity via guided Playwright browser sessions or arbitrary HAR uploads without hardcoding application routes, schemas, or domain logic.
2. **Deterministic Baseline Reproduction**: Execute workflows in isolated environments with automated database reset hooks to reliably reproduce target failure signatures.
3. **Dynamic Value Extraction & Rebinding**: Discover and substitute volatile runtime identifiers (tokens, IDs, cookies) across request/response boundaries during replay.
4. **State-Aware Workflow Minimization (ReplayDD)**: Prune irrelevant requests to achieve a verified 1-minimal workflow while preserving the exact failure signature.
5. **Causal Explanation (Necessity Map)**: Conduct counterfactual state-injection experiments to classify each workflow step as *Trigger*, *Setup*, *Noise*, or *Symptom*.
6. **Verified Regression Test Generation**: Synthesize standalone, executable test suites (pytest/declarative) that fail on the defect and pass on correct implementations.
7. **Spectrum-Based Fault Localization & Validated Repair**: Pinpoint suspicious source lines using coverage differentials between failing and passing look-alike workflows, proposing candidate patches validated through automated multi-stage test gates.
8. **Secure GitHub Delivery**: Integrate via GitHub App with least-privilege scoping to open pull requests with detailed reports, maintaining human-in-the-loop merge authorization.

---

## 4. Core Research Contributions

ReplaySmith provides two principal research contributions alongside its engineering architecture:

### A. ReplayDD: State-Aware & Rebinding-Informed Minimization
ReplayDD is a novel workflow reducer tailored for stateful API sequences. Unlike classic delta debugging, ReplayDD:
- Traverses a multi-layered dependency graph (differential value flow, HTTP semantics, and internal database read/write tracking) to compute a backward dependency slice.
- Employs priority- and probability-guided candidate batching to eliminate high-probability noise early.
- Learns from invalid replay candidates to uncover hidden state dependencies and refine reduction constraints.
- Formally verifies **1-minimality** over defined removal groups under bounded replay budgets.

### B. The Necessity Map & Counterfactual State Analysis
The Necessity Map moves beyond black-box reduction by providing a causal taxonomy for each step in the workflow:
- **Trigger**: The execution of the request itself is strictly required to induce the defect.
- **Setup**: The request establishes prerequisite server-side state; replacing the request with direct database state injection still reproduces the failure.
- **Noise**: The request can be omitted without altering the failure signature.
- **Symptom**: The terminal request where the failure is directly observed.
- **Unclear**: Evidence is insufficient or unstable to reach causal certainty.

---

## 5. High-Level System Workflow

```
[ User Interaction / HAR File ]
             │
             ▼
[ 1. Ingestion & Sanitization ] ────► PII / Credential Redaction & Grouping
             │
             ▼
[ 2. Baseline Replay & Sign ]   ────► Isolated Docker Sandbox + DB Reset
             │                        Extracts Target Failure Signature
             ▼
[ 3. Dependency Graph ]         ────► Layer 1: Differential Value-Flow Analysis
             │                        Layer 2: Protocol & Semantic Heuristics
             │                        Layer 3: White-Box DB Read/Write Tracing
             ▼
[ 4. ReplayDD Reduction ]       ────► Backward Slicing -> Priority Search ->
             │                        Invalid-Run Learning -> 1-Minimality Verification
             ▼
[ 5. Necessity Map Analysis ]   ────► Counterfactual State Injection & Look-Alike Synthesis
             │
             ▼
[ 6. Test & Repair Pipeline ]   ────► Pytest Regression Test Generation
             │                        Spectrum-Based Fault Localization
             │                        Optional Patch Generation & Validation
             ▼
[ 7. Secure GitHub Delivery ]   ────► Scoped GitHub App PR (Branch, Diff, Evidence)
```

---

## 6. Planned Technology Stack

| Layer | Technologies | Rationale |
|---|---|---|
| **Presentation Layer** | Next.js 14, React, TypeScript, Tailwind CSS | High-performance, modern dashboard for project management, interactive graph visualization, and real-time execution logs. |
| **Control Plane API** | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0 | Async-first REST API handling job orchestration, project configurations, token scoping, and state management. |
| **Relational Metadata** | PostgreSQL 16 | Relational store for users, projects, job traces, dependency edges, and experiment records. |
| **Queue & Broker** | Redis 7, Celery / ARQ | Asynchronous background task dispatching and job scheduling across isolated workers. |
| **Sandbox Execution** | Docker Engine, Docker Compose, Linux cgroups | Strict process isolation, CPU/memory quotas, deny-by-default network policies, and disposable volume mounts. |
| **Browser Capture** | Playwright (Chromium) | Headless/headed guided browser automation for capturing user actions and raw network traces. |
| **Target Reference App**| Python, FastAPI, SQLite / PostgreSQL | Deterministic reference e-commerce application with seeded fixtures and ground-truth bugs for benchmarking. |
| **Code & PR Delivery** | GitHub App (REST API + Octokit / PyGithub) | Scoped, short-lived installation access tokens without storing persistent user credentials. |

---

## 6a. Research status at a glance (updated 2026-12-19, branch `research-completion`)

Honest summary: the replay, minimization, synthesis, validation and budget machinery are built and tested; the **model-repair experiment has not been run** (no Gemini key, billing undecided), and several central claims came out **negative** in the key-free evaluation.
Section 7 below is the original implementation checklist and predates these evaluations; where it says "supporting Google Gemini" it means code that exists, not results that exist.

| Component | Status | Where / headline |
|---|---|---|
| HAR ingestion, deterministic replay + fingerprints | DONE | 3 DemoShop bugs and 30 TaskBoard workloads reproduce; the detector only sees HTTP status >= 400 |
| ReplayDD | DONE; **claim not supported vs baselines** | v1: fewer dependency-violating candidates than ddmin but not fewer evaluations and larger results. Opt-in structural id-flow graph (v2): far fewer evaluations and 0 dependency-violating candidates, but larger and less often 1-minimal results; pre-registered adoption rule **not met** on development and frozen final data (`docs/research/FINAL_EVALUATION.md`). cdd_lite with the same graph is better |
| Baselines (ddmin, ProbDD, dependency-aware `cdd_lite`) | DONE (re-implementations, not the published tools) | `engine/minimization/baselines/`; pre-registered dev comparison (7 variants) and one-shot final evaluation (`docs/research/FLOW_V2_DEV_RESULTS.md`, `FINAL_EVALUATION.md`) |
| Necessity Map | PARTIAL (TRIGGER claim retired) | TRIGGER is unreachable by construction and never emitted; essential-vs-noise labels work (`docs/research/NECESSITY_TRIGGER_DECISION.md`) |
| Regression-test synthesis | PARTIAL | opt-in `null_safe` fixes the TaskBoard wrong-null assertion (final set, sequential ids: 10/10 per bug vs 0/10); not for opaque ids or with the v2 graph; BUG-001 5/10 |
| Fault localization | PARTIAL | large tie groups; reported as intervals; opt-in control-dependence flag helps two wrong-guard defects and slightly worsens three cases |
| Evidence packages C0/C1/C2 + leak scan | DONE | `evidence_contains_defect` recorded as a covariate; C2 is diagnostic only |
| Budget proxy, ledger, price verification | DONE (mock upstream) | no real provider call has ever been made |
| Aider sandbox | PARTIAL | host virtual environment with proxy-only egress; weaker than Docker |
| ValidationEngine + held-out tests | DONE (DemoShop) | wrong patches that pass everything visible are caught only by held-out tests |
| Repair orchestrator, experiment runner | DONE (mock rehearsal) | real use **BLOCKED-ON-KEY** |
| Second application (TaskBoard) | DONE | replay and ReplayDD transfer; Necessity and localization do not (`docs/research/TASKBOARD_GENERALIZATION.md`) |
| PR adapter, CI template, `real_pr_demo.ps1` | DONE locally | never run against GitHub; real run **needs your repository and token** |
| Results/figures tooling, paper scaffold | DONE / PARTIAL | `storage/research/report/`, `paper/` (no citations written; claims map in `paper/CLAIMS_TO_EVIDENCE.md`) |
| Real model repair (the C0 vs C1 vs C2 ablation) | **BLOCKED-ON-KEY** | pre-registered and frozen by hash (`docs/research/REPAIR_ABLATION_PROTOCOL.md`) |

Run the key-free pieces (no network, no model, never reads `GEMINI_API_KEY`; Windows PowerShell):

```powershell
# one command: hash checks, fast unit tests, reduced minimization comparison, reduced TaskBoard run, report build (reduced runs never overwrite stored results)
.\scripts\reproduce_keyfree.ps1
# the full pre-registered scale (hours)
.\scripts\reproduce_keyfree.ps1 -Full
# rebuild tables and figures from the stored results
python scripts\build_results_report.py --copy-to-paper
python scripts\build_claims_to_evidence.py
```

---

## 7. Current Implementation Status

ReplaySmith has completed **Phase 8: Fault Localization and Evidence-Grounded Multi-Model Automated Program Repair**.

- [x] Initial workspace inspection and Git foundation established.
- [x] Comprehensive root documentation and technical specifications created.
- [x] Project ignore rules and environment templates configured.
- [x] Documentation structure (Architecture, Research, Decisions, Security) established.
- [x] Phased 11-step implementation roadmap formulated.
- [x] Backend control-plane scaffold (FastAPI, SQLAlchemy 2.x, Pydantic Settings, Pytest suite).
- [x] Deterministic reference application (`demo-shop`: FastAPI, seeded SQLite/PostgreSQL, BUG-001 ground truth, 42 tests).
- [x] Generic workflow representation and canonical schema (`NormalizedWorkflow` v1.0, interactions, requests, responses).
- [x] Resilient HAR 1.2 traffic parser (preserving sequence, handling redirects, incomplete responses, and multi-content-type payloads).
- [x] Cryptographic sensitive data redaction with HMAC-SHA256 pseudonymization (preserving dependency graphs without raw secret persistence).
- [x] Structural integrity validation and canonical normalization engine (URL, method, header, query parameter canonicalization).
- [x] Secure atomic filesystem artifact storage with path traversal defenses.
- [x] FastAPI REST ingestion endpoints (`POST /workflows/ingest/har`, `POST /workflows/preview`, `GET /workflows`, `GET /workflows/{id}`, `GET /workflows/{id}/export`).
- [x] Dynamic value extraction engine (RFC 6901 JSON pointer extractor, HTTP header tokens/locations, cookie/session extractors, path segment and multi-occurrence query param extractors).
- [x] Structural and semantic value classification (UUIDs, JWTs, hex tokens, Shannon entropy, prefixed IDs, timestamps, numeric identifiers, and HMAC pseudonymization preservation).
- [x] Producer-consumer correlation engine enforcing strict temporal precedence ($seq_{producer} < seq_{consumer}$), multi-producer ambiguity detection (< 0.60 confidence penalty), and confidence scoring.
- [x] Safe parameter rebinding templating (`{{value.*}}`, `{{secret.*}}`) with deep URL, header, cookie, query, and JSON mutation.
- [x] Runtime reference resolver with context instantiations and explicit `UnresolvedReferenceError` handling.
- [x] Central `WorkflowValueAnalyzer` orchestration service synthesizing `WorkflowValueGraph` and `WorkflowTemplate`.
- [x] Baseline workflow replay domain models (`ReplayConfiguration`, `ReplayExecution`, `ReplayInteractionResult`, `FailureSignature`, `ReplayReport`).
- [x] Authorized target registry and anti-SSRF network guard (`TargetRegistry`, `NetworkGuard`, `RedirectValidator`) screening private IPs, link-local, and cloud metadata.
- [x] Runtime replay execution context and isolated secret injection (`ReplayExecutionContext`, `InMemorySecretProvider`, `EnvironmentSecretProvider`).
- [x] Sequential request executor with dynamic runtime value resolution, hop-by-hop header scrubbing, sensitive header redaction, and response capture.
- [x] Target environment manager supporting containerized bridge network Docker execution (`DockerEnvironmentAdapter`) and high-speed in-process ASGI fallback (`InProcessEnvironmentAdapter`).
- [x] Deterministic application state reset and seeding (`StateManager`, `AdminEndpointResetStrategy`).
- [x] Empirical failure detection (`FailureDetector`: business invariant, application exception, protocol, auth, transport, infrastructure) and stable structural fingerprinting (`FailureFingerprintEngine` stripping timestamps, UUIDs, IDs, hashes).
- [x] Multi-run comparative controlled failure reproduction verifier (`ReproductionVerifier`) confirming 100% deterministic reproducibility on DemoShop BUG-001 benchmark.
- [x] Persistent replay execution reports (`save_replay_report`, `load_replay_report`, `list_replay_reports`).
- [x] Versioned REST APIs for replay orchestration (`POST /workflows/{id}/replay`, `GET /replays/{id}`, `GET /workflows/{id}/replays`, `POST /workflows/{id}/verify-reproduction`).
- [x] State-Aware ReplayDD minimization engine verifying 1-minimality with forward/backward dependency slicing and invalid-run learning.
- [x] Necessity Map counterfactual state-injection engine classifying Trigger, Setup, Noise, Symptom, and Unclear interactions.
- [x] Standalone regression test synthesizer generating verified pytest scripts with dynamic rebinding and financial business-invariant assertions.
- [x] Spectrum-based fault localization engine calculating Ochiai suspiciousness with tie-aware ranking, reporting Spectrum Adequacy and Localization Discrimination independently.
- [x] Multi-model Automated Program Repair framework supporting Google Gemini (`google-genai` SDK) and local Qwen 2.5 Coder (`qwen2.5-coder:7b-instruct` via Ollama) through a unified provider interface with honest health probes.
- [x] Static AST repository intelligence indexing symbols, classes, call graphs, and caller/callee relationships with token-budgeted context retrieval across 10 evidence categories.
- [x] Evidence-grounded root-cause reasoning separating observed facts from model hypotheses (`RepairHypothesis`) and structured repair planning (`RepairPlan`).
- [x] Independent 9-criteria patch reviewer (`PatchReviewer`), static anti-tampering guards, and deterministic candidate selector (`CandidateSelector`).
- [x] Controlled research experiment runner implementing E1 (one-shot), E2 (repository-aware), E3 (iterative feedback), and E4 (full methodology) with 14 quantitative evaluation metrics.
- [x] Comprehensive automated test suite with 250+ backend tests and 42 DemoShop tests passing.
- [ ] Frontend dashboard scaffold (Pending Phase 10).

---

## 8. Development Roadmap Overview

The ReplaySmith platform is engineered through eleven structured phases:

1. **Phase 1: Repository and Application Foundation**
2. **Phase 2: Dynamic Workflow Ingestion, HAR Parsing, and Replay**
3. **Phase 3: Dynamic Value Extraction and Rebinding**
4. **Phase 4: Dependency Inference and Graph Construction**
5. **Phase 5: ReplayDD Implementation**
6. **Phase 6: Necessity Map and Counterfactual Analysis**
7. **Phase 7: Regression Test Synthesis**
8. **Phase 8: Fault Localization and Automated Code Repair**
9. **Phase 9: GitHub Integration and CI/CD**
10. **Phase 10: Dashboard and Complete User Experience**
11. **Phase 11: Benchmarking, Evaluation, Security, and Research-Paper Preparation**

For full details, consult the [Comprehensive Roadmap](docs/ROADMAP.md).

---

## 9. Backend Setup and Local Development

The control-plane backend resides in `apps/backend`.

### 9.1 Environment Setup
```bash
# Navigate to backend directory
cd apps/backend

# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

# Install dependencies in editable mode with test tools
pip install -e ".[dev]"
```

### 9.2 Running the Backend Server
```bash
# Start development server with reload
uvicorn replaysmith.main:app --host 0.0.0.0 --port 8000 --reload
```

- **Swagger UI:** [http://localhost:8000/docs](http://localhost:8000/docs)
- **OpenAPI Schema:** [http://localhost:8000/openapi.json](http://localhost:8000/openapi.json)
- **Liveness Probe:** [http://localhost:8000/health/live](http://localhost:8000/health/live)
- **Readiness Probe:** [http://localhost:8000/health/ready](http://localhost:8000/health/ready)

### 9.3 Running Backend Tests
```bash
pytest -v
```

### 9.4 ReplayDD Workflow Minimization
ReplayDD minimizes failing API workflows down to minimal reproduction traces preserving identical failure fingerprints.

- **Algorithm Architecture:** [`docs/architecture/REPLAYDD_ALGORITHM.md`](docs/architecture/REPLAYDD_ALGORITHM.md)
- **Empirical Evaluation Benchmark:** [`docs/research/REPLAYDD_EVALUATION.md`](docs/research/REPLAYDD_EVALUATION.md)

Endpoints:
- `POST /api/v1/workflows/{id}/minimize` — Launch ReplayDD or baseline ddmin minimization.
- `GET /api/v1/minimizations/{id}` — Retrieve minimization status, audit steps, and report.
- `GET /api/v1/minimizations/{id}/workflow` — Retrieve minimal runnable workflow template artifact.
- `GET /api/v1/workflows/{id}/minimizations` — List prior minimization runs for a workflow.

### 9.5 Automated Regression Test Synthesis & Verification
Synthesizes standalone, executable pytest regression tests with dynamic value rebinding and financial business-invariant assertions.

- **Research Evaluation:** [`docs/research/REGRESSION_TEST_SYNTHESIS_EVALUATION.md`](docs/research/REGRESSION_TEST_SYNTHESIS_EVALUATION.md)

Endpoints:
- `POST /api/v1/synthesis/{workflow_id}/synthesize` — Synthesize verified regression test suite.
- `GET  /api/v1/synthesis/{synthesis_id}` — Retrieve synthesis report artifact.
- `GET  /api/v1/synthesis/{synthesis_id}/report` — Retrieve human-readable synthesis report summary.

### 9.6 Spectrum-Based Fault Localization (Ochiai SBFL)
Pinpoints root defect statements by comparing runtime line execution coverage across failing and passing test executions using the Ochiai suspiciousness coefficient.

- **Formulation & Architecture:** [`docs/research/FAULT_LOCALIZATION.md`](docs/research/FAULT_LOCALIZATION.md)
- **Benchmark Evaluation:** [`docs/research/FAULT_LOCALIZATION_EVALUATION.md`](docs/research/FAULT_LOCALIZATION_EVALUATION.md)

Endpoints:
- `POST /api/v1/localization/{workflow_id}/analyze` — Calculate Ochiai rankings across execution spectra.
- `GET  /api/v1/localization/{localization_id}` — Retrieve full fault localization report artifact.
- `GET  /api/v1/localization/{localization_id}/report` — Retrieve GitHub Flavored Markdown report.
- `GET  /api/v1/localization/{localization_id}/rankings` — Retrieve ranked suspicious statements with source context.
- `GET  /api/v1/localization/{localization_id}/executions` — Retrieve execution evidence summary and diversity score.
- `GET  /api/v1/localization` — List stored fault localization reports.

### 9.7 Autonomous Code Repair & Multi-Model Research Framework
Provides an evidence-grounded autonomous repair framework supporting Google Gemini (`google-genai` SDK) and local Qwen 2.5 Coder (`qwen2.5-coder:7b-instruct` via Ollama) with AST repository intelligence, 9-criterion patch review, deterministic candidate selection, and controlled E1–E4 experiments.

- **Architecture:** [`docs/architecture/AUTOMATED_PROGRAM_REPAIR.md`](docs/architecture/AUTOMATED_PROGRAM_REPAIR.md)
- **Methodology & Theory:** [`docs/research/AUTOMATED_PROGRAM_REPAIR.md`](docs/research/AUTOMATED_PROGRAM_REPAIR.md)
- **Research Questions (RQ1–RQ4):** [`docs/research/RESEARCH_QUESTIONS.md`](docs/research/RESEARCH_QUESTIONS.md)
- **Experimental Roadmap (E1–E4):** [`docs/research/EXPERIMENT_ROADMAP.md`](docs/research/EXPERIMENT_ROADMAP.md)

Endpoints:
- `GET  /api/v1/repairs/providers` — List configured LLM providers and operational modes.
- `GET  /api/v1/repairs/providers/health` — Probe real-time provider health (live generation and model tag checks).
- `GET  /api/v1/repairs/experiments/configurations` — List available controlled experiment configurations (E1–E4).
- `POST /api/v1/repairs/experiments` — Execute controlled repair experiment (E1: One-shot, E2: Repo-aware, E3: Feedback, E4: Full).
- `GET  /api/v1/repairs/experiments/{id}` — Retrieve experiment execution manifest with 14 research metrics.
- `GET  /api/v1/repairs/experiments/{id}/report` — Retrieve human-readable markdown research report for experiment.
- `POST /api/v1/repairs/{synthesis_id}/repair` — Run autonomous agent repair loop with containerized validation.
- `GET  /api/v1/repairs/{repair_id}` — Retrieve repair session artifact and status.
- `GET  /api/v1/repairs/{repair_id}/report` — Retrieve human-readable repair report.



---

## 10. Reference Application & Benchmark Suite (`demo-shop`)

A realistic e-commerce application serving as the primary benchmark target for ReplaySmith research resides in `demo-shop/`.

- **Deterministic Seed**: Users, products, and coupons initialized via `python demo-shop/scripts/reset_database.py --seed`.
- **BUG-001 Ground Truth**: Toggleable via `BUG_MODE=enabled` (`DemoShopSettings.bug_mode = True`).
- **Benchmark Catalog**: 10 controlled defects cataloged in [`demo-shop/benchmarks/BUG_CATALOG.md`](demo-shop/benchmarks/BUG_CATALOG.md).
- **Automated Tests**: Complete integration and failure reproduction tests in `demo-shop/tests/`.

```bash
# Run benchmark tests
pytest demo-shop/tests -v
```

---

## 11. License & Research Attribution

This project is licensed under the [MIT License](LICENSE). 

When citing or building upon ReplaySmith for academic literature, refer to the research documentation in [`docs/research/`](docs/research/).
