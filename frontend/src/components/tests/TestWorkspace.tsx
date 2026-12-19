"use client";
import { Download } from "lucide-react";
import { useState } from "react";
import type { TestsView } from "@/lib/api/types";
import { SourceBadge } from "../ui/Badges";
import { Banner, Button, Card, KV, Mono } from "../ui/Primitives";
import { CaveatList } from "../ui/Caveats";

export function TestWorkspace({ view }: { view: TestsView }) {
  const [sel, setSel] = useState(0);
  if (!view.available) return <Card title="Regression tests"><p className="text-sm text-muted">{view.reason}</p><p className="mt-2 text-xs text-muted">{view.graph_note}</p></Card>;
  const t = view.tests![sel];
  const download = () => { const b = new Blob([t.source_code ?? ""], { type: "text/x-python" }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = t.file ?? "test.py"; a.click(); URL.revokeObjectURL(a.href); };
  return (
    <div className="space-y-5">
      <Card title="Generated regression tests" subtitle="Generation is not validation: a test counts only if it fails on the buggy app and passes on the fixed one" right={<SourceBadge source="stored" label="STORED RESULT" />}>
        <div className="overflow-x-auto"><table className="w-full text-left text-sm" data-testid="tests-table"><thead className="bg-cream text-xs text-muted"><tr><th className="px-2 py-1.5">Test</th><th>Steps</th><th>Verification</th><th>Discriminates buggy / fixed</th><th>Quality</th><th>Validated</th></tr></thead><tbody>
          {view.tests!.map((x, k) => (
            <tr key={k} onClick={() => setSel(k)} className={`cursor-pointer border-t border-line/60 hover:bg-primary-soft ${sel === k ? "bg-primary-light/60" : ""}`}>
              <td className="break-all px-2 py-1.5 font-mono text-xs">{x.file ?? "(source not kept)"}</td><td>{x.steps}</td><td>{x.verification}</td><td>{x.discriminating ? "yes" : "no"}</td><td>{x.quality}</td>
              <td><span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${x.validated ? "bg-ok-bg text-ok" : "bg-warn-bg text-warn"}`}>{x.validated ? "validated" : "not validated"}</span></td></tr>))}
        </tbody></table></div>
        <div className="mt-3"><Banner tone="info">{view.graph_note}</Banner></div>
      </Card>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Validation evidence" subtitle="Does the test reproduce the original failure?">
          <dl><KV k="Verification" v={t.verification} /><KV k="Discriminating" v={t.discriminating ? "yes" : "no"} /><KV k="Buggy runs that failed" v={t.buggy_runs_failed ?? "-"} /><KV k="Fixed runs that passed" v={t.fixed_runs_passed ?? "-"} /><KV k="Flakiness" v={t.flakiness ?? "-"} />
            <KV k="Quality" v={t.quality} /><KV k="Unresolved placeholders" v={t.placeholders && t.placeholders.length ? <Mono>{t.placeholders.join(", ")}</Mono> : "none found in the source"} /></dl>
          {t.quality_reasons && t.quality_reasons.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm">{t.quality_reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
          <p className="mt-2 text-xs text-muted">Source: <code>{t.source.path}</code> ({t.source.sha256_short}…). {view.execution && !view.execution.offered && view.execution.reason}</p>
        </Card>
        <Card title="Test source" subtitle={t.file ? `${t.file} · sha256 ${t.sha256?.slice(0, 12)}…` : "not kept"} right={t.source_code ? <Button onClick={download}><Download className="h-4 w-4" aria-hidden />Download</Button> : undefined}>
          <p className="mb-2 text-xs text-muted">{t.source_note}</p>
          {t.source_code ? <pre tabIndex={0} aria-label="Test source (scrollable)" className="max-h-[28rem] overflow-auto rounded-lg border border-line bg-cream p-3 font-mono text-[12px] leading-relaxed" data-testid="test-source">{t.source_code.split("\n").map((l, i) => <div key={i}><span className="mr-3 inline-block w-8 select-none text-right text-muted">{i + 1}</span>{l}</div>)}</pre> : <p className="text-sm text-muted">No source to show.</p>}
        </Card>
      </div>
      <CaveatList items={view.caveats} />
    </div>
  );
}
