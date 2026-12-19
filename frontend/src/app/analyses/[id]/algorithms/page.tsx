"use client";
import Link from "next/link";
import { useWorkspace } from "@/components/analysis/WorkspaceContext";
import { Comparison } from "@/components/algorithms/Comparison";
import { NecessityMatrix } from "@/components/algorithms/NecessityMatrix";
import { TracePanel } from "@/components/algorithms/AlgorithmLab";
import { CaveatList } from "@/components/ui/Caveats";
import { Offline } from "@/components/ui/Offline";
import { SourceBadge } from "@/components/ui/Badges";
import { Banner, Card, KV, Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function AlgorithmsPage({ params }: { params: { id: string } }) {
  const { run } = useWorkspace();
  const v = useAsync(() => api.algorithmsView(params.id), [params.id, run?.overall_status]);
  const lab = useAsync(() => api.labIndex(), []);
  if (v.error) return <Offline error={v.error} offline={v.offline} />;
  if (!v.data) return <Skeleton className="h-96" />;
  const d = v.data, m = d.minimization_summary;
  return (
    <div className="space-y-6">
      <Card title="Dynamic dependency inference" right={<SourceBadge source="live" label="ENGINE OUTPUT" />}>
        {d.dependency ? <p className="text-sm">{d.dependency.edges_total} edges inferred (value-flow {d.dependency.flow_mode}). Explore them on the <Link className="text-primary-strong underline" href={`/analyses/${params.id}/workflow`}>Workflow</Link> screen.</p> : <p className="text-sm text-muted">No dependency inference for this analysis.</p>}
      </Card>
      <Card title="Workflow minimization" subtitle="ReplayDD (default) and the baselines" right={d.minimization.available ? <SourceBadge source="live" label="RECORDED TRACE" /> : <SourceBadge source="deferred" label="TRACE NOT RECORDED" />}>
        {m && <dl className="mb-4 grid gap-x-8 md:grid-cols-2"><KV k="This analysis (stored ReplayDD result)" v={`${m.original} → ${m.minimized} steps`} /><KV k="Evaluations / oracle executions" v={`${m.evaluations} / ${m.oracle_executions}`} /><KV k="1-minimal" v={String(m.is_1_minimal)} /><KV k="Invalid candidates avoided statically" v={m.invalid_avoided} /></dl>}
        {d.minimization.available ? (
          <>
            <div className="mb-3"><Banner tone="info">Candidate trace of the {d.minimization.workflow}{d.minimization.same_workflow === true ? " (this analysis)" : ` (${d.minimization.same_workflow})`}.</Banner></div>
            {lab.data ? <TracePanel lab={lab.data} /> : <Skeleton className="h-64" />}
          </>
        ) : <Banner tone="warn" title="Trace not recorded">{d.minimization.reason}</Banner>}
      </Card>
      {lab.data && d.minimization.available && <Comparison lab={lab.data} />}
      <NecessityMatrix nec={d.necessity} />
      <CaveatList items={[...d.caveats.minimization, ...d.caveats.necessity]} />
    </div>
  );
}
