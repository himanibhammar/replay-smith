"use client";
import { TestWorkspace } from "@/components/tests/TestWorkspace";
import { Offline } from "@/components/ui/Offline";
import { Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function TestsPage({ params }: { params: { id: string } }) {
  const v = useAsync(() => api.testsView(params.id), [params.id]);
  if (v.error) return <Offline error={v.error} offline={v.offline} />;
  return v.data ? <TestWorkspace view={v.data} /> : <Skeleton className="h-96" />;
}
