import { Banner } from "./Primitives";
export function Offline({ error, offline }: { error: string | null; offline: boolean }) {
  if (!error) return null;
  return offline
    ? <Banner tone="warn" title="Backend offline">The workspace API (127.0.0.1:8100) is not reachable, so live data cannot be shown. Start it with <code className="font-mono">scripts\ui.ps1</code>. Nothing on this page was invented to fill the gap.</Banner>
    : <Banner tone="err" title="Could not load">{error}</Banner>;
}
