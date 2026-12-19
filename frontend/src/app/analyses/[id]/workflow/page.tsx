"use client";
import { useWorkspace } from "@/components/analysis/WorkspaceContext";
import { WorkflowExplorer } from "@/components/workflow/WorkflowExplorer";
import { Offline } from "@/components/ui/Offline";
import { Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function WorkflowPage({ params }: { params: { id: string } }) {
  const { run } = useWorkspace();
  const wf = useAsync(() => api.workflowView(params.id), [params.id, run?.stages.dependency_inference?.status]);
  const rp = useAsync(() => api.replayView(params.id).catch(() => null), [params.id]);
  if (wf.error) return <Offline error={wf.error} offline={wf.offline} />;
  if (!wf.data) return <Skeleton className="h-96" />;
  return <WorkflowExplorer view={wf.data} replay={rp.data ?? null} />;
}
