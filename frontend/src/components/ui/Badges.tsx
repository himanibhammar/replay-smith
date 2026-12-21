import { AlertTriangle, CheckCircle2, CircleDashed, Clock, FlaskConical, Hourglass, Loader2, Lock, MinusCircle, XCircle } from "lucide-react";
import type { Source, StageStatus, OverallStatus } from "@/lib/api/types";

const SOURCE: Record<Source, { label: string; cls: string; title: string }> = {
  live: { label: "LIVE RUN", cls: "bg-ok-bg text-ok", title: "Executed by the engine for this analysis" },
  stored: { label: "STORED RESULT", cls: "bg-info-bg text-info", title: "Read from a stored artifact (path, time and hash are shown where available)" },
  fixture: { label: "FIXTURE", cls: "bg-warn-bg text-warn", title: "Demo fixture, not a real analysis" },
  mock: { label: "MOCK", cls: "bg-warn-bg text-warn", title: "Local mock upstream, plumbing only: not a model repair" },
  none: { label: "NO DATA", cls: "bg-cream text-muted", title: "Nothing recorded" },
};
export function SourceBadge({ source, label }: { source: Source | "mock" | "deferred"; label?: string }) {
  if (source === "mock") return <span className="rounded-full bg-warn-bg px-2 py-0.5 text-[11px] font-semibold tracking-wide text-warn" title="Local mock, plumbing only">{label ?? "MOCK"}</span>;
  if (source === "deferred") return <span className="rounded-full bg-cream px-2 py-0.5 text-[11px] font-semibold tracking-wide text-muted ring-1 ring-line" title="Not available yet">{label ?? "DEFERRED"}</span>;
  const s = SOURCE[source];
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold tracking-wide ${s.cls}`} title={s.title}>{label ?? s.label}</span>;
}

const STATUS: Record<string, { label: string; cls: string; Icon: any; spin?: boolean }> = {
  completed: { label: "Completed", cls: "bg-ok-bg text-ok", Icon: CheckCircle2 },
  running: { label: "Running", cls: "bg-info-bg text-info", Icon: Loader2, spin: true },
  queued: { label: "Queued", cls: "bg-info-bg text-info", Icon: Hourglass },
  failed: { label: "Failed", cls: "bg-err-bg text-err", Icon: XCircle },
  experimental: { label: "Experimental", cls: "bg-warn-bg text-warn", Icon: FlaskConical },
  blocked: { label: "Blocked", cls: "bg-cream text-muted ring-1 ring-line", Icon: Lock },
  deferred: { label: "Deferred", cls: "bg-cream text-muted ring-1 ring-line", Icon: Clock },
  not_started: { label: "Not started", cls: "bg-cream text-muted", Icon: CircleDashed },
  unavailable: { label: "Unavailable", cls: "bg-cream text-muted ring-1 ring-line", Icon: MinusCircle },
  cancelled: { label: "Cancelled", cls: "bg-cream text-muted ring-1 ring-line", Icon: MinusCircle },
  created: { label: "Created", cls: "bg-cream text-muted", Icon: CircleDashed },
  not_analysable: { label: "Not analysable", cls: "bg-warn-bg text-warn", Icon: AlertTriangle },
};
export function StatusChip({ status, size = "md" }: { status: StageStatus | OverallStatus; size?: "sm" | "md" }) {
  const s = STATUS[status] ?? STATUS.not_started;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full font-medium ${s.cls} ${size === "sm" ? "px-2 py-0.5 text-xs" : "px-2.5 py-1 text-xs"}`} data-status={status}>
      <s.Icon className={`h-3.5 w-3.5 ${s.spin ? "animate-spin" : ""}`} aria-hidden /> {s.label}
    </span>
  );
}

const CAP: Record<string, { label: string; cls: string }> = {
  implemented: { label: "Implemented", cls: "bg-ok-bg text-ok" }, partial: { label: "Partial", cls: "bg-info-bg text-info" },
  experimental: { label: "Experimental", cls: "bg-warn-bg text-warn" }, deferred: { label: "Deferred", cls: "bg-cream text-muted ring-1 ring-line" },
  not_implemented: { label: "Not implemented", cls: "bg-err-bg text-err" }, dry_run: { label: "Dry-run only", cls: "bg-warn-bg text-warn" },
};
export function CapabilityChip({ capability }: { capability: string }) {
  const c = CAP[capability] ?? CAP.partial;
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${c.cls}`}>{c.label}</span>;
}
