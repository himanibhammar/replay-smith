import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import type { AlgorithmsView, DeliveryView, LocView, RepairView, ReportView, TestsView, Trace, TraceStep } from "@/lib/api/types";
import { MinimizationPlayer } from "@/components/algorithms/MinimizationPlayer";
import { NecessityMatrix } from "@/components/algorithms/NecessityMatrix";
import { Comparison } from "@/components/algorithms/Comparison";
import { TestWorkspace } from "@/components/tests/TestWorkspace";
import { LocalizationWorkspace, shade } from "@/components/localization/LocalizationWorkspace";
import { RepairWorkspace } from "@/components/sandbox/RepairWorkspace";
import { DeliveryWorkspace } from "@/components/github/DeliveryWorkspace";
import { ReportView as Report } from "@/components/report/ReportView";
import { CaveatList } from "@/components/ui/Caveats";
import { clamp, frameAt, intervalMs, reasonOf, scale } from "@/lib/minimize";

const st = (n: number, retained: number[], outcome: string, o: Partial<TraceStep> = {}): TraceStep => ({ n, phase: "search", retained, size: retained.length, outcome, failure_preserved: outcome === "TARGET_FAILURE_PRESERVED", dependencies_valid: true, duration_ms: 20, new_smallest_preserving: false, ...o });
const trace = (): Trace => ({ algorithm: "ddmin", workflow: "canonical", length: 4, budget: 300, budget_exhausted: false, evaluations: 3, invalid_by_outcome: 1, dependency_violating: 1, verification_evaluations: 1, final_retained: [0, 3], is_1_minimal: true, provenance: {},
  steps: [st(1, [0, 1], "SUCCESS", { dependencies_valid: true }), st(2, [0, 3], "TARGET_FAILURE_PRESERVED", { new_smallest_preserving: true }), st(3, [3], "DIFFERENT_FAILURE", { dependencies_valid: false }), st(4, [0], "SUCCESS", { phase: "verification" })] });

