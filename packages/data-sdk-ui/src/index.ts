/**
 * Public surface of @thebranchdriftcatalyst/data-sdk-ui.
 *
 * This is the package's contract. Everything a host needs to mount the
 * views against its own API prefix is here, and nothing else is: internal
 * resource classes stay internal so their paths can change without a
 * major bump.
 */

import "./styles.css";

// ── The seam ──────────────────────────────────────────────────────────────
export { DataSdkProvider, useDataSdk, useOptionalDataSdk } from "./context/DataSdkContext";
export type { DataSdkProviderProps } from "./context/DataSdkContext";

export { createDataSdkClient } from "./api/createClient";
export type { DataSdkClient, DataSdkClientOptions } from "./api/createClient";

// Exported so hosts can build a client for non-React code (workers,
// loaders) off the same transport the components use.
export { DataSdkTransport, DataSdkHttpError, DataSdkHtmlResponseError, joinUrl } from "./api/http";
export type { DataSdkTransportOptions, RequestOptions, QueryValue } from "./api/http";

// ── Data hooks ────────────────────────────────────────────────────────────
export { useRunReport, useGroundTruthList } from "./hooks/useRunReport";
export { useRunIndex } from "./hooks/useRunIndex";
export type { UseRunIndexResult } from "./hooks/useRunIndex";

// ── Components ────────────────────────────────────────────────────────────
export { ActiveGtBadge } from "./components/ActiveGtBadge";
export type { ActiveGtBadgeProps } from "./components/ActiveGtBadge";

// ── Types ─────────────────────────────────────────────────────────────────
export type * from "./types/benchmark";
export type * from "./types/bench";
export type * from "./types/s3";
