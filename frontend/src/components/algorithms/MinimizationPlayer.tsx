"use client";
import { Pause, Play, RotateCcw, SkipBack, SkipForward } from "lucide-react";
import { useEffect, useState } from "react";
import type { Trace } from "@/lib/api/types";
import { SPEEDS, clamp, frameAt, intervalMs, outcomeClass, outcomeLabel, reasonOf } from "@/lib/minimize";
import { Button, Card, inputCls } from "../ui/Primitives";

export function MinimizationPlayer({ trace, label }: { trace: Trace; label: string }) {
  const n = trace.steps.length;
  const [i, setI] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<number>(1);
  useEffect(() => { setI(0); setPlaying(false); }, [trace]);
  useEffect(() => {
    if (!playing) return;
    if (i >= n - 1) { setPlaying(false); return; }
    const t = setTimeout(() => setI((x) => clamp(x + 1, n)), intervalMs(speed));
    return () => clearTimeout(t);
  }, [playing, i, n, speed]);
  const f = frameAt(trace, i);
  const s = f.step;
  const all = Array.from({ length: trace.length }, (_, k) => k);
  const final = i >= n - 1;
  return (
    <div className="space-y-4" data-testid="player">
      <Card title={`${label}: candidate ${s.n} of ${n}`} subtitle={`${s.phase === "verification" ? "Final minimality verification" : "Search"} · retained ${s.size} of ${trace.length} steps`}>
        <div className="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label="Playback controls">
          <Button aria-label="Step back" onClick={() => { setPlaying(false); setI(clamp(i - 1, n)); }} disabled={i === 0}><SkipBack className="h-4 w-4" aria-hidden /></Button>
          <Button variant="primary" aria-label={playing ? "Pause" : "Play"} onClick={() => { if (!playing && i >= n - 1) setI(0); setPlaying(!playing); }}>{playing ? <Pause className="h-4 w-4" aria-hidden /> : <Play className="h-4 w-4" aria-hidden />}{playing ? "Pause" : "Play"}</Button>
          <Button aria-label="Step forward" onClick={() => { setPlaying(false); setI(clamp(i + 1, n)); }} disabled={i >= n - 1}><SkipForward className="h-4 w-4" aria-hidden /></Button>
          <Button aria-label="Restart" onClick={() => { setPlaying(false); setI(0); }}><RotateCcw className="h-4 w-4" aria-hidden /></Button>
          <label className="text-sm">Speed <select aria-label="Speed" className={`${inputCls} inline-block w-auto`} value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>{SPEEDS.map((x) => <option key={x} value={x}>{x}x</option>)}</select></label>
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          <div><h4 className="mb-1 text-sm font-semibold">Original workflow ({trace.length} requests)</h4>
            <ol className="flex flex-wrap gap-1.5" aria-label="Original workflow" data-testid="original">{all.map((k) => {
              const kept = s.retained.includes(k), inBest = f.best.includes(k);
              return <li key={k} data-step={k} data-kept={kept} data-best={inBest} className={`rounded-md border px-2.5 py-1.5 text-xs ${kept ? "border-primary-strong bg-primary-light font-semibold" : "border-line text-muted line-through"} ${inBest ? "ring-2 ring-sage" : ""}`} title={kept ? "kept in this candidate" : "removed in this candidate"}>{k}</li>;
            })}</ol>
            <p className="mt-2 text-xs text-muted">Blue: kept in the candidate being tested. Struck through: removed. Green ring: part of the smallest failing workflow found so far.</p></div>
          <div data-testid="decision"><h4 className="mb-1 text-sm font-semibold">This candidate</h4>
            <dl className="text-sm"><div className="flex justify-between border-b border-line/60 py-1"><dt className="text-muted">Replay result</dt><dd className={outcomeClass(s) === "ok" ? "text-ok" : outcomeClass(s) === "err" ? "text-err" : ""}>{outcomeLabel(s)}</dd></div>
              <div className="flex justify-between border-b border-line/60 py-1"><dt className="text-muted">Target failure persisted</dt><dd>{s.failure_preserved ? "yes" : "no"}</dd></div>
              <div className="flex justify-between border-b border-line/60 py-1"><dt className="text-muted">Dependencies valid</dt><dd>{s.dependencies_valid ? "yes" : "no"}</dd></div>
              <div className="flex justify-between border-b border-line/60 py-1"><dt className="text-muted">Actions</dt><dd>{s.size}</dd></div>
              <div className="flex justify-between py-1"><dt className="text-muted">Duration</dt><dd>{Math.round(s.duration_ms)} ms</dd></div></dl>
            <p className="mt-2 rounded-lg bg-cream px-3 py-2 text-sm" data-testid="reason">{reasonOf(s, s.phase)}</p></div>
        </div>
        <p className="mt-3 text-sm" data-testid="counters">After this step: {f.searchDone} search candidates ({f.accepted} preserved the failure, {f.rejected} did not, {f.invalid} invalid or different failure) · smallest failing workflow so far: {f.bestSize} steps [{f.best.join(", ")}]{f.verifyDone ? ` · ${f.verifyDone} verification candidates` : ""}</p>
        {final && <p className="mt-2 rounded-lg bg-ok-bg px-3 py-2 text-sm text-ok" data-testid="final">Result: final workflow [{trace.final_retained.join(", ")}] ({trace.final_retained.length} steps), {trace.evaluations} search evaluations, {trace.verification_evaluations} verification evaluations, 1-minimal: {String(trace.is_1_minimal)}.</p>}
      </Card>
      <Card title="Candidate timeline" subtitle="Click a candidate to jump to it">
        <ol className="flex flex-wrap gap-1.5" aria-label="Candidate timeline" data-testid="cand-timeline">{trace.steps.map((t, k) => (
          <li key={t.n}><button type="button" onClick={() => { setPlaying(false); setI(k); }} aria-current={k === i ? "step" : undefined} title={`${outcomeLabel(t)}, ${t.size} steps`}
            className={`h-8 min-w-[2rem] rounded-md border px-1.5 text-xs ${k === i ? "border-primary-strong bg-primary-light font-semibold" : t.phase === "verification" ? "border-dashed border-line bg-cream" : t.failure_preserved ? "border-sage bg-ok-bg text-ok" : "border-line bg-surface text-muted"} ${t.new_smallest_preserving ? "font-bold underline" : ""}`}>{t.n}</button></li>))}</ol>
        <p className="mt-2 text-xs text-muted">Green: failure preserved. Grey: not preserved. Underlined: a new smallest failing workflow. Dashed: final 1-minimality verification.</p>
      </Card>
    </div>
  );
}
