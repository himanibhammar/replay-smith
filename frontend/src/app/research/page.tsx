"use client";
import { PageHeader } from "@/components/ui/PageHeader";
import { Banner, Card, Mono, Skeleton } from "@/components/ui/Primitives";
import { SourceBadge } from "@/components/ui/Badges";
import { Offline } from "@/components/ui/Offline";
import { api } from "@/lib/api/client";
import { when } from "@/lib/format";
import { useAsync } from "@/hooks/useAsync";

const tone = (s: string) => (s.startsWith("SUPPORTED") ? "bg-ok-bg text-ok" : s.startsWith("NOT") ? "bg-err-bg text-err" : s.startsWith("PENDING") ? "bg-cream text-muted ring-1 ring-line" : "bg-warn-bg text-warn");

export default function ResearchPage() {
  const rs = useAsync(() => api.researchStatus(), []);
  const d = rs.data;
  return (
    <div className="space-y-6">
      <PageHeader title="Research status" subtitle="What is supported by evidence, what is partial and what is not. Read at run time from the paper's claims-to-evidence table; nothing here is hand-written prose." right={<SourceBadge source="stored" />} />
      <Offline error={rs.error} offline={rs.offline} />
      {rs.loading && <Skeleton className="h-40" />}
      {d && <p className="text-xs text-muted">Source <Mono>{d.source}</Mono> · {when(d.mtime)} · sha256 <Mono>{d.sha256_short}</Mono></p>}
      {d?.claims.length === 0 && d.available && <Banner tone="warn">The claims file has no parsable rows.</Banner>}
      <div className="space-y-3">
        {d?.claims.map((c) => (
          <Card key={c.id} id={c.id}>
            <div className="flex flex-wrap items-center gap-2"><span className="font-display font-semibold">{c.id}</span><span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${tone(c.status)}`}>{c.status}</span></div>
            <p className="mt-1 text-sm">{c.claim}</p><p className="mt-1 text-sm text-muted">{c.wording}</p>
            {c.artifacts.length > 0 && <p className="mt-2 break-all font-mono text-[11px] text-muted">{c.artifacts.map((a) => `${a.path} (${a.sha16})`).join(" · ")}</p>}
          </Card>
        ))}
      </div>
      {(d?.weak_points?.length ?? 0) > 0 && <Card title="Known weak points"><ul className="list-disc space-y-1 pl-5 text-sm">{d!.weak_points!.map((w) => <li key={w}>{w}</li>)}</ul></Card>}
    </div>
  );
}
