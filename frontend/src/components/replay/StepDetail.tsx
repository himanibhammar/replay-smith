"use client";
import { useState } from "react";
import type { Step } from "@/lib/replay";
import { CodeBlock } from "../ui/Viewers";
import { Banner } from "../ui/Primitives";

const tone = (s: number | null) => (s === null ? "text-muted" : s >= 400 ? "text-err font-semibold" : "text-ok");

export function StatusText({ status }: { status: number | null }) { return <span className={tone(status)}>{status ?? "-"}</span>; }

export function StepDetail({ step, other }: { step: Step | null; other: { label: string; step: Step } | null }) {
  const [tab, setTab] = useState<"request" | "response" | "values">("request");
  if (!step) return <p className="text-sm text-muted">Select a step.</p>;
  const tabs: [typeof tab, string][] = [["request", "Request"], ["response", "Response"], ["values", `Extracted values (${Object.keys(step.extracted).length})`]];
  return (
    <div data-testid="step-detail">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="font-mono text-sm font-semibold">{step.method}</span><span className="break-all font-mono text-sm">{step.path}</span>
        <span className="text-sm">status <StatusText status={step.status} /></span><span className="text-sm text-muted">{step.outcome}{step.durationMs !== null ? ` · ${Math.round(step.durationMs)} ms` : ""}</span>
      </div>
      {step.error && <div className="mb-3"><Banner tone={step.skipped ? "info" : "err"} title={step.skipped ? "Not executed" : "Error"}>{step.error}</Banner></div>}
      {other && (
        <p className="mb-3 rounded-lg bg-cream px-3 py-2 text-sm" data-testid="counterpart">
          {other.label}: status <StatusText status={other.step.status} /> ({other.step.outcome}){other.step.status !== step.status ? <strong className="text-primary-strong"> differs here</strong> : " same"}
        </p>
      )}
      <div role="tablist" className="mb-3 flex gap-1 border-b border-line">
        {tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={`-mb-px border-b-2 px-3 py-1.5 text-sm ${tab === k ? "border-primary-strong font-medium text-primary-strong" : "border-transparent text-muted"}`}>{l}</button>)}
      </div>
      {tab === "request" && <><Headers rows={step.requestHeaders} /><div className="mt-3">{step.requestBody ? <CodeBlock code={step.requestBody} label="Request body (redacted)" /> : <p className="text-sm text-muted">No request body.</p>}</div></>}
      {tab === "response" && <><Headers rows={step.responseHeaders} /><div className="mt-3">{step.responseBody ? <CodeBlock code={pretty(step.responseBody)} label="Response body (redacted)" /> : <p className="text-sm text-muted">No response body recorded.</p>}</div></>}
      {tab === "values" && (Object.keys(step.extracted).length ? (
        <dl className="text-sm">{Object.entries(step.extracted).map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-line/60 py-1.5"><dt className="font-mono text-xs">{k}</dt><dd className="break-all font-mono text-xs">{v}</dd></div>)}</dl>
      ) : <p className="text-sm text-muted">No values were extracted from this step{step.error === null && other === null ? " (a recorded session has no extraction step)" : ""}.</p>)}
    </div>
  );
}
function pretty(s: string) { try { return JSON.stringify(JSON.parse(s), null, 2); } catch { return s; } }
function Headers({ rows }: { rows: [string, string][] }) {
  if (!rows.length) return <p className="text-sm text-muted">No headers recorded.</p>;
  return <table className="w-full text-left text-xs"><tbody>{rows.map(([k, v], i) => <tr key={k + i} className="border-t border-line/60"><td className="w-44 py-1 pr-3 font-mono text-muted">{k}</td><td className="break-all py-1 font-mono">{v}</td></tr>)}</tbody></table>;
}
