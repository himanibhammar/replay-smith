"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Play, RotateCcw, Square, RefreshCw, ShieldCheck } from "lucide-react";
import { SourceBadge, StatusChip } from "../ui/Badges";
import { Banner, Button, Card, KV, Mono, Skeleton, inputCls } from "../ui/Primitives";
import { Artifacts } from "./Artifacts";
import { demoApi } from "@/lib/api/demo";
import { FINAL_COPY, confirmed, fmtSeconds, oneLine, stageSeconds, type DemoMode, type DemoPreflight, type DemoRun, type DemoScenario } from "@/lib/demo";

type Setup = { scenarios: DemoScenario[]; modes: DemoMode[]; confirm_word: string; supported_targets: string };

function Preflight({ pf, onRefresh, busy }: { pf: DemoPreflight | null; onRefresh: () => void; busy: boolean }) {
  const yn = (b?: boolean) => (b ? "yes" : "no");
  return (
    <Card title="Pre-flight" subtitle="Computed by the runner in a separate process. This page never reads the model key: it only learns whether one is present." right={<Button variant="ghost" onClick={onRefresh} loading={busy} aria-label="Refresh pre-flight"><RefreshCw className="h-4 w-4" aria-hidden /></Button>}>
      {!pf ? <Skeleton className="h-28" /> : !pf.ok ? <Banner tone="warn" title="Pre-flight did not complete">{pf.error}</Banner> : (
        <dl data-testid="preflight">
          <KV k="Model key present (yes/no only)" v={yn(pf.key_present)} />
          <KV k="Spent so far" v={`INR ${pf.spent_inr}`} />
          <KV k="Usable budget remaining" v={`INR ${pf.usable_remaining_inr}`} />
          <KV k="Demo spend" v={`INR ${pf.demo_spent_inr} of ${pf.demo_cap_inr}`} />
          <KV k="Demo requests used" v={`${pf.demo_requests} of ${pf.demo_max_requests}`} />
          <KV k="Worst case per request" v={`INR ${pf.worst_case_inr_per_request} (ceiling ${pf.ceiling} output tokens)`} />
          <KV k="Docker" v={pf.docker_up ? "up" : "not running"} />
          <KV k="Ports 8001, 8002, 8041 free" v={Object.values(pf.ports_free ?? {}).every(Boolean) ? "yes" : "no: " + Object.entries(pf.ports_free ?? {}).filter(([, v]) => !v).map(([k]) => k).join(", ")} />
          <KV k="Price entry valid until" v={pf.price_valid_until ?? "none"} />
          <KV k="Ready for a paid run" v={<span className={pf.ready_for_real ? "text-ok" : "text-err"}>{yn(pf.ready_for_real)}</span>} />
        </dl>)}
      {pf?.ok && pf.blocking_reasons && pf.blocking_reasons.length > 0 && <Banner tone="warn" title="Blocking a paid run">{pf.blocking_reasons.join("; ")}</Banner>}
      {pf?.ok && <p className="mt-2 text-xs text-muted">{pf.awake_reminder} Costs are {pf.cost_label}.</p>}
    </Card>
  );
}

function Timeline({ run, now }: { run: DemoRun; now: number }) {
  return (
    <Card title="Stage timeline" subtitle="Polled from the run's event log every 1.5 seconds. The badge on each row is the source recorded in that event." right={<span className="text-xs text-muted" aria-live="polite">{run.running ? "running" : run.status.replace(/_/g, " ")}</span>}>
      <ol className="divide-y divide-line/60" data-testid="timeline">
        {run.stages.map((s) => (
          <li key={s.id} data-demo-stage={s.id} className="flex flex-wrap items-start gap-x-3 gap-y-1 py-2">
            <span className="w-52 shrink-0 text-sm font-medium">{s.label}</span>
            <StatusChip status={s.status === "not_started" ? "not_started" : s.status} size="sm" />
            {s.source !== "none" && <SourceBadge source={s.source} />}
            <span className="w-14 text-right font-mono text-xs text-muted" aria-label={s.seconds != null || s.status === "running" ? "elapsed" : undefined}>{fmtSeconds(stageSeconds(s, now))}</span>
            <span className="min-w-0 flex-1 text-xs text-muted [overflow-wrap:anywhere]">{s.error ?? (oneLine(s) || (s.status === "not_started" || s.status === "deferred" ? s.what : ""))}</span>
          </li>))}
      </ol>
    </Card>
  );
}

