"use client";
import { FileUp, X } from "lucide-react";
import { DragEvent, useRef, useState } from "react";
import { bytes } from "@/lib/format";

export function FileDrop({ file, onFile, onClear, disabled, accept = ".har" }: { file: File | null; onFile: (f: File) => void; onClear: () => void; disabled?: boolean; accept?: string }) {
  const [over, setOver] = useState(false);
  const ref = useRef<HTMLInputElement>(null);
  const pick = (f?: File | null) => { if (f) onFile(f); };
  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); if (!disabled) pick(e.dataTransfer.files?.[0]); };
  if (file) {
    return (
      <div className="flex items-center justify-between rounded-card border border-line bg-primary-soft px-4 py-3" data-testid="file-chosen">
        <div className="flex items-center gap-3"><FileUp className="h-5 w-5 text-primary-strong" aria-hidden /><div><p className="text-sm font-medium">{file.name}</p><p className="text-xs text-muted">{bytes(file.size)}</p></div></div>
        <button type="button" onClick={() => { onClear(); if (ref.current) ref.current.value = ""; }} className="rounded-lg p-2 text-muted hover:bg-surface" aria-label="Remove file"><X className="h-4 w-4" /></button>
      </div>
    );
  }
  return (
    <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}
         className={`flex flex-col items-center rounded-card border-2 border-dashed px-6 py-10 text-center transition-colors ${over ? "border-primary-strong bg-primary-light/50" : "border-primary bg-primary-soft/70"}`}>
      <FileUp className="mb-3 h-8 w-8 text-primary-strong" aria-hidden />
      <p className="font-display text-base font-semibold">Upload Browser Session</p>
      <p className="mt-1 text-sm text-muted">Upload the HTTP Archive file containing the failed browser session.</p>
      <label className="mt-4 cursor-pointer rounded-lg bg-surface px-4 py-2 text-sm font-medium ring-1 ring-line hover:bg-primary-soft focus-within:outline focus-within:outline-2 focus-within:outline-focus">
        Choose a .har file
        <input ref={ref} data-testid="har-input" type="file" accept={accept} disabled={disabled} className="sr-only" onChange={(e) => pick(e.target.files?.[0])} />
      </label>
      <p className="mt-2 text-xs text-muted">or drag it here. Secrets are redacted before anything is stored.</p>
    </div>
  );
}
