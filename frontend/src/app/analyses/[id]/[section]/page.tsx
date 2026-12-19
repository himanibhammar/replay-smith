"use client";
import { Clock } from "lucide-react";
import { notFound } from "next/navigation";
import { SECTIONS, useWorkspace } from "@/components/analysis/WorkspaceContext";
import { StageTable } from "@/components/analysis/StageList";
import { Banner, Card } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

const NOTES: Record<string, { title: string; body: string }> = {
  workflow: { title: "Workflow and dependency graph", body: "Workflow reconstruction, the interactive dependency graph and value-flow evidence are built in phase 4." },
  algorithms: { title: "Algorithm Lab", body: "Step-by-step minimization playback needs per-candidate traces; the stored experiments keep only counts. Phase 5 adds an additive recorder and shows 'trace not recorded' wherever none exists." },
  tests: { title: "Regression tests", body: "The test workspace (source, assertions, discrimination on buggy versus fixed code) is built in phase 6." },
  localization: { title: "Fault localization", body: "The source investigation workspace is built in phase 6." },
  repair: { title: "Repair and sandbox", body: "Repair is deferred: no model has been called and none will be until access and billing exist. The sandbox view is built in phase 7. Aider will run in a host virtual environment with proxy-only network access, which is weaker isolation than the Docker mode used by the validation engine." },
  delivery: { title: "GitHub delivery and CI", body: "Only a dry-run adapter, a local bare remote and a mocked API exist. Every view in phase 8 will be labelled DRY-RUN, LOCAL REMOTE or MOCK. No pull request is ever merged automatically." },
  report: { title: "Final report", body: "The exportable report is built in phase 8." },
};

export default function SectionPage({ params }: { params: { id: string; section: string } }) {
  const sec = SECTIONS.find((s) => s.slug === params.section);
  const { run } = useWorkspace();
  const caps = useAsync(() => api.capabilities(), []);
  if (!sec || !sec.slug) notFound();
  const note = NOTES[sec.slug];
  const states = sec.stages.map((s) => run?.stages[s]?.status);
  const running = states.includes("running");
  return (
    <div className="space-y-5">
      <Banner tone="info" title={`${note.title}: built in phase ${sec.phase}`}>{note.body}</Banner>
      {sec.stages.length > 0 && caps.data && run && (
        <Card title="What is recorded for this section so far">
          <StageTable caps={{ ...caps.data, stages: caps.data.stages.filter((s) => sec.stages.includes(s.id)) }} />
          {running && <p className="mt-2 text-sm text-muted"><Clock className="mr-1 inline h-4 w-4" aria-hidden />A stage in this section is running.</p>}
        </Card>
      )}
    </div>
  );
}
