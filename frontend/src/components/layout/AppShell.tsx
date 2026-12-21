"use client";
import { BookOpenCheck, FlaskConical, History, LayoutDashboard, PlusCircle, Settings, WifiOff, Wrench } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ReactNode } from "react";
import { DATA_MODE } from "@/lib/api/client";
import { SourceBadge } from "../ui/Badges";

const NAV = [
  { href: "/", label: "Overview", Icon: LayoutDashboard },
  { href: "/new", label: "New Analysis", Icon: PlusCircle },
  { href: "/history", label: "Analysis History", Icon: History },
  { href: "/lab", label: "Algorithm Lab", Icon: FlaskConical },
  { href: "/demo", label: "Live demo", Icon: Wrench },
  { href: "/research", label: "Research status", Icon: BookOpenCheck },
  { href: "/settings", label: "Settings", Icon: Settings },
];

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname() ?? "/";
  const active = (h: string) => (h === "/" ? path === "/" : path.startsWith(h));
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line bg-surface px-3 py-5 md:flex" aria-label="Primary">
        <Link href="/" className="mb-6 flex items-center gap-2 px-2">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-primary-light font-display text-sm font-bold text-primary-strong">R</span>
          <span className="font-display text-lg font-semibold">ReplaySmith</span>
        </Link>
        <nav className="flex flex-col gap-1">
          {NAV.map(({ href, label, Icon }) => (
            <Link key={href} href={href} aria-current={active(href) ? "page" : undefined}
                  className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium ${active(href) ? "bg-primary-light text-primary-strong" : "text-fg hover:bg-primary-soft"}`}>
              <Icon className="h-4 w-4" aria-hidden /> {label}
            </Link>
          ))}
        </nav>
        <div className="mt-auto space-y-2 rounded-lg bg-cream p-3 text-xs text-muted" aria-label="Badge legend">
          <p className="font-semibold text-fg">Where data comes from</p>
          <div className="flex flex-wrap gap-1"><SourceBadge source="live" /><SourceBadge source="stored" /><SourceBadge source="fixture" /><SourceBadge source="mock" /><SourceBadge source="deferred" /></div>
          <p>Every panel states its source. Nothing here calls a model.</p>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <MobileNav active={active} />
        {DATA_MODE === "snapshot" && (
          <div className="flex items-center gap-2 bg-info-bg px-6 py-2 text-sm text-info" role="status"><WifiOff className="h-4 w-4" aria-hidden /> Snapshot mode: no backend is running. Every panel shows a stored result and nothing can be started.</div>
        )}
        <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8">{children}</main>
      </div>
    </div>
  );
}

function MobileNav({ active }: { active: (h: string) => boolean }) {
  return (
    <nav className="flex gap-1 overflow-x-auto border-b border-line bg-surface px-3 py-2 md:hidden" aria-label="Primary (compact)">
      {NAV.map(({ href, label }) => <Link key={href} href={href} className={`whitespace-nowrap rounded-lg px-3 py-1.5 text-sm ${active(href) ? "bg-primary-light text-primary-strong" : "text-fg"}`}>{label}</Link>)}
    </nav>
  );
}
