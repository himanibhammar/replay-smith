"use client";
import { ReactNode } from "react";
import { useRunEvents } from "@/lib/events/useRunEvents";
import { Offline } from "../ui/Offline";
import { ExecutionHeader } from "./ExecutionHeader";
import { WorkspaceContext } from "./WorkspaceContext";
import { WorkspaceTabs } from "./WorkspaceTabs";

export function Workspace({ id, children }: { id: string; children: ReactNode }) {
  const s = useRunEvents(id);
  return (
    <WorkspaceContext.Provider value={s}>
      <div className="space-y-5">
        <ExecutionHeader />
        <WorkspaceTabs id={id} />
        {s.error && !s.run ? <Offline error={s.error} offline={s.conn === "offline"} /> : children}
      </div>
    </WorkspaceContext.Provider>
  );
}
