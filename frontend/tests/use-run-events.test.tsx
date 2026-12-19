import { act, renderHook, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { ev, run } from "./helpers";

const mockApi = vi.hoisted(() => ({ getAnalysis: vi.fn(), events: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ api: mockApi, DATA_MODE: "live", streamUrl: (id: string, after: number) => `http://x/${id}/stream?after=${after}` }));
import { useRunEvents } from "@/lib/events/useRunEvents";

class FakeES {
  static last: FakeES | null = null; url: string; listeners: Record<string, ((m: any) => void)[]> = {}; closed = false; onopen: any; onerror: any;
  constructor(url: string) { this.url = url; FakeES.last = this; }
  addEventListener(k: string, f: any) { (this.listeners[k] ||= []).push(f); }
  close() { this.closed = true; }
  emit(k: string, data?: unknown) { (this.listeners[k] || []).forEach((f) => f({ data: JSON.stringify(data) })); }
}
beforeEach(() => { FakeES.last = null; (globalThis as any).EventSource = FakeES; mockApi.getAnalysis.mockReset(); mockApi.events.mockReset(); });

test("loads history, then streams new events resuming after the last contiguous seq, dropping duplicates", async () => {
  mockApi.getAnalysis.mockResolvedValue(run());
  mockApi.events.mockResolvedValue({ events: [ev(1), ev(2)], last_seq: 2, terminal: false });
  const { result } = renderHook(() => useRunEvents("RS-0001"));
  await waitFor(() => expect(FakeES.last).not.toBeNull());
  expect(FakeES.last!.url).toContain("after=2");
  act(() => { FakeES.last!.onopen(); });
  await waitFor(() => expect(result.current.conn).toBe("live"));
  act(() => { FakeES.last!.emit("log", ev(3)); FakeES.last!.emit("log", ev(3)); FakeES.last!.emit("log", ev(2)); });
  await waitFor(() => expect(result.current.events.map((e) => e.seq)).toEqual([1, 2, 3]));
});

test("a finished run is read once and no stream is opened", async () => {
  mockApi.getAnalysis.mockResolvedValue(run({ overall_status: "completed" }));
  mockApi.events.mockResolvedValue({ events: [ev(1), ev(2)], last_seq: 2, terminal: true });
  const { result } = renderHook(() => useRunEvents("RS-0001"));
  await waitFor(() => expect(result.current.conn).toBe("closed"));
  expect(FakeES.last).toBeNull(); expect(result.current.events).toHaveLength(2);
});

test("a dropped stream reconnects with the last seq instead of starting over", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  mockApi.getAnalysis.mockResolvedValue(run());
  mockApi.events.mockResolvedValueOnce({ events: [ev(1)], last_seq: 1, terminal: false }).mockResolvedValue({ events: [ev(2)], last_seq: 2, terminal: false });
  const { result } = renderHook(() => useRunEvents("RS-0001"));
  await waitFor(() => expect(FakeES.last).not.toBeNull());
  const first = FakeES.last!;
  act(() => { first.onerror(); });
  expect(result.current.conn).toBe("reconnecting"); expect(first.closed).toBe(true);
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  await waitFor(() => expect(FakeES.last).not.toBe(first));
  expect(mockApi.events).toHaveBeenLastCalledWith("RS-0001", 1);
  expect(FakeES.last!.url).toContain("after=2");
  vi.useRealTimers();
});

test("an unreachable backend is reported as offline", async () => {
  mockApi.events.mockRejectedValue(Object.assign(new Error("Backend offline"), { status: 0 }));
  const { result } = renderHook(() => useRunEvents("RS-0001"));
  await waitFor(() => expect(result.current.conn).toBe("offline"));
  expect(result.current.error).toBe("Backend offline");
});

test("an unknown run id is a closed error, not a hang", async () => {
  mockApi.events.mockRejectedValue(Object.assign(new Error("unknown run"), { status: 404 }));
  const { result } = renderHook(() => useRunEvents("RS-9999"));
  await waitFor(() => expect(result.current.conn).toBe("closed"));
  expect(result.current.error).toBe("unknown run");
});
