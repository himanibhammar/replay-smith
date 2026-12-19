"use client";
import { useWorkspace } from "@/components/analysis/WorkspaceContext";
import { ReplayViewer } from "@/components/replay/ReplayViewer";
import { Offline } from "@/components/ui/Offline";
import { Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function ReplayPage({ params }: { params: { id: string } }) {
  const { run, events } = useWorkspace();
  const replayEvents = events.filter((e) => e.stage === "replay").length;
  const view = useAsync(() => api.replayView(params.id), [params.id, run?.overall_status, replayEvents]);
  if (view.error) return <Offline error={view.error} offline={view.offline} />;
  if (!view.data) return <Skeleton className="h-96" />;
  return <ReplayViewer view={view.data} events={events} />;
}
