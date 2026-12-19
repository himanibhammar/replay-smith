"use client";
import type { ReplayView, WfEdge, WorkflowView } from "@/lib/api/types";
import { fromRecorded } from "@/lib/replay";
import { confirmation, describe, edgesOf } from "@/lib/workflow";
import { KV, Mono } from "../ui/Primitives";
import { StepDetail } from "../replay/StepDetail";

export function EdgeDetail({ edge }: { edge: WfEdge }) {
  return (
    <div data-testid="edge-detail">
      <p className="mb-3 text-sm">{describe(edge)}</p>
      {edge.kind !== "sequence" && (
        <dl>
          <KV k="Classification" v={edge.classification ?? "-"} /><KV k="Status" v={confirmation(edge)} />
          <KV k="Value (extracted)" v={<Mono>{edge.value_preview ?? "-"}</Mono>} />
          <KV k="Source location" v={<Mono>step {edge.from}: {edge.producer?.location} {edge.producer?.path}</Mono>} />
          <KV k="Consumer location" v={<Mono>step {edge.to}: {edge.consumer?.location} {edge.consumer?.path}</Mono>} />
          <KV k="Matching method" v={<Mono>{edge.method}</Mono>} />
          <KV k="Rebinding operation" v={edge.placeholder ? <Mono>replace with {edge.placeholder}</Mono> : "none recorded by the engine"} />
          <KV k="Engine confidence score" v={typeof edge.confidence === "number" ? edge.confidence.toFixed(2) : "-"} />
        </dl>
      )}
      {edge.evidence && edge.evidence.length > 0 && (
        <div className="mt-3"><h4 className="mb-1 text-sm font-semibold">Matching evidence</h4><ul className="list-disc space-y-1 pl-5 text-sm">{edge.evidence.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
      )}
      {edge.kind === "data" && !edge.confirmed && <p className="mt-3 rounded-lg bg-warn-bg px-3 py-2 text-xs text-warn">Inferred from matching values; the engine has not confirmed it, and the stored workflow was not replayed with this value changed.</p>}
      {edge.self_edge && <p className="mt-3 text-xs text-muted">Both ends are inside the same request (for example a password used within the login call).</p>}
    </div>
  );
}

export function NodeDetail({ view, index, replay, onEdge }: { view: WorkflowView; index: number; replay: ReplayView | null; onEdge: (id: string) => void }) {
  const node = view.nodes.find((n) => n.index === index);
  if (!node) return null;
  const { produces, consumes, internal } = edgesOf(view, index);
  const rec = replay?.recorded.entries.find((e) => e.index === index);
  const step = rec ? fromRecorded([rec])[0] : null;
  const list = (title: string, es: WfEdge[], dir: "to" | "from") => (
    <div className="mb-3"><h4 className="mb-1 text-sm font-semibold">{title} ({es.length})</h4>
      {es.length === 0 ? <p className="text-sm text-muted">None found by the engine.</p> : (
        <ul className="space-y-1">{es.map((e) => <li key={e.id}><button className="text-left text-sm text-primary-strong underline" onClick={() => onEdge(e.id)}>step {e[dir]} · {e.consumer?.path ?? e.producer?.path}{e.kind === "credential" ? " (credential)" : e.kind === "ambiguous" ? " (ambiguous)" : ""}</button></li>)}</ul>)}
    </div>
  );
  return (
    <div data-testid="node-detail">
      <div className="mb-3 flex flex-wrap items-baseline gap-3"><span className="font-mono text-sm font-semibold">{node.method}</span><span className="break-all font-mono text-sm">{node.path}</span><span className="text-sm text-muted">recorded status {node.status ?? "-"}</span></div>
      {Object.keys(node.replay).length > 0 && <p className="mb-3 text-sm">Replay outcome: {Object.entries(node.replay).map(([m, s]) => `${m} app ${s ?? "-"}`).join(" · ")}</p>}
      {list("Values this step produces for later steps", produces, "to")}
      {list("Values this step consumes from earlier steps", consumes, "from")}
      {internal.length > 0 && <p className="mb-3 text-sm text-muted">{internal.length} value(s) reused inside this same request.</p>}
      {node.placeholders.length > 0 && <div className="mb-3"><h4 className="mb-1 text-sm font-semibold">Rebinding placeholders in the request</h4><p className="font-mono text-xs">{node.placeholders.join(", ")}</p></div>}
      {step && <details className="mt-3"><summary className="cursor-pointer text-sm font-medium">Recorded request and response</summary><div className="mt-3"><StepDetail step={step} other={null} /></div></details>}
    </div>
  );
}
