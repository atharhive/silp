import { API, keyStore } from "./api";
import type { SilpEvent } from "./types";

export interface Frame {
  id?: string;
  event?: string;
  data: string;
}

/** Split a text stream into complete server-sent-event frames. `rest` is the unfinished tail. */
export function parseFrames(buffer: string): { frames: Frame[]; rest: string } {
  const parts = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = parts.pop() ?? "";
  const frames: Frame[] = [];
  for (const part of parts) {
    const frame: Frame = { data: "" };
    let any = false;
    for (const line of part.split("\n")) {
      if (line.startsWith(":") || line === "") continue;
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (field === "id") frame.id = value;
      else if (field === "event") frame.event = value;
      else if (field === "data") frame.data += (frame.data ? "\n" : "") + value;
      else continue;
      any = true;
    }
    if (any) frames.push(frame);
  }
  return { frames, rest };
}

export type LiveStatus = "connecting" | "live" | "offline";

interface Options {
  onEvent: (event: SilpEvent) => void;
  onStatus: (status: LiveStatus) => void;
  signal: AbortSignal;
  /** Injected for tests. */
  fetchFn?: typeof fetch;
  backoffMs?: (attempt: number) => number;
}

/**
 * Follow /stream/events with the API key in a header (EventSource cannot send one) and resume
 * from the last id after a drop. Runs until `signal` aborts.
 */
export async function followEvents({
  onEvent,
  onStatus,
  signal,
  fetchFn = fetch,
  backoffMs = (n) => Math.min(1000 * 2 ** n, 15000),
}: Options): Promise<void> {
  let lastId: string | null = null;
  let attempt = 0;
  while (!signal.aborted) {
    onStatus("connecting");
    try {
      const headers: Record<string, string> = { "X-API-Key": keyStore.get() ?? "" };
      if (lastId) headers["Last-Event-ID"] = lastId;
      const res = await fetchFn(`${API}/stream/events`, { headers, signal });
      if (!res.ok || !res.body) throw new Error(`stream refused (${res.status})`);
      if (res.status === 401) return;
      onStatus("live");
      attempt = 0;
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        const { frames, rest } = parseFrames(buffer);
        buffer = rest;
        for (const f of frames) {
          if (f.id) lastId = f.id;
          if (f.data) onEvent(JSON.parse(f.data) as SilpEvent);
        }
      }
    } catch {
      if (signal.aborted) return;
    }
    onStatus("offline");
    await new Promise<void>((resolve) => {
      const t = setTimeout(resolve, backoffMs(attempt++));
      signal.addEventListener("abort", () => (clearTimeout(t), resolve()), { once: true });
    });
  }
}