test("frameAt derives the best-so-far and counters only from recorded steps", () => {
  const t = trace();
  expect(frameAt(t, 0).best).toEqual([0, 1, 2, 3]); expect(frameAt(t, 0).rejected).toBe(1);
  const f = frameAt(t, 2); expect(f.best).toEqual([0, 3]); expect(f.accepted).toBe(1); expect(f.invalid).toBe(1); expect(f.searchDone).toBe(3);
  expect(frameAt(t, 3).verifyDone).toBe(1); expect(frameAt(t, 3).searchDone).toBe(3);
  expect(clamp(9, 4)).toBe(3); expect(intervalMs(4)).toBeLessThan(intervalMs(1));
  expect(reasonOf(t.steps[1], "search")).toMatch(/smallest known failing workflow/); expect(reasonOf(t.steps[2], "search")).toMatch(/lost a step it depends on/); expect(reasonOf(t.steps[3], "verification")).toMatch(/consistent with 1-minimality/);
  const sc = scale([{ id: "a", label: "a", median: 5, q1: 2, q3: 10 }], 100); expect(sc.x(10)).toBe(100); expect(sc.x(5)).toBe(50);
});
test("player: stepping shows each candidate with its replay result, validity, reason and kept steps", async () => {
  render(<MinimizationPlayer trace={trace()} label="ddmin" />);
  expect(screen.getByText(/candidate 1 of 4/)).toBeInTheDocument(); expect(within(screen.getByTestId("decision")).getByText("failure gone")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Step forward" }));
  expect(within(screen.getByTestId("decision")).getByText("failure preserved")).toBeInTheDocument(); expect(screen.getByTestId("reason")).toHaveTextContent("smallest known failing workflow");
  const kept = [...screen.getByTestId("original").querySelectorAll("[data-kept=true]")].map((e) => e.getAttribute("data-step")); expect(kept).toEqual(["0", "3"]);
  await userEvent.click(screen.getByRole("button", { name: "Step forward" }));
  expect(screen.getByTestId("decision")).toHaveTextContent("Dependencies valid"); expect(screen.getByTestId("decision")).toHaveTextContent("no");
  await userEvent.click(screen.getByRole("button", { name: "Step forward" }));
  expect(screen.getByText(/Final minimality verification/)).toBeInTheDocument(); expect(screen.getByTestId("final")).toHaveTextContent("1-minimal: true");
  expect(screen.getByRole("button", { name: "Step forward" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Restart" })); expect(screen.getByText(/candidate 1 of 4/)).toBeInTheDocument();
});
afterEach(() => { vi.useRealTimers(); });
test("player: timeline click seeks; play advances on a timer and stops at the end", async () => {
  render(<MinimizationPlayer trace={trace()} label="ddmin" />);
  await userEvent.click(within(screen.getByTestId("cand-timeline")).getAllByRole("button")[2]);
  expect(screen.getByText(/candidate 3 of 4/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Restart" }));
  vi.useFakeTimers();
  act(() => { screen.getByRole("button", { name: "Play" }).click(); });
  act(() => { vi.advanceTimersByTime(1100); }); expect(screen.getByText(/candidate 2 of 4/)).toBeInTheDocument();
  for (let k = 0; k < 6; k++) act(() => { vi.advanceTimersByTime(1100); });
  expect(screen.getByText(/candidate 4 of 4/)).toBeInTheDocument(); expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
  vi.useRealTimers();
});

const nec: AlgorithmsView["necessity"] = { available: true, rows: [{ index: 0, interaction: "i0: POST /login", engine_label: "SETUP", class: "Essential" }, { index: 1, interaction: "i1: GET /products", engine_label: "NOISE", class: "Noise" }, { index: 2, interaction: "i2: POST /checkout", engine_label: "UNCLEAR", class: "Unclear" }], experiments: 11, source: { path: "x.json", mtime: "", sha256_short: "abc" }, note: "TRIGGER is retired and is never shown." };
test("necessity matrix shows only Essential, Noise and Unclear, plus the retirement note; unavailable states the reason", () => {
  const { rerender } = render(<NecessityMatrix nec={nec} />);
  const t = screen.getByTestId("necessity"); expect(within(t).getAllByRole("row")).toHaveLength(4);
  for (const c of ["Essential", "Noise", "Unclear"]) expect(within(t).getByText(c)).toBeInTheDocument();
  expect(within(t).queryByText(/^TRIGGER$|^SYMPTOM$/)).not.toBeInTheDocument(); expect(screen.getByText(/TRIGGER is retired/)).toBeInTheDocument();
  rerender(<NecessityMatrix nec={{ available: false, reason: "The necessity stage was not run for this analysis." }} />);
  expect(screen.getByText("The necessity stage was not run for this analysis.")).toBeInTheDocument();
});
test("comparison renders a bar per algorithm with its numbers, flags the experimental algorithm and declares no winner", () => {
  const S = (m: number) => ({ median: m, q1: m - 2, q3: m + 2, n: 21 });
  const stats = (m: number) => ({ evaluations: S(m), dependency_violating: S(m / 2), invalid_by_outcome: S(m), final_length: S(7) });
  const lab = { algorithms: [{ id: "replaydd", label: "ReplayDD (v1 graph)", status: "default" as const, note: "", trace_recorded: true, stats: stats(78), minimality: { workflows_verified_1_minimal: 20 } }, { id: "cdd_lite", label: "cdd_lite", status: "experimental" as const, note: "", trace_recorded: true, stats: stats(72), minimality: { workflows_verified_1_minimal: 21 } }],
    comparison: { n_workflows: 21, source: { path: "s.json", mtime: "", sha256_short: "ab" }, results_sha256_short: "cd", meta: { code_commit_tested: "e6dbb4cc" }, notes: ["ReplayDD v2 failed its pre-registered adoption rule and is not adopted."], doc: "d" }, traces: null };
  const { container } = render(<Comparison lab={lab} />);
  expect(container.querySelector('[data-bar="evaluations-replaydd"]')).toBeTruthy(); expect(container.querySelector('[data-bar="evaluations-cdd_lite"]')).toBeTruthy();
  expect(screen.getAllByText(/experimental/).length).toBeGreaterThan(0); expect(screen.getByText(/not adopted/)).toBeInTheDocument(); expect(screen.getByText(/no algorithm is declared best/i)).toBeInTheDocument();
});

const testsView = (over: Partial<TestsView> = {}): TestsView => ({ run_id: "ST-1", available: true, graph_note: "v2 graph incompatible", caveats: [], execution: { offered: false, reason: "Running tests is not offered." },
  tests: [{ file: "test_x.py", sha256: "f0a0cd6c808a", verification: "SUCCESS", discriminating: true, quality: "MEDIUM", steps: 5, buggy_runs_failed: 5, fixed_runs_passed: 5, flakiness: 0, source: { path: "r.json", mtime: "", sha256_short: "aa" }, validated: true, source_code: "def test_a():\n    assert 1", placeholders: [], source_note: "canonical" }], ...over });
test("test workspace separates generation from validation and shows source with line numbers", () => {
  render(<TestWorkspace view={testsView()} />);
  expect(screen.getByText("validated")).toBeInTheDocument(); expect(screen.getByTestId("test-source")).toHaveTextContent("def test_a():"); expect(screen.getByRole("button", { name: /Download/ })).toBeInTheDocument();
  expect(screen.getByText(/Generation is not validation/)).toBeInTheDocument();
});
test("a generated but non-discriminating test is not shown as validated; missing source has no download", () => {
  const v = testsView(); v.tests![0] = { ...v.tests![0], discriminating: false, verification: "FALSE_FAILURE", validated: false, source_code: null, file: null, source_note: "The generated test file is not kept" };
  render(<TestWorkspace view={v} />);
  expect(screen.getByText("not validated")).toBeInTheDocument(); expect(screen.queryByRole("button", { name: /Download/ })).not.toBeInTheDocument(); expect(screen.getByText("No source to show.")).toBeInTheDocument();
});
test("test workspace unavailable state gives the reason", () => { render(<TestWorkspace view={{ run_id: "x", available: false, reason: "not run", graph_note: "g", caveats: [] }} />); expect(screen.getByText("not run")).toBeInTheDocument(); });

const loc = (over: Partial<LocView> = {}): LocView => ({ run_id: "ST-1", available: true, kind: "full", caveats: [], formula: "Ochiai", note: "Ties are not answers.", evidence: { adequacy: "HIGH", failing: 2, passing: 5, reasons: ["ok"] }, discrimination: { grade: "LIMITED", top_tie_group_size: 15, unique_scores: 2 },
  rankings: [{ rank: 1, file: "a/b.py", line: 2, score: 1, ef: 2, ep: 0, nf: 0, np: 5, failing_executions: ["f1"], passing_executions: [], explanation: "ran only in failing", context: [] }, { rank: 2, file: "a/b.py", line: 3, score: 0.5, ef: 1, ep: 1, nf: 1, np: 4, failing_executions: ["f1"], passing_executions: ["p1"], explanation: "mixed", context: [] }],
  sources: { "a/b.py": { text: "x = 1\ny = 2\nz = 3\nw = 4", lines: 4 } }, ...over });
test("localization: ranked lines are shaded, selecting a rank shows its Ochiai evidence, next/previous navigate", async () => {
  const { container } = render(<LocalizationWorkspace view={loc()} />);
  expect(container.querySelector('[data-line="2"]')?.getAttribute("data-ranked")).toBe("1"); expect(container.querySelector('[data-line="2"]')?.getAttribute("data-selected")).toBe("true");
  expect(container.querySelector('[data-line="4"]')?.getAttribute("data-ranked")).toBeNull();
  const ev = screen.getByTestId("loc-evidence"); expect(ev).toHaveTextContent("1.0000"); expect(ev).toHaveTextContent("ran only in failing");
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByTestId("loc-evidence")).toHaveTextContent("0.5000"); expect(container.querySelector('[data-line="3"]')?.getAttribute("data-selected")).toBe("true");
  await userEvent.click(within(screen.getByTestId("loc-ranking")).getByText("#1 line 2")); expect(screen.getByTestId("loc-evidence")).toHaveTextContent("1.0000");
  expect(screen.getByText("Ties are not answers")).toBeInTheDocument(); expect(shade(1)).toBe("bg-err-bg"); expect(shade(0.6)).toBe("bg-warn-bg");
});
test("localization summary-only results offer no source view; unavailable states the reason", () => {
  const { rerender } = render(<LocalizationWorkspace view={loc({ kind: "summary", rankings: [], sources: {}, summary: { top1: "x.py:79", top_tie_group: 4, failing: 2, passing: 6, adequacy: "HIGH", discrimination: "LOW" }, note: "Only the summary was stored." })} />);
  expect(screen.getByText("Only the summary was stored.")).toBeInTheDocument(); expect(screen.queryByTestId("loc-source")).not.toBeInTheDocument(); expect(screen.getByText(/not evidence that this statement is the defect/)).toBeInTheDocument();
  rerender(<LocalizationWorkspace view={loc({ available: false, reason: "not run", rankings: [], sources: {} })} />); expect(screen.getByText("not run")).toBeInTheDocument();
});

test("localization unavailable renders from a payload without rankings or sources", () => {
  render(<LocalizationWorkspace view={{ run_id: "x", available: false, reason: "Fault localization was not run for this analysis.", caveats: [] } as any} />);
  expect(screen.getByText("Fault localization was not run for this analysis.")).toBeInTheDocument();
});
test("repair workspace: deferred, no model output, no patch, isolation levels differ, resources not collected", () => {
  const v: RepairView = { run_id: "x", status: "deferred", reason: "Repair execution needs a model API key.", agent: { status: "not configured", provider: "none", model: "none", attempts: [], aider: { version: "0.86.2", edit_format: "diff" } },
    sandbox: { validation_engine: { mode: "Docker container (isolated)", details: "d" }, aider_runtime: { mode: "host virtual environment, proxy-only egress", details: "Weaker isolation than Docker." }, monitoring: { cpu: "not collected", memory: "not collected", reason: "No sandbox run is active." } },
    patch: { available: false, reason: "No candidate patch exists" }, verification_steps: ["Apply", "Run"], verification_note: "never because a model produced code", budget: { available: true, model_calls_made: 0, freeze: { version: "v4", experiment_code_sealed: true }, plan_costs: { rows: [{ study: "primary", attempts: 45, worst_case: "INR 130.63", allocation: "INR 140", fits: true }] } } };
  render(<RepairWorkspace view={v} />);
  expect(screen.getByText("Repair is deferred")).toBeInTheDocument(); expect(screen.getByTestId("agent")).toHaveTextContent("none"); expect(screen.getByText("No candidate patch")).toBeInTheDocument();
  expect(screen.getByTestId("isolation")).toHaveTextContent("Weaker isolation than Docker"); expect(screen.getAllByText("not collected").length).toBe(2); expect(screen.getByText(/INR 130.63/)).toBeInTheDocument();
});
test("delivery workspace labels everything DRY-RUN or MOCK and shows no PR or CI run", () => {
  const v: DeliveryView = { run_id: "x", label: "DRY-RUN / MOCK", real_pr: false, explanation: "No pull request exists.", branch: { source: "main", repair: "not created" }, pull_request: { exists: false, title_would_be: "Fix: x", url: null, status: "none" },
    ci: { template: "ci.yml", steps: ["Install", "Test"], runs: [], note: "No run has happened." }, approval: { required: true, policy: "Human review is required." }, adapters: [{ name: "dry run", kind: "DRY-RUN" }, { name: "mock", kind: "MOCK" }] };
  render(<DeliveryWorkspace view={v} />);
  expect(screen.getByText("DRY-RUN / MOCK")).toBeInTheDocument(); expect(screen.getByTestId("pr")).toHaveTextContent("none"); expect(screen.getByTestId("ci-steps").children).toHaveLength(2); expect(screen.getByText("Human review required: yes")).toBeInTheDocument();
});
test("report: sections carry evidence classes and export buttons; caveats list de-duplicates", () => {
  const v: ReportView = { run_id: "ST-1", mode_note: "Stored analysis", classes: ["Observed", "Deferred"], evidence: [], sections: [{ title: "1. Issue", class: "Observed (user input)", lines: ["a"] }, { title: "10. Repair", class: "Deferred", lines: ["none"] }] };
  const { rerender } = render(<Report view={v} downloadUrl="http://x/report?format=md" />);
  expect(screen.getByText("Observed (user input)")).toBeInTheDocument(); expect(screen.getByText("Deferred")).toBeInTheDocument(); expect(screen.getByRole("link", { name: /Markdown/ })).toHaveAttribute("href", "http://x/report?format=md"); expect(screen.getByRole("button", { name: /JSON/ })).toBeInTheDocument();
  rerender(<Report view={v} downloadUrl={null} />); expect(screen.queryByRole("link", { name: /Markdown/ })).not.toBeInTheDocument();
  const c = { claim: "C3", status: "PARTIAL", wording: "w", source: "paper/x.md" };
  render(<CaveatList items={[c, c]} />); expect(screen.getAllByText(/C3 · PARTIAL/)).toHaveLength(1);
});
