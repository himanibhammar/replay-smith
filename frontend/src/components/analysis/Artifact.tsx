import type { ArtifactRef } from "@/lib/api/types";
import { when } from "@/lib/format";
export function ArtifactLine({ a }: { a: ArtifactRef }) {
  return <p className="mt-1 break-all font-mono text-[11px] text-muted" title="Stored artifact: path, file time, short SHA-256">{a.path} · {when(a.mtime)} · sha256 {a.sha256_short}</p>;
}
