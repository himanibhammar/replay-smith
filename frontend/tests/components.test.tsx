import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Pipeline } from "@/components/analysis/Pipeline";
import { EventTimeline } from "@/components/analysis/EventTimeline";
import { StageTable } from "@/components/analysis/StageList";
import { WorkspaceContext } from "@/components/analysis/WorkspaceContext";
import { ExecutionHeader } from "@/components/analysis/ExecutionHeader";
import { SourceBadge, StatusChip } from "@/components/ui/Badges";
import { EmptyState } from "@/components/ui/Primitives";
import { CAPS, ev, run } from "./helpers";

const wrap = (r: any, evs: any[] = [], conn: any = "live") => ({ run: r, events: evs, conn, error: null });

test("status chips cover the full vocabulary", () => {
  for (const s of ["completed", "running", "failed", "experimental", "blocked", "deferred", "not_started"] as const) {
    const { container, unmount } = render(<StatusChip status={s} />);
    expect(container.querySelector(`[data-status="${s}"]`)).toBeInTheDocument(); unmount();
  }
});
test("source badges name their origin", () => {
  render(<><SourceBadge source="live" /><SourceBadge source="stored" /><SourceBadge source="fixture" /><SourceBadge source="mock" /><SourceBadge source="deferred" /></>);
  for (const t of ["LIVE RUN", "STORED RESULT", "FIXTURE", "MOCK", "DEFERRED"]) expect(screen.getByText(t)).toBeInTheDocument();
});
test("pipeline stage opens an honest explanation with caveats", async () => {
  render(<Pipeline caps={CAPS} />);
  expect(screen.getByRole("list", { name: "ReplaySmith pipeline" }).children).toHaveLength(3);
  await userEvent.click(screen.getByRole("button", { name: /Repair/ }));
  const d = screen.getByTestId("stage-detail");
  expect(within(d).getByText(/Deferred: no model access/)).toBeInTheDocument();
  expect(within(d).getByText(/C13/)).toBeInTheDocument();
  expect(within(d).getByText(/paper\/CLAIMS_TO_EVIDENCE.md/)).toBeInTheDocument();
});
test("pipeline reflects real run state instead of capability when a run is given", () => {
  render(<Pipeline caps={CAPS} states={run().stages} />);
  expect(screen.getByText("Running")).toBeInTheDocument();
  expect(screen.getByText("Deferred")).toBeInTheDocument();
});
test("empty state renders title and action", () => {
  render(<EmptyState title="No analyses yet" action={<button>Go</button>}>Nothing here.</EmptyState>);
  expect(screen.getByText("No analyses yet")).toBeInTheDocument(); expect(screen.getByRole("button", { name: "Go" })).toBeInTheDocument();
});
test("event timeline filters and searches without losing the total", async () => {
  render(<EventTimeline events={[ev(1, "run_created"), ev(2, "stage_started", "har_ingestion"), ev(3, "stage_completed", "har_ingestion")]} />);
  expect(screen.getByTestId("event-count")).toHaveTextContent("3 of 3");
  await userEvent.selectOptions(screen.getByLabelText("Filter by event type"), "stage_completed");
  expect(screen.getByTestId("event-count")).toHaveTextContent("1 of 3");
  await userEvent.selectOptions(screen.getByLabelText("Filter by event type"), "all");
  await userEvent.type(screen.getByLabelText("Search events"), "stage_started");
  expect(screen.getByTestId("event-count")).toHaveTextContent("1 of 3");
});
test("event timeline shows an empty message", () => {
  render(<EventTimeline events={[]} />);
  expect(screen.getByText("No events recorded yet.")).toBeInTheDocument();
});
test("stage table renders each stage with its status, source and artifact", () => {
  const r = run();
  r.stages.har_ingestion = { ...r.stages.har_ingestion, status: "completed", source: "stored", artifacts: [{ path: "storage/x.json", mtime: "2026-12-18T00:00:00+00:00", sha256_short: "abc123abc123" }], summary: { entries: 9 } };
  render(<WorkspaceContext.Provider value={wrap(r) as any}><StageTable caps={CAPS} /></WorkspaceContext.Provider>);
  const row = screen.getByTestId("stage-har_ingestion");
  expect(within(row).getByText("Completed")).toBeInTheDocument(); expect(within(row).getByText("STORED RESULT")).toBeInTheDocument();
  expect(within(row).getByText(/storage\/x.json/)).toBeInTheDocument(); expect(within(row).getByText(/entries/)).toBeInTheDocument();
  expect(within(screen.getByTestId("stage-repair")).getByText("Deferred")).toBeInTheDocument();
});
test("execution header shows id, state, repository, branch and a cancel control while running", () => {
  render(<WorkspaceContext.Provider value={wrap(run()) as any}><ExecutionHeader /></WorkspaceContext.Provider>);
  expect(screen.getByTestId("run-id")).toHaveTextContent("RS-0001");
  expect(screen.getAllByText("Running").length).toBeGreaterThan(0);
  expect(screen.getByText("DemoShop")).toBeInTheDocument(); expect(screen.getByText("main")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Cancel/ })).toBeInTheDocument();
  expect(screen.getByTestId("conn")).toHaveTextContent("Live updates");
});
test("execution header for a failed run shows the error and no cancel", () => {
  const r = run({ overall_status: "failed", error: { message: "ingestion failed: boom", stage: "har_ingestion" } });
  render(<WorkspaceContext.Provider value={wrap(r, [], "closed") as any}><ExecutionHeader /></WorkspaceContext.Provider>);
  expect(screen.getByRole("alert")).toHaveTextContent("ingestion failed: boom");
  expect(screen.queryByRole("button", { name: /Cancel/ })).not.toBeInTheDocument();
});
test("execution header for a not-analysable run is labelled as such", () => {
  render(<WorkspaceContext.Provider value={wrap(run({ overall_status: "not_analysable", current_stage: null })) as any}><ExecutionHeader /></WorkspaceContext.Provider>);
  expect(screen.getByText("Not analysable")).toBeInTheDocument();
});
