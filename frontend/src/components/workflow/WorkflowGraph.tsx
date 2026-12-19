"use client";
import type { EdgeKind, WorkflowView } from "@/lib/api/types";
import { KINDS, KIND_LABEL, NODE_H, NODE_W, TOP, layout, nodeTone } from "@/lib/workflow";

export const EDGE_STYLE: Record<EdgeKind, { stroke: string; dash?: string; width: number }> = {
  sequence: { stroke: "var(--color-muted)", width: 1.5 }, credential: { stroke: "var(--color-sage-strong)", dash: "2 4", width: 1.6 },
  data: { stroke: "var(--color-primary-strong)", width: 2.4 }, ambiguous: { stroke: "var(--color-warning)", dash: "6 4", width: 2 },
};

export function WorkflowGraph({ view, show, selNode, selEdge, onNode, onEdge }: { view: WorkflowView; show: Record<EdgeKind, boolean>; selNode: number | null; selEdge: string | null; onNode: (i: number) => void; onEdge: (id: string) => void }) {
  const L = layout(view.nodes, view.edges);
  const seq = view.edges.filter((e) => e.kind === "sequence");
  return (
    <div className="overflow-x-auto rounded-lg border border-line bg-surface" data-testid="wf-graph">
      <svg width={L.width} height={L.height} role="group" aria-label="Workflow dependency graph" className="block">
        <defs>
          <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 L8 4 L0 8 z" fill="var(--color-muted)" /></marker>
          <marker id="arrow-data" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 L8 4 L0 8 z" fill="var(--color-primary-strong)" /></marker>
        </defs>
        {show.sequence && seq.map((e) => (
          <line key={e.id} x1={L.x(e.from) + NODE_W} y1={TOP + NODE_H / 2} x2={L.x(e.to)} y2={TOP + NODE_H / 2} stroke="var(--color-muted)" strokeWidth={1.5} markerEnd="url(#arrow)" />
        ))}
        {L.arcs.filter((a) => show[a.edge.kind]).map((a) => {
          const st = EDGE_STYLE[a.edge.kind]; const sel = selEdge === a.edge.id;
          return (
            <g key={a.edge.id} data-edge={a.edge.id} data-kind={a.edge.kind}>
              <path d={a.d} fill="none" stroke={st.stroke} strokeWidth={sel ? st.width + 2 : st.width} strokeDasharray={st.dash} opacity={selEdge && !sel ? 0.35 : 1} markerEnd={a.edge.kind === "data" ? "url(#arrow-data)" : undefined} />
              <path d={a.d} fill="none" stroke="transparent" strokeWidth={14} className="cursor-pointer" tabIndex={0} role="button" aria-label={`${KIND_LABEL[a.edge.kind]} from step ${a.edge.from} to step ${a.edge.to}`}
                    onClick={() => onEdge(a.edge.id)} onKeyDown={(ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onEdge(a.edge.id); } }} />
            </g>
          );
        })}
        {view.nodes.map((n) => {
          const sel = selNode === n.index; const tone = nodeTone(n); const shown = n.path.length > 19 ? "…" + n.path.slice(-18) : n.path;
          return (
            <g key={n.index} transform={`translate(${L.x(n.index)},${TOP})`} tabIndex={0} role="button" aria-describedby={`node-desc-${n.index}`} aria-pressed={sel} data-node={n.index}
               onClick={() => onNode(n.index)} onKeyDown={(ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onNode(n.index); } }} className="cursor-pointer outline-none focus-visible:[&>rect]:stroke-[3]">
              <desc id={`node-desc-${n.index}`}>{`Step ${n.index}: ${n.method} ${n.path}`}</desc>
              <rect width={NODE_W} height={NODE_H} rx={10} fill={sel ? "var(--color-primary-light)" : tone === "err" ? "var(--color-error-bg)" : "var(--color-surface)"} stroke={sel ? "var(--color-primary-strong)" : tone === "err" ? "var(--color-error)" : "var(--color-border)"} strokeWidth={sel ? 2.5 : 1.5} />
              <text x={10} y={20} fontSize={12} fontWeight={600} fill="var(--color-fg)">{n.index}. {n.method}</text>
              <text x={NODE_W - 10} y={20} fontSize={12} textAnchor="end" fill={tone === "err" ? "var(--color-error)" : "var(--color-muted)"}>{n.status ?? ""}</text>
              <text x={10} y={40} fontSize={11} fontFamily="JetBrains Mono, monospace" fill="var(--color-fg)">{shown}</text>
            </g>
          );
        })}
      </svg>
      <ul className="flex flex-wrap gap-x-5 gap-y-1 border-t border-line px-4 py-2 text-xs text-muted" aria-label="Edge legend">
        {KINDS.map((k) => (
          <li key={k} className="flex items-center gap-2"><svg width="28" height="8" aria-hidden><line x1="0" y1="4" x2="28" y2="4" stroke={EDGE_STYLE[k].stroke} strokeWidth={EDGE_STYLE[k].width} strokeDasharray={EDGE_STYLE[k].dash} /></svg>{KIND_LABEL[k]}</li>
        ))}
      </ul>
    </div>
  );
}
