# Automated Program Repair (APR) Research & Empirical Evaluation

## 1. Research Motivation & Core Questions

Automated Program Repair (APR) for web services and e-commerce applications faces severe empirical challenges:
1. **The Plausible Patch Problem**: Candidate repairs frequently overfit to a single failing test by returning a hardcoded status code or deleting assertions without satisfying the underlying domain invariants.
2. **Oracle Entrenchment**: When test generators assert HTTP 500 status codes, APR tools "repair" defects by maintaining the crash.
3. **Localization Ambiguity in Straight-Line Code**: In straight-line basic blocks, Spectrum-Based Fault Localization (SBFL) assigns identical suspiciousness scores across all co-executed statements.

ReplaySmith investigates four primary research questions for APR:

- **RQ1 (Evidence Utility)**: Does integrating ReplayDD minimization, Necessity Map interaction roles, and Ochiai tie-aware localization enable generation of valid repair candidates?
- **RQ2 (Invariant Discrimination)**: Does multi-stage validation against synthesized business invariants prevent plausible but invalid patches?
- **RQ3 (Regression Preservation)**: Can isolated candidate execution ensure that candidate repairs introduce zero regressions into existing application suites?
- **RQ4 (Autonomous Agent Reasoning)**: Can an autonomous LLM agent equipped with controlled investigation and testing tools iteratively hypothesize, test, reflect on failures, and converge on genuine repairs within a bounded iteration budget?

---

## 2. Autonomous LLM-Powered Repair Agent Architecture

Prompt 12 elevates ReplaySmith from a static one-shot diff generator into an autonomous, evidence-driven software repair engineer.

```text
               +-------------------------------------------+
               |        Start Autonomous Campaign          |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |         Load Multi-Stage Evidence         |
               |  (ReplayDD, Necessity Map, Ochiai, Synth) |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |       Agent Investigation (Tools)         |
               |   read_source_file, inspect_function,     |
               |   search_source_code, get_regression_test  |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |      Formulate Root-Cause Hypothesis      |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |    Propose Patch (Diff Security Check)    |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               |   Stage in Ephemeral Workspace & Verify   |
               |         Syntax (AST / py_compile)         |
               +-------------------------------------------+
                                     |
                                     v
               +-------------------------------------------+
               | Execute Synthesized Regression Test in    |
               |          Restricted Docker Sandbox        |
               +-------------------------------------------+
                                /         \
                         (Pass)/           \(Fail)
                              /             \
                             v               v
               +-------------------+   +---------------------------+
               | Execute Existing  |   | Feed Failure Diagnostics  |
               | Test Suite (0 Reg)|   | Back to LLM Agent         |
               +-------------------+   +---------------------------+
                      /      \                       |
               (Pass)/        \(Fail)                v
                    /          \       +---------------------------+
                   v            +----> |  Revise Hypothesis and    |
    +---------------------------+      |  Refine Patch (Iter <= 5) |
    | ACCEPT_CANDIDATE: Clean   |      +---------------------------+
    | Research-Confirmed Repair |                    |
    +---------------------------+                    +---> (Iter > 5) -> STOP_BUDGET_EXHAUSTED
```

