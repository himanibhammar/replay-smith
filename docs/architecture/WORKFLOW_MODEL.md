# ReplaySmith Canonical Workflow Model Specification

**Document ID:** ARCH-002  
**Status:** Canonical Architecture Specification  
**Current Schema Version:** `1.0`  
**Applies To:** Core Ingestion Engine, Replay Engine, ReplayDD, Necessity Map, Test Generator  

---

## 1. Executive Summary and Architecture Role

The **Canonical Workflow Model** is ReplaySmith's unified, application-independent intermediate representation (IR) for multi-step stateful web and API executions. 

Production traffic recordings (such as HAR 1.2 files, browser session captures, or Playwright traces) are parsed, sanitized, canonicalized, and converted into this standard representation. All downstream research algorithms—including dynamic value binding, dependency inference, ReplayDD workflow minimization, necessity mapping, and regression test generation—operate exclusively upon this intermediate schema.

```mermaid
flowchart LR
    A["Raw HAR 1.2"] --> E["Parser Adapter"]
    B["Browser Trace"] --> E
    C["Manual Definition"] --> E
    E --> F["Sensitive Data Redactor"]
    F --> G["Entity Normalizers"]
    G --> H["Workflow Validator"]
    H --> I[("NormalizedWorkflow 1.0 JSON")]
    I --> J["Replay Engine"]
    I --> K["Dependency Graph"]
    I --> L["ReplayDD Minimizer"]
    I --> M["Test Synthesizer"]
```

---

## 2. Core Design Principles

1. **Strict Application Independence**: The model contains zero domain concepts, application routes, or framework-specific constructs. All interactions represent standard HTTP abstractions.
2. **Deterministic Sequence Ordering**: Interactions are indexed using a continuous, strictly monotonic, 0-based sequence counter (`sequence_index: 0, 1, 2, ...`).
3. **Producer-Consumer Relationship Preservation**: Although sensitive credentials and personally identifiable information (PII) are scrubbed at ingestion, identical raw secrets are mapped to identical cryptographic pseudonyms (`PSEUDO_<CATEGORY>_<HASH>`). This preserves dynamic value dependency graph topology without leaking production credentials.
4. **Declarative and Replay-Neutral**: Ingestion creates a passive declarative specification. Ingestion never executes or replays network interactions.
5. **Schema Versioning**: Every artifact explicitly declares `schema_version: "1.0"` to ensure forwards compatibility and seamless database/artifact migrations.

---

## 3. Entity Hierarchy and Schema Definitions

### 3.1 `NormalizedWorkflow` (Root Container)

The top-level container encapsulating an entire recorded and sanitized workflow trace.

| Field Name | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `workflow_id` | `str` | UUID / Alphanumeric | Globally unique identifier for this workflow recording. |
| `name` | `Optional[str]` | Max 255 chars | Descriptive user-defined or inferred title. |
| `schema_version` | `str` | Default `"1.0"` | SemVer schema compatibility identifier. |
| `source_type` | `WorkflowSourceType` | Enum (`HAR_UPLOAD`, `BROWSER_CAPTURE`, `MANUAL`) | Capture modality. |
| `source_metadata` | `WorkflowMetadata` | Object | Client recorder provenance and environment metadata. |
| `target_origin` | `Optional[str]` | RFC 3986 Origin | Dominant target origin (e.g. `https://api.example.com`). |
| `capture_start_timestamp` | `Optional[datetime]` | UTC ISO-8601 | Capture time of the first observed interaction. |
| `capture_end_timestamp` | `Optional[datetime]` | UTC ISO-8601 | Capture time of the final observed interaction. |
| `interactions` | `List[NormalizedInteraction]` | Non-empty | Strictly ordered list of atomic HTTP interactions. |
| `request_count` | `int` | `>= 1` | Total count of interactions in sequence. |
| `ingested_at` | `datetime` | UTC ISO-8601 | Timestamp when ReplaySmith completed normalization. |
| `validation_status` | `ValidationStatus` | Enum (`VALID`, `WARNINGS`, `INVALID`) | Structural integrity classification. |
| `warnings` | `List[str]` | Array | Non-fatal observations detected during normalization. |
| `errors` | `List[str]` | Array | Fatal integrity issues (if invalid). |
| `redaction_summary` | `RedactionSummary` | Object | Audit metrics of sanitized sensitive data. |

---

### 3.2 `NormalizedInteraction` (Atomic Step)

Represents an atomic request-response exchange.

