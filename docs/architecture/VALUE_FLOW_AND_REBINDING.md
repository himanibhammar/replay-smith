# Dynamic Value Extraction, Producer-Consumer Correlation, and Rebinding Engine

This document details the architectural design, formal models, algorithms, and security guarantees of the **Dynamic Value Extraction and Rebinding Subsystem** in **ReplaySmith**.

---

## 1. System Overview

ReplaySmith ingests real-world, multi-step HTTP recordings (such as HAR archives or captured browser sessions) and reconstructs them into deterministic, minimal test cases. A core challenge in replaying stateful web applications is that interactions frequently consume dynamic values produced by prior interactions:
- Primary key IDs and prefixed identifiers (e.g., `ord_98765`, `cart_101`).
- UUIDs (e.g., `550e8400-e29b-41d4-a716-446655440000`).
- Transient session identifiers, cookies, and tokens.
- Cryptographic authentication tokens and bearer credentials.
- Redacted pseudonyms (`PSEUDO_*`) generated during sensitive data redaction.

Direct replay of recorded HTTP traffic without parameter rebinding fails because downstream requests submit stale identifiers that no longer exist or are invalid in fresh execution sessions.

The **Dynamic Value Extraction, Producer-Consumer Correlation, and Rebinding Engine** solves this problem by performing an offline, static value-flow analysis across recorded workflow interactions. It discovers producer responses, matches them to subsequent consumer requests, evaluates correlation confidence, handles multi-producer ambiguities, generates safe placeholder templates, and resolves references dynamically at runtime.

```mermaid
flowchart TD
    subgraph Ingestion
        HAR[HAR / Raw Capture] --> IngestService[Workflow Ingestion Service]
        IngestService --> NormWF[Normalized Workflow IR]
    end

    subgraph Extraction
        NormWF --> RespExt[Response Value Extractor]
        NormWF --> ReqExt[Request Value Extractor]
        RespExt -->|JSON Pointer / Headers / Cookies| ProducedVals[Produced Dynamic Values]
        ReqExt -->|Path / Query / Headers / Form / Body| ConsumedVals[Consumed Dynamic Values]
    end

    subgraph Classification
        ProducedVals --> Classifier[Value Classifier]
        ConsumedVals --> Classifier
        Classifier -->|UUID / Token / ID / Timestamp / Sensitivity| TypedVals[Typed & Classified Values]
    end

    subgraph Correlation
        TypedVals --> CorrEngine[Correlation Engine]
        CorrEngine -->|Temporal Precedence Filter| TimeFilter[producer.seq < consumer.seq]
        TimeFilter --> Score[Confidence Scoring & Ambiguity Detection]
    end

    subgraph Synthesis
        Score --> ValGraph[Workflow Value Graph]
        Score --> Templater[Template Engine]
        Templater -->|Safe Placeholders| WF甭Template[Workflow Template]
    end

    subgraph Runtime
        WF甭Template --> Resolver[Reference Resolver]
        RuntimeContext[Runtime Execution Context] --> Resolver
        Resolver --> ExecutableReq[Instantiated Concrete Request]
    end
```

---

## 2. Core Domain Models

The rebinding subsystem is defined under `apps/backend/src/replaysmith/engine/rebinding/models/`:

### 2.1 Value Reference (`ValueReference`)
A structural pointer that uniquely locates a value within an interaction request or response:
- **`location_type`**: `JSON_POINTER`, `REQUEST_HEADER`, `RESPONSE_HEADER`, `COOKIE`, `URL_PATH_SEGMENT`, `QUERY_PARAM`, `FORM_FIELD`, `REQUEST_BODY`, `RESPONSE_BODY`.
- **`interaction_id`**: UUID of the containing interaction.
- **`sequence_index`**: 0-indexed position in the workflow trace.
- **`path`**: Canonical expression (e.g., `#/data/id`, `Authorization`, `/path/2`, `query[filter:0]`).
- **`to_canonical_pointer()`**: Produces deterministic structural path representations such as `interaction[0].response_header[Authorization]` or `interaction[1].json_pointer#/order_id`.

### 2.2 Dynamic Value (`DynamicValue`)
An extracted scalar value candidate:
- **`value_type`**: `IDENTIFIER`, `TOKEN`, `SESSION_IDENTIFIER`, `COOKIE`, `TIMESTAMP`, `NUMERIC_IDENTIFIER`, `UUID`, `URL`, `GENERIC_SCALAR`, `UNKNOWN`.
- **`source_direction`**: `REQUEST` (consumed) or `RESPONSE` (produced).
- **`sensitivity`**: `ORDINARY`, `SENSITIVE_PROTECTED`, `PSEUDONYMIZED_SECRET`.
- **`structural_metadata`**: JSON pointer leaf keys, entropy score, original string length, header or parameter names.

