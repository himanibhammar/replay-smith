"use client";
import { AlertTriangle, CheckCircle2, ChevronDown, GitBranch, Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { api } from "@/lib/api/client";
import type { HarReport, RepoReport } from "@/lib/api/types";
import { bytes } from "@/lib/format";
import { SourceBadge } from "../ui/Badges";
import { FileDrop } from "../ui/FileDrop";
import { Banner, Button, Card, Field, KV, Mono, inputCls } from "../ui/Primitives";

type HarState = { phase: "idle" | "validating" | "done" | "error"; report?: HarReport; error?: string };
type RepoState = { phase: "idle" | "validating" | "done" | "error"; report?: RepoReport; error?: string };
const EXAMPLE = "When I apply a fixed 200 coupon to a cart worth 1200, the checkout calculates an incorrect discount and fails.";
export const MIN_ISSUE = 10;

export function NewAnalysisForm() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [har, setHar] = useState<HarState>({ phase: "idle" });
  const [repoText, setRepoText] = useState("");
  const [repo, setRepo] = useState<RepoState>({ phase: "idle" });
  const [branch, setBranch] = useState("");
  const [issue, setIssue] = useState("");
  const [open, setOpen] = useState(false);
  const [flow, setFlow] = useState<"v1" | "v2">("v1");
  const [timeout, setTimeoutS] = useState(300);
  const [replay, setReplay] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const seq = useRef(0);

  async function onFile(f: File) {
    setFile(f); const my = ++seq.current; setHar({ phase: "validating" });
    try { const report = await api.validateHar(f); if (my === seq.current) setHar({ phase: report.valid ? "done" : "error", report, error: report.valid ? undefined : report.errors[0] }); }
    catch (e: any) { if (my === seq.current) setHar({ phase: "error", error: e.message }); }
  }
  function clearFile() { seq.current++; setFile(null); setHar({ phase: "idle" }); }

  async function checkRepo(value: string) {
    setRepoText(value); setBranch("");
    if (!value.trim()) { setRepo({ phase: "idle" }); return; }
    setRepo({ phase: "validating" });
    try { const r = await api.validateRepo(value.trim()); setRepo({ phase: r.valid ? "done" : "error", report: r, error: r.valid ? undefined : r.errors[0] }); if (r.valid && r.default_branch) setBranch(r.default_branch); }
    catch (e: any) { setRepo({ phase: "error", error: e.message }); }
  }

  const issueTrim = issue.trim();
  const issueError = issue.length > 0 && issueTrim.length < MIN_ISSUE ? `Add a little more detail (at least ${MIN_ISSUE} characters).` : null;
  const ready = har.phase === "done" && repo.phase === "done" && issueTrim.length >= MIN_ISSUE && !submitting && api.writable;
  const target = har.report?.target;

  async function start() {
    if (!ready || !har.report?.upload_id) return;
    setSubmitting(true); setSubmitError(null);
    try {
      const run = await api.createAnalysis({ upload_id: har.report.upload_id, repository: repo.report!.id!, branch: branch || null, issue: issueTrim, config: { flow_mode: flow, timeout_seconds: timeout, run_replay: replay } });
      router.push(`/analyses/${run.id}`);
    } catch (e: any) { setSubmitError(e.message); setSubmitting(false); }
  }

  return (
    <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); void start(); }} noValidate>
      <Card title="1. Browser session" subtitle="The recording of the failed session.">
        <FileDrop file={file} onFile={onFile} onClear={clearFile} />
        {har.phase === "validating" && <p className="mt-3 flex items-center gap-2 text-sm text-muted" role="status"><Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Validating and redacting…</p>}
        {har.phase === "error" && <div className="mt-3"><Banner tone="err" title="This file cannot be used">{har.error}</Banner></div>}
        {har.phase === "done" && har.report && <HarSummary r={har.report} />}
      </Card>

      <Card title="2. Repository" subtitle="Where the application source lives.">
        <Field label="Connect GitHub Repository" hint="https://github.com/owner/repository. No token is ever requested here." error={repo.phase === "error" ? repo.error : null}>
          {(id, d) => <input id={id} aria-describedby={d} className={inputCls} placeholder="https://github.com/owner/repository" value={repoText} onChange={(e) => setRepoText(e.target.value)} onBlur={(e) => void checkRepo(e.target.value)} />}
        </Field>
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm"><span className="text-muted">or use a reference application in this checkout:</span>
          <Button type="button" onClick={() => void checkRepo("local:demoshop")}>DemoShop</Button>
          <Button type="button" onClick={() => void checkRepo("local:taskboard")}>TaskBoard</Button></div>
        {repo.phase === "validating" && <p className="mt-3 flex items-center gap-2 text-sm text-muted" role="status"><Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Checking…</p>}
        {repo.phase === "done" && repo.report && (
          <div className="mt-4 rounded-lg bg-primary-soft p-4" data-testid="repo-result">
            <div className="mb-2 flex items-center gap-2 font-medium"><GitBranch className="h-4 w-4" aria-hidden /> {repo.report.display}</div>
            <dl><KV k="Access" v={accessLabel(repo.report.access_status)} /><KV k="Default branch" v={repo.report.default_branch ?? "unknown (not checked)"} />
              <KV k="Selected branch" v={repo.report.branches && repo.report.branches.length ? (
                <select className="rounded border border-line bg-surface px-2 py-1 text-sm" value={branch} onChange={(e) => setBranch(e.target.value)} aria-label="Branch">{repo.report.branches.map((b) => <option key={b}>{b}</option>)}</select>) : "default"} />
              <KV k="Analysable by this engine" v={repo.report.analysable ? "yes" : "no"} /></dl>
            <p className="mt-2 text-sm text-muted">{repo.report.reason}</p>
          </div>
        )}
      </Card>

      <Card title="3. The issue" subtitle="In your own words. The engine does not read this yet; it is stored with the analysis and shown in the report.">
        <Field label="Describe the Issue" hint={<>Expected behaviour, what actually happened, how to recognise the failure. <button type="button" className="text-primary-strong underline" onClick={() => setIssue(EXAMPLE)}>Use an example</button></>} error={issueError}>
          {(id, d) => <textarea id={id} aria-describedby={d} rows={5} maxLength={5000} className={inputCls} value={issue} onChange={(e) => setIssue(e.target.value)} placeholder="Describe what happened, what you expected to happen, and how the failure can be recognized." />}
        </Field>
      </Card>

      <div>
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex items-center gap-2 text-sm font-medium text-primary-strong"><ChevronDown className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden /> Advanced configuration</button>
        {open && (
          <Card className="mt-3">
            <p className="mb-4 text-sm text-muted">Only settings the engine actually supports are listed.</p>
            <div className="grid gap-5 md:grid-cols-2">
              <Field label="Dependency inference mode" hint={flow === "v2" ? "v2 is experimental: it did not meet its pre-registered adoption rule and its graph cannot be used for test synthesis." : "v1 is the default."}>
                {(id, d) => <select id={id} aria-describedby={d} className={inputCls} value={flow} onChange={(e) => setFlow(e.target.value as "v1" | "v2")}><option value="v1">v1 (default)</option><option value="v2">v2 (experimental, opt-in)</option></select>}
              </Field>
              <Field label="Request replay" hint="Replays the recorded requests against the local DemoShop app (seeded bug on, then off). Needs port 8001 free; DemoShop only.">
                {(id, d) => <label className="flex items-center gap-2 text-sm"><input id={id} aria-describedby={d} type="checkbox" checked={replay} onChange={(e) => setReplay(e.target.checked)} /> Replay after ingestion</label>}
              </Field>
              <Field label="Run timeout (seconds)" hint="30 to 900.">
                {(id, d) => <input id={id} aria-describedby={d} type="number" min={30} max={900} className={inputCls} value={timeout} onChange={(e) => setTimeoutS(Math.max(30, Math.min(900, Number(e.target.value) || 300)))} />}
              </Field>
            </div>
          </Card>
        )}
      </div>

      <Card title="What will happen" right={<SourceBadge source="live" label="LIVE RUN WHEN STARTED" />}>
        <WhatHappens target={target} repo={repo.report} harReady={har.phase === "done"} writable={api.writable} />
        {submitError && <div className="mt-3"><Banner tone="err" title="Could not start the analysis">{submitError}</Banner></div>}
        <div className="mt-4 flex items-center gap-3">
          <Button type="submit" variant="primary" loading={submitting} disabled={!ready}>Start Analysis</Button>
          {!ready && <p className="text-sm text-muted">{missing(har.phase, repo.phase, issueTrim.length >= MIN_ISSUE, api.writable)}</p>}
        </div>
      </Card>
    </form>
  );
}

