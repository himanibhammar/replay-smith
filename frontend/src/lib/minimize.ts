import type { Trace, TraceStep } from "./api/types";

export const SPEEDS = [1, 2, 4] as const;
export const intervalMs = (speed: number) => Math.round(1000 / speed);
export const clamp = (i: number, n: number) => (n <= 0 ? 0 : Math.max(0, Math.min(n - 1, i)));

export interface Frame { step: TraceStep; best: number[]; bestSize: number; searchDone: number; verifyDone: number; accepted: number; rejected: number; invalid: number }

/** Replay state after step index `i` (0-based). `best` is the smallest candidate that preserved the failure so far (all derived from recorded steps). */
export function frameAt(trace: Trace, i: number): Frame {
  const upto = trace.steps.slice(0, i + 1);
  let best = Array.from({ length: trace.length }, (_, k) => k);
  let accepted = 0, rejected = 0, invalid = 0, searchDone = 0, verifyDone = 0;
  for (const s of upto) {
    if (s.phase === "verification") { verifyDone++; continue; }
    searchDone++;
    if (s.new_smallest_preserving) { best = s.retained; accepted++; }
    else if (s.failure_preserved) accepted++;
    else if (!s.dependencies_valid || s.outcome !== "SUCCESS") invalid++;
    else rejected++;
  }
  return { step: trace.steps[i], best, bestSize: best.length, searchDone, verifyDone, accepted, rejected, invalid };
}

/** Plain-language reason, composed only from the recorded fields. */
export function reasonOf(s: TraceStep, phase: string): string {
  const dep = s.dependencies_valid ? "every kept step still has the step it needs" : "a kept step lost a step it depends on";
  if (phase === "verification") return s.failure_preserved ? `Verification: removing one more step still preserved the failure, so the result is NOT 1-minimal (${dep}).` : `Verification: this one-step-smaller candidate did not preserve the failure (${s.outcome}), consistent with 1-minimality (${dep}).`;
  if (s.failure_preserved) return s.new_smallest_preserving ? `Preserved the target failure with fewer steps than before, so it becomes the smallest known failing workflow (${dep}).` : `Preserved the target failure but is not smaller than the best so far (${dep}).`;
  return `Did not preserve the target failure: replay outcome ${s.outcome} (${dep}).`;
}
export const outcomeClass = (s: TraceStep) => (s.failure_preserved ? "ok" : s.outcome === "SUCCESS" ? "muted" : "err");
export const outcomeLabel = (s: TraceStep) => (s.failure_preserved ? "failure preserved" : s.outcome === "SUCCESS" ? "failure gone" : s.outcome === "DIFFERENT_FAILURE" ? "different failure" : s.outcome.toLowerCase().replace(/_/g, " "));

export interface Bar { id: string; label: string; median: number; q1: number; q3: number }
export function scale(bars: Bar[], width: number): { x: (v: number) => number; max: number } {
  const max = Math.max(1, ...bars.map((b) => b.q3));
  return { max, x: (v) => Math.round((v / max) * width) };
}
