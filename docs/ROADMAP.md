# ReplaySmith: Phased Implementation Roadmap

**Document ID:** ROAD-001  
**Status:** Comprehensive Engineering & Research Plan  
**Current Phase:** Phase 8 Complete (Fault Localization & Automated Program Repair Implemented and Audited)  

---

## 1. Roadmap Architecture and Delivery Strategy

ReplaySmith is developed through eleven sequential, milestone-driven phases. Each phase represents a cohesive engineering and research capability, culminating in verified tests, complete documentation, and disciplined Git commits.

```
[ Phase 1: Foundation & Scaffold ] (COMPLETE)
             │
             ▼
[ Phase 2: Ingestion & Baseline Replay ] (COMPLETE) ──► [ Phase 3: Dynamic Value Rebinding ] (COMPLETE)
                                                                │
                                                                ▼
[ Phase 5: ReplayDD Reducer ] (COMPLETE) ◄── [ Phase 4: Dependency Inference Graph ] (COMPLETE)
             │
             ▼
[ Phase 6: Necessity Map & State Injection ] (COMPLETE)
             │
             ▼
[ Phase 7: Regression Test Synthesis ] (COMPLETE)
             │
             ▼
[ Phase 8: Fault Localization & Code Repair ] (COMPLETE)
             │
             ▼
[ Phase 9: GitHub App & CI/CD Integration ] (PLANNED)
             │
             ▼
[ Phase 10: Presentation Dashboard (Next.js) ] (PLANNED)
             │
             ▼
[ Phase 11: Benchmarking, Evaluation & Paper ] (PLANNED)
```

---

## 2. Detailed Phase Breakdown

### Phase 1: Repository and Application Foundation
- **Focus:** Infrastructure, code organization, Git workflow, and baseline reference application.
- **Key Deliverables:**
  - Standardized repository structure and granular Git conventions.
  - Core documentation: System Architecture, Research Overview, Decisions, Security, and Roadmap.
  - Project configuration: `.gitignore`, `.env.example`, Python and Node tooling configurations.
  - Control-plane backend scaffold (FastAPI, SQLAlchemy, Pydantic, Redis).
  - Docker Compose orchestration for local multi-service development.
  - Deterministic reference application: a self-contained FastAPI e-commerce store with seeded fixtures (products, users, coupons), ground-truth bug injection, and reliable database reset endpoints.
- **Success Criteria:** Reference application boots deterministically in Docker, resets cleanly, and passes baseline smoke tests.

---

### Phase 2: Dynamic Workflow Ingestion, HAR Parsing, and Replay
- **Focus:** Ingesting browser interactions and static HAR files into a unified format.
- **Key Deliverables:**
  - Guided Playwright browser recording session module.
  - HAR file parser and validator with PII/secret scrubbing, asset filtering, and size limit checks.
  - Common declarative workflow schema (`workflow.json`).
  - Worker replay runner capable of executing serialized workflows against target containers.
  - Failure signature extractor (HTTP method, route, status code, error text, exception type).
  - Baseline reproducibility check with bounded retries.
- **Success Criteria:** Workflows captured via Playwright or uploaded as HAR files parse identically into the common format and reliably reproduce target failures in the sandbox.

---

### Phase 3: Dynamic Value Extraction and Rebinding
- **Focus:** Overcoming static value staleness across repeated replay runs.
- **Key Deliverables:**
  - Differential value comparator analyzing response fields across multiple runs from equivalent reset states.
  - Automatic detection of volatile primary keys, UUIDs, timestamps, session cookies, and JWT tokens.
  - Symbolic reference model (`producer.response.body.id -> consumer.request.path.id`).
  - Runtime rebinding engine that extracts newly generated values during execution and dynamically substitutes them into downstream requests.
- **Success Criteria:** Stateful multi-step workflows (e.g., Create Cart -> Add Item -> Checkout) execute deterministically across restarts with freshly minted identifiers.

---

### Phase 4: Dependency Inference and Graph Construction
- **Focus:** Constructing the multi-layer dependency graph to constrain reduction.
- **Key Deliverables:**
  - **Layer 1:** Value-flow producer-consumer dependency edges.
  - **Layer 2:** HTTP protocol and REST semantic heuristics (resource path hierarchies, method constraints).
  - **Layer 3:** White-box database read/write tracking linking requests that mutate rows to subsequent readers.
  - Atomic removal group clusterer (deriving groups from browser actions, initiators, or endpoints).
  - Backward dependency slicing algorithm starting from the terminal failure request.
- **Success Criteria:** Dependency graph accurately reflects data and state links; backward slice preserves the target failure while pruning disconnected requests.

---

### Phase 5: ReplayDD Implementation
- **Focus:** The central state-aware, rebinding-informed delta debugging reducer.
- **Key Deliverables:**
  - Implementation of the five-phase ReplayDD reduction pipeline:
    1. Backward slice initialization.
    2. Probability- and priority-guided batch candidate removal.
    3. Dependency learning from invalid candidate executions.
    4. Admissibility-preserving 1-minimality verification pass.
    5. Payload simplification and safe reordering.
  - Snapshot manager maintaining database checkpoints at common request prefixes to accelerate search.
  - Categorization of candidate outcomes: Same Failure, Failure Disappeared, Different Failure, Invalid, Inconclusive.
