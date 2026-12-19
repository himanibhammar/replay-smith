"use client";
import { Archive } from "lucide-react";
import { useState } from "react";
import { RunList } from "@/components/analysis/RunList";
import { Offline } from "@/components/ui/Offline";
import { PageHeader } from "@/components/ui/PageHeader";
import { Button, Card, EmptyState, Skeleton } from "@/components/ui/Primitives";
import { SourceBadge } from "@/components/ui/Badges";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

const BUGS = [["BUG-001", "Checkout fails after a fixed coupon"], ["BUG-002", "Last available unit rejected"], ["BUG-003", "Stock deducted twice"]];

export default function HistoryPage() {
  const runs = useAsync(() => api.listAnalyses(), []);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function open(bug: string) {
    setBusy(bug); setErr(null);
    try { await api.openStored(bug); await runs.reload(); } catch (e: any) { setErr(e.message); } finally { setBusy(null); }
  }
  return (
    <div className="space-y-6">
      <PageHeader title="Analysis History" subtitle="Live analyses you started, and stored analyses imported from the benchmark result files." />
      <Offline error={runs.error} offline={runs.offline} />
      <Card title="All analyses">
        {runs.loading ? <Skeleton className="h-24" /> : (runs.data?.analyses.length ?? 0) ? <RunList runs={runs.data!.analyses} /> : <EmptyState icon={<Archive className="h-8 w-8" />} title="Nothing here yet">Start a new analysis, or import a stored benchmark analysis below.</EmptyState>}
      </Card>
      <Card title="Stored benchmark analyses" subtitle="Imports the stage results already produced for DemoShop BUG-001/002/003. Nothing is re-run; evaluator-only content is never read." right={<SourceBadge source="stored" />}>
        <div className="grid gap-3 md:grid-cols-3">
          {BUGS.map(([id, label]) => (
            <div key={id} className="rounded-lg border border-line p-3"><p className="font-medium">{id}</p><p className="mb-3 text-sm text-muted">{label}</p>
              <Button loading={busy === id} disabled={!api.writable} onClick={() => void open(id)}>Open analysis</Button></div>
          ))}
        </div>
        {err && <p className="mt-3 text-sm text-err" role="alert">{err}</p>}
      </Card>
    </div>
  );
}
