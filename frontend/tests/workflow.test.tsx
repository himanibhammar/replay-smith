import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { WfEdge, WfNode, WorkflowView } from "@/lib/api/types";
import { WorkflowExplorer } from "@/components/workflow/WorkflowExplorer";
import { NODE_W, GAP, confirmation, describe, edgesOf, layout, nodeTone, visibleEdges } from "@/lib/workflow";

const node = (i: number, status = 200, replay: Record<string, string> = {}): WfNode => ({ index: i, method: i === 0 ? "POST" : "GET", path: `/api/${i}`, status, placeholders: i === 1 ? ["{{secret.access_token}}"] : [], replay });
const edge = (o: Partial<WfEdge> & Pick<WfEdge, "id" | "kind" | "from" | "to">): WfEdge => ({ confirmed: false, confidence: 0.9, method: "json_pointer_to_json_pointer", evidence: ["value 'FLAT200' matched"], producer: { location: "JSON_POINTER", path: "#/data/code" }, consumer: { location: "JSON_POINTER", path: "#/code" }, placeholder: "{{value.code}}", value_preview: "FLAT200", ...o });
const view = (over: Partial<WorkflowView> = {}): WorkflowView => ({
  run_id: "RS-1", available: true, workflow_id: "w", flow_mode: "v1", source: "live", source_note: "", nodes: [node(0), node(1), node(2, 500, { buggy: "failed" })],
  edges: [edge({ id: "s0", kind: "sequence", from: 0, to: 1 }), edge({ id: "s1", kind: "sequence", from: 1, to: 2 }),
          edge({ id: "c1", kind: "credential", from: 0, to: 1, confirmed: true, value_preview: "[hidden: credential]", classification: "PROTECTED_CREDENTIAL", producer: { location: "JSON_POINTER", path: "#/data/access_token" }, consumer: { location: "REQUEST_HEADER", path: "Authorization" } }),
          edge({ id: "d1", kind: "data", from: 0, to: 2, classification: "HIGH_CONFIDENCE_INFERRED" }), edge({ id: "a1", kind: "ambiguous", from: 1, to: 2, classification: "AMBIGUOUS_CANDIDATE" }),
          edge({ id: "x1", kind: "credential", from: 0, to: 0, self_edge: true, value_preview: "[hidden: credential]" })],
  edge_counts: { sequence: 2, credential: 2, data: 1, ambiguous: 1 }, unresolved: [{ step: 1, location: "URL_PATH_SEGMENT", path: "/path/0", value_preview: "api" }, { step: 1, location: "REQUEST_HEADER", path: "Authorization", value_preview: "[hidden]" }], statistics: { total_dependencies: 4 }, diagnostics: [], ...over,
});

test("layout: one x per node in order, arcs only for dependency edges, longer spans arc higher, self edges get a loop", () => {
  const v = view(); const L = layout(v.nodes, v.edges);
  expect(L.x(1) - L.x(0)).toBe(NODE_W + GAP); expect(L.arcs).toHaveLength(4); expect(L.arcs.some((a) => a.edge.kind === "sequence")).toBe(false);
  const h = (id: string) => Number(L.arcs.find((a) => a.edge.id === id)!.d.match(/C [\d.]+ ([\d.-]+)/)![1]);
  expect(h("d1")).toBeLessThan(h("a1"));                      // smaller y = higher; span 2 arcs above span 1
  expect(L.arcs.find((a) => a.edge.id === "x1")!.d).toContain("C");
  expect(L.width).toBeGreaterThan(3 * NODE_W);
});
test("helpers: produced and consumed edges per node, filtering, descriptions and node tone", () => {
  const v = view();
  const e0 = edgesOf(v, 0); expect(e0.produces.map((e) => e.id)).toEqual(["c1", "d1"]); expect(e0.internal.map((e) => e.id)).toEqual(["x1"]); expect(edgesOf(v, 2).consumes.map((e) => e.id)).toEqual(["d1", "a1"]);
  expect(visibleEdges(v, { sequence: false, credential: false, data: true, ambiguous: false }).map((e) => e.id)).toEqual(["d1"]);
  expect(describe(v.edges[0])).toContain("order only, not a data dependency"); expect(describe(v.edges[3])).toContain("also appears in step 2");
  expect(confirmation(v.edges[3])).toBe("inferred, not confirmed"); expect(confirmation(v.edges[2])).toBe("confirmed by the engine"); expect(confirmation(v.edges[0])).toBe("n/a");
  expect(nodeTone(v.nodes[2])).toBe("err"); expect(nodeTone(v.nodes[0])).toBe("ok");
});

