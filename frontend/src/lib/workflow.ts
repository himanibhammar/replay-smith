import type { EdgeKind, WfEdge, WfNode, WorkflowView } from "./api/types";

export const KINDS: EdgeKind[] = ["sequence", "credential", "data", "ambiguous"];
export const KIND_LABEL: Record<EdgeKind, string> = { sequence: "Order", credential: "Credential reuse", data: "Data dependency (inferred)", ambiguous: "Ambiguous candidate" };
export const NODE_W = 150, NODE_H = 56, GAP = 40, TOP = 220, PAD = 30;

export interface Layout { width: number; height: number; x: (i: number) => number; arcs: { edge: WfEdge; d: string; lx: number; ly: number }[] }

/** Left-to-right row of nodes in recorded order; dependency edges are arcs above the row (taller for longer spans), order edges are short arrows. Pure. */
export function layout(nodes: WfNode[], edges: WfEdge[]): Layout {
  const x = (i: number) => PAD + i * (NODE_W + GAP);
  const width = PAD * 2 + Math.max(nodes.length, 1) * (NODE_W + GAP) - GAP;
  const arcs = edges.filter((e) => e.kind !== "sequence").map((e) => {
    const a = x(e.from) + NODE_W / 2, b = x(e.to) + NODE_W / 2, y = TOP;
    if (e.from === e.to) { const r = 18; return { edge: e, d: `M ${a - 12} ${y} C ${a - 40} ${y - 60}, ${a + 40} ${y - 60}, ${a + 12} ${y}`, lx: a, ly: y - 52 + 0 * r }; }
    const span = Math.abs(e.to - e.from);
    const h = Math.min(TOP - 20, 36 + span * 28 + (e.kind === "credential" ? 0 : 10));
    const mid = (a + b) / 2;
    return { edge: e, d: `M ${a} ${y} C ${a} ${y - h}, ${b} ${y - h}, ${b} ${y}`, lx: mid, ly: y - h * 0.75 };
  });
  return { width, height: TOP + NODE_H + 40, x, arcs };
}

export const edgesOf = (v: WorkflowView, i: number) => ({
  produces: v.edges.filter((e) => e.kind !== "sequence" && e.from === i && e.to !== i),
  consumes: v.edges.filter((e) => e.kind !== "sequence" && e.to === i && e.from !== i),
  internal: v.edges.filter((e) => e.kind !== "sequence" && e.from === i && e.to === i),
});
export const visibleEdges = (v: WorkflowView, on: Record<EdgeKind, boolean>) => v.edges.filter((e) => on[e.kind]);
export function describe(e: WfEdge): string {
  if (e.kind === "sequence") return `Step ${e.from} happens before step ${e.to} in the recording. This is order only, not a data dependency.`;
  const what = e.kind === "credential" ? "A secret value (token or password)" : e.kind === "ambiguous" ? "A value that more than one earlier response could have produced" : "A value";
  return `${what} found in step ${e.from} (${e.producer?.location} ${e.producer?.path}) also appears in step ${e.to} (${e.consumer?.location} ${e.consumer?.path}).`;
}
export const confirmation = (e: WfEdge) => (e.kind === "sequence" ? "n/a" : e.confirmed ? "confirmed by the engine" : "inferred, not confirmed");
export const nodeTone = (n: WfNode) => ((n.status ?? 0) >= 400 || Object.values(n.replay).includes("failed") ? "err" : "ok");
