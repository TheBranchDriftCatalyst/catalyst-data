/**
 * react-query binding for the bench run index.
 *
 * Moved from `catalyst-data-ui/src/hooks/useRunIndex.ts`. The 30-line
 * inline SPA-fallback guard that file carried is gone — it now lives
 * once, in `DataSdkTransport.getJson`, and applies to every endpoint
 * rather than this one.
 */

import { useQuery } from "@tanstack/react-query";
import { useDataSdk } from "../context/DataSdkContext";
import type { RunIndex } from "../types/bench";

export interface UseRunIndexResult {
  /** Newest-first, lex-sorted run ids. */
  runs: string[];
  latest: string | null;
  isLoading: boolean;
  error: Error | null;
}

export function useRunIndex(): UseRunIndexResult {
  const client = useDataSdk();
  const q = useQuery<RunIndex>({
    queryKey: ["data-sdk", client.baseUrl, "bench", "runs", "index"],
    queryFn: ({ signal }) => client.bench.runs(signal),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });
  // The backend already returns newest-first; the defensive sort makes
  // the ordering an invariant of this hook so callers can trust it.
  const runs = [...(q.data?.runs ?? [])].sort((a, b) => (a < b ? 1 : a > b ? -1 : 0));
  return {
    runs,
    latest: q.data?.latest ?? runs[0] ?? null,
    isLoading: q.isLoading,
    error: (q.error as Error | null) ?? null,
  };
}
