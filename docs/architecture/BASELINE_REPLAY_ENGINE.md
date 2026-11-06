# Baseline Workflow Replay Engine and Failure Reproduction Architecture

## 1. Executive Summary & Design Principles

The **Baseline Workflow Replay Engine** represents the core operational execution subsystem of ReplaySmith. While ingestion (Prompt 04) normalizes raw HAR recordings and the rebinding engine (Prompt 05) infers producer-consumer value dependencies, the Replay Engine executes these reconstructed workflows against controlled target environments to deterministically reproduce software failures.

```
       +-----------------------------------------------------------+
       |           Canonical Workflow / Templated Workflow         |
       +-----------------------------------------------------------+
                                     |
                                     v
                      +-----------------------------+
                      |     ReplayOrchestrator      |
                      +-----------------------------+
                        /            |            \
                       v             v             v
       +-------------------+ +---------------+ +-----------------------+
       |   TargetRegistry  | | StateManager  | | SecretProvider        |
       |   & NetworkGuard  | | (Reset State) | | (Isolated In-Memory)  |
       +-------------------+ +---------------+ +-----------------------+
                       \             |             /
                        v            v            v
                      +-----------------------------+
                      |      WorkflowExecutor       |
                      | (Sequential Replay & Pacing)|
                      +-----------------------------+
                                     |
                                     v
                      +-----------------------------+
                      |       RequestExecutor       |
                      |  - Dynamic Rebinding        |
                      |  - Target Retargeting       |
                      |  - Redirect Validation      |
                      +-----------------------------+
                                     |  HTTP (ASGI/Docker)
                                     v
                      +-----------------------------+
                      | Target Application Sandbox  |
                      |  (DemoShop Buggy / Clean)   |
                      +-----------------------------+
                                     |
                                     v
                      +-----------------------------+
                      |       ResponseCapture       |
                      |  - Runtime Value Extraction |
                      |  - Sanitized Telemetry      |
                      +-----------------------------+
                                     |
                                     v
                      +-----------------------------+
                      |       FailureDetector       |
                      |  & FailureFingerprintEngine |
                      +-----------------------------+
                                     |
                                     v
                      +-----------------------------+
                      |     ReplayReport Artifact   |
                      | (Stored in Artifact Store)  |
                      +-----------------------------+
```

### Core Invariants

1. **Empirical Execution Invariant**: ReplaySmith never fakes or mocks target responses to assert failure reproduction. Every interaction in a replay workflow is dispatched as a real HTTP request against an authorized target service, and all evidence is captured from actual responses.
2. **Dynamic Rebinding Invariant**: Responses produced during replay are captured at runtime. Newly generated values (e.g. JWT tokens, session IDs, transaction identifiers) are extracted and injected into subsequent requests using the Prompt 05 reference resolver.
3. **Application Independence Invariant**: The replay engine contains zero hardcoded assumptions about DemoShop or any specific application. All domain models, executors, and failure detectors operate strictly on generic HTTP constructs, JSON pointers, headers, and status codes.
4. **Security & Target Authorization Invariant**: ReplaySmith never dispatches requests to arbitrary external hostnames recorded in HAR files. Destination origins must be explicitly registered and authorized in `TargetRegistry`. All outbound traffic is strictly screened by `NetworkGuard` against Server-Side Request Forgery (SSRF) and cloud metadata exfiltration.
5. **Credential Isolation & Redaction Invariant**: Credentials and secrets are managed in memory via `SecretProvider`. Secrets are injected only at HTTP dispatch time and are never serialized into persisted replay reports, logs, or error responses.

---

## 2. Subsystem Components

The replay engine is located under `apps/backend/src/replaysmith/engine/replay/`:

