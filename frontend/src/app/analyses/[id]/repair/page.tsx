"use client";
import { RepairWorkspace } from "@/components/sandbox/RepairWorkspace";
import { Offline } from "@/components/ui/Offline";
import { Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function RepairPage({ params }: { params: { id: string } }) {
  const v = useAsync(() => api.repairView(params.id), [params.id]);
  if (v.error) return <Offline error={v.error} offline={v.offline} />;
  return v.data ? <RepairWorkspace view={v.data} /> : <Skeleton className="h-96" />;
}
