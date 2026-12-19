import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { HAR_BAD, HAR_OK, REPO_GH, REPO_LOCAL, run } from "./helpers";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/new" }));
const mockApi = vi.hoisted(() => ({ writable: true, validateHar: vi.fn(), validateRepo: vi.fn(), createAnalysis: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ api: mockApi, DATA_MODE: "live", API_BASE: "http://x" }));
import { NewAnalysisForm } from "@/components/analysis/NewAnalysisForm";

const file = () => new File(["{}"], "a.har", { type: "application/json" });
beforeEach(() => { vi.clearAllMocks(); mockApi.writable = true; });

test("Start Analysis stays disabled until HAR, repository and issue are all valid", async () => {
  mockApi.validateHar.mockResolvedValue(HAR_OK); mockApi.validateRepo.mockResolvedValue(REPO_LOCAL);
  render(<NewAnalysisForm />);
  const start = screen.getByRole("button", { name: "Start Analysis" });
  expect(start).toBeDisabled();
  expect(screen.getByText(/Still needed: a valid HAR file, a validated repository, an issue description/)).toBeInTheDocument();
  await userEvent.upload(screen.getByTestId("har-input"), file());
  expect(await screen.findByTestId("har-result")).toHaveTextContent("Requests detected");
  expect(start).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "DemoShop" }));
  expect(await screen.findByTestId("repo-result")).toHaveTextContent("local reference application");
  expect(start).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Describe the Issue"), "A fixed coupon breaks checkout.");
  expect(start).toBeEnabled();
});

test("an invalid HAR shows the error and keeps the button disabled", async () => {
  mockApi.validateHar.mockResolvedValue(HAR_BAD);
  render(<NewAnalysisForm />);
  await userEvent.upload(screen.getByTestId("har-input"), file());
  expect(await screen.findByRole("alert")).toHaveTextContent("not valid JSON");
  expect(screen.queryByTestId("har-result")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Start Analysis" })).toBeDisabled();
});

test("removing the file resets validation", async () => {
  mockApi.validateHar.mockResolvedValue(HAR_OK);
  render(<NewAnalysisForm />);
  await userEvent.upload(screen.getByTestId("har-input"), file());
  await screen.findByTestId("har-result");
  await userEvent.click(screen.getByRole("button", { name: "Remove file" }));
  expect(screen.queryByTestId("har-result")).not.toBeInTheDocument();
  expect(screen.getByText("Upload Browser Session")).toBeInTheDocument();
});

test("a github URL is shown as unchecked and not analysable", async () => {
  mockApi.validateRepo.mockResolvedValue(REPO_GH);
  render(<NewAnalysisForm />);
  await userEvent.type(screen.getByLabelText("Connect GitHub Repository"), "https://github.com/o/r");
  await userEvent.tab();
  const r = await screen.findByTestId("repo-result");
  expect(r).toHaveTextContent("not checked (offline mode)"); expect(r).toHaveTextContent("Analysable by this engine");
});

test("an unsupported target is described as validated but not analysable", async () => {
  mockApi.validateHar.mockResolvedValue({ ...HAR_OK, target: { target: null, supported: false, reason: "no request path matches DemoShop or TaskBoard" } });
  render(<NewAnalysisForm />);
  await userEvent.upload(screen.getByTestId("har-input"), file());
  await screen.findByTestId("har-result");
  expect(screen.getByText("Validated, but not analysable by the current engine")).toBeInTheDocument();
});

test("a short issue shows an inline error", async () => {
  render(<NewAnalysisForm />);
  await userEvent.type(screen.getByLabelText("Describe the Issue"), "bad");
  expect(screen.getByRole("alert")).toHaveTextContent("at least 10 characters");
});

test("submit sends the upload id, canonical repository and chosen config, then opens the workspace", async () => {
  mockApi.validateHar.mockResolvedValue(HAR_OK); mockApi.validateRepo.mockResolvedValue(REPO_LOCAL); mockApi.createAnalysis.mockResolvedValue(run({ id: "RS-0007" }));
  render(<NewAnalysisForm />);
  await userEvent.upload(screen.getByTestId("har-input"), file());
  await userEvent.click(screen.getByRole("button", { name: "DemoShop" }));
  await screen.findByTestId("repo-result");
  await userEvent.type(screen.getByLabelText("Describe the Issue"), "A fixed coupon breaks checkout.");
  await userEvent.click(screen.getByRole("button", { name: /Advanced configuration/ }));
  await userEvent.selectOptions(screen.getByLabelText("Dependency inference mode"), "v2");
  expect(screen.getByText(/did not meet its pre-registered adoption rule/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Start Analysis" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/analyses/RS-0007"));
  expect(mockApi.createAnalysis).toHaveBeenCalledWith({ upload_id: "0123456789abcdef", repository: "local:demoshop", branch: "main", issue: "A fixed coupon breaks checkout.", config: { flow_mode: "v2", timeout_seconds: 300, run_replay: true } });
});

test("a backend error on submit is shown and the form stays usable", async () => {
  mockApi.validateHar.mockResolvedValue(HAR_OK); mockApi.validateRepo.mockResolvedValue(REPO_LOCAL); mockApi.createAnalysis.mockRejectedValue(new Error("Backend offline"));
  render(<NewAnalysisForm />);
  await userEvent.upload(screen.getByTestId("har-input"), file());
  await userEvent.click(screen.getByRole("button", { name: "DemoShop" }));
  await screen.findByTestId("repo-result");
  await userEvent.type(screen.getByLabelText("Describe the Issue"), "A fixed coupon breaks checkout.");
  await userEvent.click(screen.getByRole("button", { name: "Start Analysis" }));
  expect(await screen.findByText("Backend offline")).toBeInTheDocument();
  expect(push).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Start Analysis" })).toBeEnabled();
});

test("snapshot (read-only) mode cannot start an analysis", async () => {
  mockApi.writable = false; mockApi.validateHar.mockResolvedValue(HAR_OK); mockApi.validateRepo.mockResolvedValue(REPO_LOCAL);
  render(<NewAnalysisForm />);
  await userEvent.upload(screen.getByTestId("har-input"), file());
  await userEvent.click(screen.getByRole("button", { name: "DemoShop" }));
  await screen.findByTestId("repo-result");
  await userEvent.type(screen.getByLabelText("Describe the Issue"), "A fixed coupon breaks checkout.");
  expect(screen.getByRole("button", { name: "Start Analysis" })).toBeDisabled();
});