### 2.1 State Management & Decision Taxonomy
The agent maintains structured state [`AgentState`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/agent/agent_state.py#L48-L82) with formal lifecycle transitions:
- `CREATED`: Campaign initialized.
- `INVESTIGATING`: Autonomous repository exploration via tools.
- `GENERATING`: Formulating hypothesis and unified diff.
- `VALIDATING`: Multi-tier gate checking in Docker sandbox.
- `REVISING`: Incorporating test failure feedback into subsequent iteration.
- `COMPLETED`: Candidate passed synthesized regression assertions and existing test suite.
- `FAILED`: Iteration budget exhausted or candidate rejected.
- `STOPPED`: Clean termination upon user request.
- `PROVIDER_NOT_CONFIGURED`: Missing LLM API credentials.
- `SANDBOX_UNAVAILABLE`: Docker daemon not accessible for untrusted code execution.

Decisions reached at each iteration:
`CONTINUE_INVESTIGATION` | `GENERATE_PATCH` | `REVISE_PATCH` | `ACCEPT_CANDIDATE` | `REJECT_CANDIDATE` | `STOP_INSUFFICIENT_EVIDENCE` | `STOP_BUDGET_EXHAUSTED`.

---

## 3. Controlled Agent Tools & Safety Boundaries

The agent operates strictly through an explicit tool inventory implemented in [`apps/backend/src/replaysmith/engine/repair/agent/agent_tools.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/agent/agent_tools.py):

| Tool Category | Tool Name | Description |
|---|---|---|
| **Repository Investigation** | `list_source_files` | Safe directory file listing relative to workspace root |
| | `read_source_file` | Line-numbered file inspection (max 200 lines per call) |
| | `search_source_code` | Substring and identifier search across workspace source |
| | `inspect_function` | AST-based exact function implementation extraction |
| | `inspect_related_tests` | Discovers existing tests testing target components |
| | `inspect_dependency_information` | Dynamic data flow and value propagation references |
| **Evidence Investigation** | `get_failure_evidence` | Structural failure fingerprint $H^*$ and failure classification |
| | `get_minimized_workflow` | ReplayDD minimal 1-reproducible interaction sequence |
| | `get_necessity_map` | Causal interaction roles (Trigger, Setup, Symptom) |
| | `get_regression_test` | Immutable regression test path, SHA-256, and invariant assertions |
| | `get_localization_report` | Ochiai rankings, tie group size (e.g. 15), discrimination grades |
| **Repair Actions** | `propose_patch` | Validates unified diff format and rejects test tampering |
| | `apply_patch` | Applies patch in isolated workspace |
| | `run_regression_test` | Executes exact synthesized test in Docker execution sandbox |
| | `run_existing_tests` | Executes target application's full test suite in sandbox |
| | `inspect_test_failure` | Gathers assertion failures, tracebacks, and violated invariants |
| | `inspect_current_diff` | Views currently applied workspace diff |

### Security Guarantees:
- **No Host Shell Access**: The agent cannot execute arbitrary shell or bash commands.
- **Path Traversal Protection**: Enforces relative containment within ephemeral workspace root. Blocks `../`, absolute paths, and `.git` modification.
- **Immutable Test Artifact**: Proactively rejects any patch modifying `synthesized_test_path` or files matching `test_*.py`.
- **Secret Redaction**: Redacts API keys, Bearer tokens, and passwords from prompts, tool outputs, and diagnostic logs.

---

## 4. Docker-Based Execution Sandbox

Candidate code execution is isolated using [`DockerExecutionSandbox`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/sandbox/docker_sandbox.py):

| Sandbox Dimension | Implementation Mechanism |
|---|---|
| **Base Image** | `replaysmith/demo-shop:latest` (or application target container) |
| **Code Mounting** | Isolated workspace mounted read-only at `/app/src:ro` |
| **Ephemeral Data** | `--tmpfs /tmp:rw,noexec,nosuid,size=64m` for SQLite databases |
| **Privileges** | `--security-opt no-new-privileges:true` |
| **Capabilities** | Dropped all Linux capabilities (`--cap-drop ALL`) |
| **User** | Non-root container user (`--user 1000:1000`) |
| **Resource Quotas** | `--cpus 2.0`, `--memory 1g`, `--pids-limit 100` |
| **Network Boundary** | Attached to internal isolated network (`replaysmith_sandbox_net`) with no outbound internet access |
| **Lifecycle** | Ephemeral containers cleaned up in `finally` blocks upon both success and failure |
| **Daemon Check** | Returns honest `SANDBOX_UNAVAILABLE` when Docker daemon is unreachable |

---

## 5. LLM Provider Integration

The provider abstraction [`LLMClient`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/engine/repair/provider/client.py) supports:
- **OpenAI API & OpenAI-Compatible Endpoints**: Configured via `REPAIR_LLM_BASE_URL`, `REPAIR_LLM_API_KEY`, and `REPAIR_LLM_MODEL`.
- **Transient Failure Retries**: Bounded retries with exponential backoff on HTTP 429, 500, 502, 503, 504, and connect timeouts.
- **Deterministic Mock Client**: `MockLLMClient` for repeatable, offline test suites.
- **Honest Unconfigured Fallback**: `UnconfiguredLLMClient` raising `PROVIDER_NOT_CONFIGURED` without silent fallback to mock generators.
- **Token Usage Accounting**: Records `prompt_tokens`, `completion_tokens`, and `total_tokens` where available.

---

## 6. Live LLM Benchmark on DemoShop BUG-001

A dedicated benchmark test is established in [`apps/backend/tests/test_repair_agent_demoshop_live.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/tests/test_repair_agent_demoshop_live.py):

- **Target Defect**: DemoShop `BUG-001` (Erroneous fixed discount calculation in `checkout_service.py`).
- **Input Artifacts**:
  - ReplayDD Minimized Workflow: 5 interactions.
  - Necessity Map: Step 7 Trigger, Step 8 Symptom.
  - Fault Localization: 15-statement tie group around line 134.
  - Synthesized Regression Test: SHA-256 `f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67`.
- **Ground Truth Isolation**: The known fix is never provided in prompt examples or hidden templates. The candidate must originate autonomously from the live model response.
- **Benchmark Execution Status**:
  - In environments without active live provider credentials (`REPAIR_LLM_API_KEY` / `OPENAI_API_KEY`), the live benchmark cleanly reports **`BLOCKED: Awaiting live provider credentials`** while skipping without failure.
  - When live provider credentials are provided, the agent autonomously drives the multi-turn investigation and repair loop.

---

## 7. Quantitative Research Metrics

| Metric | Target Definition | Observed Prompt 11 Result (Mock) | Prompt 12 Architecture (Autonomous Agent) |
|---|---|:---:|:---:|
| **Autonomous Repair Success Rate** | Candidates passing 5-tier validation | 100.0% (Mock-Provider) | Configured for live evaluation |
| **First Attempt Success** | Repairs passing on iteration 1 | 100.0% (Single candidate) | Evaluated across iterations |
| **Iteration Success Rate** | Repairs succeeding after revision | N/A (single-shot) | Verified in multi-iteration test |
| **Average Repair Iterations** | Mean iterations to achieve repair | 1.0 | Bounded (max 5) |
| **Patch Acceptance Rate** | Candidates accepted by validation gates | 100.0% (1/1) | Enforced via Docker sandbox |
| **Regression Pass Rate** | Synthesized test invariant clearance | 100.0% (27/27 assertions) | SHA-256 verified |
| **Existing Test Preservation** | Target suite passing rate | 100.0% (42/42 tests) | Enforced via Docker sandbox |
| **Repeated Patch Rate** | Rate of identical unsuccessful diffs | 0.0% | Proactively blocked via diff hashing |
| **Canonical Repo Invariant** | Canonical source modified | 0 files (100% clean) | Canonical hash verified (`8c32eda9...`) |

---

## 8. REST API Endpoints

The repair agent exposes five REST endpoints in [`apps/backend/src/replaysmith/api/routes/repairs.py`](file:///d:/data/vs%20code/replay-smith/apps/backend/src/replaysmith/api/routes/repairs.py):

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/repairs/{repair_id}/agent/start` | Launches autonomous repair agent campaign |
| `GET` | `/api/v1/repairs/{repair_id}/agent/status` | Returns current lifecycle state and decision metrics |
| `GET` | `/api/v1/repairs/{repair_id}/agent/iterations` | Returns iteration history, hypotheses, and tool telemetry |
| `GET` | `/api/v1/repairs/{repair_id}/agent/trace` | Retrieves full reasoning trace, token usage, and research metrics |
| `POST` | `/api/v1/repairs/{repair_id}/agent/stop` | Cleanly signals the active repair agent to terminate |
