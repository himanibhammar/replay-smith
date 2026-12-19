"use client";
import { useState } from "react";
import type { EdgeKind, ReplayView, WorkflowView } from "@/lib/api/types";
import { KINDS, KIND_LABEL, confirmation, describe } from "@/lib/workflow";
import { SourceBadge } from "../ui/Badges";
import { Banner, Card, EmptyState } from "../ui/Primitives";
import { EdgeDetail, NodeDetail } from "./WorkflowDetail";
import { WorkflowGraph } from "./WorkflowGraph";

type Tab = "graph" | "requests" | "dependencies";

export function WorkflowExplorer({ view, replay }: { view: WorkflowView; replay: ReplayView | null }) {
  const [tab, setTab] = useState<Tab>("graph");
  const [show, setShow] = useState<Record<EdgeKind, boolean>>({ sequence: true, credential: false, data: true, ambiguous: true });
  const [selNode, setSelNode] = useState<number | null>(null);
  const [selEdge, setSelEdge] = useState<string | null>(null);
  if (!view.available) return <Card><EmptyState title="No workflow was reconstructed">{view.reason}</EmptyState></Card>;
  const edge = view.edges.find((e) => e.id === selEdge) ?? null;
  const pickNode = (i: number) => { setSelNode(i); setSelEdge(null); };
  const pickEdge = (id: string) => { setSelEdge(id); setSelNode(null); };
  const deps = view.edges.filter((e) => e.kind !== "sequence");
  const c = view.edge_counts!;
  const tabs: [Tab, string][] = [["graph", "Dependency graph"], ["requests", "Requests"], ["dependencies", `Dependencies (${deps.length})`]];
  return (
    <div className="space-y-5">
      <Card title="Reconstructed workflow" subtitle={`${view.nodes.length} requests · ${c.credential} credential edges · ${c.data} inferred data edges · ${c.ambiguous} ambiguous · ${view.unresolved.length} unresolved references`}
            right={<SourceBadge source={view.source === "live" ? "live" : "live"} label={view.source === "live" ? "LIVE RUN" : "COMPUTED NOW (FIXTURE HAR)"} />}>
        {view.source_note && <div className="mb-3"><Banner tone="warn">{view.source_note}</Banner></div>}
        <p className="mb-3 text-sm text-muted">Nodes are the recorded requests. Edges come from the engine&apos;s value-flow analysis (v{(view.flow_mode ?? "v1").replace("v", "")}). Only order edges are certain; dependency edges are inferences, and the label says whether the engine confirmed them.</p>
        <div role="tablist" className="mb-4 flex gap-1 border-b border-line">
          {tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={`-mb-px border-b-2 px-3 py-1.5 text-sm ${tab === k ? "border-primary-strong font-medium text-primary-strong" : "border-transparent text-muted"}`}>{l}</button>)}
        </div>
        {tab === "graph" && (
          <>
            <p className="mb-2 text-xs text-muted">Credential reuse is hidden by default: the same login token appears in almost every request and would hide the other edges.</p>
            <fieldset className="mb-3 flex flex-wrap gap-4"><legend className="sr-only">Edge types</legend>
              {KINDS.map((k) => <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={show[k]} onChange={(e) => setShow({ ...show, [k]: e.target.checked })} /> {KIND_LABEL[k]} ({c[k]})</label>)}
            </fieldset>
            <WorkflowGraph view={view} show={show} selNode={selNode} selEdge={selEdge} onNode={pickNode} onEdge={pickEdge} />
          </>
        )}
        {tab === "requests" && (
          <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="bg-cream text-xs text-muted"><tr><th className="px-2 py-1.5">#</th><th>Method</th><th>Path</th><th>Status</th><th>In</th><th>Out</th></tr></thead><tbody>
            {view.nodes.map((n) => (
              <tr key={n.index} onClick={() => pickNode(n.index)} className={`cursor-pointer border-t border-line/60 hover:bg-primary-soft ${selNode === n.index ? "bg-primary-light/60" : ""}`}>
                <td className="px-2 py-1.5">{n.index}</td><td className="font-mono">{n.method}</td><td className="font-mono">{n.path}</td><td>{n.status ?? "-"}</td>
                <td>{deps.filter((e) => e.to === n.index && e.from !== n.index).length}</td><td>{deps.filter((e) => e.from === n.index && e.to !== n.index).length}</td></tr>))}
          </tbody></table></div>
        )}
        {tab === "dependencies" && (
          deps.length === 0 ? <p className="text-sm text-muted">The engine found no value dependencies.</p> : (
            <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="bg-cream text-xs text-muted"><tr><th className="px-2 py-1.5">From</th><th>To</th><th>Type</th><th>Where</th><th>Status</th></tr></thead><tbody>
              {deps.map((e) => (
                <tr key={e.id} onClick={() => pickEdge(e.id)} className={`cursor-pointer border-t border-line/60 hover:bg-primary-soft ${selEdge === e.id ? "bg-primary-light/60" : ""}`}>
                  <td className="px-2 py-1.5">{e.from}</td><td>{e.to}</td><td>{KIND_LABEL[e.kind]}</td><td className="font-mono text-xs">{e.producer?.path} → {e.consumer?.path}</td><td>{confirmation(e)}</td></tr>))}
            </tbody></table></div>
          )
        )}
      </Card>

      <Card title={edge ? `Edge: step ${edge.from} to step ${edge.to}` : selNode !== null ? `Step ${selNode}` : "Inspector"} subtitle={edge ? KIND_LABEL[edge.kind] : undefined}>
        {edge ? <EdgeDetail edge={edge} /> : selNode !== null ? <NodeDetail view={view} index={selNode} replay={replay} onEdge={pickEdge} /> : <p className="text-sm text-muted">Select a step or a dependency edge in the graph, or a row in a table, to inspect it. Credential values are never shown.</p>}
      </Card>

      <Card title="Unresolved references" subtitle="Request values the engine could not trace to an earlier response" right={<span className="text-xs text-muted">{view.unresolved.length}</span>}>
        {view.unresolved.length === 0 ? <p className="text-sm text-muted">None.</p> : (
          <div tabIndex={0} role="region" aria-label="Request table (scrollable)" className="max-h-64 overflow-auto"><table className="w-full text-left text-xs"><thead className="sticky top-0 bg-cream text-muted"><tr><th className="px-2 py-1.5">Step</th><th>Location</th><th>Path</th><th>Value</th></tr></thead><tbody data-testid="unresolved">
            {view.unresolved.map((u, i) => <tr key={i} className="border-t border-line/60"><td className="px-2 py-1">{u.step}</td><td>{u.location}</td><td className="font-mono">{u.path}</td><td className="font-mono">{u.value_preview}</td></tr>)}</tbody></table></div>
        )}
        <p className="mt-2 text-xs text-muted">Most of these are ordinary constants (path words, fixed fields), not missing data. They are listed so nothing is hidden.</p>
      </Card>
    </div>
  );
}
