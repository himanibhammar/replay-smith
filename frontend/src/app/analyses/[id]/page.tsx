"use client";
import { Offline } from "@/components/ui/Offline";
import { Banner, Card, KV, Mono, Skeleton } from "@/components/ui/Primitives";
import { SourceBadge } from "@/components/ui/Badges";
import { EventTimeline } from "@/components/analysis/EventTimeline";
import { StageTable } from "@/components/analysis/StageList";
import { useWorkspace } from "@/components/analysis/WorkspaceContext";
import { api } from "@/lib/api/client";
import { bytes } from "@/lib/format";
import { useAsync } from "@/hooks/useAsync";

const SCOPE: Record<string, { tone: "info" | "warn"; title: string; text: string }> = {
  ingestion_only: { tone: "info", title: "Live analysis: ingestion stages only", text: "The engine ran HAR ingestion, workflow reconstruction and dependency inference on your file. Replay (switched off or not wired for this target), minimization, necessity, synthesis and localization are not started by this build; the benchmark bugs show them as stored analyses." },
  ingestion_and_replay: { tone: "info", title: "Live analysis: ingestion and request replay", text: "The engine ingested your HAR, rebuilt the workflow, inferred dependencies and replayed the requests against the local DemoShop app twice (seeded bug switch on, then off as a control). Minimization, necessity, synthesis and localization are not started by this build; the benchmark bugs show them as stored analyses." },
  stored_analysis: { tone: "info", title: "Stored analysis", text: "Imported from result files that already exist. Nothing here was executed just now. Each stage lists the file it came from, with its time and short hash." },
  validated_only: { tone: "warn", title: "Validated, but not analysable by the current engine", text: "The engine can only analyse its two reference applications. No stage was run and no result was invented." },
};

export default function AnalysisOverview() {
  const { run, events } = useWorkspace();
  const caps = useAsync(() => api.capabilities(), []);
  if (!run) return <Skeleton className="h-64" />;
  const har = run.inputs.har ?? {}, repo = run.inputs.repository ?? {}, sc = SCOPE[run.scope];
  return (
    <div className="space-y-5">
      {sc && <Banner tone={sc.tone} title={sc.title}>{sc.text}</Banner>}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="The reported issue" right={<SourceBadge source="stored" label="YOUR INPUT" />}><p className="whitespace-pre-wrap text-sm">{run.inputs.issue}</p></Card>
        <Card title="Inputs" right={<SourceBadge source={run.mode === "live" ? "live" : "stored"} />}>
          <dl><KV k="HAR file" v={har.filename ?? "-"} /><KV k="Size" v={har.size_bytes ? bytes(har.size_bytes) : "-"} /><KV k="sha256" v={<Mono>{String(har.sha256 ?? "").slice(0, 12)}</Mono>} />
            {har.entries !== undefined && <KV k="Requests" v={`${har.entries}${har.relevant_entries !== undefined ? ` (${har.relevant_entries} relevant)` : ""}`} />}
            {har.redactions !== undefined && <KV k="Secrets redacted" v={har.redactions} />}
            <KV k="Repository" v={repo.display ?? "-"} /><KV k="Access" v={repo.access_status ?? "-"} />
            <KV k="Dependency mode" v={run.inputs.config?.flow_mode ?? "v1"} /></dl>
          {(har.warnings ?? []).map((w: string) => <p key={w} className="mt-2 text-xs text-warn">{w}</p>)}
        </Card>
      </div>
      <Card title="Stage status" subtitle="Status comes from the run record and its event log. There are no progress percentages." right={<SourceBadge source={run.mode === "live" ? "live" : "stored"} />}>
        <Offline error={caps.error} offline={caps.offline} />
        <StageTable caps={caps.data} />
      </Card>
      <Card title="Execution events" subtitle="Append-only log with a sequence number per event. It survives a page refresh." right={<SourceBadge source={run.mode === "live" ? "live" : "stored"} />}>
        <EventTimeline events={events} />
      </Card>
    </div>
  );
}
