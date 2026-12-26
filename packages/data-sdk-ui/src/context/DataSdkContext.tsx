/**
 * React context carrying the configured client.
 *
 * `DataSdkProvider` is the seam: a host mounts the same components under
 * its own API prefix by constructing a client with its own `baseUrl` and
 * wrapping the subtree. Components never import a client — they call
 * `useDataSdk()`.
 *
 * The default context value is `null`, not a client built against some
 * assumed origin. `useDataSdk()` throws when unwrapped, so a missing
 * provider fails loudly at mount instead of quietly requesting
 * `/viewer/api` from the wrong host.
 */

import { createContext, useContext, useMemo, type ReactNode } from "react";
import {
  createDataSdkClient,
  type DataSdkClient,
  type DataSdkClientOptions,
} from "../api/createClient";

const DataSdkContext = createContext<DataSdkClient | null>(null);
DataSdkContext.displayName = "DataSdkContext";

export type DataSdkProviderProps = {
  children: ReactNode;
} & (
  | {
      /** A client the host already built (e.g. shared with non-React code). */
      client: DataSdkClient;
      baseUrl?: never;
      fetch?: never;
      headers?: never;
    }
  | ({
      client?: never;
    } & DataSdkClientOptions)
);

export function DataSdkProvider(props: DataSdkProviderProps) {
  const { children } = props;
  const provided = "client" in props ? props.client : undefined;
  const baseUrl = "client" in props ? undefined : props.baseUrl;
  const fetchImpl = "client" in props ? undefined : props.fetch;
  const headers = "client" in props ? undefined : props.headers;

  const client = useMemo(() => {
    if (provided) return provided;
    return createDataSdkClient({ baseUrl: baseUrl as string, fetch: fetchImpl, headers });
  }, [provided, baseUrl, fetchImpl, headers]);

  return <DataSdkContext.Provider value={client}>{children}</DataSdkContext.Provider>;
}

/** The configured client. Throws if no `DataSdkProvider` is above. */
export function useDataSdk(): DataSdkClient {
  const client = useContext(DataSdkContext);
  if (!client) {
    throw new Error(
      "useDataSdk() was called outside a <DataSdkProvider>. The API origin is " +
        "injected — wrap the subtree and pass your own baseUrl.",
    );
  }
  return client;
}

/** Escape hatch for conditional mounts. Returns `null` when unwrapped. */
export function useOptionalDataSdk(): DataSdkClient | null {
  return useContext(DataSdkContext);
}
