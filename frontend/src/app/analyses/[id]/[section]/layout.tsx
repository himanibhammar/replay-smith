import { ReactNode } from "react";

const SLUGS = ["replay", "workflow", "algorithms", "tests", "localization", "repair", "delivery", "report"];
export function generateStaticParams() {
  return SLUGS.map((section) => ({ section }));
}
export default function SectionLayout({ children }: { children: ReactNode }) { return <>{children}</>; }
