// Types and pure helpers for the demo runner page. Everything shown comes from the run's own events; nothing here guesses a source.
import type { Source } from "./api/types";

export type DemoSource = Source | "deferred";
export interface DemoStage {
  id: string; label: string; ui: string | null; what: string; status: "completed" | "running" | "failed" | "not_started" | "deferred";
  source: DemoSource; seconds: number | null; started_at: string | null; finished_at: string | null; summary: Record<string, any> | null; error: string | null;
}
export interface DemoRun {
  id: string; scenario: string; mode: string | null; requested_mode: string | null; status: string; running: boolean; final_state: string | null; stages: DemoStage[];
  events: { seq: number; ts: string; demo_stage: string | null; kind: string; source: Source; payload: Record<string, any> }[]; last_seq: number;
  fallback_run_id: string | null; fallback_reason: string | null; repair: string | null; offline: boolean; started_at: string | null; exit_code: number | null;
  banner: { tone: "info" | "warn" | "err" | "ok"; text: string; open?: string } | null;
}
export interface DemoScenario {
  id: string; bug: string; title: string; note: string; estimate_inr: string;
  bundle: { origin: string; sha256_short: string; created_at: string; model: string | null; cost_inr: number | null; category: string | null; label: string } | null;
}
export interface DemoMode { id: "stored" | "live_replay" | "mock" | "real"; label: string; paid: boolean; offline: boolean; what: string }
export interface DemoPreflight {
  ok: boolean; error?: string; key_present?: boolean; model?: string; price_valid_until?: string | null; today?: string; spent_inr?: number; usable_remaining_inr?: number;
  worst_case_inr_per_request?: number; ceiling?: number; demo_spent_inr?: number; demo_cap_inr?: number; demo_requests?: number; demo_max_requests?: number;
  docker_up?: boolean; ports_free?: Record<string, boolean>; ready_for_real?: boolean; blocking_reasons?: string[]; awake_reminder?: string; cost_label?: string;
}
export interface DemoArtifact { name: string; kind: string; source: DemoSource; text: string | null; withheld: string | null; note: string; local_only: boolean; available: boolean }

export const ARTIFACT_TABS: { id: string; label: string }[] = [
  { id: "evidence", label: "Evidence package" }, { id: "analysis", label: "Necessity and localization" }, { id: "regression_test", label: "Regression test" },
  { id: "validation", label: "Validation" }, { id: "patch", label: "Patch" }, { id: "pr_body", label: "PR body" },
];

export const FINAL_COPY: Record<string, { tone: "ok" | "warn" | "err"; title: string; body: string }> = {
  AWAITING_HUMAN_APPROVAL: { tone: "ok", title: "Awaiting human approval", body: "The patch passed independent validation. ReplaySmith never merges: a person must review the pull request and approve it. The pull request here is a dry-run package, nothing was pushed." },
  CAP_HIT: { tone: "err", title: "CAP_HIT", body: "The model used its whole output budget. It was not retried and the result is not exported." },
  NOT_ACCEPTED_BY_VALIDATION: { tone: "err", title: "Not accepted by validation", body: "Independent validation rejected the patch. It was not retried and the result is not exported." },
  FAILED: { tone: "err", title: "Run failed", body: "A stage failed. See the timeline for the stage and reason." },
};

/** Seconds a stage has taken: its recorded duration, or the live elapsed time while it runs. */
export function stageSeconds(s: DemoStage, nowMs: number): number | null {
  if (s.seconds != null) return s.seconds;
  if (s.status === "running" && s.started_at) { const t = Date.parse(s.started_at); return Number.isNaN(t) ? null : Math.max(0, (nowMs - t) / 1000); }
  return null;
}
export const fmtSeconds = (x: number | null) => (x == null ? "" : x < 10 ? `${x.toFixed(1)} s` : `${Math.round(x)} s`);

/** A paid run may only be started after the owner has typed the confirmation word. */
export function confirmed(typed: string, word: string): boolean { return typed.trim().toLowerCase() === word.toLowerCase(); }

export function oneLine(s: DemoStage): string {
  const m = s.summary ?? {};
  switch (s.id) {
    case "har": return `${m.entries ?? "?"} entries, ${m.redacted_values ?? 0} values redacted`;
    case "detect": return m.method ? `${m.method} ${m.path} -> ${m.status}` : "";
    case "replay": return m.buggy ? `reproduced on the buggy app (HTTP ${m.buggy.http_status}); clean app: ${m.clean_control?.reproduced ? "reproduced" : "not reproduced"}` : "";
    case "minimize": return m.reduction ? `${m.reduction}, ${m.evaluations} evaluations${m.is_1_minimal ? ", 1-minimal" : ""}` : "";
    case "analysis": return m.regression_test ? `test ${m.regression_test.steps} steps (buggy fails ${m.regression_test.buggy_runs_failed}/5, fixed passes ${m.regression_test.fixed_runs_passed}/5); top line in a tie of ${m.localization?.top_tie_group}` : "";
    case "evidence": return m.estimated_tokens ? `${m.estimated_tokens} tokens, leak scan ${m.leak_scan ?? "clean"}` : "";
    case "repair": return m.category ? `${m.category}${m.model ? `, ${m.model}` : ""}${m.cost_inr != null ? `, INR ${Number(m.cost_inr).toFixed(3)} (locally computed)` : ""}${m.cap_hit ? ", CAP_HIT" : ""}` : "";
    case "validate": return m.verdict ? `${m.verdict} (${Object.keys(m.stages ?? {}).length} stages)` : "";
    case "pr_package": return m.branch ? `dry run, branch ${m.branch}` : "";
    case "final": return m.final_state ?? "";
    case "setup": return m.source_files ? `${m.source_files} source files, no bug gate or annotation` : (m.replayed_from_files ? "replayed from files" : "");
    default: return "";
  }
}