```
replaysmith/engine/replay/
├── analysis/
│   ├── replay_orchestrator.py      # Master replay pipeline coordination
│   └── reproduction_verifier.py    # Multi-run comparative reproduction protocol
├── detection/
│   ├── failure_detector.py         # Categorizes observed failures from evidence
│   └── failure_fingerprint.py      # Computes invariant SHA-256 failure fingerprints
├── environment/
│   ├── docker_adapter.py           # Docker bridge-network container manager
│   ├── environment_manager.py      # Target environment adapter factory
│   ├── local_adapter.py            # In-process ASGI & local subprocess adapters
│   └── target_environment.py       # Abstract TargetEnvironment lifecycle interface
├── execution/
│   └── execution.py                # ReplayExecution status and run tracking
├── executor/
│   ├── execution_context.py        # Runtime responses, variables, and cancellation
│   ├── header_policy.py            # Hop-by-hop scrubbing and sensitive redaction
│   ├── redirect_policy.py          # Hop-by-hop redirect security validation
│   ├── request_executor.py         # Dynamic request resolution and HTTP dispatch
│   ├── response_capture.py         # Response metrics capture & value extraction
│   ├── secret_provider.py          # Secure credential providers (InMemory, Env)
│   └── workflow_executor.py        # Sequential interaction coordinator & pacing
├── models/
│   ├── configuration.py            # ReplayConfiguration & execution policies
│   ├── failure_signature.py        # FailureCategory, Fingerprint & Signature
│   ├── interaction_result.py       # Per-interaction telemetry & captured metrics
│   └── report.py                   # Canonical ReplayReport domain model
├── security/
│   ├── network_guard.py            # SSRF, private IP, and cloud metadata filtering
│   └── target_policy.py            # TargetRegistry and origin authorization
└── state/
    ├── reset_strategy.py           # Admin reset & database drop-and-seed strategies
    └── state_manager.py            # Baseline application state manager
```

---

## 3. Replay Security & Target Boundaries

### Target Authorization (`TargetRegistry`)
Recorded HAR files often contain third-party analytics (e.g. Google Analytics, CDN assets, tracking pixels). ReplaySmith prevents unintended outbound traffic by requiring all replay targets to be explicitly authorized:
- Targets are registered with an allowed base origin (e.g. `http://localhost:8001`, `http://demoshop.internal:8000`).
- During execution, any interaction whose destination origin does not match the configured `authorized_target_origin` is rejected with `UnauthorizedTargetError`.

