# ReplaySmith Backend

FastAPI-powered control-plane backend for ReplaySmith, responsible for workflow ingestion, traffic normalization, cryptographic sanitization, orchestration, and results management.

---

## 1. Directory Structure

The backend follows a standard `src` layout for Python packaging:

```text
apps/backend/
├── src/
│   └── replaysmith/
│       ├── __init__.py           # Package version and root exports
│       ├── main.py               # Application factory and lifespan handler
│       ├── api/
│       │   ├── __init__.py
│       │   ├── router.py         # Versioned API router aggregation (/api/v1)
│       │   └── routes/
│       │       ├── __init__.py
│       │       ├── health.py     # Liveness (/health/live) and Readiness (/health/ready)
│       │       └── workflows.py  # Workflow ingestion, preview, inspection, and export
│       ├── core/
│       │   ├── __init__.py
│       │   ├── config.py         # Pydantic Settings centralized configuration
│       │   ├── logging.py        # Centralized structured logging and correlation filter
│       │   └── exceptions.py     # Custom application exceptions and handlers
│       ├── db/
│       │   ├── __init__.py
│       │   ├── base.py           # DeclarativeBase and common mixins
│       │   ├── session.py        # Async engine, sessionmaker, and dependency
│       │   └── health.py         # Database connectivity health checks
│       ├── engine/
│       │   ├── ingestion/        # Generic traffic ingestion subsystem
│       │   │   ├── models/       # Canonical workflow, interaction, request, and response IR
│       │   │   ├── parsers/      # Traffic capture parsers (HAR 1.2)
│       │   │   ├── security/     # Sensitive data redactor and HMAC pseudonymizer
│       │   │   ├── normalizers/  # Request, response, and workflow canonicalizers
│       │   │   ├── validators/   # Structural and semantic workflow validation
│       │   │   ├── storage/      # Atomic artifact store with path traversal defenses
│       │   │   └── services/     # Ingestion & preview orchestration service
│       │   ├── rebinding/        # Dynamic value extraction, correlation & rebinding
│       │   │   ├── models/       # ValueReference, DynamicValue, ValueDependency, ValueGraph, Template
│       │   │   ├── extractors/   # JSON, Header, Cookie, URL, Body extractors
│       │   │   ├── classification/# Structural heuristics, Shannon entropy, sensitivity
│       │   │   ├── correlation/  # Temporal matching, multi-producer ambiguity, confidence scoring
│       │   │   ├── rebinding/    # PlaceholderManager, TemplateEngine, ReferenceResolver
│       │   │   └── analysis/     # WorkflowValueAnalyzer central orchestration service
│       │   ├── replay/           # Deterministic baseline replay & failure reproduction
│       │   │   ├── models/       # ReplayConfiguration, Execution, InteractionResult, Report
│       │   │   ├── security/     # TargetRegistry, NetworkGuard, RedirectValidator
│       │   │   ├── environment/  # TargetEnvironment, DockerAdapter, LocalAdapter
│       │   │   ├── state/        # StateManager, ResetStrategy
│       │   │   ├── executor/     # WorkflowExecutor, RequestExecutor, ResponseCapture, SecretProvider
│       │   │   ├── detection/    # FailureDetector, FailureFingerprintEngine, ReproductionVerifier
│       │   │   └── analysis/     # ReplayOrchestrator master execution service
│       │   └── minimization/     # ReplayDD: state-aware & dependency-aware workflow minimization
│       │       ├── models/       # MinimizationConfiguration, CandidateWorkflow, Report, Step
│       │       ├── construction/ # CandidateBuilder (sequence order & provenance preservation)
│       │       ├── oracle/       # CandidateExecutionOracle, SlippageDetector, InvalidMemory
│       │       ├── dependency/   # DependencyGrouper (transitive closures, atomic grouping)
│       │       ├── validation/   # CandidateValidator (pre-execution reachability & closures)
│       │       ├── ranking/      # CandidateRanker (noise probability heuristics)
│       │       ├── algorithm/    # ReplayDDEngine, DDMinEngine, MinimalityVerifier
│       │       ├── execution/    # BudgetManager, EvaluationCache
│       │       └── services/     # MinimizationService master orchestration service
│       │   ├── localization/     # Fault localization engine (Ochiai, spectra, tie-aware evaluation)
│       │   └── repair/           # Automated Program Repair (APR) engine
│       │       ├── models.py     # RepairRequest, RepairContext, PatchCandidate, RepairReport
│       │       ├── context_builder.py # Evidence-backed context compilation & secret redactor
│       │       ├── diff_validator.py  # Unified diff strict validator & anti-tamper checker
│       │       ├── generator.py       # Provider-independent patch generator interface & adapters
│       │       ├── workspace.py       # Ephemeral isolated workspace & hunk application
│       │       ├── validator.py       # 5-stage empirical validation pipeline
│       │       └── service.py         # RepairService master coordinator
│       └── schemas/
│           ├── __init__.py
│           ├── common.py         # Standardized API response envelopes
│           ├── health.py         # Pydantic schemas for health checks
│           └── workflow.py       # Pydantic request/response schemas for workflows
├── tests/
│   ├── fixtures/har/             # Realistic and synthetic test fixtures (REST, auth, DemoShop)
│   ├── conftest.py               # Pytest async fixtures and isolated test engine
│   ├── test_config.py            # Settings validation and env loading tests
│   ├── test_database.py          # SQLite engine and session lifecycle tests
│   ├── test_health.py            # Liveness, readiness, and 503 fallback tests
│   ├── test_observability.py     # Correlation ID and exception handler tests
│   ├── test_har_parser.py        # HAR 1.2 parser test suite
│   ├── test_redaction.py         # Cryptographic redaction and pseudonymization tests
│   ├── test_normalization.py     # URL, method, header, and sequence normalization tests
│   ├── test_workflow_validator.py# Workflow integrity and fatal error validation tests
│   ├── test_artifact_storage.py  # Path traversal defense and atomic persistence tests
│   ├── test_workflow_api.py      # End-to-end FastAPI workflow endpoint tests
│   ├── test_rebinding_extractors.py       # JSON pointer, header, cookie, URL extractor tests
│   ├── test_rebinding_classifier.py       # Structural heuristics and sensitivity tests
│   ├── test_rebinding_correlation.py      # Temporal precedence and ambiguity handling tests
│   ├── test_rebinding_template_resolver.py# Template synthesis and runtime resolver tests
│   ├── test_rebinding_service_api.py      # Value analyzer service and REST endpoint tests
│   ├── test_replay_models_and_config.py   # Replay domain models and configuration validation
│   ├── test_replay_security.py            # Target authorization, SSRF, and redirect tests
│   ├── test_replay_executor.py            # Dynamic request executor and secret injection
│   ├── test_replay_detection.py           # Failure categorization and stable fingerprinting
│   ├── test_replay_demoshop_e2e.py        # Real DemoShop reproduction and reset verification
│   ├── test_replay_api.py                 # FastAPI replay and reproduction endpoints tests
│   ├── test_minimization_models.py        # ReplayDD domain models and candidate builder tests
│   ├── test_minimization_components.py    # Validator, grouper, ranker, slippage, budget tests
│   ├── test_minimization_algorithms.py    # ReplayDD, ddmin, and 1-minimality verifier tests
│   ├── test_minimization_api.py           # REST API minimization endpoints integration tests
│   └── test_replaydd_demoshop_benchmark.py# Real DemoShop BUG-001 empirical benchmark tests
├── pyproject.toml                # Project metadata, dependencies, and tool settings
└── README.md
```

