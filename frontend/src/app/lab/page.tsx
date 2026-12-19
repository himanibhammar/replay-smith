"use client";
import { PageHeader } from "@/components/ui/PageHeader";
import { Banner, Card } from "@/components/ui/Primitives";
import { CapabilityChip, SourceBadge } from "@/components/ui/Badges";
import { Offline } from "@/components/ui/Offline";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

const ALGS = [
  { name: "ReplayDD", cap: "implemented", note: "The project's dependency- and state-aware minimizer (value-flow v1 default). v2 graph is experimental and was NOT adopted: it failed its pre-registered adoption rule on development and final data." },
  { name: "ddmin", cap: "implemented", note: "Classic delta debugging, our implementation, used as a baseline." },
  { name: "ProbDD", cap: "implemented", note: "Probabilistic delta debugging, our implementation from the paper, used as a baseline." },
  { name: "cdd_lite", cap: "experimental", note: "Our own dependency-aware re-implementation, NOT the published CDD tool. Best in the reported comparison with the v2 graph; opt-in and not a default." },
  { name: "Necessity Map", cap: "partial", note: "Counterfactual labels. Only Essential / Noise / Unclear are meaningful; the TRIGGER claim is retired." },
];

export default function LabPage() {
  const rs = useAsync(() => api.researchStatus(), []);
  const claims = (rs.data?.claims ?? []).filter((c) => ["C3", "C5", "C6", "C7", "C19"].includes(c.id));
  return (
    <div className="space-y-6">
      <PageHeader title="Algorithm Lab" subtitle="The research core. The interactive step-by-step playback arrives in phase 5; today this page states honestly what exists." />
      <Banner tone="info" title="Playback is not built yet">Stored experiments keep counts (evaluations, outcomes, final size) but not per-candidate traces. Phase 5 adds an additive recorder outside the sealed files, and shows &quot;trace not recorded&quot; wherever no trace exists.</Banner>
      <Card title="Algorithms in this build" right={<SourceBadge source="stored" label="CAPABILITY INVENTORY" />}>
        <ul className="divide-y divide-line/70">{ALGS.map((a) => <li key={a.name} className="py-3"><div className="flex items-center gap-2"><span className="font-medium">{a.name}</span><CapabilityChip capability={a.cap} /></div><p className="mt-1 text-sm text-muted">{a.note}</p></li>)}</ul>
      </Card>
      <Card title="What the evidence says" subtitle="Read at run time from paper/CLAIMS_TO_EVIDENCE.md" right={<SourceBadge source="stored" />}>
        <Offline error={rs.error} offline={rs.offline} />
        <ul className="space-y-3 text-sm">{claims.map((c) => <li key={c.id}><span className="font-semibold">{c.id} · {c.status}.</span> {c.claim}<p className="text-muted">{c.wording}</p></li>)}</ul>
      </Card>
    </div>
  );
}
