// Demo runner client. It sends a scenario, a mode and (for a paid run) the typed confirmation word. There is no field for a key or a token anywhere.
import { API_BASE, ApiError } from "./client";
import type { DemoArtifact, DemoMode, DemoPreflight, DemoRun, DemoScenario } from "../demo";

async function parse<T>(r: Response): Promise<T> {
  if (r.ok) return (await r.json()) as T;
  let msg = `HTTP ${r.status}`; let body: any = null;
  try { body = await r.json(); const d = body.detail; msg = typeof d === "string" ? d : d?.reasons ? `refused: ${d.reasons.join("; ")}` : msg; } catch { /* keep default */ }
  const e: any = new ApiError(r.status, msg); e.body = body; throw e;
}
async function get<T>(path: string): Promise<T> {
  let r: Response;
  try { r = await fetch(`${API_BASE}/api/ui/demo${path}`, { cache: "no-store" }); } catch { throw new ApiError(0, "Backend offline"); }
  return parse<T>(r);
}
async function post<T>(path: string, body?: unknown): Promise<T> {
  let r: Response;
  try { r = await fetch(`${API_BASE}/api/ui/demo${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) }); }
  catch { throw new ApiError(0, "Backend offline"); }
  return parse<T>(r);
}

export const demoApi = {
  scenarios: () => get<{ scenarios: DemoScenario[]; modes: DemoMode[]; confirm_word: string; supported_targets: string }>("/scenarios"),
  preflight: () => get<DemoPreflight>("/preflight"),
  runs: () => get<{ runs: { id: string; scenario: string | null; mode: string | null; final_state: string | null; running: boolean }[]; busy: boolean }>("/runs"),
  run: (id: string, after = 0) => get<DemoRun>(`/runs/${encodeURIComponent(id)}?after=${after}`),
  start: (scenario: string, mode: string, confirm?: string) => post<{ id: string; mode: string }>("/runs", { scenario, mode, ...(confirm ? { confirm } : {}) }),
  stop: (id: string) => post<{ stopped: boolean }>(`/runs/${encodeURIComponent(id)}/stop`),
  resume: (id: string, scenario: string, confirm?: string) => post<{ id: string }>(`/runs/${encodeURIComponent(id)}/resume`, { scenario, mode: "real", ...(confirm ? { confirm } : {}) }),
  artifact: (id: string, name: string) => get<DemoArtifact>(`/runs/${encodeURIComponent(id)}/artifact/${encodeURIComponent(name)}`),
};
