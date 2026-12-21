import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { DemoWorkspace } from "@/components/demo/DemoWorkspace";
import { confirmed, fmtSeconds, oneLine, stageSeconds, type DemoStage } from "@/lib/demo";
import { demoApi } from "@/lib/api/demo";

const stage = (o: Partial<DemoStage>): DemoStage => ({ id: "replay", label: "Replay confirmation", ui: "replay", what: "w", status: "not_started", source: "none", seconds: null, started_at: null, finished_at: null, summary: null, error: null, ...o });

test("confirmation word matches only the typed word, ignoring case and spaces", () => {
  expect(confirmed(" Approve ", "approve")).toBe(true);
  for (const t of ["", "approved", "yes", "appr", "approve please"]) expect(confirmed(t, "approve")).toBe(false);
});
test("elapsed seconds: recorded value, live value while running, nothing before start", () => {
  expect(stageSeconds(stage({ seconds: 12.34 }), 0)).toBe(12.34);
  expect(stageSeconds(stage({ status: "running", started_at: new Date(1000).toISOString() }), 6000)).toBeCloseTo(5);
  expect(stageSeconds(stage({}), 0)).toBeNull();
  expect(fmtSeconds(3.14159)).toBe("3.1 s"); expect(fmtSeconds(81.4)).toBe("81 s"); expect(fmtSeconds(null)).toBe("");
});
test("one-line summaries come from the event payload only", () => {
  expect(oneLine(stage({ id: "minimize", summary: { reduction: "9 -> 5 interactions", evaluations: 14, is_1_minimal: true } }))).toBe("9 -> 5 interactions, 14 evaluations, 1-minimal");
  expect(oneLine(stage({ id: "repair", summary: { category: "ACCEPTED", model: "m", cost_inr: 0.825, cap_hit: false } }))).toContain("(locally computed)");
  expect(oneLine(stage({ id: "repair", summary: {} }))).toBe("");
});

const SETUP = {
  confirm_word: "approve", supported_targets: "DemoShop, TaskBoard and demo-shop-l only",
  scenarios: [{ id: "hb002", bug: "HB-002", title: "Cart", note: "n", estimate_inr: "INR 0.6 to 1.3", bundle: { origin: "real", sha256_short: "abc", created_at: "x", model: "gemini-3.8-flash", cost_inr: 0.825, category: "ACCEPTED", label: "STORED RESULT" } },
              { id: "hb004", bug: "HB-004", title: "Checkout", note: "n", estimate_inr: "INR 1.3 to 3.0", bundle: null }],
  modes: [{ id: "stored", label: "Stored run", paid: false, offline: true, what: "w" }, { id: "real", label: "Live real repair (paid)", paid: true, offline: false, what: "w" }],
};
const PF = { ok: true, key_present: true, spent_inr: 63.9, usable_remaining_inr: 161.1, demo_spent_inr: 3.7, demo_cap_inr: 40, demo_requests: 2, demo_max_requests: 6, worst_case_inr_per_request: 4.3321, ceiling: 8192, docker_up: true, ports_free: { "8001": true }, price_valid_until: "2026-12-31", ready_for_real: true, blocking_reasons: [], awake_reminder: "Keep awake.", cost_label: "locally computed, not Google-verified" };

beforeEach(() => {
  vi.spyOn(demoApi, "scenarios").mockResolvedValue(SETUP as any);
  vi.spyOn(demoApi, "preflight").mockResolvedValue(PF as any);
  vi.spyOn(demoApi, "runs").mockResolvedValue({ runs: [], busy: false });
});
afterEach(() => vi.restoreAllMocks());

