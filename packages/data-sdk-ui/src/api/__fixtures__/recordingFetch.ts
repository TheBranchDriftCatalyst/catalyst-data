/**
 * A `fetch` stand-in that records the URLs it was asked for and answers
 * from a canned table. No network, no global patching — the client takes
 * its `fetch` by injection for exactly this reason.
 */

export interface RecordedCall {
  url: string;
  method: string;
}

export interface RecordingFetch {
  (input: RequestInfo | URL, init?: RequestInit): Promise<Response>;
  calls: RecordedCall[];
  /** URL of the single call made. Throws unless exactly one was made. */
  readonly onlyUrl: string;
}

export function recordingFetch(
  responder: (url: string) => { status?: number; body?: string } = () => ({}),
): RecordingFetch {
  const calls: RecordedCall[] = [];
  const impl = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    calls.push({ url, method: init?.method ?? "GET" });
    const { status = 200, body = "{}" } = responder(url);
    return new Response(body, { status, headers: { "Content-Type": "application/json" } });
  };
  return Object.defineProperties(impl, {
    calls: { value: calls },
    onlyUrl: {
      get() {
        if (calls.length !== 1) {
          throw new Error(
            `expected exactly 1 fetch, got ${calls.length}: ${JSON.stringify(calls)}`,
          );
        }
        return calls[0]!.url;
      },
    },
  }) as RecordingFetch;
}
