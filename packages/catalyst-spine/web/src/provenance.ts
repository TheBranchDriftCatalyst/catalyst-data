/**
 * The two-revision rule as a TYPE boundary — ADR-0015 §7.
 *
 * ADR-0007's hardest property is that one screen reads two stores at two revisions, both
 * labelled, never merged:
 *
 *     graph canvas  ── reads ──▶ Neo4j projection          at projection_revision
 *     state panel   ── reads ──▶ PostgreSQL (authoritative) at authoritative_revision
 *
 * SPEC §13.1 authorises exactly this — *"Canonical inspectors can deliberately show newer
 * state, but must label both revisions"* — and forbids the failure mode: *"Never silently
 * mix old graph edges with current PostgreSQL leadership fields into a supposedly
 * single-revision result."*
 *
 * A generated client makes that failure EASIER, not harder, because one response object
 * carries both revisions and can be passed around until the distinction is lost. So the wire
 * types are never the render types. The `store` discriminant makes the two provenance kinds
 * nominally non-interchangeable: TypeScript refuses to pass a
 * `Sourced<_, ProjectionProvenance>` where a canonical one is expected, so mixing them is a
 * COMPILE error rather than a rendering bug nobody notices.
 *
 * Renderers accept `Sourced<…>`, not a bare payload. A component therefore cannot display
 * data without having been handed its provenance — which is the mechanism that makes "both
 * revisions always labelled" structural instead of a convention someone remembers.
 */

/** Projection state as the spine reports it. Kept as a union so a `switch` can be exhaustive. */
export type ProjectionState =
  | "not_initialised"
  | "current"
  | "lagging"
  | "rebuilding"
  | "unavailable"
  | "error";

/**
 * Provenance for anything read from the Neo4j projection.
 *
 * Carries BOTH revisions, because the useful statement is the comparison: a projection
 * revision alone cannot tell a reader whether what they are looking at is behind.
 */
export type ProjectionProvenance = {
  readonly store: "projection";
  projection_revision: number | null;
  authoritative_revision: number | null;
  projection_state: ProjectionState;
  publication_serial: number | null;
  dataset_epoch: string | null;
  effective_on: string | null;
  truncated: boolean;
};

/**
 * Provenance for anything read from authoritative PostgreSQL.
 *
 * Deliberately has NO projection fields. A canonical read's freshness is not a function of
 * graph lag, and giving this type a `projection_revision` would invite exactly the merge
 * SPEC §13.1 prohibits.
 */
export type CanonicalProvenance = {
  readonly store: "canonical";
  authoritative_revision: number | null;
  dataset_epoch: string | null;
  /**
   * Which dataset answered, and the SERVER-CAPTURED date every temporal filter in the
   * response was evaluated against.
   *
   * Both are additions to ADR-0015 §7's literal type, and both are canonical-only facts — the
   * property §7 actually protects is that this type carries NO PROJECTION FIELDS, so that one
   * response object cannot be passed around until a graph revision and a canonical revision
   * have merged. `effective_on` is load-bearing rather than decorative: SPEC §6.3 requires
   * filtering "against a server-captured `effective_on` date at read time" instead of a
   * stored `is_current` bit, "which becomes wrong when a date boundary passes" — so a reader
   * shown an occupancy must be able to see WHICH DAY it is an occupancy on.
   */
  dataset_id: string | null;
  effective_on: string | null;
};

/** Data that cannot be rendered without saying where it came from. */
export type Sourced<T, P extends ProjectionProvenance | CanonicalProvenance> = {
  readonly data: T;
  readonly provenance: P;
};

/**
 * Whether the two stores disagree about how current they are.
 *
 * Returns `null` when the comparison CANNOT BE MADE rather than guessing — a missing
 * revision on either side means unknown lag, and "unknown" must never render as "in sync".
 * That is SPEC §6.2's unknown-is-not-vacant rule applied to revisions: the honest answer to
 * "is the graph behind?" when a revision is absent is "we cannot tell", not "no".
 */
export function graphLag(p: ProjectionProvenance): number | null {
  if (p.authoritative_revision === null || p.projection_revision === null) return null;
  return p.authoritative_revision - p.projection_revision;
}

/**
 * True only when the projection is PROVABLY current. Absence of evidence withholds.
 *
 * Note the direction: every unknown collapses to `false`, so the UI says "may be behind"
 * rather than "up to date". The opposite default would let an unreachable projector render
 * as a healthy one.
 */
export function provablyCurrent(p: ProjectionProvenance): boolean {
  return p.projection_state === "current" && graphLag(p) === 0;
}