test("explorer: selecting an edge shows value, locations, rebinding, evidence and the not-confirmed warning", async () => {
  render(<WorkflowExplorer view={view()} replay={null} />);
  await userEvent.click(screen.getByRole("button", { name: /Data dependency \(inferred\) from step 0 to step 2/ }));
  const d = screen.getByTestId("edge-detail");
  expect(d).toHaveTextContent("FLAT200"); expect(d).toHaveTextContent("replace with {{value.code}}"); expect(d).toHaveTextContent("inferred, not confirmed");
  expect(d).toHaveTextContent("value 'FLAT200' matched"); expect(d).toHaveTextContent("step 2: JSON_POINTER #/code"); expect(d).toHaveTextContent(/has not confirmed it/);
});
test("explorer: credential edges never show a value; selecting a node lists produced and consumed values and links to edges", async () => {
  render(<WorkflowExplorer view={view()} replay={null} />);
  await userEvent.click(screen.getByLabelText(/Credential reuse \(2\)/));
  await userEvent.click(screen.getByRole("button", { name: /Credential reuse from step 0 to step 1/ }));
  expect(screen.getByTestId("edge-detail")).toHaveTextContent("[hidden: credential]");
  await userEvent.click(screen.getByRole("button", { name: "Step 2: GET /api/2" }));
  const n = screen.getByTestId("node-detail");
  expect(n).toHaveTextContent("Values this step consumes from earlier steps (2)"); expect(n).toHaveTextContent("Replay outcome: buggy app failed");
  await userEvent.click(within(n).getAllByRole("button", { name: /step 0/ })[0]);
  expect(screen.getByTestId("edge-detail")).toBeInTheDocument();
});
test("explorer: edge type checkboxes hide and show edges", async () => {
  const { container } = render(<WorkflowExplorer view={view()} replay={null} />);
  expect(container.querySelectorAll('[data-kind="credential"]')).toHaveLength(0); expect(container.querySelectorAll('[data-kind="data"]')).toHaveLength(1);
  await userEvent.click(screen.getByLabelText(/Credential reuse \(2\)/));
  expect(container.querySelectorAll('[data-kind="credential"]')).toHaveLength(2);
  await userEvent.click(screen.getByLabelText(/Data dependency \(inferred\) \(1\)/));
  expect(container.querySelectorAll('[data-kind="data"]')).toHaveLength(0);
});
test("explorer: tables list requests and dependencies and drive the inspector; unresolved masks sensitive locations", async () => {
  render(<WorkflowExplorer view={view()} replay={null} />);
  await userEvent.click(screen.getByRole("tab", { name: "Requests" }));
  await userEvent.click(screen.getByText("/api/1"));
  expect(screen.getByTestId("node-detail")).toHaveTextContent("{{secret.access_token}}");
  await userEvent.click(screen.getByRole("tab", { name: /Dependencies \(4\)/ }));
  await userEvent.click(screen.getAllByText("Ambiguous candidate")[0]);
  expect(screen.getByTestId("edge-detail")).toHaveTextContent("AMBIGUOUS_CANDIDATE");
  const u = screen.getByTestId("unresolved"); expect(u).toHaveTextContent("api"); expect(within(u).getByText("[hidden]")).toBeInTheDocument();
});
test("explorer: v2 / computed-now note is shown; unavailable workflow gives an empty state with the reason", () => {
  const { rerender } = render(<WorkflowExplorer view={view({ source: "computed_now", source_note: "Computed now from the repository fixture HAR" })} replay={null} />);
  expect(screen.getByText(/Computed now from the repository fixture HAR/)).toBeInTheDocument(); expect(screen.getByText("COMPUTED NOW (FIXTURE HAR)")).toBeInTheDocument();
  rerender(<WorkflowExplorer view={view({ available: false, reason: "No recorded session exists", nodes: [], edges: [] })} replay={null} />);
  expect(screen.getByText("No workflow was reconstructed")).toBeInTheDocument(); expect(screen.getByText("No recorded session exists")).toBeInTheDocument();
});
