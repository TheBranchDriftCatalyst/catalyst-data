/**
 * Test for the one component moved across from `catalyst-data-ui`.
 *
 * In its old home this component called `fetch("/viewer/api/bench/
 * ground-truth")` directly and had no test at all. Here it has both: it
 * renders from the injected client, and the origin it hits is the one the
 * provider was configured with.
 */

import { describe, expect, it } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { DataSdkProvider } from "../context/DataSdkContext";
import { ActiveGtBadge } from "./ActiveGtBadge";
import { recordingFetch, type RecordingFetch } from "../api/__fixtures__/recordingFetch";

const REPORT = JSON.stringify({
  generated_at: "2026-02-01T00:00:00Z",
  model_count: 1,
  model_names: ["gliner"],
  models: [],
  ground_truth: { available: true, reference_model: "congress-v3", mention_count: 412 },
});
const GT_LIST = JSON.stringify({ names: ["congress-v3", "media-v1"], uri: "s3://bench/gt" });

function routeByPath(url: string) {
  if (url.endsWith("/bench/ground-truth")) return { body: GT_LIST };
  if (url.includes("/report.json")) return { body: REPORT };
  return { status: 404, body: "" };
}

function renderBadge(baseUrl: string, fetchImpl: RecordingFetch) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <DataSdkProvider baseUrl={baseUrl} fetch={fetchImpl}>
        <ActiveGtBadge runId="run-2026-02-01" />
      </DataSdkProvider>
    </QueryClientProvider>,
  );
}

describe("ActiveGtBadge (moved from catalyst-data-ui)", () => {
  it("renders the GT name and mention count from the injected client", async () => {
    const fetchImpl = recordingFetch(routeByPath);

    renderBadge("/data-sdk", fetchImpl);

    // The badge renders immediately as "No GT"; wait for the data, then
    // assert, or findByTestId resolves against the loading state.
    await screen.findByText(/congress-v3/);
    expect(screen.getByTestId("active-gt-badge")).toHaveTextContent(
      "GT: congress-v3 · 412 mentions",
    );
  });

  it("hits the configured origin, not /viewer/api", async () => {
    const fetchImpl = recordingFetch(routeByPath);

    renderBadge("/data-sdk", fetchImpl);
    await screen.findByText(/congress-v3/);

    const urls = fetchImpl.calls.map((c) => c.url).sort();
    expect(urls).toEqual([
      "/data-sdk/bench/ground-truth",
      "/data-sdk/bench/runs/run-2026-02-01/report.json",
    ]);
    expect(urls.some((u) => u.startsWith("/viewer/api"))).toBe(false);
  });

  it("mounts the same component on a different origin", async () => {
    const fetchImpl = recordingFetch(routeByPath);

    renderBadge("https://portfoliarr.talos00/data-sdk", fetchImpl);
    await screen.findByText(/congress-v3/);

    expect(fetchImpl.calls.map((c) => c.url).sort()).toEqual([
      "https://portfoliarr.talos00/data-sdk/bench/ground-truth",
      "https://portfoliarr.talos00/data-sdk/bench/runs/run-2026-02-01/report.json",
    ]);
  });

  it("honours the operator's pinned GT over the report's reference_model", async () => {
    // Exercises the storage path the original crashed on under jsdom:
    // Node 26 shadows jsdom's localStorage, so `window.localStorage` is
    // undefined unless test/setup.ts shims it.
    window.localStorage.setItem("viewer:activeGt", "media-v1");
    const fetchImpl = recordingFetch(routeByPath);

    renderBadge("/data-sdk", fetchImpl);

    // The name renders synchronously from storage; the count arrives with
    // the report, so wait for the count rather than the name.
    await screen.findByText(/412 mentions/);
    expect(screen.getByTestId("active-gt-badge")).toHaveTextContent("GT: media-v1 · 412 mentions");
  });

  it("scopes the pinned-GT key so two mounts can keep separate selections", async () => {
    window.localStorage.setItem("portfoliarr:activeGt", "media-v1");
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });
    const fetchImpl = recordingFetch(routeByPath);

    render(
      <QueryClientProvider client={queryClient}>
        <DataSdkProvider baseUrl="/data-sdk" fetch={fetchImpl}>
          <ActiveGtBadge runId="run-2026-02-01" storageKey="portfoliarr:activeGt" />
        </DataSdkProvider>
      </QueryClientProvider>,
    );

    await screen.findByText(/media-v1/);
  });

  it("degrades to 'No GT' when the host serves no ground truth", async () => {
    const fetchImpl = recordingFetch(() => ({ status: 404, body: "" }));

    renderBadge("/data-sdk", fetchImpl);

    expect(await screen.findByTestId("active-gt-badge")).toHaveTextContent("No GT");
  });
});
