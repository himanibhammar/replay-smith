"use client";
import { LocalizationWorkspace } from "@/components/localization/LocalizationWorkspace";
import { Offline } from "@/components/ui/Offline";
import { Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function LocalizationPage({ params }: { params: { id: string } }) {
  const v = useAsync(() => api.locView(params.id), [params.id]);
  if (v.error) return <Offline error={v.error} offline={v.offline} />;
  return v.data ? <LocalizationWorkspace view={v.data} /> : <Skeleton className="h-96" />;
}
