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
export interface CreateAnalysisInput { upload_id: string; repository: string; branch?: string | null; issue: string; config: { flow_mode: "v1" | "v2"; timeout_seconds: number } }
