export type Source = "live" | "stored" | "fixture" | "none";
export type StageStatus = "not_started" | "queued" | "running" | "completed" | "failed" | "blocked" | "deferred" | "experimental" | "unavailable" | "cancelled";
export type OverallStatus = "created" | "queued" | "running" | "completed" | "failed" | "cancelled" | "not_analysable";
export type Capability = "implemented" | "experimental" | "partial" | "not_implemented" | "deferred" | "dry_run";

export interface StageDef { id: string; label: string; capability: Capability; what: string; note: string }
export interface Caveat { claim: string; status: string; wording: string; source: string }
export interface Capabilities {
  stages: StageDef[];
  caveats: Record<string, Caveat[]>;
  browser_capture: { available: boolean; reason: string };
  supported_targets: { id: string; name: string }[];
}
export interface ArtifactRef { path: string; mtime: string; sha256_short: string }
export interface StageState {
  status: StageStatus; source: Source; started_at: string | null; finished_at: string | null;
  summary: Record<string, unknown>; note: string; artifacts: (ArtifactRef | string)[];
}
export interface Run {
  id: string; created_at: string; updated_at: string; mode: "live" | "stored"; scope: "ingestion_only" | "stored_analysis" | "validated_only";
  overall_status: OverallStatus; current_stage: string | null; queue_position: number | null;
  inputs: Record<string, any>; stages: Record<string, StageState>; error: { message: string; stage: string } | null; analysable?: boolean;
}
export interface RunSummary {
  id: string; created_at: string; updated_at: string; mode: "live" | "stored"; scope: string; overall_status: OverallStatus; current_stage: string | null;
  queue_position: number | null; title: string; repository: string | null; target: string | null; last_completed_stage: string | null;
}
export interface Stats { total: number; live: number; stored: number; completed: number; failed: number; running_or_queued: number; generated_regression_tests: number; validated_repairs: number; open_pull_requests: number }
export interface RunEvent { run_id: string; seq: number; ts: string; stage: string | null; kind: string; source: Source; payload: Record<string, any> }
export interface HarEntryRow { index: number; method: string; path: string; host: string; status: number; time_ms: number | null; mime: string; relevant: boolean }
export interface HarReport {
  valid: boolean; filename: string; size_bytes: number; sha256: string; errors: string[]; warnings: string[]; upload_id: string | null;
  entries?: number; relevant_entries?: number; failing_entries?: number; first_failure_index?: number | null; redactions?: number;
  entry_list?: HarEntryRow[]; hosts?: Record<string, number>;
  target?: { target: string | null; supported: boolean; reason: string } | null;
}
export interface RepoReport {
  valid: boolean; kind: string; id?: string; display?: string; owner?: string | null; name?: string; default_branch?: string | null; branches?: string[];
  access_status?: string; target?: string | null; analysable: boolean; reason?: string; errors: string[];
}
export interface ResearchClaim { id: string; claim: string; status: string; artifacts: { path: string; sha16: string }[]; wording: string }
export interface ResearchStatus { source: string; available: boolean; sha256_short?: string; mtime?: string; claims: ResearchClaim[]; weak_points?: string[] }
export interface Settings { github_token_present: boolean | null; github_read_enabled: boolean; gemini_key: string; model_calls: string; bind: string }
export interface RunnerState { busy: boolean; current: string | null; queue: string[] }
export interface CreateAnalysisInput { upload_id: string; repository: string; branch?: string | null; issue: string; config: { flow_mode: "v1" | "v2"; timeout_seconds: number; run_replay?: boolean } }

export interface RecordedEntry {
  index: number; method: string; url: string; path: string; host: string; status: number; status_text: string; time_ms: number | null; started: string | null;
  request_headers: { name: string; value: string }[]; request_body: string | null; response_headers: { name: string; value: string }[]; response_body: string | null; mime: string;
}
export interface ReplayInteraction {
  sequence_index: number; status: string; actual_method: string; actual_url: string; actual_status_code: number | null; duration_ms: number | null; expected_status_code: number | null;
  error_classification: string | null; error_detail: string | null; sanitized_request_headers: Record<string, string>; sanitized_response_headers: Record<string, string>;
  request_body: { mime_type?: string; size_bytes?: number } | null; response_body: { mime_type?: string; size_bytes?: number; preview?: string } | null; extracted_values: Record<string, string>;
}
export interface ReplayResult {
  mode: "buggy" | "fixed"; label: string; bug_mode: boolean; assessment: string | null; exec_status: string; duration_ms: number | null;
  attempted: number; successful: number; failed: number; skipped: number;
  failure: { category: string; http_status: number | null; failing_step: number | null; failing_path: string | null; error_pattern: string | null; structural_hash: string | null } | null;
  diagnostics: string[]; interactions: ReplayInteraction[];
}
export interface ReplayView {
  run_id: string; browser_view: { available: boolean; reason: string };
  recorded: { label: string; source: "live" | "stored"; entries: RecordedEntry[]; first_failure_index: number | null };
  replays: ReplayResult[]; stored_fingerprint: { summary: Record<string, any>; artifacts: any[]; source: string } | null;
  replay_stage: { status: string; note: string; source: string }; not_captured: string[];
}

export type EdgeKind = "sequence" | "credential" | "data" | "ambiguous";
export interface WfNode { index: number; method: string; path: string; status: number | null; placeholders: string[]; replay: Record<string, string | undefined> }
export interface WfEdge {
  id: string; kind: EdgeKind; from: number; to: number; classification?: string; confirmed?: boolean; confidence?: number; method?: string; evidence?: string[];
  producer?: { location: string; path: string }; consumer?: { location: string; path: string }; placeholder?: string | null; value_preview?: string | null; self_edge?: boolean;
}
export interface WorkflowView {
  run_id: string; available: boolean; reason?: string; workflow_id?: string; flow_mode?: string; source?: "live" | "computed_now"; source_note?: string;
  nodes: WfNode[]; edges: WfEdge[]; edge_counts?: Record<EdgeKind, number>; unresolved: { step: number; location: string; path: string; value_preview: string | null }[];
  statistics?: Record<string, number>; diagnostics?: string[]; legend?: Record<EdgeKind, string>;
}
