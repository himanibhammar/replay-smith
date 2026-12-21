import Link from "next/link";
import { Lock, ServerOff } from "lucide-react";
import type { RepairView } from "@/lib/api/types";
import { SourceBadge } from "../ui/Badges";
import { Banner, Card, EmptyState, KV } from "../ui/Primitives";

export function RepairWorkspace({ view }: { view: RepairView }) {
  const b = view.budget ?? {};
  const plans: any[] = b.plan_costs?.rows ?? [];
  return (
    <div className="space-y-5">
      <Banner tone="info" title="Repair is deferred">{view.reason} The <Link href="/demo" className="font-medium underline">Repair demo</Link> page runs the repair path on two reference scenarios (stored, mock and, with your approval, one real request).</Banner>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Repair agent" right={<SourceBadge source="deferred" label="DEFERRED" />}>
          <dl data-testid="agent"><KV k="Status" v={view.agent.status} /><KV k="Model provider" v={view.agent.provider} /><KV k="Model" v={view.agent.model} /><KV k="Attempts so far" v={view.agent.attempts.length} />
            <KV k="Aider version (frozen)" v={view.agent.aider.version ?? "-"} /><KV k="Edit format (frozen)" v={view.agent.aider.edit_format ?? "-"} /></dl>
          <p className="mt-2 text-xs text-muted">No model output is shown because none exists.</p>
        </Card>
        <Card title="Patch comparison" right={<SourceBadge source="deferred" label="DEFERRED" />}>
          <EmptyState icon={<ServerOff className="h-8 w-8" />} title="No candidate patch">{view.patch.reason}</EmptyState>
        </Card>
      </div>
      <Card title="Where code runs" subtitle="Host, Docker sandbox and Aider's environment are different, and not equally isolated" right={<SourceBadge source="stored" label="FROM ENGINE CONFIGURATION" />}>
        <div className="grid gap-4 md:grid-cols-2" data-testid="isolation">
          <div className="rounded-lg border border-line p-3"><h3 className="mb-1 flex items-center gap-2 text-sm font-semibold"><Lock className="h-4 w-4" aria-hidden />ValidationEngine: {view.sandbox.validation_engine.mode}</h3><p className="text-sm">{view.sandbox.validation_engine.details}</p></div>
          <div className="rounded-lg border border-warn/40 bg-warn-bg/40 p-3"><h3 className="mb-1 text-sm font-semibold">Aider: {view.sandbox.aider_runtime.mode}</h3><p className="text-sm">{view.sandbox.aider_runtime.details}</p></div>
        </div>
        <h3 className="mb-1 mt-4 text-sm font-semibold">Sandbox monitoring</h3>
        <dl>{Object.entries(view.sandbox.monitoring).filter(([k]) => k !== "reason").map(([k, v]) => <KV key={k} k={k.replace(/_/g, " ")} v={v} />)}</dl>
        <p className="mt-1 text-xs text-muted">{view.sandbox.monitoring.reason} The UI offers no terminal and no file access to the host or the sandbox.</p>
      </Card>
      <Card title="Independent verification pipeline" subtitle="What a candidate patch must pass">
        <ol className="list-decimal space-y-1 pl-5 text-sm">{view.verification_steps.map((s) => <li key={s}>{s} <span className="text-xs text-muted">(not started)</span></li>)}</ol>
        <p className="mt-2 text-sm">{view.verification_note}</p>
      </Card>
      <Card title="Budget and experiment (read-only)" right={<SourceBadge source="stored" label="STORED RESULT" />}>
        {!b.available ? <p className="text-sm text-muted">The frozen budget file is not available.</p> : (
          <>
            <dl><KV k="Freeze" v={`${b.freeze?.version} (${b.freeze?.experiment_code_sealed ? "code sealed" : "unsealed"})`} /><KV k="Model calls made" v={b.model_calls_made} /><KV k="Key displayed" v="never" /></dl>
            {plans.length > 0 && <table className="mt-3 w-full text-left text-sm"><thead className="bg-cream text-xs text-muted"><tr><th className="px-2 py-1.5">Study</th><th>Attempts</th><th>Worst case</th><th>Allocation</th><th>Fits</th></tr></thead><tbody>{plans.map((p) => <tr key={p.study} className="border-t border-line/60"><td className="px-2 py-1.5">{p.study}</td><td>{p.attempts}</td><td>{p.worst_case}</td><td>{p.allocation}</td><td>{p.fits ? "yes" : "no"}</td></tr>)}</tbody></table>}
            <p className="mt-2 text-xs text-muted">Any rehearsal records are mock rehearsal, plumbing only.</p>
          </>)}
      </Card>
    </div>
  );
}
