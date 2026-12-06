/** The REST client. Every call carries the API key; failures arrive as readable errors. */

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly title = "",
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const API = "/api/v1";
const KEY_STORAGE = "silp.key";

export const keyStore = {
  get: (): string | null => {
    try {
      return sessionStorage.getItem(KEY_STORAGE);
    } catch {
      return null;
    }
  },
  set: (key: string) => sessionStorage.setItem(KEY_STORAGE, key),
  clear: () => sessionStorage.removeItem(KEY_STORAGE),
};

let onUnauthorized: (() => void) | null = null;
/** Called when the server says the key is no longer valid, so the app can return to sign-in. */
export const setUnauthorizedHandler = (fn: (() => void) | null) => {
  onUnauthorized = fn;
};

async function problem(res: Response): Promise<ApiError> {
  let detail = res.statusText || `Request failed (${res.status})`;
  let title = "";
  try {
    const body = (await res.json()) as { detail?: string; title?: string };
    detail = body.detail ?? detail;
    title = body.title ?? "";
  } catch {
    /* not JSON: keep the status text */
  }
  if (res.status === 429) {
    const wait = res.headers.get("Retry-After");
    detail = `Too many requests. Try again${wait ? ` in ${wait} s` : " shortly"}.`;
  }
  return new ApiError(res.status, detail, title);
}

export async function request(
  path: string,
  init: RequestInit & { key?: string | null } = {},
): Promise<Response> {
  const { key = keyStore.get(), headers, ...rest } = init;
  const h = new Headers(headers);
  if (key) h.set("X-API-Key", key);
  if (rest.body && !(rest.body instanceof FormData) && !h.has("Content-Type")) {
    h.set("Content-Type", "application/json");
  }
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, { ...rest, headers: h });
  } catch {
    throw new ApiError(0, "Cannot reach the Silp server. Check that it is running.");
  }
  if (!res.ok) {
    if (res.status === 401 && key && path !== "/me") onUnauthorized?.();
    throw await problem(res);
  }
  return res;
}

async function json<T>(path: string, init?: RequestInit & { key?: string | null }): Promise<T> {
  return (await request(path, init)).json() as Promise<T>;
}

export const api = {
  get: <T>(path: string) => json<T>(path),
  post: <T>(path: string, body?: unknown) =>
    json<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body: unknown) =>
    json<T>(path, { method: "PUT", body: JSON.stringify(body) }),
  upload: <T>(path: string, form: FormData) => json<T>(path, { method: "POST", body: form }),
  /** Fetch a file with the key and hand it to the browser as a download. */
  download: async (path: string, fallbackName: string) => {
    const res = await request(path);
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(res.headers.get("Content-Disposition") ?? "");
    const name = match?.[1] ? decodeURIComponent(match[1]) : fallbackName;
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
  blobUrl: async (path: string): Promise<string> =>
    URL.createObjectURL(await (await request(path)).blob()),
};
