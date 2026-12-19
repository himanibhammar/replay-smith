import type { DeliveryView } from "@/lib/api/types";
import { SourceBadge } from "../ui/Badges";
import { Banner, Card, KV, Mono } from "../ui/Primitives";

export function DeliveryWorkspace({ view }: { view: DeliveryView }) {
  return (
    <div className="space-y-5">
      <Banner tone="warn" title={view.label}>{view.explanation}</Banner>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Git branch"><dl><KV k="Source branch" v={<Mono>{view.branch.source}</Mono>} /><KV k="Repair branch" v={view.branch.repair} /><KV k="Commit" v="none" /><KV k="Changed files" v="none" /></dl></Card>
        <Card title="Pull request" right={<SourceBadge source="deferred" label="NONE EXISTS" />}>
          <dl data-testid="pr"><KV k="Status" v={view.pull_request.status} /><KV k="PR URL" v="none" /><KV k="Title it would carry" v={view.pull_request.title_would_be} /></dl>
          <p className="mt-2 text-xs text-muted">Description, diff, generated tests and validation evidence will be attached only when a verified patch exists.</p>
        </Card>
      </div>
      <Card title="CI verification" right={<SourceBadge source="stored" label="REAL TEMPLATE, NO RUNS" />}>
        <p className="mb-2 text-sm">{view.ci.note}</p>
        {view.ci.template && <p className="mb-2 text-xs text-muted">Workflow template: <code>{view.ci.template}</code>. Steps it defines:</p>}
        <ol className="list-decimal space-y-0.5 pl-5 text-sm" data-testid="ci-steps">{view.ci.steps.map((s, i) => <li key={i}>{s} <span className="text-xs text-muted">(no run)</span></li>)}</ol>
      </Card>
      <Card title="Approval"><p className="text-sm">{view.approval.policy}</p><p className="mt-1 text-sm font-medium">Human review required: {view.approval.required ? "yes" : "no"}</p></Card>
      <Card title="Adapters that exist"><ul className="divide-y divide-line/70">{view.adapters.map((a) => <li key={a.name} className="flex justify-between py-2 text-sm"><span>{a.name}</span><span className="rounded-full bg-warn-bg px-2 py-0.5 text-xs font-semibold text-warn">{a.kind}</span></li>)}</ul></Card>
    </div>
  );
}
