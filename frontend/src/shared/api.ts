/** Typed API client. All network access goes through here: never call fetch from components. */

export interface ErrorEnvelope {
  error: { code: string; message: string; request_id: string; details?: unknown };
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId?: string,
    public details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
  get isValidation() { return this.code === "validation_error"; }
  get isTimeout() { return this.code === "timeout"; }
  get isNetwork() { return this.code === "network_error"; }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  timeoutMs?: number;
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

export interface ApiClient {
  request<T>(path: string, opts?: RequestOptions): Promise<T>;
  get<T>(path: string, query?: RequestOptions["query"]): Promise<T>;
  post<T>(path: string, body?: unknown): Promise<T>;
  patch<T>(path: string, body?: unknown): Promise<T>;
  del<T>(path: string): Promise<T>;
  url(path: string): string;
}

function isEnvelope(x: unknown): x is ErrorEnvelope {
  return !!x && typeof x === "object" && "error" in x && typeof (x as ErrorEnvelope).error?.message === "string";
}

/** `base` is same-origin ("/api/v1"): nginx (prod) or the Vite proxy (dev) forwards it. No secrets ever live here. */
export function createApiClient(base: string, defaults: { timeoutMs?: number; headers?: () => Record<string, string> } = {}): ApiClient {
  const url = (path: string) => `${base}${path}`;

  async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
    const ctrl = new AbortController();
    const timeout = opts.timeoutMs ?? defaults.timeoutMs ?? 30_000;
    const timer = setTimeout(() => ctrl.abort(new DOMException("timeout", "TimeoutError")), timeout);
    opts.signal?.addEventListener("abort", () => ctrl.abort(opts.signal?.reason), { once: true });

    const qs = opts.query
      ? "?" + new URLSearchParams(Object.entries(opts.query).filter(([, v]) => v !== undefined && v !== null && v !== "")
          .map(([k, v]) => [k, String(v)])).toString()
      : "";
    let res: Response;
    try {
      res = await fetch(url(path) + (qs === "?" ? "" : qs), {
        method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
        headers: { ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}), ...defaults.headers?.(), ...opts.headers },
        body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
        signal: ctrl.signal,
      });
    } catch (e) {
      clearTimeout(timer);
      if (ctrl.signal.aborted && !opts.signal?.aborted) throw new ApiError(0, "timeout", `The server didn't answer within ${Math.round(timeout / 1000)} s.`);
      if (opts.signal?.aborted) throw e;
      throw new ApiError(0, "network_error", "Can't reach the server. Check that the backend is running.");
    }
    clearTimeout(timer);
    const text = await res.text();
    let data: unknown = undefined;
    try { data = text ? JSON.parse(text) : undefined; } catch { /* non-JSON (e.g. proxy error page) */ }
    if (!res.ok) {
      if (isEnvelope(data)) throw new ApiError(res.status, data.error.code, data.error.message, data.error.request_id, data.error.details);
      throw new ApiError(res.status, res.status === 502 || res.status === 504 ? "upstream_unavailable" : "http_error",
        res.status === 502 || res.status === 504 ? "The backend is starting or unavailable. Try again in a moment." : `Request failed (${res.status}).`);
    }
    return data as T;
  }

  return {
    request,
    url,
    get: (p, query) => request(p, { query }),
    post: (p, body) => request(p, { method: "POST", body: body ?? {} }),
    patch: (p, body) => request(p, { method: "PATCH", body }),
    del: (p) => request(p, { method: "DELETE" }),
  };
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.requestId ? `${e.message} (request ${e.requestId.slice(0, 8)})` : e.message;
  return e instanceof Error ? e.message : String(e);
}
