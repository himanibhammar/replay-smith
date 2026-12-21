"use client";
import { PageHeader } from "@/components/ui/PageHeader";
import { DemoWorkspace } from "@/components/demo/DemoWorkspace";

export default function DemoPage() {
  return (
    <div>
      <PageHeader title="Repair demo" subtitle="Run the whole chain on a reference application: replay, minimize, evidence, repair through the budget proxy, independent validation, and a pull request package that waits for a person." />
      <DemoWorkspace />
    </div>
  );
}
