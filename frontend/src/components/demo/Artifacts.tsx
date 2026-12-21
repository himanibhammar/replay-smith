"use client";
import { useEffect, useState } from "react";
import { SourceBadge } from "../ui/Badges";
import { Banner, Card, KV, Skeleton } from "../ui/Primitives";
import { demoApi } from "@/lib/api/demo";
import { ARTIFACT_TABS, type DemoArtifact } from "@/lib/demo";

const verdictCls = (v: string) => (v === "PASS" || v === "ACCEPTED" ? "bg-ok-bg text-ok" : "bg-err-bg text-err");

function Validation({ text }: { text: string }) {
  let v: any = null;
  try { v = JSON.parse(text).validate; } catch { /* fall through to raw */ }
  if (!v) return <pre className="overflow-x-auto rounded-lg bg-cream p-3 text-xs">{text}</pre>;
  const stages: Record<string, string> = v.stages ?? {};
  return (
    <div data-testid="validation">
      <p className="mb-2 text-sm">Verdict <span className={`ml-1 rounded-full px-2 py-0.5 text-xs font-semibold ${verdictCls(v.verdict)}`}>{v.verdict}</span> {v.ran_in?.length ? <span className="text-muted">ran in {v.ran_in.join(", ")}</span> : null}</p>
      <table className="w-full text-left text-sm"><caption className="sr-only">Validation stages and verdicts</caption>
        <thead className="bg-cream text-xs text-muted"><tr><th scope="col" className="px-2 py-1.5">Stage</th><th scope="col">Verdict</th></tr></thead>
        <tbody>{Object.entries(stages).map(([k, x]) => <tr key={k} className="border-t border-line/60"><th scope="row" className="px-2 py-1.5 text-left font-normal">{k.replace(/_/g, " ")}</th><td><span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${verdictCls(x)}`}>{x}</span></td></tr>)}</tbody>
      </table>
      <p className="mt-2 text-xs text-muted">The independent suite runs evaluator-side; its contents are never shown. Cap hit: {String(v.cap_hit)}.</p>
    </div>
  );
}

function Analysis({ text }: { text: string }) {
  let a: any = null;
  try { a = JSON.parse(text); } catch { /* raw */ }
  if (!a?.analysis) return <pre className="overflow-x-auto rounded-lg bg-cream p-3 text-xs">{text}</pre>;
  const n = a.analysis.necessity, t = a.analysis.regression_test, l = a.analysis.localization, m = a.minimize;
  return (
    <div className="space-y-4" data-testid="analysis">
      {m && <section><h3 className="mb-1 text-sm font-semibold">Minimization</h3><dl><KV k="Algorithm" v={m.algorithm} /><KV k="Reduction" v={m.reduction} /><KV k="Evaluations" v={m.evaluations} /><KV k="1-minimal" v={String(m.is_1_minimal)} /></dl></section>}
      <section><h3 className="mb-1 text-sm font-semibold">Necessity labels</h3>
        <ul className="flex flex-wrap gap-2">{Object.entries(n.labels as Record<string, string>).map(([k, x]) => <li key={k} className="rounded-full bg-cream px-2 py-0.5 text-xs"><span className="font-mono">{k}</span> {x}</li>)}</ul>
        <p className="mt-1 text-xs text-muted">{n.note}</p></section>
      <section><h3 className="mb-1 text-sm font-semibold">Regression test</h3><dl><KV k="Steps" v={t.steps} /><KV k="Buggy fails" v={`${t.buggy_runs_failed}/5`} /><KV k="Fixed passes" v={`${t.fixed_runs_passed}/5`} /><KV k="Discriminating" v={String(t.discriminating)} /></dl></section>
      <section><h3 className="mb-1 text-sm font-semibold">Localization</h3><dl><KV k="Top line" v={l.top1} /><KV k="Tie group" v={l.top_tie_group} /><KV k="Discrimination" v={l.discrimination} /></dl><p className="mt-1 text-xs text-muted">{l.caveat}</p></section>
    </div>
  );
}

export function Artifacts({ runId, started, refreshKey }: { runId: string; started: boolean; refreshKey: number }) {
  const [tab, setTab] = useState("evidence");
  const [art, setArt] = useState<DemoArtifact | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!started) return;
    let live = true;
    setErr(null);
    demoApi.artifact(runId, tab).then((a) => live && setArt(a)).catch((e) => live && (setArt(null), setErr(e.message)));
    return () => { live = false; };
  }, [runId, tab, started, refreshKey]);
  return (
    <Card title="Artifacts" subtitle="Everything below is read from this run's own files and passes the leak scan before display." right={art ? <SourceBadge source={art.source} /> : null}>
      <div role="tablist" aria-label="Artifacts" className="mb-3 flex flex-wrap gap-1">
        {ARTIFACT_TABS.map((t) => (
          <button key={t.id} role="tab" id={`tab-${t.id}`} aria-selected={tab === t.id} aria-controls="artifact-panel" onClick={() => setTab(t.id)}
                  className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === t.id ? "bg-primary-light text-primary-strong" : "text-fg hover:bg-primary-soft"}`}>{t.label}</button>))}
      </div>
      <div role="tabpanel" id="artifact-panel" aria-labelledby={`tab-${tab}`}>
        {err && <Banner tone="warn">{err}</Banner>}
        {!art && !err && (started ? <Skeleton className="h-24" /> : <p className="text-sm text-muted">Start a run to see its artifacts.</p>)}
        {art && art.withheld && <Banner tone="warn" title="Withheld by the leak scan">{art.withheld}. Nothing was shown.</Banner>}
        {art && !art.available && !art.withheld && <p className="text-sm text-muted">{art.note || "Not available for this run yet."}</p>}
        {art?.available && art.text != null && (
          <>
            {art.note && <p className="mb-2 text-xs text-muted">{art.note}{art.local_only ? " Local, 127.0.0.1 only; never in a snapshot or export." : ""}</p>}
            {tab === "validation" ? <Validation text={art.text} /> : tab === "analysis" ? <Analysis text={art.text} /> :
              <pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap rounded-lg bg-cream p-3 text-xs" tabIndex={0} aria-label={`${tab} text`}>{art.text}</pre>}
          </>)}
      </div>
    </Card>
  );
}
