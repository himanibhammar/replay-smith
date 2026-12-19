"use client";
import { ReportView } from "@/components/report/ReportView";
import { Offline } from "@/components/ui/Offline";
import { Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function ReportPage({ params }: { params: { id: string } }) {
  const v = useAsync(() => api.reportView(params.id), [params.id]);
  if (v.error) return <Offline error={v.error} offline={v.offline} />;
  return v.data ? <ReportView view={v.data} downloadUrl={api.reportDownloadUrl(params.id)} /> : <Skeleton className="h-96" />;
}
