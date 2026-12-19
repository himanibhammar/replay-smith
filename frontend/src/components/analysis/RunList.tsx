import Link from "next/link";
import type { RunSummary } from "@/lib/api/types";
import { when } from "@/lib/format";
import { SourceBadge, StatusChip } from "../ui/Badges";

export function RunList({ runs }: { runs: RunSummary[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-muted"><tr><th className="py-2 pr-4">Analysis</th><th className="pr-4">Repository</th><th className="pr-4">Created</th><th className="pr-4">Status</th><th className="pr-4">Last completed stage</th><th className="pr-4">Source</th></tr></thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.id} className="border-t border-line/70 hover:bg-primary-soft/60">
              <td className="py-3 pr-4"><Link href={`/analyses/${r.id}`} className="font-medium text-primary-strong hover:underline">{r.id}</Link><p className="max-w-xs truncate text-xs text-muted" title={r.title}>{r.title}</p></td>
              <td className="pr-4">{r.repository ?? "-"}</td>
              <td className="pr-4 whitespace-nowrap">{when(r.created_at)}</td>
              <td className="pr-4"><StatusChip status={r.overall_status} size="sm" /></td>
              <td className="pr-4">{r.last_completed_stage?.replace(/_/g, " ") ?? "-"}</td>
              <td className="pr-4"><SourceBadge source={r.mode === "live" ? "live" : "stored"} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
