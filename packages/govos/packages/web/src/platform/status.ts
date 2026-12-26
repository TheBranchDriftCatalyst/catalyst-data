/**
 * The shell's platform status reads — ADR-0015 §7's carve-out, now TYPED FROM THE SCHEMA.
 *
 * The shell owns `/health/*` and `/v1/projection-status` because those are the deployment's
 * own status surface. **Every other `/v1/` path belongs to a module**, and a `make check` grep
 * guard asserts `packages/web/src/` contains no `/v1/` literal other than
 * `/v1/projection-status`.
 *
 * WHY THE SHELL GENERATES ITS OWN SCHEMA COPY. The generated client lives in the module
 * (ADR-0015 §6), and the shell must not import a module except through its registry entry. So
 * the shell generates its own copy from the same committed `openapi.json` — which §6
 * explicitly authorises: "If a second package ever needs spine data it generates its own copy
 * from the same committed schema. That is duplication of a *generated* artifact regenerated
 * from one source and verified by a dirty-tree check, which is a different thing from the
 * hand-maintained shared leaf package ADR-0002 §3 refused."
 *
 * WHAT THIS REPLACED, AND WHY IT MATTERED. These types were HAND-WRITTEN in `App.tsx` and had
 * already drifted three ways against the real schema:
 *
 *   1. `type Probe = { ok?: boolean; available?: boolean; error?: string }` merged
 *      `PostgresProbe` and `GraphProbe` into one all-optional type. Both of their required
 *      fields became optional, `host`/`port`/`uri` were DROPPED — so the UI could not say
 *      WHICH host failed — and `probe.available` type-checked on a PostgreSQL probe while
 *      being forever `undefined`, which is exactly the confusion two separate schemas exist
 *      to prevent.
 *   2. `type Ready` omitted `note`, a REQUIRED field carrying the operator-facing explanation
 *      of the ADR-0001 health split.
 *   3. `type Projection` omitted `dataset_epoch` and `lag` and marked two optional fields
 *      required — so the UI structurally could not display the graph lag ADR-0007 requires to
 *      be labelled, nor the dataset epoch SPEC §13.1 requires on every graph response.
 *
 * None of those three can recur: the types are now derived, and `make openapi` plus a drift
 * check make a schema change surface as a diff.
 */

import type { components, paths } from "./api/schema";

export type ReadyResponse = components["schemas"]["ReadyResponse"];
export type GraphResponse = components["schemas"]["GraphResponse"];
export type LiveResponse = components["schemas"]["LiveResponse"];
export type ProjectionStatus = components["schemas"]["ProjectionStatus"];
export type PostgresProbe = components["schemas"]["PostgresProbe"];
export type GraphProbe = components["schemas"]["GraphProbe"];

/**
 * The platform paths, checked against the schema at COMPILE time.
 *
 * `satisfies readonly (keyof paths)[]` means a typo or a removed endpoint is a type error
 * rather than a 404 discovered in a browser. This is the drift guard the hand-written types
 * had no equivalent of.
 */
export const PLATFORM_PATHS = [
  "/health/live",
  "/health/ready",
  "/health/graph",
  "/v1/projection-status",
] as const satisfies readonly (keyof paths)[];

/**
 * A read that failed, kept DISTINCT from a read that succeeded and reported a problem.
 *
 * The distinction is the point and the previous code lost it: an unreachable API and a
 * reachable API reporting PostgreSQL down are different operational situations, and merging
 * them into one "down" state tells an operator to investigate the wrong thing.
 */
export type Unreachable = { readonly unreachable: true; readonly reason: string };

export type Read<T> = T | Unreachable;

export function isUnreachable<T>(value: Read<T> | null): value is Unreachable {
  return value !== null && typeof value === "object" && "unreachable" in value;
}

/**
 * Fetch one platform path.
 *
 * A non-2xx is `Unreachable` with the status, not a thrown error: the shell's job is to
 * REPORT the deployment's condition, and a probe that throws would take the chrome down with
 * it. Note this is the same reasoning `api/main.py`'s `_probe_neo4j` uses — "a probe reports,
 * it does not raise".
 */
export async function readPlatform<P extends (typeof PLATFORM_PATHS)[number], T>(
  path: P,
  fetcher: (input: Request) => Promise<Response>,
): Promise<Read<T>> {
  try {
    const response = await fetcher(new Request(path, { headers: { Accept: "application/json" } }));
    if (!response.ok) {
      return { unreachable: true, reason: `HTTP ${response.status}` };
    }
    return (await response.json()) as T;
  } catch (error) {
    return {
      unreachable: true,
      reason: error instanceof Error ? error.message : String(error),
    };
  }
}

/**
 * Whether the dataset is the synthetic demo one.
 *
 * Derived from the SERVER's answer, never from a build flag — see `createHost`. Defaults to
 * `false` only when the dataset id is genuinely absent, and the caller must then treat the
 * banner question as unanswered rather than as "not demo"; `App` does that by withholding the
 * whole status panel while the first read is outstanding.
 */
export function isDemoDataset(datasetId: string | null | undefined): boolean {
  return datasetId === "demo";
}