| Field Name | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `interaction_id` | `str` | UUID | Globally unique identifier for this step. |
| `sequence_index` | `int` | `>= 0` | 0-indexed execution position in workflow. |
| `request` | `NormalizedRequest` | Required | Standardized request payload and metadata. |
| `response` | `Optional[NormalizedResponse]` | Optional | Observed response; `None` if aborted/timed out. |
| `duration_ms` | `Optional[float]` | `>= 0` | Latency turnaround time in milliseconds. |
| `is_api_call` | `bool` | Default `True` | `True` for REST/JSON API calls; `False` for static assets. |

---

### 3.3 `NormalizedRequest`

Comprehensive canonical representation of an outgoing HTTP request.

| Field Name | Type | Description |
| :--- | :--- | :--- |
| `request_id` | `str` (UUID) | Unique request identifier. |
| `sequence_index` | `int` | Order within workflow. |
| `method` | `str` | Uppercase HTTP verb (`GET`, `POST`, `PUT`, `DELETE`, etc.). |
| `original_url` | `str` | Raw original recorded URL. |
| `normalized_url` | `str` | Canonical URL with port normalized, fragments stripped, query sorted. |
| `url_scheme` | `str` | Protocol scheme (`http` or `https`). |
| `host` | `str` | Target hostname or IP address. |
| `port` | `Optional[int]` | TCP port (omitted for standard 80/443). |
| `path` | `str` | URL path component (defaults to `/`). |
| `query_params` | `List[QueryParamItem]` | Alphabetically sorted query parameters (`name`, `value`). |
| `headers` | `List[HeaderItem]` | Sanitized header pairs with original casing preserved. |
| `cookies` | `List[CookieItem]` | Cookies parsed with attributes (`path`, `http_only`, etc.). |
| `body` | `Optional[RequestBody]` | Decoded payload (JSON, form-encoded, text, or binary). |
| `mime_type` | `Optional[str]` | Content-Type MIME specification. |
| `timestamp` | `datetime` | UTC timestamp of request invocation. |
| `duration_ms` | `Optional[float]` | Recorded turnaround latency. |
| `initiator` | `Optional[Dict[str, Any]]` | Browser initiator call stack if available. |
| `correlation_id` | `Optional[str]` | Upstream trace correlation or connection id. |

---

### 3.4 `NormalizedResponse`

Standardized representation of an observed HTTP response.

| Field Name | Type | Description |
| :--- | :--- | :--- |
| `status_code` | `int` | HTTP response code (e.g. `200`, `201`, `500`; `0` if aborted). |
| `status_text` | `Optional[str]` | Reason phrase (`OK`, `Created`, `Internal Server Error`). |
| `headers` | `List[HeaderItem]` | Sanitized response headers. |
| `cookies` | `List[CookieItem]` | Set-Cookie directives. |
| `body` | `Optional[ResponseBody]` | Decoded response body (JSON, text, binary with encoding). |
| `mime_type` | `Optional[str]` | MIME content type. |
| `body_size` | `int` | Payload length in bytes. |
| `time_ms` | `Optional[float]` | Turnaround time in milliseconds. |
| `redirect_url` | `Optional[str]` | Target location if response is a 3xx redirect. |
| `error_message` | `Optional[str]` | Network failure message if request failed or timed out. |
| `is_incomplete` | `bool` | Flag set `True` if connection aborted or truncated. |

---

## 4. Example Canonical JSON Representation

