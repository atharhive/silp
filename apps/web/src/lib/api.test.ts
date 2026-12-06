import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, keyStore, setUnauthorizedHandler } from "./api";

const respond = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });

afterEach(() => {
  vi.restoreAllMocks();
  keyStore.clear();
  setUnauthorizedHandler(null);
});

describe("api", () => {
  it("sends the key and parses JSON", async () => {
    keyStore.set("silp_abc");
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(respond(200, { ok: 1 }));
    expect(await api.get("/me")).toEqual({ ok: 1 });
    const [url, init] = spy.mock.calls[0]!;
    expect(url).toBe("/api/v1/me");
    expect(new Headers(init?.headers).get("X-API-Key")).toBe("silp_abc");
  });
  it("turns a problem+json response into a readable error", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      respond(403, { title: "Forbidden", detail: "role viewer may not create_project", status: 403 }),
    );
    await expect(api.post("/projects", {})).rejects.toMatchObject({
      status: 403,
      message: "role viewer may not create_project",
    });
  });
  it("says when to retry after a rate limit", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(respond(429, { detail: "slow down" }, { "Retry-After": "12" }));
    await expect(api.get("/jobs")).rejects.toThrow("Too many requests. Try again in 12 s.");
  });
  it("reports an unreachable server in plain words", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    const err = await api.get("/jobs").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).message).toMatch(/Cannot reach the Silp server/);
  });
  it("calls the unauthorized handler when a key stops working, but not for sign-in itself", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    keyStore.set("silp_old");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(respond(401, { detail: "invalid or missing API key" }));
    await expect(api.get("/jobs")).rejects.toThrow();
    expect(handler).toHaveBeenCalledTimes(1);
    await expect(api.get("/me")).rejects.toThrow();
    expect(handler).toHaveBeenCalledTimes(1);
  });
  it("sends JSON bodies with a content type, and leaves form data alone", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => respond(200, {}));
    await api.post("/x", { a: 1 });
    expect(new Headers(spy.mock.calls[0]![1]?.headers).get("Content-Type")).toBe("application/json");
    await api.upload("/documents", new FormData());
    expect(new Headers(spy.mock.calls[1]![1]?.headers).has("Content-Type")).toBe(false);
  });
});