test("a paid run cannot be started until the confirmation word is typed, and the page has no key or token field", async () => {
  const start = vi.spyOn(demoApi, "start").mockResolvedValue({ id: "hb002r000000000", mode: "real" });
  render(<DemoWorkspace />);
  await screen.findByText(/Pre-flight/);
  await userEvent.click(screen.getByLabelText(/Live real repair/));
  const gate = await screen.findByTestId("paid-gate");
  expect(gate).toHaveTextContent("INR 4.3321"); expect(gate).toHaveTextContent("INR 0.6 to 1.3"); expect(gate).toHaveTextContent("INR 161.1"); expect(gate).toHaveTextContent("2 of 6");
  const go = screen.getByRole("button", { name: /Start paid run/ });
  expect(go).toBeDisabled();
  await userEvent.type(screen.getByLabelText(/Type/), "approv");
  expect(go).toBeDisabled();
  await userEvent.type(screen.getByLabelText(/Type/), "e");
  expect(go).toBeEnabled();
  expect(document.querySelectorAll("input[type=password]").length).toBe(0);
  expect(screen.queryByLabelText(/api key|token/i)).toBeNull();
  await userEvent.click(go);
  expect(start).toHaveBeenCalledWith("hb002", "real", "approve");
});

test("the stored run is the default and starts without any confirmation", async () => {
  const start = vi.spyOn(demoApi, "start").mockResolvedValue({ id: "hb002s000000000", mode: "stored" });
  vi.spyOn(demoApi, "run").mockResolvedValue({ id: "hb002s000000000", scenario: "hb002", mode: "stored", requested_mode: "stored", status: "completed", running: false, final_state: "AWAITING_HUMAN_APPROVAL", stages: [stage({ id: "har", label: "HAR load and redact", status: "completed", source: "fixture", seconds: 0.01, summary: { entries: 9, redacted_values: 10 } }), stage({ id: "repair", label: "Repair agent", status: "completed", source: "stored", seconds: 79 })], events: [], last_seq: 3, fallback_run_id: null, fallback_reason: null, repair: "stored", offline: true, started_at: null, exit_code: 0, banner: null } as any);
  vi.spyOn(demoApi, "artifact").mockResolvedValue({ name: "evidence", kind: "text", source: "stored", text: "BUG REPORT", withheld: null, note: "", local_only: false, available: true });
  render(<DemoWorkspace />);
  await userEvent.click(await screen.findByRole("button", { name: /Start stored run/ }));
  expect(start).toHaveBeenCalledWith("hb002", "stored", undefined);
  expect(await screen.findByText("Awaiting human approval")).toBeInTheDocument();
  expect(screen.getByText("FIXTURE")).toBeInTheDocument(); expect(screen.getAllByText("STORED RESULT").length).toBeGreaterThan(0);
  expect(screen.queryByText("LIVE RUN")).toBeNull();
  expect(await screen.findByText("BUG REPORT")).toBeInTheDocument();
});

test("a refused live step opens the stored run with a visible banner", async () => {
  const err: any = new Error("refused"); err.status = 409; err.body = { detail: { reasons: ["Docker is not running"], fallback_run_id: "hb002s111111111" } };
  vi.spyOn(demoApi, "start").mockRejectedValue(err);
  const run = vi.spyOn(demoApi, "run").mockResolvedValue({ id: "hb002s111111111", scenario: "hb002", mode: "stored", requested_mode: "live_replay", status: "completed", running: false, final_state: "AWAITING_HUMAN_APPROVAL", stages: [], events: [], last_seq: 1, fallback_run_id: null, fallback_reason: "preflight: Docker is not running", repair: "stored", offline: true, started_at: null, exit_code: 0, banner: { tone: "warn", text: "STORED RESULT (live failed: preflight: Docker is not running)" } } as any);
  render(<DemoWorkspace />);
  await userEvent.click(await screen.findByRole("button", { name: /Start stored run/ }));
  expect(await screen.findByText(/Live step refused: Docker is not running/)).toBeInTheDocument();
  expect(await screen.findByText("STORED RESULT (live failed: preflight: Docker is not running)")).toBeInTheDocument();
  expect(run).toHaveBeenCalledWith("hb002s111111111", 0);
});

test("the backend being offline is shown honestly", async () => {
  vi.spyOn(demoApi, "scenarios").mockRejectedValue(Object.assign(new Error("Backend offline"), { status: 0 }));
  render(<DemoWorkspace />);
  expect(await screen.findByText("Backend offline")).toBeInTheDocument();
});