- **Success Criteria:** Achieves verified 1-minimal workflows on benchmark traces with significantly fewer replays than unguided delta debugging.

---

### Phase 6: Necessity Map and Counterfactual Analysis
- **Focus:** Explaining why retained requests are necessary through controlled causal experiments.
- **Key Deliverables:**
  - Causal categorization engine labeling every workflow step as: **Trigger**, **Setup**, **Noise**, **Symptom**, or **Unclear**.
  - Counterfactual database state injector: replaces the HTTP execution of setup requests with direct database updates to test whether the request execution itself is mandatory.
  - Passing look-alike synthesizer: generates a minimally divergent workflow that executes successfully, establishing the behavioral pass/fail boundary.
- **Success Criteria:** Correctly separates direct triggers from prerequisite setup steps on ground-truth evaluation suites.

---

### Phase 7: Regression Test Synthesis
- **Focus:** Translating minimized workflows into permanent automated tests.
- **Key Deliverables:**
  - Oracle resolution module combining user assertions, API contracts, and differential look-alike assertions.
  - Declarative test artifact generator (`workflow.json`).
  - Native test wrapper generator (synthesizing stand-alone `pytest` scripts with fixture setup, rebinding, and assertions).
  - Control test generator derived from the passing look-alike workflow.
- **Success Criteria:** Generated pytest regression tests fail on the buggy commit, pass on the fixed commit, and exhibit zero flakiness across 50 consecutive runs.

---

### Phase 8: Fault Localization and Automated Code Repair [COMPLETED]
- **Focus:** Localizing defects and validating candidate code fixes with autonomous multi-model repair intelligence.
- **Key Deliverables:**
  - Spectrum-based fault localization (SBFL) engine computing Ochiai suspiciousness by contrasting coverage spectra of failing and passing workflows, reporting Spectrum Adequacy and Localization Discrimination independently.
  - Suspiciousness ranking report highlighting top candidate files, functions, and statement line numbers.
  - Evidence-grounded Autonomous Code Repair Agent with native Google Gemini (`google-genai` SDK) and local Qwen 2.5 Coder (`qwen2.5-coder:7b-instruct` via Ollama) providers.
  - Repository intelligence indexing symbols, call graphs, and dynamic token-budgeted context retrieval across 10 evidence categories.
  - Structured epistemic root-cause hypothesis generation (`RepairHypothesis`) and multi-file repair plans (`RepairPlan`).
  - Independent 9-criterion patch review (`PatchReviewer`), automated anti-tampering guards, and deterministic candidate selection rubric (`CandidateSelector`).
  - Controlled research experiment runner (E1: One-shot, E2: Repo-aware, E3: Iterative test-feedback, E4: Full methodology) with 14 quantitative repair metrics.
  - Multi-gate patch validator running generated regression tests, original test suites, build gates, and repeated stability runs in non-root Docker sandboxes.
- **Success Criteria:** Accurate Top-k localization; patches that clear all gates receive a verified scorecard; failing patches are rejected with diagnostics; multi-model provider interface cleanly supports Gemini and Ollama with transparent health checks.

---

### Phase 9: GitHub Integration and CI/CD
- **Focus:** Secure, automated delivery via GitHub App and GitHub Actions.
- **Key Deliverables:**
  - GitHub App integration managing installation-scoped, short-lived tokens.
  - Two-PR strategy: CI Setup PR (for un-instrumented repositories) and Repair/Test PR.
  - Pull request creator posting minimized workflows, generated tests, Necessity Maps, and candidate diffs.
  - Branch protection compliance: zero direct pushes to default branches; zero auto-merging.
- **Success Criteria:** Successfully opens well-documented pull requests with generated tests passing in GitHub Actions CI.

---

### Phase 10: Dashboard and Complete User Experience
- **Focus:** Intuitive, production-ready web interface for developers.
- **Key Deliverables:**
  - Next.js 14 web dashboard with project management, HAR upload, and guided capture.
  - Real-time job progress streaming via SSE.
  - Interactive DAG visualizer for dependency graphs and ReplayDD search progression.
  - Necessity Map visualization with plain-language causal explanations.
  - Unified diff patch reviewer and one-click GitHub PR dispatch.
- **Success Criteria:** End-to-end user workflow from browser recording to PR creation executable entirely through the web interface.

---

### Phase 11: Benchmarking, Evaluation, Security, and Research-Paper Preparation
- **Focus:** Comprehensive empirical evaluation and academic publication.
- **Key Deliverables:**
  - Synthetic trace benchmark suite (10 to 500 requests, parameterized noise and dependencies).
  - Comparative benchmark against `ddmin`, ProbDD, CDD, REST shrinkers, and LLM-only baselines.
  - Full component ablation study ($A_1$ through $A_6$).
  - Developer comprehension user study ($N = 15-20$).
  - Statistical significance analysis (Mann-Whitney U, Wilcoxon, $\hat{A}_{12}$ effect sizes).
  - Research paper manuscript, artifact evaluation package, and open-source release.
- **Success Criteria:** Empirically proves hypotheses H1 through H8 with statistical significance; complete research package prepared for submission.
