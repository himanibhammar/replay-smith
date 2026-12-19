import type { LabIndex, LabTrace, AlgorithmsView, TestsView, LocView, RepairView, DeliveryView, ReportView, WorkflowView, ReplayView, Capabilities, CreateAnalysisInput, HarReport, Run, RunEvent, RunSummary, RunnerState, RepoReport, ResearchStatus, Settings, Stats } from "./types";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8100";
export const DATA_MODE: "live" | "snapshot" = process.env.NEXT_PUBLIC_DATA_MODE === "snapshot" ? "snapshot" : "live";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function parse<T>(r: Response): Promise<T> {
  if (r.ok) return (await r.json()) as T;
  let msg = `HTTP ${r.status}`;
  try {
    const j = await r.json();
    msg = typeof j.detail === "string" ? j.detail : j.error ?? (Array.isArray(j.detail) ? j.detail.map((d: any) => d.msg).join("; ") : msg);
  } catch { /* keep default */ }
  throw new ApiError(r.status, msg);
}

async function get<T>(path: string): Promise<T> {
  let r: Response;
  try { r = await fetch(`${API_BASE}${path}`, { cache: "no-store" }); }
  catch { throw new ApiError(0, "Backend offline"); }
  return parse<T>(r);
}
async function post<T>(path: string, body?: unknown, raw?: BodyInit): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`${API_BASE}${path}`, raw !== undefined ? { method: "POST", body: raw } : { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch { throw new ApiError(0, "Backend offline"); }
  return parse<T>(r);
}

async function snap<T>(file: string): Promise<T> {
  const r = await fetch(`/snapshot/${file}`, { cache: "force-cache" });
  if (!r.ok) throw new ApiError(404, "snapshot file missing: " + file);
  return (await r.json()) as T;
}

export interface Api {
  capabilities(): Promise<Capabilities>;
  researchStatus(): Promise<ResearchStatus>;
  settings(): Promise<Settings>;
  budget(): Promise<Record<string, any>>;
  replayView(id: string): Promise<ReplayView>;
  workflowView(id: string): Promise<WorkflowView>;
  labIndex(): Promise<LabIndex>; labTrace(alg: string): Promise<LabTrace>;
  algorithmsView(id: string): Promise<AlgorithmsView>; testsView(id: string): Promise<TestsView>; locView(id: string): Promise<LocView>;
  repairView(id: string): Promise<RepairView>; deliveryView(id: string): Promise<DeliveryView>; reportView(id: string): Promise<ReportView>;
  reportDownloadUrl(id: string): string | null;
  listAnalyses(): Promise<{ analyses: RunSummary[]; stats: Stats; runner: RunnerState }>;
  getAnalysis(id: string): Promise<Run>;
  events(id: string, after?: number): Promise<{ events: RunEvent[]; last_seq: number; terminal: boolean }>;
  validateHar(file: File): Promise<HarReport>;
  validateRepo(value: string): Promise<RepoReport>;
  createAnalysis(input: CreateAnalysisInput): Promise<Run>;
  openStored(bug: string): Promise<Run>;
  cancel(id: string): Promise<Run>;
  readonly writable: boolean;
}

const liveApi: Api = {
  writable: true,
  capabilities: () => get("/api/ui/capabilities"),
  researchStatus: () => get("/api/ui/research-status"),
  settings: () => get("/api/ui/settings"),
  budget: () => get("/api/ui/budget"),
  replayView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/replay`),
  workflowView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/workflow`),
  labIndex: () => get("/api/ui/lab/minimization"), labTrace: (a) => get(`/api/ui/lab/trace/${encodeURIComponent(a)}`),
  algorithmsView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/algorithms`), testsView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/tests`),
  locView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/localization`), repairView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/repair`),
  deliveryView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/delivery`), reportView: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}/report`),
  reportDownloadUrl: (id) => `${API_BASE}/api/ui/analyses/${encodeURIComponent(id)}/report?format=md`,
  listAnalyses: () => get("/api/ui/analyses"),
  getAnalysis: (id) => get(`/api/ui/analyses/${encodeURIComponent(id)}`),
  events: (id, after = 0) => get(`/api/ui/analyses/${encodeURIComponent(id)}/events?after=${after}`),
  validateHar: (file) => post(`/api/ui/har/validate?filename=${encodeURIComponent(file.name)}`, undefined, file),
  validateRepo: (value) => post("/api/ui/repo/validate", { value }),
  createAnalysis: (input) => post("/api/ui/analyses", input),
  openStored: (bug) => post(`/api/ui/analyses/stored/${encodeURIComponent(bug)}`),
  cancel: (id) => post(`/api/ui/analyses/${encodeURIComponent(id)}/cancel`),
};

// Snapshot mode (no backend): every datum comes from files written by scripts/build_ui_snapshot.py. Read-only.
const readOnly = (): never => { throw new ApiError(0, "Snapshot mode is read-only: no backend is running."); };
const snapshotApi: Api = {
  writable: false,
  capabilities: () => snap("capabilities.json"),
  researchStatus: () => snap("research-status.json"),
  settings: () => snap("settings.json"),
  budget: () => snap("budget.json"),
  replayView: (id) => snap(`replay-${id}.json`),
  workflowView: (id) => snap(`workflow-${id}.json`),
  labIndex: () => snap("lab-index.json"), labTrace: (a) => snap(`lab-trace-${a}.json`),
  algorithmsView: (id) => snap(`algorithms-${id}.json`), testsView: (id) => snap(`tests-${id}.json`), locView: (id) => snap(`localization-${id}.json`),
  repairView: (id) => snap(`repair-${id}.json`), deliveryView: (id) => snap(`delivery-${id}.json`), reportView: (id) => snap(`report-${id}.json`), reportDownloadUrl: () => null,
  listAnalyses: () => snap("analyses.json"),
  getAnalysis: (id) => snap(`run-${id}.json`),
  events: async (id) => { const e = await snap<RunEvent[]>(`events-${id}.json`); return { events: e, last_seq: e.length ? e[e.length - 1].seq : 0, terminal: true }; },
  validateHar: async () => readOnly(), validateRepo: async () => readOnly(), createAnalysis: async () => readOnly(),
  openStored: (bug) => snap(`run-ST-${bug.replace("BUG-", "BUG")}.json`),
  cancel: async () => readOnly(),
};

export const api: Api = DATA_MODE === "snapshot" ? snapshotApi : liveApi;
export const streamUrl = (id: string, after: number) => `${API_BASE}/api/ui/analyses/${encodeURIComponent(id)}/stream?after=${after}`;