### 2.3 Value Dependency (`ValueDependency`)
A directed edge connecting a producer interaction response to a consumer request:
- **`producer_interaction_id`** and **`consumer_interaction_id`**.
- **`producer_sequence_index`** and **`consumer_sequence_index`** ($seq_{producer} < seq_{consumer}$).
- **`confidence_score`**: Float between 0.0 and 1.0.
- **`classification`**: `EXACT_MATCH`, `HIGH_CONFIDENCE_INFERRED`, `AMBIGUOUS_CANDIDATE`, `PROTECTED_CREDENTIAL`.
- **`is_confirmed`**: Boolean flag indicating whether the edge is safe for automated template substitution.
- **`placeholder`**: Canonical template expression (e.g., `{{value.<uuid>.response.body#/order_id}}`).

### 2.4 Workflow Value Graph (`WorkflowValueGraph`)
The complete graph artifact persisted alongside the workflow:
- **`workflow_id`**: Associated workflow UUID.
- **`schema_version`**: `"1.0"`.
- **`values`**: All extracted candidate values.
- **`dependencies`**: All directed dependency edges.
- **`unresolved_references`**: Consumed dynamic values without any identifying producer.
- **`statistics`** and **`diagnostics`**: Extraction and correlation metrics.

### 2.5 Workflow Template (`WorkflowTemplate`)
A derived, parameter-rebound workflow representation:
- **`interactions`**: Sequence of `TemplatedInteraction`s containing `TemplatedRequest`s with placeholders.
- **`placeholder_mappings`**: Mapping of placeholder expressions to producer canonical pointers.
- **`total_placeholders`**: Count of replaced dynamic value occurrences.

---

## 3. Structural Extraction Pipeline

The extraction subsystem is divided into specialized extractors under `apps/backend/src/replaysmith/engine/rebinding/extractors/`:

### 3.1 JSON Pointer Extraction (`JSONExtractor`)
- Conforms strictly to **RFC 6901**.
- Recursively walks nested JSON structures (dictionaries and arrays).
- Token escaping: `~` is escaped to `~0`, `/` is escaped to `~1`.
- Array indexing: `#/<array_name>/<0-indexed_position>/<field>`.
- Leaf filtering: Excludes booleans, nulls, and empty strings.

### 3.2 Header Value Extraction (`HeaderExtractor`)
- Inspects response and request headers.
- Ignores static protocol headers (`Content-Type`, `Host`, `Accept`, `Connection`, `User-Agent`).
- Extracts Bearer and Basic tokens from `Authorization`.
- Extracts redirect URLs and terminal path segments from `Location`.
- Captures custom token headers (e.g., `X-Session-ID`, `X-Trace-Token`, `ETag`).

### 3.3 Cookie Extraction (`CookieExtractor`)
- Extracts values from `CookieItem` representations (request `Cookie` and response `Set-Cookie`).
- Identifies session cookies based on standard naming conventions (`session`, `sid`, `jwt`, `token`, `auth`, `phpsessid`, `jsessionid`, `connect.sid`).

### 3.4 URL Path and Query Parameter Extraction (`URLExtractor`)
- Splits URL paths into segments and preserves 0-indexed segment positions (`/path/{segment_index}`).
- Extracts query parameters while **strictly preserving repeated parameter keys** using `query_param_occurrence` (0-indexed count for that specific parameter key).

### 3.5 Body Extraction (`RequestBodyExtractor` and `ResponseValueExtractor`)
- Handles structured JSON payloads, form-urlencoded key-value maps (`form[...]`), multipart parameters, and scalar raw text responses.

---

## 4. Value Classification & Sensitivity Preservation

Located in `apps/backend/src/replaysmith/engine/rebinding/classification/value_classifier.py`:

### 4.1 Structural & Semantic Heuristics
1. **UUIDs**: Matches standard RFC 4122 v1-v5 format (`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$`).
2. **JWTs**: Matches three base64url segments (`^ey[a-zA-Z0-9_-]+\.ey[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+$`).
3. **Hex Tokens**: High-entropy strings of 24+ hexadecimal characters.
4. **Prefixed Identifiers**: Domain strings matching `^[a-zA-Z]{2,10}_[a-zA-Z0-9_\-]{3,64}$` (e.g., `ord_98765`, `cart_abc123`).
5. **Numeric Identifiers**: Positive integer strings ($\ge 1$).
6. **Timestamps**: Valid ISO-8601 strings parsed via standard library `datetime.fromisoformat`.
7. **Shannon Entropy**: Calculated as $H(S) = -\sum_{c \in S} P(c) \log_2 P(c)$. High entropy ($\ge 3.5$) indicates crypto tokens or session keys.

### 4.2 Security & Redaction Preservation Invariant
ReplaySmith enforces strict cryptographic privacy:
- Values beginning with `PSEUDO_` (produced by HMAC-SHA256 pseudonymization during ingestion) are classified as `SensitivityClassification.PSEUDONYMIZED_SECRET`.
- Sensitive key indicators (e.g., fields containing `password`, `secret`, `api_key`, `token`, `auth`) are classified as `SensitivityClassification.SENSITIVE_PROTECTED`.
- **Never reverse pseudonyms**: Pseudonymized secrets are never reversed to plaintext credentials.
- **Secret Placeholders**: Pseudonymized tokens are mapped to `{{secret.<name>}}` placeholders rather than exposing raw credentials.