---

## 2. Local Setup and Installation

### 2.1 Prerequisites
- Python 3.11+ (Python 3.13 supported)
- Virtual environment tool (`venv`)
- Optional: PostgreSQL (for persistent integration testing)

### 2.2 Create and Activate Virtual Environment

**Windows (PowerShell):**
```powershell
cd apps/backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Linux / macOS:**
```bash
cd apps/backend
python -m venv .venv
source .venv/bin/activate
```

### 2.3 Install Dependencies
```bash
pip install -e ".[dev]"
```

---

## 3. Configuration

The backend is configured via environment variables. Key settings in `replaysmith.core.config.Settings`:

| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | Deployment environment (`development`, `testing`, `production`) |
| `DEBUG` | `false` | Enable detailed debug logs |
| `LOG_LEVEL` | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) |
| `BACKEND_HOST` | `0.0.0.0` | Bind host address |
| `BACKEND_PORT` | `8000` | Bind port number |
| `API_V1_PREFIX` | `/api/v1` | URL prefix for version 1 API endpoints |
| `CORS_ORIGINS` | `["http://localhost:3000"]` | Allowed CORS origins for the frontend dashboard |
| `DATABASE_URL` | `postgresql+asyncpg://...` | Database connection string (`sqlite+aiosqlite:///...` in tests) |
| `MAX_HAR_UPLOAD_SIZE_MB`| `50` | Maximum size for uploaded HAR archives in MB |
| `WORKFLOW_STORAGE_DIR`  | `./storage/workflows` | Filesystem storage path for normalized JSON artifacts |
| `REDACTION_MASK_SALT`   | *(Local Secret)* | Global salt fallback for pseudonymization |
| `SECRET_KEY` | *(Placeholder)* | Control-plane secret key |

