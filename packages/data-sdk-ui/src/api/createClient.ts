/**
 * Client factory — the thing a host constructs once and hands to the
 * provider.
 *
 * ```ts
 * const client = createDataSdkClient({ baseUrl: "/data-sdk" });
 * <DataSdkProvider client={client}>…</DataSdkProvider>
 * ```
 *
 * There is no default `baseUrl`. Leaving it out is a constructor error,
 * not a silent fallback to `/viewer/api` — a silent fallback is exactly
 * how the original client became unmountable.
 */

import { BenchResource } from "./bench";
import { HostResource } from "./host";
import { S3Resource } from "./s3";
import { DataSdkTransport, type DataSdkTransportOptions } from "./http";

export type DataSdkClientOptions = DataSdkTransportOptions;

export interface DataSdkClient {
  /** Normalised base URL, no trailing slash. Read-only; useful in tests. */
  readonly baseUrl: string;
  /** Resolve an API-relative path without issuing a request. */
  url(path: string, query?: Record<string, string | number | boolean | null | undefined>): string;
  readonly transport: DataSdkTransport;
  readonly bench: BenchResource;
  readonly s3: S3Resource;
  /** PROVISIONAL — host-app endpoints. See `src/api/host.ts`. */
  readonly host: HostResource;
}

export function createDataSdkClient(options: DataSdkClientOptions): DataSdkClient {
  const transport = new DataSdkTransport(options);
  return {
    baseUrl: transport.baseUrl,
    url: (path, query) => transport.url(path, query),
    transport,
    bench: new BenchResource(transport),
    s3: new S3Resource(transport),
    host: new HostResource(transport),
  };
}
