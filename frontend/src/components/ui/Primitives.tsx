"use client";
import { ButtonHTMLAttributes, ReactNode, forwardRef, useId, useState } from "react";
import { Loader2 } from "lucide-react";

type Variant = "primary" | "secondary" | "ghost" | "danger";
const V: Record<Variant, string> = {
  primary: "bg-primary-strong text-white hover:bg-[#2B5878] disabled:bg-primary-light disabled:text-muted",
  secondary: "bg-surface text-fg ring-1 ring-line hover:bg-primary-soft disabled:text-muted",
  ghost: "text-fg hover:bg-primary-soft disabled:text-muted",
  danger: "bg-surface text-err ring-1 ring-err/40 hover:bg-err-bg",
};
export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }>(
  function Button({ variant = "secondary", loading, className = "", children, disabled, ...rest }, ref) {
    return (
      <button ref={ref} disabled={disabled || loading} className={`inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed ${V[variant]} ${className}`} {...rest}>
        {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}{children}
      </button>
    );
  });

export function Card({ title, subtitle, right, children, className = "", id }: { title?: ReactNode; subtitle?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; id?: string }) {
  return (
    <section id={id} className={`min-w-0 rounded-card border border-line bg-surface p-5 shadow-soft ${className}`}>
      {(title || right) && (
        <header className="mb-4 flex items-start justify-between gap-3">
          <div className="min-w-0 [overflow-wrap:anywhere]">{title && <h2 className="text-base font-semibold">{title}</h2>}{subtitle && <p className="mt-0.5 text-sm text-muted">{subtitle}</p>}</div>
          {right && <div className="flex shrink-0 items-center gap-2">{right}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Field({ label, hint, error, children }: { label: string; hint?: ReactNode; error?: string | null; children: (id: string, describedBy: string) => ReactNode }) {
  const id = useId();
  const d = `${id}-d`;
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium">{label}</label>
      {children(id, d)}
      {error ? <p id={d} role="alert" className="mt-1.5 text-sm text-err">{error}</p> : hint ? <p id={d} className="mt-1.5 text-sm text-muted">{hint}</p> : null}
    </div>
  );
}
export const inputCls = "w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm placeholder:text-muted/70 focus:border-primary-strong";

export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center rounded-card border border-dashed border-line bg-cream/50 px-6 py-10 text-center">
      {icon && <div className="mb-3 text-primary-strong">{icon}</div>}
      <h3 className="text-base font-semibold">{title}</h3>
      {children && <p className="mt-1 max-w-md text-sm text-muted">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Tooltip({ text, children }: { text: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <span className="relative inline-flex" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} aria-describedby={open ? id : undefined}>
      {children}
      {open && <span id={id} role="tooltip" className="absolute left-1/2 top-full z-20 mt-2 w-64 -translate-x-1/2 rounded-lg bg-fg px-3 py-2 text-xs leading-snug text-white shadow-lg">{text}</span>}
    </span>
  );
}

export function Banner({ tone, title, children }: { tone: "info" | "warn" | "err" | "ok"; title?: string; children?: ReactNode }) {
  const c = { info: "bg-info-bg text-info", warn: "bg-warn-bg text-warn", err: "bg-err-bg text-err", ok: "bg-ok-bg text-ok" }[tone];
  return <div role={tone === "err" ? "alert" : "status"} className={`rounded-lg px-4 py-3 text-sm ${c}`}>{title && <p className="font-semibold">{title}</p>}{children && <div className={title ? "mt-0.5" : ""}>{children}</div>}</div>;
}

export function Skeleton({ className = "h-4 w-full" }: { className?: string }) { return <div className={`animate-pulse rounded bg-primary-light/60 ${className}`} aria-hidden />; }

export function Mono({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <code className={`rounded bg-cream px-1.5 py-0.5 font-mono text-[12px] ${className}`}>{children}</code>;
}
export function KV({ k, v }: { k: string; v: ReactNode }) {
  return <div className="flex justify-between gap-4 border-b border-line/60 py-1.5 text-sm last:border-0"><dt className="text-muted">{k}</dt><dd className="min-w-0 text-right font-medium [overflow-wrap:anywhere]">{v}</dd></div>;
}
