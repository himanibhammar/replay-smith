"use client";
import { useEffect, useRef, useState } from "react";
import { api, DATA_MODE, streamUrl } from "../api/client";
import type { Run, RunEvent } from "../api/types";
import { contiguousSeq, mergeEvents } from "./reduce";

export type Connection = "connecting" | "live" | "reconnecting" | "closed" | "offline";
const TERMINAL = ["completed", "failed", "cancelled", "not_analysable"];

/** Run state + ordered event log. Uses SSE for live runs (resuming with ?after=), a one-shot fetch for finished/stored runs and snapshot mode. */
export function useRunEvents(runId: string) {
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [conn, setConn] = useState<Connection>("connecting");
  const [error, setError] = useState<string | null>(null);
  const evRef = useRef<RunEvent[]>([]);

  useEffect(() => {
    let closed = false, es: EventSource | null = null, retry: ReturnType<typeof setTimeout> | null = null, attempts = 0;
    evRef.current = []; setEvents([]); setRun(null); setError(null); setConn("connecting");

    const absorb = (incoming: RunEvent[]) => {
      evRef.current = mergeEvents(evRef.current, incoming);
      setEvents(evRef.current);
    };
    const refreshRun = async () => {
      try { const r = await api.getAnalysis(runId); if (!closed) { setRun(r); return r; } } catch (e: any) { if (!closed) { setError(e.message); setConn(e.status === 0 ? "offline" : "closed"); } }
      return null;
    };
    const catchUp = async () => {
      const r = await api.events(runId, contiguousSeq(evRef.current));
      absorb(r.events);
    };
    const open = async () => {
      try {
        await catchUp();
        const r = await refreshRun();
        if (closed || !r) return;
        if (DATA_MODE === "snapshot" || TERMINAL.includes(r.overall_status)) { setConn("closed"); return; }
        es = new EventSource(streamUrl(runId, contiguousSeq(evRef.current)));
        es.onopen = () => { attempts = 0; setConn("live"); };
        const onEv = (m: MessageEvent) => {
          try { absorb([JSON.parse(m.data) as RunEvent]); void refreshRun(); } catch { /* ignore malformed frame */ }
        };
        ["run_created","run_queued","run_started","stage_started","stage_completed","stage_failed","stage_status","har_validated","workflow_ingested","dependencies_inferred","stored_import","log","run_completed","run_failed","run_cancelled"].forEach((k) => es!.addEventListener(k, onEv as EventListener));
        es.addEventListener("end", () => { es?.close(); setConn("closed"); void refreshRun(); });
        es.onerror = () => {
          es?.close();
          if (closed) return;
          setConn("reconnecting");
          attempts += 1;
          retry = setTimeout(open, Math.min(8000, 500 * 2 ** attempts));
        };
      } catch (e: any) {
        if (closed) return;
        setError(e.message); setConn(e.status === 0 ? "offline" : "closed");
      }
    };
    void open();
    return () => { closed = true; es?.close(); if (retry) clearTimeout(retry); };
  }, [runId]);

  return { run, events, conn, error };
}
