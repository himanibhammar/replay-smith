import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import type { RecordedEntry, ReplayInteraction, ReplayResult, ReplayView } from "@/lib/api/types";
import { ReplayViewer } from "@/components/replay/ReplayViewer";
import { atEnd, clamp, counterpart, fromRecorded, fromReplay, intervalMs, jumpToFailure, next, prev, sourcesOf } from "@/lib/replay";
import { ev } from "./helpers";

const rec = (i: number, status = 200): RecordedEntry => ({ index: i, method: i === 2 ? "POST" : "GET", url: `http://x/api/${i}`, path: `/api/${i}`, host: "x", status, status_text: status >= 400 ? "Server Error" : "OK", time_ms: 12, started: null,
  request_headers: [{ name: "Authorization", value: "Bearer [REDACTED:ab12]" }], request_body: i === 2 ? '{"a":1}' : null, response_headers: [{ name: "content-type", value: "application/json" }], response_body: status >= 400 ? '{"detail":{"error_code":"BOOM"}}' : '{"ok":true}', mime: "application/json" });
const inter = (i: number, status: string, code: number | null, over: Partial<ReplayInteraction> = {}): ReplayInteraction => ({ sequence_index: i, status, actual_method: "GET", actual_url: `http://127.0.0.1:8001/api/${i}`, actual_status_code: code, duration_ms: 5, expected_status_code: 200,
  error_classification: null, error_detail: null, sanitized_request_headers: {}, sanitized_response_headers: {}, request_body: null, response_body: code ? { mime_type: "application/json", preview: '{"x":1}' } : null, extracted_values: i === 0 ? { cart_id: "7", access_token: "[hidden]" } : {}, ...over });
const result = (mode: "buggy" | "fixed"): ReplayResult => ({ mode, label: mode, bug_mode: mode === "buggy", assessment: mode === "buggy" ? "REPRODUCED" : "NOT_REPRODUCED", exec_status: "x", duration_ms: 50, attempted: 3, successful: mode === "buggy" ? 2 : 3, failed: mode === "buggy" ? 1 : 0, skipped: 0,
  failure: mode === "buggy" ? { category: "BUSINESS_INVARIANT", http_status: 500, failing_step: 2, failing_path: "/api/2", error_pattern: "discount exceeds subtotal", structural_hash: "abcdef1234567890" } : null, diagnostics: ["d1"],
  interactions: [inter(0, "SUCCESS", 200), inter(1, "SUCCESS", 200), mode === "buggy" ? inter(2, "FAILED", 500) : inter(2, "SUCCESS", 200)] });
const view = (over: Partial<ReplayView> = {}): ReplayView => ({ run_id: "RS-0001", browser_view: { available: false, reason: "No browser capture exists." }, recorded: { label: "recorded", source: "live", entries: [rec(0), rec(1), rec(2, 500)], first_failure_index: 2 },
  replays: [result("buggy"), result("fixed")], stored_fingerprint: null, replay_stage: { status: "completed", note: "", source: "live" }, not_captured: ["browser screenshots", "browser console messages"], ...over });

test("pure playback helpers clamp, step, detect the end and jump to the failure", () => {
  expect(clamp(-1, 3)).toBe(0); expect(clamp(9, 3)).toBe(2); expect(clamp(5, 0)).toBe(0);
  expect(next(2, 3)).toBe(2); expect(prev(0, 3)).toBe(0); expect(next(0, 3)).toBe(1); expect(prev(2, 3)).toBe(1);
  expect(atEnd(2, 3)).toBe(true); expect(atEnd(1, 3)).toBe(false); expect(atEnd(0, 0)).toBe(true);
  expect(jumpToFailure(4, 1)).toBe(4); expect(jumpToFailure(null, 1)).toBe(1); expect(intervalMs(2)).toBeLessThan(intervalMs(1));
});
test("normalisers keep failures and mark skipped or blocked steps; recorded and replayed share one shape", () => {
  const r = fromRecorded([rec(0), rec(1, 404)]);
  expect(r[1].failed).toBe(true); expect(r[0].requestHeaders[0][0]).toBe("Authorization");
  const p = fromReplay([inter(0, "SUCCESS", 200), inter(1, "FAILED", 500), inter(2, "SKIPPED", null, { error_classification: "SKIPPED_DUE_TO_EARLIER_FAILURE" })]);
  expect(p.map((s) => s.failed)).toEqual([false, true, false]); expect(p[2].skipped).toBe(true); expect(p[2].path).toBe("/api/2");
});
test("sources: recorded plus buggy and fixed replays; counterpart pairs the same step across replays only", () => {
  const src = sourcesOf(view());
  expect(src.map((s) => s.id)).toEqual(["recorded", "buggy", "fixed"]);
  expect(src[1].failureIndex).toBe(2); expect(src[2].failureIndex).toBeNull(); expect(src[0].failureIndex).toBe(2);
  expect(counterpart(src, "buggy", 2)?.step.status).toBe(200); expect(counterpart(src, "recorded", 2)).toBeNull();
  expect(sourcesOf(view({ replays: [] })).map((s) => s.id)).toEqual(["recorded"]);
  expect(sourcesOf(view({ replays: [], recorded: { label: "", source: "live", entries: [], first_failure_index: null } }))).toEqual([]);
});

