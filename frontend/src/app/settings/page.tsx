"use client";
import { PageHeader } from "@/components/ui/PageHeader";
import { Banner, Card, KV, Mono, Skeleton } from "@/components/ui/Primitives";
import { SourceBadge } from "@/components/ui/Badges";
import { Offline } from "@/components/ui/Offline";
import { api, API_BASE, DATA_MODE } from "@/lib/api/client";
import { when } from "@/lib/format";
import { useAsync } from "@/hooks/useAsync";

export default function SettingsPage() {
  const s = useAsync(() => api.settings(), []);
  const b = useAsync(() => api.budget(), []);
  const bd = b.data as any;
  return (
    <div className="space-y-6">
      <PageHeader title="Settings" subtitle="Read-only. This UI never accepts, displays or stores a Gemini key or a GitHub token." />
      <Card title="Environment">
        <Offline error={s.error} offline={s.offline} />
        {s.loading ? <Skeleton className="h-16" /> : s.data && (
          <dl>
            <KV k="Data mode" v={DATA_MODE === "snapshot" ? "snapshot (stored results only)" : "live backend"} /><KV k="API" v={<Mono>{API_BASE}</Mono>} />
            <KV k="GITHUB_TOKEN set" v={s.data.github_token_present === null ? "not inspected (snapshot)" : s.data.github_token_present ? "yes" : "no"} />
            <KV k="GitHub metadata lookup" v={s.data.github_read_enabled ? "on (public, unauthenticated)" : "off (offline)"} />
            <KV k="Gemini key" v="never inspected by this UI" /><KV k="Model calls" v={s.data.model_calls} />
          </dl>
        )}
        <p className="mt-3 text-sm text-muted">The Gemini key lives only in the budget proxy&apos;s process environment. Set it with the secure-input snippet in <Mono>docs/research/PROMPT28_GEMINI_API_SETUP.md</Mono>.</p>
      </Card>
      <Card title="Budget and experiment" subtitle="Frozen plan for the later real run. Nothing has been spent." right={<SourceBadge source="stored" />}>
        <Offline error={b.error} offline={b.offline} />
        {b.loading ? <Skeleton className="h-24" /> : bd?.available && (
          <div className="space-y-5">
            <dl className="grid gap-x-8 sm:grid-cols-2">
              <KV k="Freeze version" v={bd.freeze.version} /><KV k="Supersedes" v={bd.freeze.supersedes} /><KV k="Policy" v={`${bd.freeze.policy_version} · ${bd.freeze.policy_sha256_short}`} />
              <KV k="Experiment code sealed" v={String(bd.freeze.experiment_code_sealed)} /><KV k="Aider" v={`${bd.freeze.aider_version} · ${bd.freeze.edit_format}`} /><KV k="Validation mode" v={bd.freeze.validation_mode} />
              <KV k="Spec packages frozen" v={bd.freeze.spec_packages} /><KV k="Run-order seed" v={bd.freeze.run_order_seed} />
            </dl>
            <p className="font-mono text-[11px] text-muted">{bd.freeze.source.path} · {when(bd.freeze.source.mtime)} · sha256 {bd.freeze.source.sha256_short}</p>
            <table className="w-full text-left text-sm"><thead className="text-xs uppercase text-muted"><tr><th className="py-1">Study</th><th>Attempts</th><th>Per attempt (worst)</th><th>Plan worst case</th><th>Allocation</th><th>Fits</th></tr></thead>
              <tbody>{(bd.plan_costs?.rows ?? []).map((r: any) => <tr key={r.study} className="border-t border-line/60"><td className="py-1.5 font-medium">{r.study}</td><td>{r.attempts}</td><td>{r.per_attempt || "-"}</td><td>{r.worst_case}</td><td>{r.allocation}</td><td>{r.fits ? "yes" : "NO"}</td></tr>)}</tbody></table>
            <p className="text-xs text-muted">{bd.plan_costs?.basis} Source: <Mono>{bd.plan_costs?.source.path}</Mono></p>
            <Banner tone="info" title={`Preflight: ${bd.preflight.verdict}`}>{bd.preflight.note} Refresh with <Mono>{bd.preflight.how_to_refresh}</Mono>.</Banner>
            <div className="flex flex-wrap items-center gap-2 text-sm"><SourceBadge source="mock" label="MOCK REHEARSAL, PLUMBING ONLY" />{bd.rehearsal && <span>{bd.rehearsal.n_runs} scripted runs against the local mock upstream. Not research results.</span>}</div>
            <p className="text-sm text-muted">Project ledger entries: <strong>{bd.ledger.entries}</strong>. {bd.ledger.note}</p>
          </div>
        )}
      </Card>
    </div>
  );
}
