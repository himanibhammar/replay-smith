import type { RecordedEntry, ReplayInteraction, ReplayResult, ReplayView } from "./api/types";

export interface Step {
  index: number; method: string; path: string; status: number | null; outcome: string; durationMs: number | null; failed: boolean; skipped: boolean;
  requestHeaders: [string, string][]; requestBody: string | null; responseHeaders: [string, string][]; responseBody: string | null;
  extracted: Record<string, string>; error: string | null;
}
export interface Source { id: string; label: string; kind: "recorded" | "replay"; steps: Step[]; failureIndex: number | null; result?: ReplayResult }

export function fromRecorded(entries: RecordedEntry[]): Step[] {
  return entries.map((e) => ({
    index: e.index, method: e.method, path: e.path, status: e.status || null, outcome: e.status_text || (e.status >= 400 ? "error" : "ok"), durationMs: e.time_ms, failed: e.status >= 400, skipped: false,
    requestHeaders: e.request_headers.map((h) => [h.name, h.value]), requestBody: e.request_body, responseHeaders: e.response_headers.map((h) => [h.name, h.value]), responseBody: e.response_body,
    extracted: {}, error: null,
  }));
}
function pathOf(url: string): string { try { const u = new URL(url); return u.pathname + u.search; } catch { return url; } }
export function fromReplay(items: ReplayInteraction[]): Step[] {
  return items.map((i) => {
    const skipped = i.status === "SKIPPED" || i.status === "BLOCKED";
    return {
      index: i.sequence_index, method: i.actual_method, path: pathOf(i.actual_url), status: i.actual_status_code, outcome: i.status.toLowerCase(), durationMs: i.duration_ms,
      failed: i.status === "FAILED" || (i.actual_status_code ?? 0) >= 400, skipped,
      requestHeaders: Object.entries(i.sanitized_request_headers), requestBody: i.request_body ? `${i.request_body.mime_type ?? "body"}, ${i.request_body.size_bytes ?? "?"} bytes (content is summarised by the engine, not stored)` : null,
      responseHeaders: Object.entries(i.sanitized_response_headers), responseBody: i.response_body?.preview ?? null, extracted: i.extracted_values ?? {},
      error: i.error_classification ? `${i.error_classification}${i.error_detail ? ": " + i.error_detail : ""}` : null,
    };
  });
}
export function sourcesOf(v: ReplayView): Source[] {
  const out: Source[] = [];
  if (v.recorded.entries.length) out.push({ id: "recorded", label: "Recorded session", kind: "recorded", steps: fromRecorded(v.recorded.entries), failureIndex: v.recorded.first_failure_index });
  for (const r of v.replays) {
    const steps = fromReplay(r.interactions);
    const f = steps.find((s) => s.failed);
    out.push({ id: r.mode, label: r.mode === "buggy" ? "Replay: buggy app" : "Replay: fixed app (control)", kind: "replay", steps, failureIndex: f ? f.index : null, result: r });
  }
  return out;
}

// ---- playback (pure)
export const SPEEDS = [1, 2, 4] as const;
export const clamp = (i: number, n: number) => (n <= 0 ? 0 : Math.max(0, Math.min(n - 1, i)));
export const next = (i: number, n: number) => clamp(i + 1, n);
export const prev = (i: number, n: number) => clamp(i - 1, n);
export const atEnd = (i: number, n: number) => n === 0 || i >= n - 1;
export function jumpToFailure(failureIndex: number | null, current: number): number { return failureIndex ?? current; }
export const intervalMs = (speed: number) => Math.round(1200 / speed);

/** The same step in the other replay (buggy versus fixed control). Only defined while looking at a replay. */
export function counterpart(sources: Source[], sourceId: string, index: number): { label: string; step: Step } | null {
  const cur = sources.find((s) => s.id === sourceId);
  if (!cur || cur.kind !== "replay") return null;
  const other = sources.find((s) => s.kind === "replay" && s.id !== sourceId);
  const st = other?.steps.find((x) => x.index === index);
  return other && st ? { label: other.label, step: st } : null;
}