function missing(h: string, r: string, i: boolean, writable: boolean): string {
  if (!writable) return "Snapshot mode is read-only.";
  const m = [] as string[];
  if (h !== "done") m.push("a valid HAR file"); if (r !== "done") m.push("a validated repository"); if (!i) m.push("an issue description");
  return m.length ? `Still needed: ${m.join(", ")}.` : "";
}
function accessLabel(s?: string) {
  return ({ local_fixture: "local reference application", unchecked_offline: "not checked (offline mode)", public: "public", not_found_or_private: "not found or private (no token is used)", check_failed: "check failed" } as Record<string, string>)[s ?? ""] ?? s ?? "-";
}

function WhatHappens({ target, repo, harReady, writable }: { target?: HarReport["target"]; repo?: RepoReport; harReady: boolean; writable: boolean }) {
  if (!writable) return <Banner tone="info">Snapshot mode cannot start analyses.</Banner>;
  if (!harReady) return <p className="text-sm text-muted">Validate a HAR file to see what the engine can do with it.</p>;
  if (!target?.supported) return <Banner tone="warn" title="Validated, but not analysable by the current engine">{target?.reason} The record will be created with every stage marked unavailable, and nothing will be run.</Banner>;
  return (
    <div className="space-y-2 text-sm">
      <Banner tone="ok" title={`Supported target: ${target.target}`}>{target.reason}.</Banner>
      <p>This will run the <strong>real</strong> stages now: HAR ingestion, workflow reconstruction, dependency inference and (DemoShop, unless switched off) request replay against the local app. Minimization, necessity, synthesis and localization are <strong>not started by this build</strong>; open a stored analysis from History to see them on the benchmark bugs. Repair is deferred (no model has been called).</p>
      {repo && !repo.analysable && <p className="flex items-start gap-2 text-warn"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /> This repository cannot be analysed by the engine, so only the HAR-side stages will run.</p>}
    </div>
  );
}

