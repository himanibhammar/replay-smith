import { ReactNode } from "react";
import { Workspace } from "@/components/analysis/Workspace";

export function generateStaticParams() {
  // used only by the static snapshot build; live mode renders any id on demand
  return ["ST-BUG001", "ST-BUG002", "ST-BUG003"].map((id) => ({ id }));
}

export default function AnalysisLayout({ children, params }: { children: ReactNode; params: { id: string } }) {
  return <Workspace id={params.id}>{children}</Workspace>;
}
