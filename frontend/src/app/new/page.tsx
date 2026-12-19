import { NewAnalysisForm } from "@/components/analysis/NewAnalysisForm";
import { PageHeader } from "@/components/ui/PageHeader";

export default function NewAnalysisPage() {
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="New Analysis" subtitle="Provide the recorded failure, where the code lives, and what went wrong. Each input is validated before anything runs." />
      <NewAnalysisForm />
    </div>
  );
}
