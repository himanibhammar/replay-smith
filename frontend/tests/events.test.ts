import { contiguousSeq, mergeEvents } from "@/lib/events/reduce";
import { ev } from "./helpers";

test("mergeEvents de-duplicates and orders by seq", () => {
  const a = mergeEvents([ev(1), ev(3)], [ev(2), ev(3), ev(1)]);
  expect(a.map((e) => e.seq)).toEqual([1, 2, 3]);
});
test("mergeEvents with nothing incoming returns the same list", () => {
  const cur = [ev(1)];
  expect(mergeEvents(cur, [])).toBe(cur);
});
test("contiguousSeq stops at a gap so a missed event is re-fetched", () => {
  expect(contiguousSeq([ev(1), ev(2), ev(4)])).toBe(2);
  expect(contiguousSeq([])).toBe(0);
  expect(contiguousSeq([ev(2)])).toBe(0);
  expect(contiguousSeq([ev(1), ev(2), ev(3)])).toBe(3);
});
