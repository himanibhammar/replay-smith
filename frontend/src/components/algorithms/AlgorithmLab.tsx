"use client";
import { useState } from "react";
import type { LabIndex } from "@/lib/api/types";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";
import { Banner, Skeleton } from "../ui/Primitives";
import { SourceBadge } from "../ui/Badges";
import { Comparison } from "./Comparison";
import { MinimizationPlayer } from "./MinimizationPlayer";

export function TracePanel({ lab, initial = "replaydd" }: { lab: LabIndex; initial?: string }) {
  const [alg, setAlg] = useState(initial);
  const t = useAsync(() => api.labTrace(alg), [alg]);
  const meta = lab.algorithms.find((a) => a.id === alg);
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Algorithm" className="flex flex-wrap gap-1">
        {lab.algorithms.map((a) => <button key={a.id} role="tab" aria-selected={alg === a.id} onClick={() => setAlg(a.id)} className={`rounded-lg px-3 py-1.5 text-sm ${alg === a.id ? "bg-primary-light font-medium text-primary-strong" : "hover:bg-primary-soft"}`}>{a.label}</button>)}
      </div>
      {meta && <p className="text-sm text-muted">{meta.note} <span className="font-medium">Configuration: {meta.id === "replaydd" ? "value-flow v1, dependency grouping and probability ranking on" : meta.id === "probdd" ? "seed 1000" : "defaults"}.</span></p>}
      {!t.data ? <Skeleton className="h-64" /> : !t.data.recorded ? <Banner tone="warn" title="Trace not recorded">No candidate-level trace exists for this algorithm.</Banner> : (
        <>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted"><SourceBadge source="live" label="RECORDED TRACE" />Recorded by <code>scripts/record_lab_traces.py</code> on the canonical 9-request workflow: {t.data.trace!.evaluations} real replays against the local DemoShop app (<code>{t.data.source!.path}</code>, sha256 {t.data.source!.sha256_short}…). Matches the stored comparison run.</div>
          <MinimizationPlayer trace={t.data.trace!} label={t.data.meta!.label} />
        </>
      )}
    </div>
  );
}

export function AlgorithmLab({ lab }: { lab: LabIndex }) {
  return (
    <div className="space-y-6">
      <Comparison lab={lab} />
      <TracePanel lab={lab} />
      {!lab.traces && <Banner tone="warn">No recorded traces were found.</Banner>}
    </div>
  );
}
