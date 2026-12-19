"use client";
import { createContext, useContext } from "react";
import type { Connection } from "@/lib/events/useRunEvents";
import type { Run, RunEvent } from "@/lib/api/types";

export interface WorkspaceValue { run: Run | null; events: RunEvent[]; conn: Connection; error: string | null }
export const WorkspaceContext = createContext<WorkspaceValue>({ run: null, events: [], conn: "connecting", error: null });
export const useWorkspace = () => useContext(WorkspaceContext);

export const SECTIONS = [
  { slug: "", label: "Overview", stages: [] as string[], phase: 2 },
  { slug: "replay", label: "Request Replay", stages: ["replay"], phase: 3 },
  { slug: "workflow", label: "Workflow", stages: ["workflow", "dependency_inference"], phase: 4 },
  { slug: "algorithms", label: "Algorithm Execution", stages: ["minimization", "necessity"], phase: 5 },
  { slug: "tests", label: "Regression Tests", stages: ["synthesis"], phase: 6 },
  { slug: "localization", label: "Fault Localization", stages: ["localization"], phase: 6 },
  { slug: "repair", label: "Repair & Sandbox", stages: ["repair", "sandbox"], phase: 7 },
  { slug: "delivery", label: "GitHub Delivery", stages: ["github_pr", "ci"], phase: 8 },
  { slug: "report", label: "Final Report", stages: [], phase: 8 },
];
