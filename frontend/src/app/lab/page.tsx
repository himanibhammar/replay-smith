"use client";
import { AlgorithmLab } from "@/components/algorithms/AlgorithmLab";
import { Offline } from "@/components/ui/Offline";
import { PageHeader } from "@/components/ui/PageHeader";
import { Banner, Card, Skeleton } from "@/components/ui/Primitives";
import { SourceBadge } from "@/components/ui/Badges";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function LabPage() {
  const lab = useAsync(() => api.labIndex(), []);
  const rs = useAsync(() => api.researchStatus(), []);
  const claims = (rs.data?.claims ?? []).filter((c) => ["C3", "C5", "C6", "C7", "C19"].includes(c.id));
  return (
    <div className="space-y-6">
      <PageHeader title="Algorithm Lab" subtitle="Compare the minimization algorithms and replay what each one did, candidate by candidate." />
      <Banner tone="info" title="Research results, not general performance">Everything here is from synthetic DemoShop workflows. ReplayDD v2 is not adopted; cdd_lite is our own experimental re-implementation. No algorithm is labelled best.</Banner>
      {lab.error ? <Offline error={lab.error} offline={lab.offline} /> : !lab.data ? <Skeleton className="h-96" /> : <AlgorithmLab lab={lab.data} />}
      <Card title="What the evidence says" subtitle="Read at run time from paper/CLAIMS_TO_EVIDENCE.md" right={<SourceBadge source="stored" />}>
        <ul className="space-y-3 text-sm">{claims.map((c) => <li key={c.id}><span className="font-semibold">{c.id} · {c.status}.</span> {c.claim}<p className="text-muted">{c.wording}</p></li>)}</ul>
      </Card>
    </div>
  );
}
