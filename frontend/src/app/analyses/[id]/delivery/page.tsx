"use client";
import { DeliveryWorkspace } from "@/components/github/DeliveryWorkspace";
import { Offline } from "@/components/ui/Offline";
import { Skeleton } from "@/components/ui/Primitives";
import { api } from "@/lib/api/client";
import { useAsync } from "@/hooks/useAsync";

export default function DeliveryPage({ params }: { params: { id: string } }) {
  const v = useAsync(() => api.deliveryView(params.id), [params.id]);
  if (v.error) return <Offline error={v.error} offline={v.offline} />;
  return v.data ? <DeliveryWorkspace view={v.data} /> : <Skeleton className="h-96" />;
}
