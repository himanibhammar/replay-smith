import type { AlgorithmsView } from "@/lib/api/types";
import { SourceBadge } from "../ui/Badges";
import { Banner, Card } from "../ui/Primitives";

const TONE: Record<string, string> = { Essential: "bg-ok-bg text-ok", Noise: "bg-cream text-muted ring-1 ring-line", Unclear: "bg-warn-bg text-warn" };

export function NecessityMatrix({ nec }: { nec: AlgorithmsView["necessity"] }) {
  return (
    <Card title="Necessity Map" subtitle="Which recorded steps the failure needs (counterfactual deletion experiments)" right={nec.available ? <SourceBadge source="stored" label="STORED RESULT" /> : <SourceBadge source="deferred" label="NOT RUN" />}>
      {!nec.available ? <p className="text-sm text-muted">{nec.reason}</p> : (
        <>
          <div className="mb-3"><Banner tone="info">{nec.note}</Banner></div>
          <div className="overflow-x-auto"><table className="w-full text-left text-sm" data-testid="necessity"><thead className="bg-cream text-xs text-muted"><tr><th className="px-2 py-1.5">#</th><th>Interaction</th><th>Engine label</th><th>Shown as</th></tr></thead><tbody>
            {nec.rows!.map((r) => <tr key={r.index} className="border-t border-line/60"><td className="px-2 py-1.5">{r.index}</td><td className="font-mono text-xs">{r.interaction.replace(/^i\d+: /, "")}</td><td className="font-mono text-xs">{r.engine_label}</td>
              <td><span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${TONE[r.class]}`}>{r.class}</span></td></tr>)}
          </tbody></table></div>
          <p className="mt-2 text-xs text-muted">{nec.experiments} counterfactual experiments were run. Uncertainty: <strong>Unclear</strong> means the experiments did not settle it. Source: <code>{nec.source?.path}</code> ({nec.source?.sha256_short}…).</p>
        </>
      )}
    </Card>
  );
}
