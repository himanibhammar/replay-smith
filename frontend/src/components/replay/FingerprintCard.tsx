import type { ReplayView } from "@/lib/api/types";
import { SourceBadge, StatusChip } from "../ui/Badges";
import { Card, KV, Mono } from "../ui/Primitives";

export function FingerprintCard({ view }: { view: ReplayView }) {
  const rec = view.recorded.entries.find((e) => e.index === view.recorded.first_failure_index);
  const buggy = view.replays.find((r) => r.mode === "buggy");
  const fixed = view.replays.find((r) => r.mode === "fixed");
  const sf = view.stored_fingerprint?.summary;
  return (
    <Card title="Failure fingerprint match" subtitle="Does replay reproduce the failure that was recorded?" right={<SourceBadge source={buggy ? "live" : sf ? "stored" : "deferred"} label={buggy ? "LIVE RUN" : sf ? "STORED RESULT" : "NOT RUN"} />}>
      <div className="grid gap-5 md:grid-cols-2" data-testid="fingerprint">
        <div><h3 className="mb-1 text-sm font-semibold">Recorded</h3>
          {rec ? <dl><KV k="Failing request" v={<Mono>{rec.method} {rec.path}</Mono>} /><KV k="Status" v={rec.status} /><KV k="Step" v={rec.index} /></dl> : <p className="text-sm text-muted">The recording contains no response with status 400 or above.</p>}</div>
        <div><h3 className="mb-1 text-sm font-semibold">Replayed</h3>
          {buggy ? (
            <dl><KV k="Assessment" v={buggy.assessment ?? "-"} /><KV k="Category" v={buggy.failure?.category ?? "-"} /><KV k="Status" v={buggy.failure?.http_status ?? "-"} /><KV k="Failing step" v={buggy.failure?.failing_step ?? "-"} />
              <KV k="Failing path" v={<Mono>{buggy.failure?.failing_path ?? "-"}</Mono>} /><KV k="Structural hash" v={<Mono>{(buggy.failure?.structural_hash ?? "-").slice(0, 12)}</Mono>} />
              <KV k="Fixed-app control" v={fixed ? (fixed.failed === 0 ? "no failing step" : `${fixed.failed} failing step(s)`) : "not run"} /></dl>
          ) : sf ? (
            <dl><KV k="Assessment" v={sf.assessment ?? "-"} /><KV k="Category" v={sf.category ?? "-"} /><KV k="Status" v={sf.http_status ?? "-"} /><KV k="Failing step" v={sf.failing_step ?? "-"} /><KV k="Failing path" v={<Mono>{sf.failing_path ?? "-"}</Mono>} /><KV k="Structural hash" v={<Mono>{String(sf.structural_hash ?? "-").slice(0, 12)}</Mono>} /></dl>
          ) : <p className="text-sm text-muted">No replay result for this analysis ({view.replay_stage.status.replace(/_/g, " ")}).</p>}
        </div>
      </div>
      {buggy?.failure?.error_pattern && <p className="mt-3 rounded-lg bg-err-bg px-3 py-2 text-sm text-err"><strong>Observed error:</strong> {buggy.failure.error_pattern}</p>}
      {sf?.error_pattern && !buggy && <p className="mt-3 rounded-lg bg-err-bg px-3 py-2 text-sm text-err"><strong>Stored error:</strong> {String(sf.error_pattern)}</p>}
      {buggy && rec && buggy.failure?.http_status === rec.status && buggy.failure.failing_step === rec.index && <p className="mt-3 text-sm text-ok" data-testid="match">Match: the replay failed at the same step with the same status as the recording.</p>}
      {view.replay_stage.note && <p className="mt-2 text-xs text-muted">{view.replay_stage.note}</p>}
      <div className="mt-2"><StatusChip status={view.replay_stage.status as any} size="sm" /></div>
    </Card>
  );
}