test("viewer: jump to failure shows the failing step, its response and the fixed-app counterpart", async () => {
  render(<ReplayViewer view={view()} events={[]} />);
  expect(screen.getByTestId("position")).toHaveTextContent("step 1 of 3");
  await userEvent.click(screen.getByRole("button", { name: "Jump to failure" }));
  expect(screen.getByTestId("position")).toHaveTextContent("step 3 of 3");
  const d = screen.getByTestId("step-detail");
  expect(within(d).getByText("500")).toBeInTheDocument();
  expect(screen.getByTestId("counterpart")).toHaveTextContent("differs here");
  await userEvent.click(within(d).getByRole("tab", { name: "Response" }));
  expect(within(d).getByText(/"x": 1/)).toBeInTheDocument();
  expect(screen.getByTestId("match")).toHaveTextContent("same step with the same status");
});
test("viewer: stepping, restart and clicking the timeline seek within recorded events", async () => {
  render(<ReplayViewer view={view()} events={[]} />);
  await userEvent.click(screen.getByRole("button", { name: "Step forward" }));
  expect(screen.getByTestId("position")).toHaveTextContent("step 2 of 3");
  await userEvent.click(screen.getByRole("button", { name: "Step back" }));
  expect(screen.getByTestId("position")).toHaveTextContent("step 1 of 3");
  await userEvent.click(within(screen.getByTestId("timeline")).getAllByRole("button")[2]);
  expect(screen.getByTestId("position")).toHaveTextContent("step 3 of 3");
  expect(screen.getByRole("button", { name: "Step forward" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Restart" }));
  expect(screen.getByTestId("position")).toHaveTextContent("step 1 of 3");
});
test("viewer: play advances on a timer and stops at the end", () => {
  vi.useFakeTimers();
  render(<ReplayViewer view={view()} events={[]} />);
  act(() => { screen.getByRole("button", { name: "Play" }).click(); });
  act(() => { vi.advanceTimersByTime(1300); });
  expect(screen.getByTestId("position")).toHaveTextContent("step 2 of 3");
  act(() => { vi.advanceTimersByTime(5000); });
  expect(screen.getByTestId("position")).toHaveTextContent("step 3 of 3");
  expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
  vi.useRealTimers();
});
test("viewer: the browser view is unavailable and says why; there are no screenshot controls", async () => {
  render(<ReplayViewer view={view()} events={[]} />);
  await userEvent.click(screen.getByRole("tab", { name: /Browser view/ }));
  expect(screen.getByText("No browser capture exists")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /screenshot|fullscreen/i })).not.toBeInTheDocument();
});
test("viewer: filter by failures and by text", async () => {
  render(<ReplayViewer view={view()} events={[]} />);
  await userEvent.click(screen.getByLabelText("Failures only"));
  expect(screen.getByText("1 of 3")).toBeInTheDocument();
  await userEvent.click(screen.getByLabelText("Failures only"));
  await userEvent.type(screen.getByLabelText("Filter requests"), "/api/1");
  expect(screen.getByText("1 of 3")).toBeInTheDocument();
});
test("viewer: stored analysis shows the stored fingerprint and no replay sources", () => {
  const v = view({ replays: [], stored_fingerprint: { summary: { assessment: "REPRODUCED", category: "BUSINESS_INVARIANT", http_status: 500, failing_step: 8, failing_path: "/api/v1/checkout", structural_hash: "d5e46f99564b" }, artifacts: [], source: "stored" }, recorded: { label: "fixture", source: "stored", entries: [rec(0), rec(1, 500)], first_failure_index: 1 } });
  render(<ReplayViewer view={v} events={[]} />);
  expect(screen.getByTestId("fingerprint")).toHaveTextContent("REPRODUCED");
  expect(screen.getByText("STORED RESULT")).toBeInTheDocument();
  expect(screen.queryByText(/Replay: buggy/)).not.toBeInTheDocument();
  expect(screen.getByText("No replay events were recorded for this analysis.")).toBeInTheDocument();
});
test("viewer: nothing recorded gives an empty state, and a skipped replay is explained", () => {
  render(<ReplayViewer view={view({ replays: [], recorded: { label: "", source: "live", entries: [], first_failure_index: null }, replay_stage: { status: "not_started", note: "", source: "none" } })} events={[]} />);
  expect(screen.getByText("No recorded requests for this analysis")).toBeInTheDocument();
  expect(screen.getByText(/replay stage was not run/)).toBeInTheDocument();
});
test("viewer: replay log lists replay events only", () => {
  render(<ReplayViewer view={view()} events={[ev(1, "run_created", null), { ...ev(2, "replay_started", "replay"), payload: { mode: "buggy" } }]} />);
  const log = screen.getByTestId("replay-log");
  expect(within(log).getAllByRole("listitem")).toHaveLength(1); expect(log).toHaveTextContent("replay_started");
});