function HarSummary({ r }: { r: HarReport }) {
  const [all, setAll] = useState(false);
  const rows = r.entry_list ?? [];
  const shown = all ? rows : rows.slice(0, 8);
  return (
    <div className="mt-4 space-y-3" data-testid="har-result">
      <div className="flex items-center gap-2 text-sm font-medium text-ok"><CheckCircle2 className="h-4 w-4" aria-hidden /> Valid HAR · {bytes(r.size_bytes)} · sha256 <Mono>{r.sha256.slice(0, 12)}</Mono></div>
      <dl className="grid gap-x-8 sm:grid-cols-2">
        <KV k="Requests detected" v={r.entries} /><KV k="Relevant (non-static) requests" v={r.relevant_entries} />
        <KV k="Failing responses (status 400+)" v={r.failing_entries} /><KV k="Secrets redacted before storage" v={r.redactions} />
        <KV k="Target" v={r.target?.supported ? <span className="text-ok">{r.target.target}</span> : <span className="text-warn">not supported</span>} />
      </dl>
      {r.warnings.map((w) => <Banner key={w} tone="warn">{w}</Banner>)}
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-left text-xs"><thead className="bg-cream text-muted"><tr><th className="px-3 py-1.5">#</th><th>Method</th><th>Path</th><th>Status</th></tr></thead>
          <tbody>{shown.map((e) => <tr key={e.index} className={`border-t border-line/60 ${e.status >= 400 ? "bg-err-bg/60" : ""}`}><td className="px-3 py-1.5">{e.index}</td><td className="font-mono">{e.method}</td><td className="font-mono">{e.path}</td><td className={e.status >= 400 ? "font-semibold text-err" : ""}>{e.status}</td></tr>)}</tbody></table>
      </div>
      {rows.length > 8 && <button type="button" className="text-sm text-primary-strong underline" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${rows.length}`}</button>}
    </div>
  );
}
