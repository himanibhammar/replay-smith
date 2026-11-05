# ReplaySmith HAR Ingestion Security Architecture

**Document ID:** SEC-002  
**Status:** Security Specification & Threat Model  
**Applies To:** Ingestion Subsystem, Storage Artifacts, API Gateway  

---

## 1. Threat Model for Network Traffic Ingestion

HTTP Archive (HAR 1.2) files and network recordings captured from production browsers or services are untrusted external inputs. Without rigorous controls, ingesting raw network traces introduces serious security risks:

```mermaid
flowchart TD
    A["Untrusted HAR File Upload"] --> B{"Threat Vector"}
    B -->|Credential Exposure| C["1. Secret Leakage (Bearer tokens, cookies, passwords)"]
    B -->|Large Payloads| D["2. Denial of Service (Memory exhaustion, zip bombs)"]
    B -->|Crafted Filenames| E["3. Path Traversal (Directory escape, file overwrite)"]
    B -->|Malicious JSON| F["4. Code Execution & Injection Attacks"]
    B -->|Network Triggers| G["5. SSRF / Premature Outbound Requests"]
```

---

## 2. Threat Vectors and Architectural Defenses

### 2.1 Sensitive Credential Leakage
- **Threat**: HAR archives routinely contain sensitive authentication headers (`Authorization: Bearer <token>`, `Cookie`, `Set-Cookie`), payment cards, API keys, and plain passwords in POST bodies. Persisting or logging these plaintext secrets risks massive data leaks and compliance violations (GDPR, PCI-DSS).
- **Defense Implementation**:
  - `SensitiveDataRedactor` executes recursive scrubbing across headers, query parameters, cookies, and JSON/form bodies.
  - Employs deterministic **HMAC-SHA256 pseudonymization** seeded by a per-workflow 256-bit cryptographic salt:
    $$\text{Pseudonym} = \text{"PSEUDO\_"} \parallel \text{Category} \parallel \text{"\_"} \parallel \text{HMAC-SHA256}(\text{Salt}, \text{RawValue})[0:12]$$
  - Preserves referential integrity (the same secret within a trace receives the exact same pseudonym) so causal dependency graphs remain valid without retaining raw secrets.
  - The per-workflow salt is ephemeral and discarded from memory after ingestion, rendering pseudonyms cryptographically irreversible.
  - Generates an audit `RedactionSummary` metric without ever recording plaintext secrets.

---

### 2.2 Denial of Service (DoS) and Resource Exhaustion
- **Threat**: Attackers upload multi-gigabyte files, deeply nested JSON objects, or maliciously compressed data to exhaust server memory and CPU.
- **Defense Implementation**:
  - Enforces strict server-side upload quotas: `settings.max_har_upload_size_mb` (default 50 MB).
  - Streams incoming multipart uploads in 1 MB chunks and immediately aborts with HTTP 400 Bad Request if the byte threshold is breached.
  - Bounded JSON deserialization avoids memory bloat or exponential recursion.

---

### 2.3 Path Traversal and Storage Manipulation
- **Threat**: Attackers supply crafted workflow identifiers or file paths (e.g., `../../etc/passwd`, `..\windows\system32`) to overwrite system files or escape designated storage locations.
- **Defense Implementation**:
  - `WorkflowArtifactStore` enforces strict regex whitelisting on workflow IDs: `^[a-zA-Z0-9_\-]+$`.
  - Resolves target paths using `Path.resolve()` and explicitly validates that the path is an exact descendant of the configured base directory:
    ```python
    target = (self.base_dir / f"{clean_id}.json").resolve()
    target.relative_to(self.base_dir)  # Raises ValueError if escaped
    ```
  - Employs an **atomic write pattern**: writes to `.tmp` files with `flush()` and `os.fsync()`, then atomically moves (`replace()`) into the target location. This prevents file corruption and race conditions during simultaneous reads/writes.

---

### 2.4 Server-Side Request Forgery (SSRF) and Premature Replay
- **Threat**: Processing a HAR file could cause the server to issue HTTP requests to internal networks (`http://169.254.169.254`, `http://localhost:5432`) or attack third parties.
- **Defense Implementation**:
  - **Strict Offline Ingestion Boundary**: The ingestion engine is 100% passive and declarative. It contains no HTTP clients, sockets, or outbound fetch logic.
  - Ingesting a HAR file merely parses, sanitizes, validates, and stores a JSON artifact. Network execution is strictly quarantined to the Replay Engine within isolated container sandboxes.

---

## 3. Best Practices for Users Recording HAR Traces

1. **Use Dedicated Staging / Test Accounts**:
   Always record traces using test users or staging environments rather than live production administrative credentials whenever feasible.
2. **Review Upload Summary**:
   Inspect the `total_redactions` and `categories_found` in the ingestion API response to verify that all credential categories were recognized and sanitized.
3. **Strip Binary Media**:
   Avoid recording unnecessary video streams or high-resolution images in HAR files. ReplaySmith automatically classifies image and binary assets as non-API traffic, but excluding them during recording saves bandwidth and disk space.
4. **Export Verification**:
   Before sharing a normalized workflow outside your security boundary, download the exported JSON via `GET /api/v1/workflows/{id}/export` and inspect it to confirm the complete absence of proprietary secrets.
