"use client";
import { Radio, Square } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api/client";
import { elapsed, when } from "@/lib/format";
import { SourceBadge, StatusChip } from "../ui/Badges";
import { Button } from "../ui/Primitives";
import { useWorkspace } from "./WorkspaceContext";

const CONN: Record<string, string> = { connecting: "Connecting…", live: "Live updates", reconnecting: "Reconnecting…", closed: "Up to date", offline: "Backend offline" };

export function ExecutionHeader() {
  const { run, conn } = useWorkspace();
  const [now, setNow] = useState(() => Date.now());
  const active = run && (run.overall_status === "running" || run.overall_status === "queued");
  useEffect(() => { if (!active) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, [active]);
  if (!run) return <div className="h-24 animate-pulse rounded-card bg-primary-light/50" aria-hidden />;
  const cur = run.current_stage ? run.stages[run.current_stage] : null;
  const repo = run.inputs.repository ?? {};
  const end = active ? null : run.updated_at;
  return (
    <header className="rounded-card border border-line bg-surface p-5 shadow-soft" aria-label="Execution header">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2"><h1 className="font-display text-xl font-semibold" data-testid="run-id">{run.id}</h1><StatusChip status={run.overall_status} />
            <SourceBadge source={run.mode === "live" ? "live" : "stored"} /></div>
          <p className="mt-1 max-w-3xl truncate text-sm text-muted" title={run.inputs.title ?? run.inputs.issue}>{run.inputs.title ?? run.inputs.issue}</p>
        </div>
        <div className="flex items-center gap-3 text-xs text-muted">
          {conn !== "closed" || active ? <span className="inline-flex items-center gap-1.5" data-testid="conn"><Radio className={`h-3.5 w-3.5 ${conn === "live" ? "text-ok" : ""}`} aria-hidden /> {CONN[conn]}</span> : null}
          {active && api.writable && <Button variant="danger" onClick={() => void api.cancel(run.id)}><Square className="h-3.5 w-3.5" aria-hidden /> Cancel</Button>}
        </div>
      </div>
      <dl className="mt-4 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-5">
        <Item k="Repository" v={repo.display ?? "-"} /><Item k="Branch" v={repo.branch ?? "-"} />
        <Item k="Current stage" v={run.current_stage ? run.current_stage.replace(/_/g, " ") : run.overall_status === "queued" ? `queued (position ${run.queue_position ?? "-"})` : "none"} />
        <Item k="Stage status" v={cur ? <StatusChip status={cur.status} size="sm" /> : "-"} />
        <Item k={run.mode === "stored" ? "Imported" : "Started · elapsed"} v={run.mode === "stored" ? when(run.created_at) : `${when(run.created_at)} · ${elapsed(run.created_at, end, now)}`} />
      </dl>
      {run.error && <p role="alert" className="mt-3 rounded-lg bg-err-bg px-3 py-2 text-sm text-err"><strong>{run.error.stage.replace(/_/g, " ")}:</strong> {run.error.message}</p>}
    </header>
  );
}
const Item = ({ k, v }: { k: string; v: React.ReactNode }) => <div><dt className="text-xs text-muted">{k}</dt><dd className="font-medium">{v}</dd></div>;
