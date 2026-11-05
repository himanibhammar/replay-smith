# ReplaySmith: Security Principles and Threat Mitigation

**Document ID:** SEC-001  
**Status:** Security Policy & Implementation Standards  
**Current Phase:** Phase 1 Foundation  

---

## 1. Security Philosophy and Defense-in-Depth

ReplaySmith processes untrusted external artifacts: user-submitted HAR files, arbitrary third-party application URLs, and target repository source code. Consequently, security is not an optional add-on—it is a primary architectural invariant.

The system adheres to four core security principles:
1. **Least Privilege**: Every process, container, token, and API endpoint operates with the absolute minimum permissions required for its function.
2. **Zero-Trust Execution**: Target application code and replayed requests are treated as hostile, untrusted inputs and executed exclusively inside disposable sandboxes.
3. **Complete Credential Isolation**: Platform credentials (such as GitHub App private keys, control plane database passwords) are strictly segregated from worker environments.
4. **Data Minimization & Redaction**: Sensitive personal data (PII) and production secrets in traces are sanitized at ingestion and replaced with consistent synthetic tokens.

---

## 2. Threat Vector Mitigations

### 2.1 HAR and Trace Handling
HAR files recorded from production environments frequently contain session cookies, OAuth Bearer tokens, passwords, and sensitive user payloads.
- **Strict Size and Parsing Bounds**:
  - Maximum upload size capped (default 50 MB).
  - Decompressed size and JSON entity depth strictly validated to prevent JSON/ZIP bomb DoS attacks.
  - Parsing executed inside isolated Python subprocesses with bounded memory limits.
- **Non-Execution Invariant**: HAR files are ingested purely as passive declarative data. ReplaySmith **never** executes embedded scripts or eval functions from HAR files.
- **Consistent Pseudonymization**:
  - Volatile credentials (e.g., `Bearer ey...`, session cookies) are scrubbed and replaced with deterministic pseudonymized references (`TOKEN_REF_<hash>`).
  - This preserves downstream value-flow graph edges (producer-to-consumer relationships) without storing or replaying plaintext production credentials.

---

### 2.2 User-Supplied URL Safety & SSRF Prevention
When users specify an application URL for guided browser capture or replay:
- **Server-Side Request Forgery (SSRF) Defenses**:
  - Prohibit all requests to loopback addresses (`127.0.0.1`, `localhost`, `::1`).
  - Prohibit private RFC 1918 subnets (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`).
  - Prohibit link-local and cloud provider metadata services (e.g., AWS/GCP metadata IP `169.254.169.254`).
  - Enforce DNS resolution validation before connecting and re-check target IPs across HTTP redirects.
- **Production Protection Invariant**:
  - Black-box production URLs may only be observed in read-only mode with verified ownership authorization.
  - Repeated replay, state-changing mutations, and database state injections are strictly forbidden on production endpoints and must execute against containerized or authorized staging environments.

---

### 2.3 Worker Sandbox Isolation
Workers execute arbitrary user code (build scripts, database migrations, server binaries):
- **Container Hardening**:
  - Containers run as non-root users (`uid 1000:1000`).
  - Privileged containers (`--privileged`) are strictly prohibited.
  - The host Docker socket (`/var/run/docker.sock`) is **never** mounted inside a worker container.
  - Writable areas are restricted to temporary, job-scoped directories (`/workspace`, `/tmp`), with read-only root filesystems where supported.
- **Resource Limits**:
  - Strict CPU limits (`--cpus=2.0`), memory caps (`-m 2g`), process limits (`--pids-limit 100`), and wall-clock execution timeouts (default 10 minutes).
- **Network Egress Filtering**:
  - Sandboxed target apps execute inside an isolated Docker bridge network with egress filtering. Outbound internet access is denied by default except for allowlisted package mirrors required during build phases.

---

### 2.4 GitHub Integration and Credential Scoping
- **GitHub App vs. Personal Access Tokens**:
  - ReplaySmith uses a registered GitHub App. Personal access tokens (PATs) with account-wide access are prohibited.
  - The repository owner explicitly authorizes specific repositories during GitHub App installation.
- **Short-Lived Installation Access Tokens**:
  - The GitHub App private key resides exclusively within the Control Plane's secure secret store.
  - When an operation (such as opening a PR) is approved, the Control Plane mints an installation access token scoped exclusively to the target repository with minimum required permissions (e.g., `contents:write`, `pull_requests:write`).
  - Tokens expire within 1 hour and are never logged, stored in worker environments, or exposed to the frontend.
- **Protected Branch Invariant**:
  - ReplaySmith will never push directly to `main`, `master`, or other protected default branches.
  - All contributions are submitted as isolated topic branches (`replaysmith/fix-...`) via Pull Requests.
  - **Zero Auto-Merge Policy**: ReplaySmith will never automatically merge a pull request. Repository maintainers retain full discretion over merging.

---

### 2.5 Data Retention and User Privacy
- **Configurable Retention**: Stored network traces, candidate experiment logs, and sandbox snapshots adhere to configurable retention policies (e.g., default 30 days).
- **Right to Deletion**: The Control Plane exposes explicit deletion endpoints (`DELETE /projects/{id}/data`) that purge all retained traces, logs, and artifacts from both PostgreSQL and object storage.
- **Log Sanitization**: Application server logs and worker execution outputs pass through a regex redaction pipeline before persistence or display in the UI, ensuring tokens and Authorization headers are masked.