---

## 4. Running the Backend

Start the development server with automatic reload:

```bash
uvicorn replaysmith.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive documentation:
- **Swagger UI:** [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc:** [http://localhost:8000/redoc](http://localhost:8000/redoc)
- **OpenAPI Schema:** [http://localhost:8000/openapi.json](http://localhost:8000/openapi.json)

---

## 5. Workflow Ingestion and Management API

### 5.1 Ingest a HAR Recording
Upload, redact, normalize, validate, and store a recorded HAR file:
```bash
curl -X POST http://localhost:8000/api/v1/workflows/ingest/har \
  -F "file=@tests/fixtures/har/demoshop_motivating.har" \
  -F "name=DemoShop Benchmark Failure"
```

### 5.2 Preview a Workflow Without Persisting
Evaluate statistics, method distribution, and detect candidate dynamic dependencies without saving:
```bash
curl -X POST http://localhost:8000/api/v1/workflows/preview \
  -H "Content-Type: application/json" \
  -d @tests/fixtures/har/dynamic_identifiers.har
```

### 5.3 List Stored Workflows
Retrieve metadata descriptors for all persisted workflows:
```bash
curl -X GET http://localhost:8000/api/v1/workflows
```

### 5.4 Get Workflow by ID
Inspect the complete canonical JSON representation of a workflow:
```bash
curl -X GET http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>
```

### 5.5 Export Workflow Attachment
Download the normalized workflow JSON as a file attachment:
```bash
curl -X GET http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>/export -OJ
```

### 5.6 Analyze Dynamic Values and Inferred Dependencies
Execute offline dynamic value extraction, producer-consumer correlation, and template synthesis:
```bash
curl -X POST http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>/analyze/values
```

### 5.7 Retrieve Workflow Value Graph
Retrieve the synthesized dependency graph artifact with exact pointers, diagnostics, and confidence scores:
```bash
curl -X GET http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>/value-graph
```

### 5.8 Retrieve Templated Workflow
Retrieve the derived workflow template with dynamic values replaced by safe parameter rebinding placeholders:
```bash
curl -X GET http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>/template
```

### 5.9 Execute Workflow Replay
Execute a deterministic replay of a workflow against an authorized target environment:
```bash
curl -X POST http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>/replay \
  -H "Content-Type: application/json" \
  -d '{
    "authorized_target_origin": "http://localhost:8001",
    "secret_bindings": {"password": "AlicePassword123!"},
    "bug_mode": true
  }'
```

### 5.10 Retrieve Replay Report
Retrieve a stored replay report artifact including per-interaction telemetry and observed failure signatures:
```bash
curl -X GET http://localhost:8000/api/v1/replays/<REPLAY_ID>
```

### 5.11 List Workflow Replay History
List metadata summaries for all historical replays of a given workflow:
```bash
curl -X GET http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>/replays
```

### 5.12 Verify Defect Reproduction (Comparative Multi-Run)
Execute a controlled multi-run experiment comparing buggy and fixed application modes:
```bash
curl -X POST http://localhost:8000/api/v1/workflows/<WORKFLOW_ID>/verify-reproduction \
  -H "Content-Type: application/json" \
  -d '{
    "authorized_target_origin": "http://localhost:8001",
    "secret_bindings": {"password": "AlicePassword123!"},
    "repetitions": 3
  }'
```

---

## 6. Health & Monitoring Endpoints

- **Liveness:** `GET /health/live` and `GET /api/v1/health/live`
- **Readiness:** `GET /health/ready` and `GET /api/v1/health/ready`

---

## 7. Running Tests

Execute the automated test suite with pytest:

```bash
pytest
```

With test coverage:

```bash
pytest --cov=replaysmith --cov-report=term-missing
```
