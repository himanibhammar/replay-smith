"use client";
import { Check, Copy } from "lucide-react";
import { useState } from "react";

export function CodeBlock({ code, label }: { code: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-cream">
      <div className="flex items-center justify-between border-b border-line px-3 py-1.5 text-xs text-muted"><span>{label}</span>
        <button type="button" className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-surface" onClick={() => { void navigator.clipboard?.writeText(code); setDone(true); setTimeout(() => setDone(false), 1500); }}>
          {done ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}{done ? "Copied" : "Copy"}</button></div>
      <pre tabIndex={0} aria-label={label ? `${label} (scrollable)` : "Code (scrollable)"} className="max-h-80 overflow-auto p-3 font-mono text-[12px] leading-relaxed">{code}</pre>
    </div>
  );
}
export function JsonBlock({ value, label }: { value: unknown; label?: string }) { return <CodeBlock code={JSON.stringify(value, null, 2)} label={label} />; }
