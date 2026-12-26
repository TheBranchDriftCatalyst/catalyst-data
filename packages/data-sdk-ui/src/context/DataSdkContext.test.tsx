/**
 * Proves the provider is a real seam: a component that reads data through
 * `useDataSdk()` renders from whichever origin the provider was given,
 * with no change to the component.
 */

import { describe, expect, it } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { DataSdkProvider, useDataSdk } from "./DataSdkContext";
import { useRunIndex } from "../hooks/useRunIndex";
import { recordingFetch, type RecordingFetch } from "../api/__fixtures__/recordingFetch";

function withQueryClient(children: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}

/** A consumer that reports what it got, purely through the hook. */
function RunList() {
  const client = useDataSdk();
  const { runs, isLoading } = useRunIndex();
  return (
    <div>
      <span data-testid="base">{client.baseUrl}</span>
      <span data-testid="state">{isLoading ? "loading" : "ready"}</span>
      <ul data-testid="runs">
        {runs.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
    </div>
  );
}

function renderAgainst(baseUrl: string, fetchImpl: RecordingFetch) {
  return render(
    withQueryClient(
      <DataSdkProvider baseUrl={baseUrl} fetch={fetchImpl}>
        <RunList />
      </DataSdkProvider>,
    ),
  );
}

describe("DataSdkProvider", () => {
  it("supplies the client and a component renders data fetched through it", async () => {
    const fetchImpl = recordingFetch(() => ({
      body: JSON.stringify({
        runs: ["run-2026-02-01", "run-2026-01-30"],
        latest: "run-2026-02-01",
      }),
    }));

    renderAgainst("/data-sdk", fetchImpl);

    expect(await screen.findByText("run-2026-02-01")).toBeInTheDocument();
    expect(screen.getByText("run-2026-01-30")).toBeInTheDocument();
    expect(screen.getByTestId("base")).toHaveTextContent("/data-sdk");
    expect(fetchImpl.onlyUrl).toBe("/data-sdk/bench/runs");
  });

  it("points the identical component at a different origin with no code change", async () => {
    const fetchImpl = recordingFetch(() => ({ body: JSON.stringify({ runs: ["only-run"] }) }));

    renderAgainst("/viewer/api", fetchImpl);

    expect(await screen.findByText("only-run")).toBeInTheDocument();
    expect(screen.getByTestId("base")).toHaveTextContent("/viewer/api");
    expect(fetchImpl.onlyUrl).toBe("/viewer/api/bench/runs");
  });

  it("accepts a client the host built itself", async () => {
    const fetchImpl = recordingFetch(() => ({ body: JSON.stringify({ runs: ["prebuilt"] }) }));
    const { createDataSdkClient } = await import("../api/createClient");
    const client = createDataSdkClient({ baseUrl: "https://host/api", fetch: fetchImpl });

    render(
      withQueryClient(
        <DataSdkProvider client={client}>
          <RunList />
        </DataSdkProvider>,
      ),
    );

    expect(await screen.findByText("prebuilt")).toBeInTheDocument();
    expect(fetchImpl.onlyUrl).toBe("https://host/api/bench/runs");
  });

  it("throws a useful error when a consumer is mounted without a provider", () => {
    // React logs the thrown render error; silence it for this one case.
    const consoleError = console.error;
    console.error = () => {};
    try {
      expect(() => render(withQueryClient(<RunList />))).toThrow(/outside a <DataSdkProvider>/);
    } finally {
      console.error = consoleError;
    }
  });
});
