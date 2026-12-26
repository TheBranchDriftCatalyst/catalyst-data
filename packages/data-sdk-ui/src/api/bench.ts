/**
 * Bench resource — the extraction-benchmark surface.
 *
 * Every path here is API-relative. The transport prepends the injected
 * base, so `runs()` hits `<base>/bench/runs` and nothing in this file
 * knows or cares what `<base>` is.
 *
 * Endpoint surface ported from the hardcoded `fetch("/viewer/api/...")`
 * calls scattered across `catalyst-data-ui/src/{components,hooks,pages}`
 * — 13 files that bypassed the client entirely. They are consolidated
 * here so there is exactly one place that knows the paths.
 */

import type { DataSdkTransport } from "./http";
import type { GroundTruthList, RunIndex, RunReport } from "../types/bench";
import type { BenchmarkReport, GroundTruthFile, RunEvent } from "../types/benchmark";

export class BenchResource {
  constructor(private readonly transport: DataSdkTransport) {}

  /** `GET <base>/bench/runs` — newest-first run ids + latest/live pointers. */
  async runs(signal?: AbortSignal): Promise<RunIndex> {
    return (await this.transport.getJson<RunIndex>("/bench/runs", { signal })) ?? {};
  }

  /**
   * `GET <base>/bench/runs/<id>/report.json`.
   *
   * 404 resolves to `null` rather than throwing: an in-flight run has no
   * report yet, and that is a normal state, not an error.
   */
  report(runId: string, signal?: AbortSignal): Promise<RunReport | null> {
    return this.transport.getJson<RunReport>(
      `/bench/runs/${encodeURIComponent(runId)}/report.json`,
      { signal, tolerate: [404] },
    );
  }

  /** Same endpoint as {@link report}, typed as the full report schema. */
  fullReport(runId: string, signal?: AbortSignal): Promise<BenchmarkReport | null> {
    return this.transport.getJson<BenchmarkReport>(
      `/bench/runs/${encodeURIComponent(runId)}/report.json`,
      { signal, tolerate: [404] },
    );
  }

  /**
   * `GET <base>/bench/runs/<id>/events` — NDJSON audit stream.
   *
   * Returned as parsed rows; the endpoint emits one JSON object per line
   * rather than a JSON array, so this cannot go through `getJson`.
   */
  async events(runId: string, limit = 50_000, signal?: AbortSignal): Promise<RunEvent[]> {
    const res = await this.transport.request(
      `/bench/runs/${encodeURIComponent(runId)}/events`,
      { method: "GET" },
      { query: { limit }, signal },
    );
    if (!res.ok) {
      if (res.status === 404) return [];
      throw new Error(`${this.transport.url(`/bench/runs/${runId}/events`)} failed: ${res.status}`);
    }
    const body = await res.text();
    return body
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => JSON.parse(line) as RunEvent);
  }

  /** `GET <base>/bench/ground-truth` — names of the available GT sets. */
  groundTruthList(signal?: AbortSignal): Promise<GroundTruthList | null> {
    return this.transport.getJson<GroundTruthList>("/bench/ground-truth", {
      signal,
      tolerate: [404],
    });
  }

  /** `GET <base>/bench/ground-truth/<name>.json` — one full GT file. */
  groundTruth(name: string, signal?: AbortSignal): Promise<GroundTruthFile | null> {
    return this.transport.getJson<GroundTruthFile>(
      `/bench/ground-truth/${encodeURIComponent(name)}.json`,
      { signal, tolerate: [404] },
    );
  }

  /** `GET <base>/bench/prompts/<hash>` — the rendered prompt for one call. */
  prompt(promptHash: string, signal?: AbortSignal): Promise<unknown> {
    return this.transport.getJson<unknown>(`/bench/prompts/${encodeURIComponent(promptHash)}`, {
      signal,
      tolerate: [404],
    });
  }

  /** `GET <base>/bench/runner/configs` — runner config presets. */
  runnerConfigs(signal?: AbortSignal): Promise<unknown> {
    return this.transport.getJson<unknown>("/bench/runner/configs", { signal });
  }
}
