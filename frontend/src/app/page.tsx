"use client";
import { FileSearch, PlusCircle } from "lucide-react";
import Link from "next/link";
import { Pipeline } from "@/components/analysis/Pipeline";
import { RunList } from "@/components/analysis/RunList";
import { SourceBadge } from "@/components/ui/Badges";
import { Button, Card, EmptyState, Skeleton } from "@/components/ui/Primitives";
import { Offline } from "@/components/ui/Offline";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function OverviewPage() {
  const runs = useAsync(() => api.listAnalyses(), []);
  const caps = useAsync(() => api.capabilities(), []);
  const stats = runs.data?.stats;
  const tiles: [string, number | undefined][] = [
    ["Total analyses", stats?.total], ["Completed", stats?.completed], ["Failed", stats?.failed],
    ["Regression tests generated", stats?.generated_regression_tests], ["Validated repairs", stats?.validated_repairs], ["Open pull requests", stats?.open_pull_requests],
  ];
  return (
    <div className="space-y-8">
      <header className="rounded-card bg-gradient-to-br from-primary-soft to-cream px-8 py-9">
        <h1 className="text-3xl font-bold">ReplaySmith</h1>
        <p className="mt-2 text-lg text-muted">Turn production failures into reproducible regression tests.</p>
        <div className="mt-5 flex flex-wrap gap-3">
          <Link href="/new"><Button variant="primary"><PlusCircle className="h-4 w-4" aria-hidden /> New Analysis</Button></Link>
          <Link href="/research"><Button><FileSearch className="h-4 w-4" aria-hidden /> What is proven and what is not</Button></Link>
        </div>
      </header>
      <Offline error={runs.error} offline={runs.offline} />

      <Card title="Project statistics" subtitle="Counted from the analyses persisted on this machine. Stored analyses are imported from existing result files." right={<SourceBadge source="live" label="PERSISTED RUNS" />}>
        <dl className="grid grid-cols-2 gap-4 md:grid-cols-6">
          {tiles.map(([k, v]) => (
            <div key={k} className="rounded-lg bg-primary-soft/70 p-3"><dt className="text-xs text-muted">{k}</dt><dd className="mt-1 font-display text-2xl font-semibold" data-testid={`stat-${k}`}>{runs.loading ? <Skeleton className="h-7 w-10" /> : v ?? "-"}</dd></div>
          ))}
        </dl>
        <p className="mt-3 text-xs text-muted">Validated repairs and open pull requests stay at 0: repair is deferred (no model access) and no real pull request has been opened.</p>
      </Card>

      <Card title="Recent analyses" right={<Link href="/history" className="text-sm text-primary-strong hover:underline">View all</Link>}>
        {runs.loading ? <Skeleton className="h-20" /> : (runs.data?.analyses.length ?? 0) === 0 ? (
          <EmptyState icon={<FileSearch className="h-8 w-8" />} title="No analyses yet" action={<Link href="/new"><Button variant="primary">Start your first analysis</Button></Link>}>
            Upload a HAR file of a failed session, or open one of the stored benchmark analyses from the history page.
          </EmptyState>
        ) : <RunList runs={runs.data!.analyses.slice(0, 5)} />}
      </Card>

      <Card title="The ReplaySmith pipeline" subtitle="Select a stage to see what it does and how far it is implemented in this build." right={<SourceBadge source="stored" label="CAPABILITY INVENTORY" />}>
        {caps.loading ? <Skeleton className="h-24" /> : caps.data ? <Pipeline caps={caps.data} /> : <Offline error={caps.error} offline={caps.offline} />}
        {caps.data && !caps.data.browser_capture.available && (
          <p className="mt-4 rounded-lg bg-warn-bg px-3 py-2 text-sm text-warn"><strong>No browser view.</strong> {caps.data.browser_capture.reason}</p>
        )}
      </Card>
    </div>
  );
}
