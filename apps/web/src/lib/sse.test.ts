import { describe, expect, it, vi } from "vitest";
import { followEvents, parseFrames } from "./sse";

const frame = (id: number, type: string) =>
  `id: ${id}\nevent: ${type}\ndata: ${JSON.stringify({ seq: id, type })}\n\n`;

describe("parseFrames", () => {
  it("reads complete frames and keeps the unfinished tail", () => {
    const { frames, rest } = parseFrames(": connected\n\n" + frame(1, "a") + "id: 2\nevent: b\ndata: {");
    expect(frames).toEqual([{ id: "1", event: "a", data: '{"seq":1,"type":"a"}' }]);
    expect(rest).toBe("id: 2\nevent: b\ndata: {");
  });
  it("ignores comments and joins multi-line data", () => {
    const { frames } = parseFrames(": ping\n\ndata: one\ndata: two\n\n");
    expect(frames).toEqual([{ data: "one\ntwo" }]);
  });
  it("handles CRLF line endings", () => {
    expect(parseFrames("id: 5\r\ndata: x\r\n\r\n").frames[0]).toEqual({ id: "5", data: "x" });
  });
});

function streamOf(...chunks: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      const enc = new TextEncoder();
      for (const chunk of chunks) c.enqueue(enc.encode(chunk));
      c.close();
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

describe("followEvents", () => {
  it("delivers events split across chunks, then resumes from the last id", async () => {
    const seen: number[] = [];
    const calls: Record<string, string>[] = [];
    const abort = new AbortController();
    const fetchFn = vi.fn(async (_url: unknown, init?: RequestInit) => {
      calls.push(init?.headers as Record<string, string>);
      if (calls.length === 1) return streamOf(frame(1, "a"), frame(2, "b").slice(0, 12), frame(2, "b").slice(12));
      abort.abort();
      return streamOf();
    }) as unknown as typeof fetch;
    const statuses: string[] = [];
    await followEvents({
      onEvent: (e) => seen.push(e.seq),
      onStatus: (s) => statuses.push(s),
      signal: abort.signal,
      fetchFn,
      backoffMs: () => 0,
    });
    expect(seen).toEqual([1, 2]);
    expect(calls[1]?.["Last-Event-ID"]).toBe("2"); // picked up right after the last event seen
    expect(statuses).toContain("live");
    expect(statuses).toContain("offline");
  });
  it("goes offline and retries when the server is unreachable", async () => {
    const abort = new AbortController();
    let n = 0;
    const fetchFn = vi.fn(async () => {
      if (++n === 2) abort.abort();
      throw new Error("down");
    }) as unknown as typeof fetch;
    const statuses: string[] = [];
    await followEvents({
      onEvent: () => undefined,
      onStatus: (s) => statuses.push(s),
      signal: abort.signal,
      fetchFn,
      backoffMs: () => 0,
    });
    expect(n).toBe(2);
    expect(statuses.filter((s) => s === "offline").length).toBeGreaterThanOrEqual(1);
  });
});
