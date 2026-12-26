/**
 * Transport for the data-sdk UI.
 *
 * The one rule this file exists to enforce: **the origin is injected**.
 * There is no module-level `API_BASE`, no bare `fetch("/...")`, and no
 * `import.meta.env` read at module scope. Every request path is resolved
 * against the `baseUrl` the host handed us at construction time, so the
 * same components can be mounted at `/viewer/api`, `/data-sdk`, or
 * `https://portfoliarr.talos00/data-sdk` without a rebuild.
 *
 * `fetchImpl` is injectable for the same reason: tests assert on the URL
 * the client *would* request, with no network and no global patching.
 */

/** Anything the transport knows how to turn into a querystring value. */
export type QueryValue = string | number | boolean | null | undefined;

export interface DataSdkTransportOptions {
  /**
   * Prefix every request is resolved against. Root-relative
   * (`/viewer/api`) or absolute (`https://host/data-sdk`) both work.
   * A trailing slash is tolerated and normalised away.
   */
  baseUrl: string;
  /** Defaults to `globalThis.fetch`. Injected in tests. */
  fetch?: typeof globalThis.fetch;
  /** Static or per-request headers merged into every call. */
  headers?: HeadersInit | (() => HeadersInit);
}

export interface RequestOptions {
  query?: Record<string, QueryValue>;
  signal?: AbortSignal;
  /** Statuses to resolve as `null` instead of throwing (e.g. `[404]`). */
  tolerate?: number[];
}

/** Thrown for any non-OK response the caller did not `tolerate`. */
export class DataSdkHttpError extends Error {
  constructor(
    readonly status: number,
    readonly url: string,
    readonly body: string,
  ) {
    super(`${status} ${url}: ${body}`);
    this.name = "DataSdkHttpError";
  }
}

/** Thrown when an endpoint answers with the SPA shell instead of JSON. */
export class DataSdkHtmlResponseError extends Error {
  constructor(
    readonly url: string,
    readonly preview: string,
  ) {
    super(
      `${url} returned HTML, not JSON — the API prefix is probably ` +
        `falling through to the SPA. First 80 chars: ${preview}`,
    );
    this.name = "DataSdkHtmlResponseError";
  }
}

/** `/viewer/api/` + `bench/runs` -> `/viewer/api/bench/runs`, for any base. */
export function joinUrl(baseUrl: string, path: string): string {
  const base = baseUrl.replace(/\/+$/, "");
  const suffix = path === "" ? "" : path.startsWith("/") ? path : `/${path}`;
  return `${base}${suffix}`;
}

export function buildQuery(query?: Record<string, QueryValue>): string {
  if (!query) return "";
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined) continue;
    params.set(key, String(value));
  }
  const serialised = params.toString();
  return serialised ? `?${serialised}` : "";
}

function looksLikeHtml(text: string): boolean {
  return /^<(!doctype|html)/i.test(text.trimStart());
}

/**
 * The injected-origin transport. Hosts rarely touch this directly —
 * they get it through {@link createDataSdkClient} and the provider — but
 * every resource namespace is built on exactly these three methods.
 */
export class DataSdkTransport {
  /** Normalised; never has a trailing slash. */
  readonly baseUrl: string;
  private readonly fetchImpl: typeof globalThis.fetch;
  private readonly headers: HeadersInit | (() => HeadersInit) | undefined;

  constructor(options: DataSdkTransportOptions) {
    if (typeof options?.baseUrl !== "string" || options.baseUrl.trim() === "") {
      throw new Error(
        "DataSdkTransport requires a non-empty baseUrl — the origin is injected, not assumed.",
      );
    }
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.fetchImpl = options.fetch ?? globalThis.fetch;
    this.headers = options.headers;
  }

  /**
   * Resolve an API-relative path to the absolute (or root-relative) URL
   * this client will request. Exposed because it is the single property
   * the whole package exists to guarantee — and so `<img src>` / `<video
   * src>` call sites can get a URL without a fetch.
   */
  url(path: string, query?: Record<string, QueryValue>): string {
    return `${joinUrl(this.baseUrl, path)}${buildQuery(query)}`;
  }

  async request(
    path: string,
    init: RequestInit = {},
    options: RequestOptions = {},
  ): Promise<Response> {
    const resolved = this.url(path, options.query);
    const extra = typeof this.headers === "function" ? this.headers() : this.headers;
    const headers = new Headers(extra);
    for (const [key, value] of new Headers(init.headers).entries()) headers.set(key, value);
    return this.fetchImpl(resolved, { ...init, headers, signal: options.signal ?? init.signal });
  }

  /** GET + parse JSON. Guards against the SPA-fallback-returns-HTML trap. */
  async getJson<T>(path: string, options: RequestOptions = {}): Promise<T | null> {
    const resolved = this.url(path, options.query);
    const res = await this.request(path, { method: "GET" }, options);
    const text = await res.text();
    if (!res.ok) {
      if (options.tolerate?.includes(res.status)) return null;
      throw new DataSdkHttpError(res.status, resolved, text.slice(0, 200));
    }
    if (looksLikeHtml(text))
      throw new DataSdkHtmlResponseError(resolved, text.trimStart().slice(0, 80));
    return JSON.parse(text) as T;
  }

  /** Any body-carrying verb + parse JSON. */
  async sendJson<T>(
    method: "POST" | "PUT" | "PATCH" | "DELETE",
    path: string,
    body?: unknown,
    options: RequestOptions = {},
  ): Promise<T> {
    const resolved = this.url(path, options.query);
    const res = await this.request(
      path,
      {
        method,
        ...(body === undefined
          ? {}
          : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
      },
      options,
    );
    const text = await res.text();
    if (!res.ok) throw new DataSdkHttpError(res.status, resolved, text.slice(0, 200));
    return (text ? JSON.parse(text) : null) as T;
  }
}