---

## 5. Producer-Consumer Correlation & Ambiguity Rules

Located in `apps/backend/src/replaysmith/engine/rebinding/correlation/`:

### 5.1 Strict Temporal Precedence Invariant
A response can only produce values for **subsequent** requests:
$$seq_{producer} < seq_{consumer}$$
Any candidate where $seq_{producer} \ge seq_{consumer}$ is rejected.

### 5.2 Multi-Producer Ambiguity Rule
If a value consumed by a request was produced by multiple prior responses (e.g., identical status tokens or duplicate query results):
1. The engine **never** binds arbitrarily to the first producer.
2. It generates dependency candidate edges for **all** matching producers.
3. Every ambiguous candidate is classified as `DependencyClassification.AMBIGUOUS_CANDIDATE`.
4. Its confidence score is penalized to $< 0.60$ (default $0.45$).
5. `is_confirmed` is set to `False`, preventing automated unsafe placeholder replacement until resolved.

### 5.3 Confidence Scoring Rubric
- **Exact UUID Match**: $1.00$ (`EXACT_MATCH`)
- **JWT / High-Entropy Token**: $0.98$ (`EXACT_MATCH`)
- **Prefixed Identifier (`ord_*`, `cart_*`)**: $0.95$ (`EXACT_MATCH`)
- **Protected Pseudonymized Secret**: $0.95$ (`PROTECTED_CREDENTIAL`)
- **Numeric ID with Matching Semantic Key**: $0.92$ (`HIGH_CONFIDENCE_INFERRED`)
- **Numeric ID without Key Correlation**: $0.85$ (`HIGH_CONFIDENCE_INFERRED`)
- **Consecutive Interaction Boost**: $+0.02$ for immediately sequential interaction steps ($seq_{consumer} - seq_{producer} = 1$).

---

## 6. Template Synthesis and Runtime Reference Resolution

Located in `apps/backend/src/replaysmith/engine/rebinding/rebinding/`:

### 6.1 Canonical Placeholder Syntax
- Ordinary values: `{{value.<producer_interaction_id>.response.<component>}}`
  - Body JSON Pointer: `{{value.8f1e....response.body#/order_id}}`
  - Header: `{{value.8f1e....response.header[Authorization]}}`
  - Cookie: `{{value.8f1e....response.cookie[session_id]}}`
  - URL Path Segment: `{{value.8f1e....response.path[2]}}`
- Protected Credentials: `{{secret.<key_name>}}`

### 6.2 Deep Structural Substitution (`TemplateEngine`)
`TemplateEngine.synthesize_template` creates a `WorkflowTemplate` without mutating the canonical workflow:
- Path segments are replaced at their exact segment index.
- Query parameters are replaced at their exact occurrence count.
- Headers are replaced while preserving auth schemes (`Bearer {{...}}`).
- Cookies are replaced by name.
- JSON payloads are navigated via unescaped RFC 6901 pointers and replaced at leaf nodes.

### 6.3 Runtime Instantiation (`ReferenceResolver`)
During execution replay, `ReferenceResolver.resolve_request` accepts a `TemplatedRequest` and a `runtime_context: Dict[str, Any]` (containing observed runtime responses and decrypted or injected environment secrets). It resolves all placeholders and reconstitutes an instantiated, executable `NormalizedRequest`.

If an expected producer response or JSON path is missing at runtime, the resolver raises an explicit `UnresolvedReferenceError` rather than silently submitting malformed requests.

---

## 7. REST API Endpoints

The value-flow analysis subsystem exposes versioned FastAPI endpoints under `/api/v1/workflows/`:

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/v1/workflows/{workflow_id}/analyze/values` | Executes offline value-flow analysis, computes value graph and workflow template, and persists artifacts. |
| `GET` | `/api/v1/workflows/{workflow_id}/value-graph` | Retrieves the stored `WorkflowValueGraph` JSON artifact. |
| `GET` | `/api/v1/workflows/{workflow_id}/template` | Retrieves the stored `WorkflowTemplate` JSON artifact. |

---

## 8. Architectural Invariants

1. **Complete Application Independence**:
   The rebinding engine contains zero application-specific routes, schemas, or hardcoded logic. DemoShop is strictly a downstream evaluation benchmark.
2. **Offline Invariant**:
   All dynamic value extraction, classification, correlation, and templating operations run strictly offline without issuing outbound network requests or executing Docker replay sandboxes.
3. **Data Integrity & Immutability**:
   Canonical workflows stored in artifact storage are treated as immutable source traces; templated workflows and value graphs are stored as separate, versioned derived artifacts (`<id>_value_graph.json` and `<id>_template.json`).
