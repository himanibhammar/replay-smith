"use client";
import { ArrowRight } from "lucide-react";
import { useState } from "react";
import type { Capabilities, StageState } from "@/lib/api/types";
import { CapabilityChip, StatusChip } from "../ui/Badges";
import { Tooltip } from "../ui/Primitives";

export function Pipeline({ caps, states, onSelect }: { caps: Capabilities; states?: Record<string, StageState>; onSelect?: (id: string) => void }) {
  const [sel, setSel] = useState<string | null>(null);
  const pick = (id: string) => { setSel(sel === id ? null : id); onSelect?.(id); };
  const stage = caps.stages.find((s) => s.id === sel);
  return (
    <div>
      <ol className="flex flex-wrap items-stretch gap-y-3" aria-label="ReplaySmith pipeline">
        {caps.stages.map((s, i) => {
          const st = states?.[s.id];
          return (
            <li key={s.id} className="flex items-center">
              <Tooltip text={s.what + (s.note ? " " + s.note : "")}>
                <button type="button" onClick={() => pick(s.id)} aria-pressed={sel === s.id} data-stage={s.id}
                        className={`flex w-[8.4rem] flex-col items-start gap-1.5 rounded-xl border px-3 py-2.5 text-left transition-colors ${sel === s.id ? "border-primary-strong bg-primary-light" : "border-line bg-surface hover:bg-primary-soft"}`}>
                  <span className="text-[11px] font-semibold text-muted">{String(i + 1).padStart(2, "0")}</span>
                  <span className="text-sm font-medium leading-tight">{s.label}</span>
                  {st ? <StatusChip status={st.status} size="sm" /> : <CapabilityChip capability={s.capability} />}
                </button>
              </Tooltip>
              {i < caps.stages.length - 1 && <ArrowRight className="mx-1 h-4 w-4 shrink-0 text-primary" aria-hidden />}
            </li>
          );
        })}
      </ol>
      {stage && (
        <div className="mt-4 rounded-card border border-line bg-cream/60 p-4 text-sm" data-testid="stage-detail">
          <div className="mb-1 flex items-center gap-2"><h3 className="font-semibold">{stage.label}</h3><CapabilityChip capability={stage.capability} /></div>
          <p>{stage.what}</p>
          {stage.note && <p className="mt-1 text-muted">{stage.note}</p>}
          {(caps.caveats[stage.id] ?? []).map((c) => (
            <p key={c.claim} className="mt-2 rounded-lg bg-surface px-3 py-2 text-xs text-muted ring-1 ring-line"><span className="font-semibold text-fg">{c.claim} · {c.status}.</span> {c.wording} <span className="opacity-80">(source: {c.source})</span></p>
          ))}
        </div>
      )}
    </div>
  );
}
