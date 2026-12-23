/**
 * react-query bindings for the bench run report + ground-truth list.
 *
 * Moved from `catalyst-data-ui/src/hooks/useRunReport.ts`. The only
 * change is the one this package exists to make: the two `fetch(
 * "/viewer/api/...")` calls are gone, replaced by `useDataSdk()` →
 * `client.bench.*`. The query keys are namespaced by `client.baseUrl` so
 * two mounts against different origins in one React tree do not share a
 * cache entry.
 */

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useDataSdk } from "../context/DataSdkContext";
import type { GroundTruthList, RunReport } from "../types/bench";

/** `<base>/bench/runs/<id>/report.json`. Disabled when `runId` is null. */
export function useRunReport(runId: string | null | undefined): UseQueryResult<RunReport | null> {
  const client = useDataSdk();
  return useQuery<RunReport | null>({
    queryKey: ["data-sdk", client.baseUrl, "bench", "report", runId],
    enabled: !!runId,
    queryFn: ({ signal }) => (runId ? client.bench.report(runId, signal) : Promise.resolve(null)),
    refetchOnWindowFocus: false,
    staleTime: 5 * 60_000,
  });
}

/** `<base>/bench/ground-truth` — names of the available GT sets. */
export function useGroundTruthList(): UseQueryResult<GroundTruthList | null> {
  const client = useDataSdk();
  return useQuery<GroundTruthList | null>({
    queryKey: ["data-sdk", client.baseUrl, "bench", "ground-truth", "list"],
    queryFn: async ({ signal }) => {
      // A host that does not serve the GT endpoint is a supported
      // configuration, not an error — the badge degrades to read-only.
      try {
        return await client.bench.groundTruthList(signal);
      } catch {
        return null;
      }
    },
    refetchOnWindowFocus: false,
    staleTime: 5 * 60_000,
  });
}
