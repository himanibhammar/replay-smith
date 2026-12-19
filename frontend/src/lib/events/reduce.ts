import type { RunEvent } from "../api/types";

/** Merge incoming events into an ordered, de-duplicated list (by seq). Safe against replays after a reconnect. */
export function mergeEvents(current: RunEvent[], incoming: RunEvent[]): RunEvent[] {
  if (!incoming.length) return current;
  const bySeq = new Map<number, RunEvent>();
  for (const e of current) bySeq.set(e.seq, e);
  for (const e of incoming) if (!bySeq.has(e.seq)) bySeq.set(e.seq, e);
  return Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
}

/** Highest seq such that 1..seq are all present. A gap means a missed event: the caller re-fetches from this value. */
export function contiguousSeq(events: RunEvent[]): number {
  let n = 0;
  for (const e of events) { if (e.seq === n + 1) n = e.seq; else if (e.seq > n + 1) break; }
  return n;
}
