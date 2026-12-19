"use client";
import { Download, Printer } from "lucide-react";
import type { ReportView as RV } from "@/lib/api/types";
import { Button, Card } from "../ui/Primitives";

const TONE = (c: string) => (c.startsWith("Observed") ? "bg-ok-bg text-ok" : c.startsWith("Algorithm") ? "bg-info-bg text-info" : c.startsWith("Experimental") ? "bg-info-bg text-info" : c.startsWith("Deferred") ? "bg-cream text-muted ring-1 ring-line" : "bg-warn-bg text-warn");

export function ReportView({ view, downloadUrl }: { view: RV; downloadUrl: string | null }) {
  const saveJson = () => { const b = new Blob([JSON.stringify(view, null, 2)], { type: "application/json" }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `${view.run_id}-report.json`; a.click(); URL.revokeObjectURL(a.href); };
  return (
    <div className="space-y-4" data-testid="report">
      <div className="flex flex-wrap items-center gap-2">
        <p className="mr-auto text-sm text-muted">{view.mode_note}</p>
        {downloadUrl && <a className="inline-flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm font-medium hover:bg-primary-soft" href={downloadUrl} download><Download className="h-4 w-4" aria-hidden />Markdown</a>}
        <Button onClick={saveJson}><Download className="h-4 w-4" aria-hidden />JSON</Button>
        <Button onClick={() => window.print()}><Printer className="h-4 w-4" aria-hidden />Print</Button>
      </div>
      <p className="text-xs text-muted">Every section is tagged with how strong its evidence is: {view.classes.join(" · ")}.</p>
      {view.sections.map((s) => (
        <Card key={s.title} title={s.title} right={<span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${TONE(s.class)}`}>{s.class}</span>}>
          <ul className="space-y-1 text-sm">{s.lines.map((l, i) => <li key={i}>{l}</li>)}</ul>
        </Card>
      ))}
    </div>
  );
}
