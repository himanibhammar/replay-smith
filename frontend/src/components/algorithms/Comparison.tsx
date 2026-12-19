"use client";
import type { LabIndex } from "@/lib/api/types";
import { scale } from "@/lib/minimize";
import { CapabilityChip, SourceBadge } from "../ui/Badges";
import { Card } from "../ui/Primitives";

const METRICS: [keyof NonNullable<LabIndex["algorithms"][number]["stats"]>, string][] = [["evaluations", "Evaluations"], ["dependency_violating", "Dependency-violating candidates"], ["final_length", "Final workflow size"]];

export function Comparison({ lab }: { lab: LabIndex }) {
  const algs = lab.algorithms.filter((a) => a.stats);
  return (
    <Card title="Algorithm comparison" subtitle={lab.comparison ? `${lab.comparison.n_workflows} generated DemoShop workflows, medians with interquartile range` : "No stored comparison"} right={<SourceBadge source="stored" label="STORED RESULT" />}>
      {!lab.comparison ? <p className="text-sm text-muted">The stored comparison file is not available.</p> : (
        <>
          <ul className="mb-4 list-disc space-y-1 pl-5 text-sm" data-testid="lab-notes">{lab.comparison.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          {METRICS.map(([key, title]) => {
            const bars = algs.map((a) => ({ id: a.id, label: a.label, ...a.stats![key] }));
            const sc = scale(bars, 300);
            return (
              <figure key={key} className="mb-5" aria-label={`${title} by algorithm`}>
                <figcaption className="mb-1 text-sm font-semibold">{title} (lower is better)</figcaption>
                <svg width="100%" viewBox={`0 0 620 ${bars.length * 34 + 6}`} role="img" aria-label={`${title}: ` + bars.map((b) => `${b.label} median ${b.median}`).join(", ")}>
                  {bars.map((b, k) => (
                    <g key={b.id} transform={`translate(0,${k * 34 + 4})`} data-bar={`${key}-${b.id}`}>
                      <text x={0} y={17} fontSize={12} fill="var(--color-fg)">{b.label}</text>
                      <rect x={150} y={4} width={sc.x(b.median)} height={18} rx={4} fill={b.id === "replaydd" ? "var(--color-primary-strong)" : "var(--color-sage)"} />
                      <line x1={150 + sc.x(b.q1)} x2={150 + sc.x(b.q3)} y1={13} y2={13} stroke="var(--color-fg)" strokeWidth={2} />
                      <text x={150 + sc.x(b.q3) + 8} y={17} fontSize={12} fill="var(--color-fg)">{b.median} [{b.q1}–{b.q3}]</text>
                    </g>))}
                </svg>
              </figure>
            );
          })}
          <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="bg-cream text-xs text-muted"><tr><th className="px-2 py-1.5">Algorithm</th><th>Status</th><th>Evaluations</th><th>Dependency-violating</th><th>Final size</th><th>Verified 1-minimal</th></tr></thead><tbody>
            {lab.algorithms.map((a) => (
              <tr key={a.id} className="border-t border-line/60"><td className="px-2 py-1.5 font-medium">{a.label}</td><td><CapabilityChip capability={a.status === "experimental" ? "experimental" : "implemented"} /> <span className="text-xs text-muted">{a.status}</span></td>
                <td>{a.stats ? `${a.stats.evaluations.median} [${a.stats.evaluations.q1}–${a.stats.evaluations.q3}]` : "-"}</td><td>{a.stats ? `${a.stats.dependency_violating.median}` : "-"}</td><td>{a.stats ? a.stats.final_length.median : "-"}</td>
                <td>{a.minimality ? `${a.minimality.workflows_verified_1_minimal}/${lab.comparison!.n_workflows}` : "-"}</td></tr>))}
          </tbody></table></div>
          <p className="mt-3 text-xs text-muted">Source: <code>{lab.comparison.source.path}</code> (sha256 {lab.comparison.source.sha256_short}…, results file {lab.comparison.results_sha256_short}…), code commit {String(lab.comparison.meta.code_commit_tested).slice(0, 8)}. Descriptive; no algorithm is declared best here.</p>
        </>
      )}
    </Card>
  );
}
