# ReplaySmith Backend

FastAPI-powered control-plane backend for ReplaySmith, responsible for workflow orchestration, project configuration, job scheduling, and results management.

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
│       │       └── health.py     # Liveness (/health/live) and Readiness (/health/ready)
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
│       └── schemas/
│           ├── __init__.py
│           ├── common.py         # Standardized API response envelopes
│           └── health.py         # Pydantic schemas for health checks
├── tests/
│   ├── conftest.py               # Pytest async fixtures and isolated test engine
│   ├── test_config.py            # Settings validation and env loading tests
│   ├── test_database.py          # SQLite engine and session lifecycle tests
│   ├── test_health.py            # Liveness, readiness, and 503 fallback tests
│   └── test_observability.py     # Correlation ID and exception handler tests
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

The backend is configured via environment variables. For local development, copy the root `.env.example` to `.env`:

```bash
cp ../../.env.example .env
```

Key environment variables:
| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | Deployment environment (`development`, `testing`, `production`) |
| `DEBUG` | `false` | Enable detailed debug logs |
| `LOG_LEVEL` | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) |
| `BACKEND_HOST` | `0.0.0.0` | Bind host address |
| `BACKEND_PORT` | `8000` | Bind port number |
| `API_V1_PREFIX` | `/api/v1` | URL prefix for version 1 API endpoints |
| `CORS_ORIGINS` | `["http://localhost:3000"]` | Allowed CORS origins for the frontend dashboard |
| `DATABASE_URL` | `postgresql+asyncpg://...` | Database connection string (or `sqlite+aiosqlite:///...` for testing) |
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

## 5. Health Endpoints

- **Liveness:** `GET /health/live` and `GET /api/v1/health/live`
  - Validates process liveness without external dependencies.
- **Readiness:** `GET /health/ready` and `GET /api/v1/health/ready`
  - Validates connectivity to configured database via active `SELECT 1` ping.
  - Returns `200 OK` when healthy, `503 Service Unavailable` when database fails.

---

## 6. Running Tests

Execute the automated test suite with pytest:

```bash
pytest
```

With test coverage:

```bash
pytest --cov=replaysmith --cov-report=term-missing
```