### SSRF Prevention (`NetworkGuard`)
Before any socket or HTTP connection is initiated, destination URLs are validated:
- **Disallowed Schemes**: Only `http` and `https` are permitted. Schemes such as `file://`, `ftp://`, or `gopher://` are rejected.
- **Embedded Credentials**: URLs containing userinfo (e.g. `http://admin:secret@target`) are blocked.
- **Cloud Metadata Protection**: Requests to link-local and cloud metadata addresses (e.g. `169.254.169.254`, `metadata.google.internal`) are unconditionally blocked.
- **Private IP Protection**: Loopback (`127.0.0.0/8`, `::1`) and RFC 1918 private ranges (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`) are blocked unless `allow_local_sandbox=True` is explicitly configured.

### Redirect Policy (`RedirectValidator`)
Redirect chains (HTTP 301, 302, 307, 308) can be leveraged by attackers to pivot an authorized endpoint to an internal private host. `RedirectValidator` intercepts each redirect hop:
- Disallows open redirects to origins outside `authorized_target_origin` when `same_origin_only=True`.
- Screens the redirect target through `NetworkGuard`.
- Enforces a maximum hop ceiling (default: 5 hops) to prevent redirect loops.

---

## 4. Dynamic Rebinding & Secret Injection Lifecycle

During sequential execution, the engine reconciles three sources of data:

```
[Har Ingestion] ────────> [Derived Template] ──────+
                                                   |
[Live Target Response] ─> [Extracted Values] ─────┼──> [Reconstituted Request] ──> [Target]
                                                   |
[Secret Provider] ──────> [Protected Secrets] ────+
```

1. **Pre-Execution Template**: Consumed values (tokens, item IDs) are replaced with placeholders like `{{value.<uuid>.response.body#/data/access_token}}` or `{{secret.password}}`.
2. **Response Capture & Dynamic Extraction**: When an interaction finishes with a response, `ResponseCapture` invokes `ResponseValueExtractor` to extract dynamic scalar values from the actual response body and headers. These values are recorded in `ReplayExecutionContext`.
3. **Reference Resolution**: Before dispatching interaction $N$, `RequestExecutor` calls `ReferenceResolver.resolve_request(templated_req, runtime_context)`:
   - Dynamic placeholders are resolved from previously captured live responses.
   - Secret placeholders are resolved from `SecretProvider`.
4. **Header Sanitization**: Hop-by-hop headers (`Connection`, `Keep-Alive`, `Transfer-Encoding`, `Host`) and HTTP/2 pseudo-headers are removed. Sensitive headers (`Authorization`, `Cookie`, `X-Api-Key`) are redacted in the recorded telemetry.

---

## 5. Target Environment Management & State Reset

### Adapters
ReplaySmith supports multiple environment backends via the `TargetEnvironment` interface:
- **`DockerEnvironmentAdapter`**: Provisions DemoShop in an isolated Docker container attached to a user-defined bridge network. Environment variables such as `BUG_MODE` configure defect state.
- **`InProcessEnvironmentAdapter`**: When Docker Desktop or the container daemon is unavailable, the system falls back to binding DemoShop's FastAPI ASGI application directly via `httpx.ASGITransport`. This enables high-speed, zero-dependency replay and testing without requiring external network ports.
- **`EnvironmentManager`**: Automatically selects Docker when available, gracefully falling back to in-process execution.

### Deterministic State Reset (`StateManager`)
Flaky reproduction often stems from leftover state from prior runs. `StateManager` enforces a clean baseline state before every replay:
- Invokes target administrative reset hooks (`POST /api/v1/admin/reset`) or drops and recreates SQLite database tables.
- Seeds deterministic initial entities (seed users, catalog products, valid coupons).
- Records reset timing and metrics in the replay report.

---

## 6. Failure Detection & Structural Invariant Fingerprinting

### Categorization (`FailureDetector`)
When an interaction fails or returns an error status code ($\ge 400$), `FailureDetector` classifies the defect:
- `BUSINESS_INVARIANT`: HTTP 500 triggered by business logic violations (e.g. coupon calculation overflow, negative balances).
- `APPLICATION_EXCEPTION`: HTTP 500 resulting from unhandled server exceptions.
- `AUTHENTICATION`: HTTP 401 Unauthorized or HTTP 403 Forbidden.
- `INFRASTRUCTURE`: HTTP 502/503/504 or security policy violations.
- `TRANSPORT`: Connection refused, DNS resolution failure, or timeout.
- `HTTP_PROTOCOL`: HTTP 400 Bad Request, 404 Not Found, 422 Unprocessable Entity.

### Invariant Fingerprint Engine (`FailureFingerprintEngine`)
Dynamic values like timestamps, UUIDs, and incremental IDs vary between runs. `FailureFingerprintEngine` strips volatile tokens to compute a stable structural signature:
- Replaces UUIDs (`[0-9a-f]{8}-...`) with `<UUID>`.
- Replaces ISO-8601 timestamps with `<TIMESTAMP>`.
- Replaces hex hashes with `<HASH>`.
- Replaces dynamic IDs (e.g. `ord_123456`) with `<ID>`.
- Normalizes URL paths (e.g. `/orders/123e4567-...` $\to$ `/orders/{uuid}`).
- Computes SHA-256 structural hash across `{status_code}|{method}|{normalized_path}|{normalized_error_pattern}`.

---

## 7. Multi-Run Controlled Failure Reproduction Protocol

To distinguish genuine deterministic bugs from transient flaky errors, `ReproductionVerifier` executes a comparative experiment:

$$\text{Reproducibility Rate} = \frac{\text{Buggy Runs with Target Fingerprint}}{\text{Total Buggy Runs}}$$

| Verification Status | Buggy Runs | Fixed Runs | Deterministic? |
| :--- | :--- | :--- | :--- |
| `REPRODUCED` | 100% exhibit target fingerprint | 100% succeed with HTTP 2xx | **Yes** |
| `PARTIALLY_REPRODUCED` | $1 \dots N-1$ buggy runs reproduce | Variable | No |
| `NONDETERMINISTIC` | Buggy runs exhibit multiple distinct fingerprints | Variable | No |
| `NOT_REPRODUCED` | 0 buggy runs exhibit failure | Any | No |

---

## 8. REST API Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/v1/workflows/{id}/replay` | `POST` | Execute baseline replay against authorized target |
| `/api/v1/replays/{replay_id}` | `GET` | Retrieve stored replay execution report by ID |
| `/api/v1/workflows/{id}/replays` | `GET` | List metadata summaries of all prior replays for a workflow |
| `/api/v1/workflows/{id}/verify-reproduction` | `POST` | Execute multi-run comparative reproduction verification |
