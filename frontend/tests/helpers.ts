import type { Capabilities, HarReport, Run, RunEvent, RepoReport } from "@/lib/api/types";

export const CAPS: Capabilities = {
  stages: [
    { id: "har_ingestion", label: "HAR ingestion", capability: "implemented", what: "Parses the recording.", note: "" },
    { id: "replay", label: "Request replay", capability: "partial", what: "Replays HTTP requests.", note: "HTTP-level replay only." },
    { id: "repair", label: "Repair", capability: "deferred", what: "An agent proposes a patch.", note: "Deferred: no model access." },
  ],
  caveats: { repair: [{ claim: "C13", status: "PENDING-KEY", wording: "No real repair run exists.", source: "paper/CLAIMS_TO_EVIDENCE.md" }] },
  browser_capture: { available: false, reason: "No browser capture exists." },
  supported_targets: [{ id: "local:demoshop", name: "DemoShop" }],
};
export const HAR_OK: HarReport = {
  valid: true, filename: "a.har", size_bytes: 2048, sha256: "a".repeat(64), errors: [], warnings: [], upload_id: "0123456789abcdef", entries: 9, relevant_entries: 9,
  failing_entries: 1, first_failure_index: 8, redactions: 10, entry_list: [{ index: 8, method: "POST", path: "/api/v1/checkout", host: "x", status: 500, time_ms: 1, mime: "", relevant: true }],
  target: { target: "demoshop", supported: true, reason: "request paths match the DemoShop reference application" },
};
export const HAR_BAD: HarReport = { valid: false, filename: "b.har", size_bytes: 3, sha256: "b".repeat(64), errors: ["file is not valid JSON (x)"], warnings: [], upload_id: null };
export const REPO_LOCAL: RepoReport = { valid: true, kind: "local_fixture", id: "local:demoshop", display: "DemoShop (reference application)", default_branch: "main", branches: ["main"], access_status: "local_fixture", target: "demoshop", analysable: true, reason: "Source is read from this checkout.", errors: [] };
export const REPO_GH: RepoReport = { valid: true, kind: "github", id: "https://github.com/o/r", display: "o/r", default_branch: null, branches: [], access_status: "unchecked_offline", analysable: false, reason: "Repository access was not checked (offline mode).", errors: [] };

export function run(over: Partial<Run> = {}): Run {
  const st = (status: any, source: any = "live") => ({ status, source, started_at: null, finished_at: null, summary: {}, note: "", artifacts: [] });
  return {
    id: "RS-0001", created_at: "2026-12-19T10:00:00.000+00:00", updated_at: "2026-12-19T10:00:09.000+00:00", mode: "live", scope: "ingestion_only", overall_status: "running", current_stage: "har_ingestion",
    queue_position: null, error: null, inputs: { issue: "coupon breaks checkout", repository: { display: "DemoShop", branch: "main" }, har: { filename: "a.har" } },
    stages: { har_ingestion: st("running"), replay: st("not_started", "none"), repair: st("deferred", "none") }, ...over,
  };
}
export const ev = (seq: number, kind = "log", stage: string | null = null): RunEvent => ({ run_id: "RS-0001", seq, ts: "2026-12-19T10:00:00.000+00:00", stage, kind, source: "live", payload: { n: seq } });
