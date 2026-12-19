"use client";
import { Pipeline } from "./Pipeline";
import { ArtifactLine } from "./Artifact";
import { SourceBadge, StatusChip } from "../ui/Badges";
import { Card, Skeleton } from "../ui/Primitives";
import type { Capabilities } from "@/lib/api/types";
import { useWorkspace } from "./WorkspaceContext";

export function StageTable({ caps }: { caps: Capabilities | null }) {
  const { run } = useWorkspace();
  if (!run) return <Skeleton className="h-40" />;
  return (
    <ul className="divide-y divide-line/70" aria-label="Stage status">
      {(caps?.stages ?? Object.keys(run.stages).map((id) => ({ id, label: id, what: "", note: "", capability: "partial" as const }))).map((s) => {
        const st = run.stages[s.id];
        if (!st) return null;
        return (
          <li key={s.id} className="py-3" data-testid={`stage-${s.id}`}>
            <div className="flex flex-wrap items-center gap-2"><span className="w-48 font-medium">{s.label}</span><StatusChip status={st.status} size="sm" />{st.source !== "none" && <SourceBadge source={st.source} />}</div>
            {st.note && <p className="mt-1 text-sm text-muted">{st.note}</p>}
            {Object.keys(st.summary).length > 0 && <SummaryLine data={st.summary} />}
            {st.artifacts.filter((a) => typeof a !== "string").map((a: any) => <ArtifactLine key={a.path} a={a} />)}
          </li>
        );
      })}
    </ul>
  );
}

function SummaryLine({ data }: { data: Record<string, unknown> }) {
  const shown = Object.entries(data).filter(([, v]) => ["string", "number", "boolean"].includes(typeof v));
  return <p className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-muted">{shown.slice(0, 8).map(([k, v]) => <span key={k}><span>{k.replace(/_/g, " ")}:</span> <span className="font-medium text-fg">{String(v).slice(0, 60)}</span></span>)}</p>;
}

export function PipelineForRun({ caps }: { caps: Capabilities }) {
  const { run } = useWorkspace();
  return <Pipeline caps={caps} states={run?.stages} />;
}
export { Card };