export function DemoWorkspace() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [setupErr, setSetupErr] = useState<{ msg: string; offline: boolean } | null>(null);
  const [pf, setPf] = useState<DemoPreflight | null>(null);
  const [pfBusy, setPfBusy] = useState(false);
  const [scenario, setScenario] = useState("hb002");
  const [mode, setMode] = useState<DemoMode["id"]>("stored");
  const [typed, setTyped] = useState("");
  const [runId, setRunId] = useState<string | null>(null);
  const [run, setRun] = useState<DemoRun | null>(null);
  const [msg, setMsg] = useState<{ tone: "warn" | "err" | "info"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const cursor = useRef(0);

  const loadPf = useCallback(async () => { setPfBusy(true); try { setPf(await demoApi.preflight()); } catch (e: any) { setPf({ ok: false, error: e.message }); } finally { setPfBusy(false); } }, []);
  useEffect(() => {
    demoApi.scenarios().then(setSetup).catch((e) => setSetupErr({ msg: e.message, offline: e.status === 0 }));
    void loadPf();
    demoApi.runs().then((r) => { const live = r.runs.find((x) => x.running); if (live) setRunId(live.id); }).catch(() => undefined);
  }, [loadPf]);

  const poll = useCallback(async (id: string) => {
    try {
      const r = await demoApi.run(id, cursor.current);
      cursor.current = r.last_seq;
      setRun(r);
      if (r.fallback_run_id && r.banner?.open) { setMsg({ tone: "warn", text: r.banner.text }); cursor.current = 0; setRunId(r.fallback_run_id); }
      return r;
    } catch (e: any) { setMsg({ tone: "warn", text: e.status === 0 ? "Backend offline. Use the stored run once the API is back, or open the stored snapshot pages." : e.message }); return null; }
  }, []);
  useEffect(() => {
    if (!runId) return;
    cursor.current = 0;
    void poll(runId);
    const t = setInterval(() => { setNow(Date.now()); void poll(runId); }, 1500);
    return () => clearInterval(t);
  }, [runId, poll]);

  const word = setup?.confirm_word ?? "approve";
  const modeInfo = setup?.modes.find((m) => m.id === mode);
  const sc = setup?.scenarios.find((s) => s.id === scenario);
  const paid = mode === "real";
  const canStart = !busy && !run?.running && (!paid || confirmed(typed, word));

  async function start(m: DemoMode["id"]) {
    setBusy(true); setMsg(null);
    try {
      const r = await demoApi.start(scenario, m, m === "real" ? typed : undefined);
      cursor.current = 0; setRun(null); setRunId(r.id);
    } catch (e: any) {
      const fb = e.body?.detail?.fallback_run_id;
      if (e.status === 409 && fb) { setMsg({ tone: "warn", text: `Live step refused: ${(e.body.detail.reasons ?? []).join("; ")}. Showing the STORED RESULT instead.` }); cursor.current = 0; setRun(null); setRunId(fb); }
      else setMsg({ tone: "err", text: e.status === 0 ? "Backend offline: nothing was started." : e.message });
    } finally { setBusy(false); void loadPf(); }
  }
  async function stop() { if (!runId) return; try { await demoApi.stop(runId); } catch (e: any) { setMsg({ tone: "err", text: e.message }); } }
  async function resume() { if (!runId) return; try { await demoApi.resume(runId, scenario, typed); void poll(runId); } catch (e: any) { setMsg({ tone: "err", text: e.message }); } }

  if (setupErr) return setupErr.offline
    ? <Banner tone="warn" title="Backend offline">The workspace API (127.0.0.1:8100) is not reachable. The demo runner needs it. The stored snapshot pages (Analyses, Algorithm Lab) still work. Start the API with <Mono>scripts\ui.ps1</Mono>.</Banner>
    : <Banner tone="err" title="Could not load">{setupErr.msg}</Banner>;
  if (!setup) return <Skeleton className="h-96" />;
  const fin = run?.final_state ? FINAL_COPY[run.final_state] : null;
  const interrupted = run && !run.running && !run.final_state && run.mode && run.mode !== "stored" && run.status !== "failed_live" && run.status !== "not_started";

  return (
    <div className="space-y-5">
      <Banner tone="info" title="What this shows">An autonomous end-to-end pipeline with independent validation and a human approval gate. It makes no claim that ReplaySmith evidence improves repair success: that study is in progress. Supported targets: {setup.supported_targets}. The repair agent runs on the host with network access limited to the budget proxy, which is weaker isolation than Docker.</Banner>

      <Card title="Run" subtitle="Choose a scenario and a mode. Stored run is the default and always works offline.">
        <fieldset className="mb-4"><legend className="mb-1 text-sm font-semibold">Scenario</legend>
          <div className="flex flex-wrap gap-3">
            {setup.scenarios.map((s) => (
              <label key={s.id} className={`flex min-w-0 flex-1 cursor-pointer gap-2 rounded-lg border p-3 text-sm ${scenario === s.id ? "border-primary-strong bg-primary-soft" : "border-line"}`}>
                <input type="radio" name="scenario" value={s.id} checked={scenario === s.id} onChange={() => setScenario(s.id)} className="mt-1" />
                <span className="min-w-0"><span className="font-medium">{s.id} ({s.bug}): {s.title}</span><br /><span className="text-xs text-muted">{s.note}</span>
                  {s.bundle && <span className="mt-1 block text-xs">Stored bundle: <SourceBadge source={s.bundle.origin === "real" ? "stored" : "mock"} /> {s.bundle.model}, {s.bundle.category}, INR {s.bundle.cost_inr} <span className="text-muted">(locally computed, not Google-verified)</span></span>}</span>
              </label>))}
          </div>
        </fieldset>
        <fieldset className="mb-4"><legend className="mb-1 text-sm font-semibold">Mode</legend>
          <div className="grid gap-2 md:grid-cols-2">
            {setup.modes.map((m) => (
              <label key={m.id} className={`flex cursor-pointer gap-2 rounded-lg border p-3 text-sm ${mode === m.id ? "border-primary-strong bg-primary-soft" : "border-line"}`}>
                <input type="radio" name="mode" value={m.id} checked={mode === m.id} onChange={() => setMode(m.id)} className="mt-1" />
                <span><span className="font-medium">{m.label}</span> {m.paid && <span className="ml-1 rounded-full bg-err-bg px-2 py-0.5 text-[11px] font-semibold text-err">PAID</span>}<br /><span className="text-xs text-muted">{m.what}</span></span>
              </label>))}
          </div>
        </fieldset>

        {paid && (
          <div className="mb-4 rounded-lg border border-err/40 bg-err-bg/30 p-4" data-testid="paid-gate">
            <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold"><ShieldCheck className="h-4 w-4" aria-hidden />Paid step: one real model request</h3>
            <dl>
              <KV k="Scenario" v={`${scenario} (${sc?.bug})`} />
              <KV k="Evidence mode" v="ReplaySmith evidence package" />
              <KV k="Estimated cost" v={sc?.estimate_inr} />
              <KV k="Worst-case reservation" v={pf?.ok ? `INR ${pf.worst_case_inr_per_request} at the ${pf.ceiling}-token ceiling` : "unknown (pre-flight unavailable)"} />
              <KV k="Budget remaining" v={pf?.ok ? `INR ${pf.usable_remaining_inr}` : "unknown"} />
              <KV k="Demo caps" v={pf?.ok ? `INR ${pf.demo_spent_inr} of ${pf.demo_cap_inr} spent, ${pf.demo_requests} of ${pf.demo_max_requests} requests` : "unknown"} />
            </dl>
            <p className="mt-2 text-xs">One request, no retries. A cap hit is reported as CAP_HIT and not exported. There is no key or token field here: the key lives only in your environment and is read only by the runner. The server refuses to start unless every runner guard also passes.</p>
            <label htmlFor="confirm" className="mt-3 block text-sm font-medium">Type <Mono>{word}</Mono> to allow this paid request</label>
            <input id="confirm" className={`${inputCls} mt-1 max-w-xs`} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} aria-describedby="confirm-hint" />
            <p id="confirm-hint" className="mt-1 text-xs text-muted">Nothing is sent to the model until this box matches.</p>
          </div>)}

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" onClick={() => start(mode)} disabled={!canStart} loading={busy}><Play className="h-4 w-4" aria-hidden />{paid ? "Start paid run" : `Start ${modeInfo?.label.toLowerCase() ?? "run"}`}</Button>
          <Button onClick={stop} disabled={!run?.running}><Square className="h-4 w-4" aria-hidden />Stop</Button>
          <Button onClick={resume} disabled={!interrupted || (run?.mode === "real" && !confirmed(typed, word))}><RotateCcw className="h-4 w-4" aria-hidden />Resume</Button>
          <Button variant="secondary" onClick={() => start("stored")} disabled={busy || !!run?.running}>Replay stored run</Button>
        </div>
        {run?.running && <p className="mt-2 text-xs text-muted">One job runs at a time. Stop it before starting another.</p>}
      </Card>

      {msg && <Banner tone={msg.tone}>{msg.text}</Banner>}
      {run?.banner && <Banner tone={run.banner.tone} title={run.banner.text.startsWith("STORED RESULT") ? "STORED RESULT" : undefined}>{run.banner.text}</Banner>}

      <div className="grid gap-5 lg:grid-cols-[2fr_1fr]">
        <div className="space-y-5">
          {run ? <Timeline run={run} now={now} /> : <Card title="Stage timeline"><p className="text-sm text-muted">No run yet. Start one, or replay the stored run.</p></Card>}
          {fin && run && (
            <Banner tone={fin.tone} title={fin.title}>{fin.body}{run.final_state === "AWAITING_HUMAN_APPROVAL" && <span className="mt-1 block text-xs">Merge: never automatic. Pull request: dry run, not pushed. Source of this result: {run.repair === "real" ? "LIVE RUN" : run.repair === "mock" ? "MOCK" : "STORED RESULT"}.</span>}</Banner>)}
        </div>
        <Preflight pf={pf} onRefresh={loadPf} busy={pfBusy} />
      </div>

      {runId && <Artifacts runId={runId} started={!!run && run.stages.some((s) => s.status !== "not_started")} refreshKey={run ? run.stages.filter((s) => s.status === "completed").length : 0} />}
    </div>
  );
}
