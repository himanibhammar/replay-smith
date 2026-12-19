"use client";
import { useMemo, useState } from "react";
import type { RunEvent } from "@/lib/api/types";
import { SourceBadge } from "../ui/Badges";
import { inputCls } from "../ui/Primitives";

const TONE: Record<string, string> = { stage_failed: "text-err", run_failed: "text-err", run_completed: "text-ok", stage_completed: "text-ok", run_cancelled: "text-muted" };

export function EventTimeline({ events }: { events: RunEvent[] }) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("all");
  const kinds = useMemo(() => Array.from(new Set(events.map((e) => e.kind))), [events]);
  const shown = events.filter((e) => (kind === "all" || e.kind === kind) && (!q || JSON.stringify(e).toLowerCase().includes(q.toLowerCase())));
  return (
    <div>
      <div className="mb-3 flex flex-wrap gap-2">
        <input aria-label="Search events" className={`${inputCls} max-w-xs`} placeholder="Search events" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Filter by event type" className={`${inputCls} max-w-[12rem]`} value={kind} onChange={(e) => setKind(e.target.value)}><option value="all">All events</option>{kinds.map((k) => <option key={k}>{k}</option>)}</select>
        <span className="self-center text-xs text-muted" data-testid="event-count">{shown.length} of {events.length}</span>
      </div>
      {events.length === 0 ? <p className="text-sm text-muted">No events recorded yet.</p> : (
        <ol tabIndex={0} aria-label="Execution events (scrollable)" className="max-h-96 space-y-1.5 overflow-auto rounded-lg border border-line bg-cream/50 p-3 font-mono text-xs" aria-live="polite" data-testid="event-list">
          {shown.map((e) => (
            <li key={e.seq} className="flex flex-wrap items-baseline gap-x-3">
              <span className="w-8 text-right text-muted">{e.seq}</span>
              <span className="text-muted">{new Date(e.ts).toLocaleTimeString()}</span>
              <span className={`font-semibold ${TONE[e.kind] ?? ""}`}>{e.kind}</span>
              {e.stage && <span className="text-primary-strong">{e.stage}</span>}
              <SourceBadge source={e.source} />
              <span className="min-w-0 break-all text-muted">{summ(e)}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
function summ(e: RunEvent): string {
  const p = e.payload ?? {};
  const bits = Object.entries(p).filter(([, v]) => ["string", "number", "boolean"].includes(typeof v)).map(([k, v]) => `${k}=${String(v).slice(0, 80)}`);
  return bits.join(" ");
}