```json
{
  "workflow_id": "wf-c2a4128f-7b02-4c28-9844-3cfa9e39487b",
  "name": "User Registration and Order Placement",
  "schema_version": "1.0",
  "source_type": "HAR_UPLOAD",
  "source_metadata": {
    "creator": "ReplaySmith Chrome Recorder 1.0",
    "browser": "Chrome",
    "browser_version": "131.0.6778.86",
    "os": "Windows",
    "environment": "testing"
  },
  "target_origin": "https://api.example.com",
  "capture_start_timestamp": "2026-11-05T12:00:00Z",
  "capture_end_timestamp": "2026-11-05T12:00:02Z",
  "request_count": 2,
  "ingested_at": "2026-11-05T12:00:10Z",
  "validation_status": "VALID",
  "warnings": [],
  "errors": [],
  "redaction_summary": {
    "total_redactions": 2,
    "complete": true,
    "categories_found": ["PASSWORD", "AUTHORIZATION_HEADER"],
    "records": [
      {
        "field_path": "interaction[0].request.body.password",
        "category": "PASSWORD",
        "is_pseudonymized": true,
        "pseudo_value": "PSEUDO_PASSWORD_84a12c4f89d1"
      },
      {
        "field_path": "interaction[1].request.headers.Authorization",
        "category": "AUTHORIZATION_HEADER",
        "is_pseudonymized": true,
        "pseudo_value": "Bearer PSEUDO_AUTHORIZATION_HEADER_84a12c4f89d1"
      }
    ]
  },
  "interactions": [
    {
      "interaction_id": "inter-001",
      "sequence_index": 0,
      "duration_ms": 65.0,
      "is_api_call": true,
      "request": {
        "request_id": "req-001",
        "sequence_index": 0,
        "method": "POST",
        "original_url": "https://api.example.com/api/v1/auth/login",
        "normalized_url": "https://api.example.com/api/v1/auth/login",
        "url_scheme": "https",
        "host": "api.example.com",
        "port": null,
        "path": "/api/v1/auth/login",
        "query_params": [],
        "headers": [
          {"name": "Content-Type", "value": "application/json"}
        ],
        "cookies": [],
        "body": {
          "mime_type": "application/json",
          "raw_text": "{\n  \"username\": \"alice\",\n  \"password\": \"PSEUDO_PASSWORD_84a12c4f89d1\"\n}",
          "json_payload": {
            "username": "alice",
            "password": "PSEUDO_PASSWORD_84a12c4f89d1"
          },
          "is_binary": false,
          "size_bytes": 62
        },
        "mime_type": "application/json",
        "timestamp": "2026-11-05T12:00:00Z"
      },
      "response": {
        "status_code": 200,
        "status_text": "OK",
        "headers": [
          {"name": "Content-Type", "value": "application/json"}
        ],
        "cookies": [],
        "body": {
          "mime_type": "application/json",
          "raw_text": "{\"token\": \"PSEUDO_TOKEN_SECRET_84a12c4f89d1\", \"user_id\": 42}",
          "json_payload": {
            "token": "PSEUDO_TOKEN_SECRET_84a12c4f89d1",
            "user_id": 42
          },
          "is_binary": false,
          "size_bytes": 60
        },
        "time_ms": 65.0,
        "is_incomplete": false
      }
    },
    {
      "interaction_id": "inter-002",
      "sequence_index": 1,
      "duration_ms": 40.0,
      "is_api_call": true,
      "request": {
        "request_id": "req-002",
        "sequence_index": 1,
        "method": "GET",
        "original_url": "https://api.example.com/api/v1/users/42/profile",
        "normalized_url": "https://api.example.com/api/v1/users/42/profile",
        "url_scheme": "https",
        "host": "api.example.com",
        "port": null,
        "path": "/api/v1/users/42/profile",
        "query_params": [],
        "headers": [
          {"name": "Authorization", "value": "Bearer PSEUDO_AUTHORIZATION_HEADER_84a12c4f89d1"},
          {"name": "Accept", "value": "application/json"}
        ],
        "cookies": [],
        "body": null,
        "timestamp": "2026-11-05T12:00:01Z"
      },
      "response": {
        "status_code": 200,
        "status_text": "OK",
        "headers": [
          {"name": "Content-Type", "value": "application/json"}
        ],
        "cookies": [],
        "body": {
          "mime_type": "application/json",
          "raw_text": "{\"username\": \"alice\", \"email\": \"alice@example.com\"}",
          "json_payload": {
            "username": "alice",
            "email": "alice@example.com"
          },
          "is_binary": false,
          "size_bytes": 52
        },
        "time_ms": 40.0,
        "is_incomplete": false
      }
    }
  ]
}
```

---

## 5. Relationship to Downstream Research Components

1. **Replay Engine**: Consumes the `interactions` list to dispatch HTTP requests in sequence. Evaluates response divergence by comparing observed status codes and JSON payloads against the baseline recordings.
2. **Dependency Inference Engine**: Inspects response payloads for dynamic identifiers (UUIDs, tokens, incremental IDs) that reappear in subsequent request paths, query parameters, or headers, establishing causal value-flow edges.
3. **ReplayDD Workflow Minimizer**: Partitions `NormalizedWorkflow.interactions` using hierarchical Delta Debugging ($O(n \log n)$) to isolate the 1-minimal subset of interactions necessary and sufficient to reproduce a failure.
4. **Necessity Map & Counterfactuals**: Systematically tests edge mutations and step removals to quantify whether each interaction is strictly causal, invariant, or benign noise.
5. **Regression Test Synthesizer**: Compiles the minimized `NormalizedWorkflow` directly into clean, self-contained `pytest` / `httpx` or Playwright test suites.
