"use client";
import { EyeOff, Pause, Play, RotateCcw, SkipBack, SkipForward, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { ReplayView, RunEvent } from "@/lib/api/types";
import { SPEEDS, atEnd, counterpart, intervalMs, jumpToFailure, next, prev, sourcesOf } from "@/lib/replay";
import { SourceBadge } from "../ui/Badges";
import { Banner, Button, Card, EmptyState, inputCls } from "../ui/Primitives";
import { FingerprintCard } from "./FingerprintCard";
import { StatusText, StepDetail } from "./StepDetail";

export function ReplayViewer({ view, events }: { view: ReplayView; events: RunEvent[] }) {
  const sources = useMemo(() => sourcesOf(view), [view]);
  const [sid, setSid] = useState<string>(() => sources.find((s) => s.id === "buggy")?.id ?? sources[0]?.id ?? "recorded");
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<number>(1);
  const [q, setQ] = useState("");
  const [onlyFail, setOnlyFail] = useState(false);
  const [tab, setTab] = useState<"request" | "browser">("request");
  const src = sources.find((s) => s.id === sid) ?? sources[0];
  const n = src?.steps.length ?? 0;

  useEffect(() => { setCursor(0); setPlaying(false); }, [sid]);
  useEffect(() => {
    if (!playing) return;
    if (atEnd(cursor, n)) { setPlaying(false); return; }
    const t = setTimeout(() => setCursor((c) => next(c, n)), intervalMs(speed));
    return () => clearTimeout(t);
  }, [playing, cursor, n, speed]);

  const step = src?.steps[cursor] ?? null;
  const other = step && src ? counterpart(sources, src.id, step.index) : null;
  const rows = (src?.steps ?? []).filter((s) => (!onlyFail || s.failed) && (!q || `${s.method} ${s.path} ${s.status}`.toLowerCase().includes(q.toLowerCase())));
  const log = events.filter((e) => e.kind.startsWith("replay_"));

  return (
    <div className="space-y-5">
      <div role="tablist" aria-label="Replay view" className="flex gap-1">
        <button role="tab" aria-selected={tab === "request"} onClick={() => setTab("request")} className={`rounded-lg px-4 py-2 text-sm font-medium ${tab === "request" ? "bg-primary-light text-primary-strong" : "hover:bg-primary-soft"}`}>Request view</button>
        <button role="tab" aria-selected={tab === "browser"} onClick={() => setTab("browser")} className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${tab === "browser" ? "bg-primary-light text-primary-strong" : "hover:bg-primary-soft"}`}>Browser view <span className="rounded-full bg-cream px-2 py-0.5 text-[10px] font-semibold text-muted ring-1 ring-line">UNAVAILABLE</span></button>
      </div>

      {tab === "browser" && <Card title="Browser view"><EmptyState icon={<EyeOff className="h-8 w-8" />} title="No browser capture exists">{view.browser_view.reason} Nothing is simulated, and screenshot, fullscreen and DOM controls are not offered because there is nothing to act on.</EmptyState></Card>}

      {tab === "request" && (!src ? (
        <Card><EmptyState icon={<TriangleAlert className="h-8 w-8" />} title="No recorded requests for this analysis">The recording is not available (for example the analysis was not analysable).</EmptyState></Card>
      ) : (
        <>
          <Card title="Request replay" subtitle="Steps in recorded order. Playback moves through recorded results; it does not send requests again."
                right={<SourceBadge source={src.kind === "recorded" ? (view.recorded.source === "stored" ? "stored" : "live") : "live"} label={src.kind === "recorded" ? `RECORDED (${view.recorded.source === "stored" ? "STORED RESULT" : "YOUR HAR"})` : "LIVE RUN"} />}>
            <div className="mb-4 flex flex-wrap items-center gap-3">
              <label className="text-sm">Source{" "}
                <select aria-label="Source" className={`${inputCls} inline-block w-auto`} value={sid} onChange={(e) => setSid(e.target.value)}>{sources.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</select></label>
              <div className="flex items-center gap-1" role="group" aria-label="Playback controls">
                <Button aria-label="Step back" onClick={() => { setPlaying(false); setCursor(prev(cursor, n)); }} disabled={cursor === 0}><SkipBack className="h-4 w-4" aria-hidden /></Button>
                <Button variant="primary" aria-label={playing ? "Pause" : "Play"} onClick={() => { if (!playing && atEnd(cursor, n)) setCursor(0); setPlaying(!playing); }}>{playing ? <Pause className="h-4 w-4" aria-hidden /> : <Play className="h-4 w-4" aria-hidden />}{playing ? "Pause" : "Play"}</Button>
                <Button aria-label="Step forward" onClick={() => { setPlaying(false); setCursor(next(cursor, n)); }} disabled={atEnd(cursor, n)}><SkipForward className="h-4 w-4" aria-hidden /></Button>
                <Button aria-label="Restart" onClick={() => { setPlaying(false); setCursor(0); }}><RotateCcw className="h-4 w-4" aria-hidden /></Button>
              </div>
              <label className="text-sm">Speed{" "}<select aria-label="Speed" className={`${inputCls} inline-block w-auto`} value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>{SPEEDS.map((x) => <option key={x} value={x}>{x}x</option>)}</select></label>
              <Button onClick={() => { setPlaying(false); setCursor(jumpToFailure(src.failureIndex, cursor)); }} disabled={src.failureIndex === null}>Jump to failure</Button>
              <span className="text-xs text-muted" data-testid="position">step {n ? cursor + 1 : 0} of {n}</span>
            </div>
            <ol className="flex gap-2 overflow-x-auto pb-2" aria-label="Replay timeline" data-testid="timeline">
              {src.steps.map((s, i) => (
                <li key={s.index}>
                  <button type="button" onClick={() => { setPlaying(false); setCursor(i); }} aria-current={i === cursor ? "step" : undefined} data-step={s.index}
                          className={`w-36 rounded-lg border px-2.5 py-2 text-left text-xs ${i === cursor ? "border-primary-strong bg-primary-light" : s.failed ? "border-err/50 bg-err-bg/60" : s.skipped ? "border-line bg-cream text-muted" : "border-line bg-surface hover:bg-primary-soft"}`}>
                    <span className="block font-semibold">{s.index}. {s.method}</span><span className="block truncate font-mono" title={s.path}>{s.path}</span>
                    <span className="mt-1 block"><StatusText status={s.status} /> <span className="text-muted">{s.skipped ? s.outcome : s.durationMs !== null ? `${Math.round(s.durationMs)} ms` : ""}</span></span>
                  </button>
                </li>
              ))}
            </ol>
          </Card>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card title={`Step ${step ? step.index : "-"}`} subtitle="Request, response and extracted values"><StepDetail step={step} other={other} /></Card>
            <Card title="Network" right={<span className="text-xs text-muted">{rows.length} of {n}</span>}>
              <div className="mb-3 flex flex-wrap gap-3"><input aria-label="Filter requests" className={`${inputCls} max-w-[14rem]`} placeholder="Filter by path or status" value={q} onChange={(e) => setQ(e.target.value)} />
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={onlyFail} onChange={(e) => setOnlyFail(e.target.checked)} /> Failures only</label></div>
              <div tabIndex={0} role="region" aria-label="Request table (scrollable)" className="max-h-80 overflow-auto rounded-lg border border-line">
                <table className="w-full text-left text-xs"><thead className="sticky top-0 bg-cream text-muted"><tr><th className="px-2 py-1.5">#</th><th>Method</th><th>Path</th><th>Status</th><th>ms</th></tr></thead>
                  <tbody>{rows.map((s) => { const i = src.steps.indexOf(s); return (
                    <tr key={s.index} onClick={() => { setPlaying(false); setCursor(i); }} className={`cursor-pointer border-t border-line/60 hover:bg-primary-soft ${i === cursor ? "bg-primary-light/60" : ""} ${s.failed ? "text-err" : ""}`}>
                      <td className="px-2 py-1.5">{s.index}</td><td className="font-mono">{s.method}</td><td className="max-w-[12rem] truncate font-mono" title={s.path}>{s.path}</td><td>{s.status ?? s.outcome}</td><td>{s.durationMs !== null ? Math.round(s.durationMs) : "-"}</td></tr>); })}</tbody></table>
              </div>
            </Card>
          </div>
        </>
      ))}

      <FingerprintCard view={view} />

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Replay log" subtitle="Events recorded by the run" right={<SourceBadge source={log.length ? "live" : "deferred"} label={log.length ? "LIVE RUN" : "NONE"} />}>
          {log.length === 0 ? <p className="text-sm text-muted">No replay events were recorded for this analysis.</p> : (
            <ol tabIndex={0} aria-label="Replay log (scrollable)" className="max-h-64 space-y-1 overflow-auto rounded-lg bg-cream/60 p-3 font-mono text-xs" data-testid="replay-log">{log.map((e) => <li key={e.seq}><span className="text-muted">{e.seq}</span> <strong>{e.kind}</strong> {Object.entries(e.payload).map(([k, v]) => `${k}=${String(v)}`).join(" ")}</li>)}</ol>)}
          {view.replays.flatMap((r) => r.diagnostics.map((d) => <p key={r.mode + d} className="mt-2 text-xs text-muted">[{r.mode}] {d}</p>))}
        </Card>
        <Card title="Console and state" right={<span className="rounded-full bg-cream px-2 py-0.5 text-[11px] font-semibold text-muted ring-1 ring-line">NOT CAPTURED</span>}>
          <p className="text-sm text-muted">Not captured by this engine: {view.not_captured.join(", ")}. The panels exist only where real data exists.</p>
        </Card>
      </div>
      {view.replay_stage.status === "not_started" && <Banner tone="info">The replay stage was not run for this analysis (it can be switched off in the advanced configuration, and is only wired for DemoShop). The recorded session above is real; no replay is implied.</Banner>}
    </div>
  );
}
