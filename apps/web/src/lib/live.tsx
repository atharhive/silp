import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { followEvents, type LiveStatus } from "./sse";
import type { SilpEvent } from "./types";

const RECENT = 40;

interface LiveValue {
  status: LiveStatus;
  /** Newest first. Feeds the activity ticker. */
  recent: SilpEvent[];
}

const LiveContext = createContext<LiveValue>({ status: "connecting", recent: [] });

/** Which cached queries an event makes stale. */
export function staleKeys(e: SilpEvent): unknown[][] {
  const keys: unknown[][] = [["audit"], ["overview"]];
  const job = e.job_id;
  if (/^(job|task|plan|skill|handoff)/.test(e.type) && job) {
    keys.push(["jobs"], ["job", job], ["events", job], ["bids", job]);
  }
  if (e.type.startsWith("approval") || e.type === "task_status_changed") {
    keys.push(["approvals"]);
    if (job) keys.push(["job", job]);
  }
  if (e.type === "document_uploaded") keys.push(["documents"]);
  if (e.type === "policy_updated") keys.push(["policy"]);
  if (e.type === "user_created") keys.push(["users"]);
  return keys;
}

export function invalidateFor(queries: QueryClient, events: SilpEvent[]): void {
  const seen = new Set<string>();
  for (const e of events) {
    for (const key of staleKeys(e)) {
      const id = JSON.stringify(key);
      if (seen.has(id)) continue;
      seen.add(id);
      void queries.invalidateQueries({ queryKey: key });
    }
  }
}

/** Opens one event stream for the whole app and keeps the screens fresh from it. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const queries = useQueryClient();
  const [status, setStatus] = useState<LiveStatus>("connecting");
  const [recent, setRecent] = useState<SilpEvent[]>([]);
  const pending = useRef<SilpEvent[]>([]);

  useEffect(() => {
    const abort = new AbortController();
    // Batch: a burst of events refreshes each screen once, not once per event.
    const flush = setInterval(() => {
      if (pending.current.length === 0) return;
      const batch = pending.current;
      pending.current = [];
      invalidateFor(queries, batch);
      setRecent((old) => [...batch.slice().reverse(), ...old].slice(0, RECENT));
    }, 400);
    void followEvents({
      signal: abort.signal,
      onStatus: setStatus,
      onEvent: (e) => pending.current.push(e),
    });
    return () => {
      abort.abort();
      clearInterval(flush);
    };
  }, [queries]);

  const value = useMemo(() => ({ status, recent }), [status, recent]);
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export const useLive = (): LiveValue => useContext(LiveContext);
