import { ShieldAlert } from "lucide-react";
import type { Caveat } from "@/lib/api/types";

export function CaveatList({ items }: { items: Caveat[] }) {
  if (!items.length) return null;
  const seen = new Set<string>();
  const uniq = items.filter((c) => (seen.has(c.claim) ? false : (seen.add(c.claim), true)));
  return (
    <aside aria-label="Research caveats" className="rounded-xl border border-line bg-cream px-4 py-3" data-testid="caveats">
      <h3 className="mb-1 flex items-center gap-2 text-sm font-semibold"><ShieldAlert className="h-4 w-4" aria-hidden />Research caveats</h3>
      <ul className="space-y-1 text-sm">{uniq.map((c) => <li key={c.claim}><span className="font-semibold">{c.claim} · {c.status}.</span> {c.wording} <span className="text-xs text-muted">(source: {c.source})</span></li>)}</ul>
    </aside>
  );
}
