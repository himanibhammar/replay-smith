"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { SECTIONS, useWorkspace } from "./WorkspaceContext";

export function WorkspaceTabs({ id }: { id: string }) {
  const path = usePathname() ?? "";
  const { run } = useWorkspace();
  const base = `/analyses/${id}`;
  return (
    <nav aria-label="Analysis sections" className="flex gap-1 overflow-x-auto rounded-card border border-line bg-surface p-1.5">
      {SECTIONS.map((s) => {
        const href = s.slug ? `${base}/${s.slug}` : base;
        const current = s.slug ? path === href || path === href + "/" : path === base || path === base + "/";
        const stages = s.stages.map((x) => run?.stages[x]?.status);
        const dot = stages.includes("failed") ? "bg-err" : stages.length && stages.every((x) => x === "completed") ? "bg-ok" : stages.includes("running") ? "bg-primary-strong rs-pulse" : stages.includes("deferred") || stages.includes("blocked") ? "bg-muted/50" : "bg-line";
        return (
          <Link key={s.label} href={href} aria-current={current ? "page" : undefined}
                className={`flex shrink-0 items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium ${current ? "bg-primary-light text-primary-strong" : "text-fg hover:bg-primary-soft"}`}>
            {s.stages.length > 0 && <span className={`h-2 w-2 rounded-full ${dot}`} aria-hidden />}{s.label}
          </Link>
        );
      })}
    </nav>
  );
}
