"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import type { LocRow, LocView } from "@/lib/api/types";
import { SourceBadge } from "../ui/Badges";
import { Banner, Card, KV, Mono } from "../ui/Primitives";
import { CaveatList } from "../ui/Caveats";

export const shade = (score: number) => (score >= 0.999 ? "bg-err-bg" : score >= 0.5 ? "bg-warn-bg" : "bg-primary-soft");

export function LocalizationWorkspace({ view }: { view: LocView }) {
  const [sel, setSel] = useState(0);
  const [file, setFile] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const rows: LocRow[] = useMemo(() => view.rankings ?? [], [view.rankings]);
  const cur = rows[sel];
  const files = Object.keys(view.sources ?? {});
  const active = file ?? cur?.file ?? files[0];
  const byLine = useMemo(() => { const m = new Map<number, LocRow>(); rows.filter((r) => r.file === active).forEach((r) => m.set(r.line, r)); return m; }, [rows, active]);
  const text = view.sources?.[active]?.text ?? "";
  useEffect(() => { ref.current?.scrollIntoView?.({ block: "center" }); }, [sel, active]);
  if (!view.available) return <Card title="Fault localization"><p className="text-sm text-muted">{view.reason}</p></Card>;
  if (view.kind === "summary") {
    const s = view.summary!;
    return (
      <div className="space-y-5"><Card title="Fault localization (summary only)" right={<SourceBadge source="stored" label="STORED RESULT" />}>
        <Banner tone="info">{view.note}</Banner>
        <dl className="mt-3"><KV k="Top-ranked location" v={<Mono>{s.top1}</Mono>} /><KV k="Statements sharing the top score" v={s.top_tie_group} /><KV k="Failing / passing executions" v={`${s.failing} / ${s.passing}`} /><KV k="Spectrum adequacy" v={s.adequacy} /><KV k="Discrimination" v={s.discrimination ?? "-"} /></dl>
        <p className="mt-2 text-xs text-muted">A top rank inside a tie group of {s.top_tie_group} is not evidence that this statement is the defect. Source: <code>{view.source?.path}</code> ({view.source?.sha256_short}…).</p>
      </Card><CaveatList items={view.caveats} /></div>
    );
  }
  return (
    <div className="space-y-5">
      <Banner tone="warn" title="Ties are not answers">{view.note} {view.discrimination?.top_tie_group_size} statements share the highest score ({view.discrimination?.grade} discrimination).</Banner>
      <div className="grid gap-4 lg:grid-cols-[14rem_minmax(0,1fr)_20rem]">
        <Card title="Files" className="self-start"><ul data-testid="loc-files">{files.map((f) => {
          const n = rows.filter((r) => r.file === f).length;
          return <li key={f}><button className={`w-full break-all rounded px-2 py-1.5 text-left font-mono text-xs ${active === f ? "bg-primary-light font-semibold" : "hover:bg-primary-soft"}`} onClick={() => setFile(f)}>{f}<span className="ml-1 text-muted">({n} ranked)</span></button></li>; })}</ul>
          <h3 className="mb-1 mt-4 text-sm font-semibold">Ranking</h3>
          <ol className="max-h-72 overflow-auto" tabIndex={0} aria-label="Ranked statements (scrollable)" data-testid="loc-ranking">{rows.map((r, k) => <li key={k}><button onClick={() => { setSel(k); setFile(r.file); }} aria-current={k === sel ? "true" : undefined} className={`flex w-full justify-between rounded px-2 py-1 text-left text-xs ${k === sel ? "bg-primary-light font-semibold" : "hover:bg-primary-soft"}`}><span>#{r.rank} line {r.line}</span><span>{r.score.toFixed(2)}</span></button></li>)}</ol>
        </Card>
        <Card title={<span className="font-mono text-sm">{active}</span>} subtitle="Shaded lines are ranked statements; shade follows the Ochiai score" right={<SourceBadge source="stored" label="STORED RESULT" />}>
          <div tabIndex={0} role="region" aria-label="Source code (scrollable)" className="max-h-[34rem] overflow-auto rounded-lg border border-line bg-cream font-mono text-[12px] leading-relaxed" data-testid="loc-source">
            {text.split("\n").map((l, i) => {
              const no = i + 1, r = byLine.get(no), isSel = cur && cur.file === active && cur.line === no;
              return <div key={no} ref={isSel ? ref : undefined} data-line={no} data-ranked={r ? r.rank : undefined} data-selected={isSel || undefined} className={`flex ${r ? shade(r.score) : ""} ${isSel ? "outline outline-2 outline-primary-strong" : ""}`}>
                <span className="w-10 shrink-0 select-none pr-2 text-right text-muted">{no}</span><span className="whitespace-pre pr-3">{l}</span></div>;
            })}
          </div>
        </Card>
        <Card title={cur ? `Rank ${cur.rank}: line ${cur.line}` : "Evidence"} subtitle="Why this statement scored as it did" className="self-start">
          {cur ? (
            <div data-testid="loc-evidence"><dl><KV k="File" v={<Mono>{cur.file}</Mono>} /><KV k="Ochiai score" v={cur.score.toFixed(4)} /><KV k="Failing tests that ran it (ef)" v={cur.ef} /><KV k="Passing tests that ran it (ep)" v={cur.ep} /><KV k="Failing tests that did not (nf)" v={cur.nf} /><KV k="Passing tests that did not (np)" v={cur.np} /></dl>
              <p className="mt-2 text-sm">{cur.explanation}</p>
              <p className="mt-2 text-xs text-muted">Ochiai = ef / √((ef+nf)·(ef+ep)) = {cur.ef} / √(({cur.ef}+{cur.nf})·({cur.ef}+{cur.ep})).</p>
              <h3 className="mb-1 mt-3 text-sm font-semibold">Failing executions</h3><ul className="text-xs">{cur.failing_executions.map((e) => <li key={e} className="font-mono">{e}</li>)}</ul>
              <h3 className="mb-1 mt-3 text-sm font-semibold">Passing executions</h3>{cur.passing_executions.length ? <ul className="text-xs">{cur.passing_executions.map((e) => <li key={e} className="font-mono">{e}</li>)}</ul> : <p className="text-xs text-muted">None ran this statement.</p>}
              <div className="mt-3 flex gap-2"><button className="rounded border border-line px-2 py-1 text-xs disabled:opacity-40" disabled={sel === 0} onClick={() => setSel(sel - 1)}>Previous</button><button className="rounded border border-line px-2 py-1 text-xs disabled:opacity-40" disabled={sel >= rows.length - 1} onClick={() => setSel(sel + 1)}>Next</button></div>
            </div>
          ) : <p className="text-sm text-muted">Select a ranked statement.</p>}
        </Card>
      </div>
      <Card title="Evidence base" right={<span className="text-xs text-muted">{view.formula}</span>}><p className="text-sm">{view.evidence?.failing} failing and {view.evidence?.passing} passing executions; spectrum adequacy {view.evidence?.adequacy}.</p><ul className="mt-1 list-disc pl-5 text-sm">{view.evidence?.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        <p className="mt-2 text-xs text-muted">{view.hidden_note} Source: <code>{view.source?.path}</code> ({view.source?.sha256_short}…).</p></Card>
      <CaveatList items={view.caveats} />
    </div>
  );
}
