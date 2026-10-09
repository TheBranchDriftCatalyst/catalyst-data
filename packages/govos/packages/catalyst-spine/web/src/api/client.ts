/**
 * The spine's typed API client — ADR-0015 §6. THE ONLY place that may read `schema.d.ts`.
 *
 *     spine code  ──▶  spine openapi  ──▶  packages/catalyst-spine/openapi.json   (committed)
 *                                                  │
 *                                                  ▼  openapi-typescript 7.13.0
 *                                  packages/catalyst-spine/web/src/api/schema.d.ts (committed)
 *                                                  │
 *                                                  ▼  openapi-fetch 0.17.0
 *                                              this file
 *
 * Both generated artifacts are COMMITTED and `make openapi` regenerates them, so a drifted
 * contract surfaces as a failing diff rather than as a runtime surprise (ADR-0013 §5's
 * discipline applied to TypeScript).
 *
 * Generation never touches a server, a database or the network: `app.openapi()` produces the
 * document from the FastAPI app object without serving it. That is what keeps CI, `make
 * check` and a clean checkout free of a running backend — SPEC §17.1's clean-checkout
 * property.
 *
 * WHY `openapi-fetch` AND NOT A FULLER GENERATOR. `orval`, `@hey-api/openapi-ts` and
 * `openapi-generator-cli` all emit more — hooks, service classes, or a JVM-dependent
 * runtime. `openapi-typescript` emits TYPES ONLY and `openapi-fetch` is a thin typed wrapper
 * over `fetch` that accepts a custom `fetch: (input: Request) => Promise<Response>`, which
 * is exactly the seam `ModuleHost.fetch` provides. A generated client with its own fetching
 * and caching would duplicate the layer the shell already owns.
 *
 * WHY THE CLIENT LIVES IN THE MODULE. `packages/catalyst-spine/web` is the spine's UI, so the
 * spine's client belongs to it. Putting it in the shell would make modules import the shell
 * to reach it, inverting the dependency ADR-0015 exists to protect.
 */

import createClient from "openapi-fetch";

import type { ModuleHost } from "@gov-os/web-contract";

import type { components, paths } from "./schema";

/** The spine's API, typed from the committed schema. */
export type SpineClient = ReturnType<typeof createClient<paths>>;

/**
 * The response shapes, RE-EXPORTED from the generated schema.
 *
 * ADR-0015 §7 makes `src/api/` the only directory permitted to read `schema.d.ts` (rule R5).
 * `src/data/canonical/` still needs the types, so this is the seam: one hop through this
 * file, and the rest of the module never names the generated artifact. Every alias below is a
 * lookup into `components["schemas"]`, so none of them can drift — a renamed or removed
 * backend model is a compile error here rather than a wrong render downstream.
 *
 * The discriminated unions are the point of the whole exercise. `SeatOccupancy` is a union of
 * six members keyed on `status`, so a `switch` over it is exhaustive and `unknown` CANNOT
 * fall through a default branch into "vacant" — which is ADR-0015 §7's stated requirement and
 * the reason the backend serves six shapes rather than one nullable occupant.
 */
export type SourcedSeatPage = components["schemas"]["SourcedSeatPage"];
export type SourcedSeatDetail = components["schemas"]["SourcedSeatDetail"];
export type SourcedOfficialPage = components["schemas"]["SourcedOfficialPage"];
export type SourcedFindingPage = components["schemas"]["SourcedFindingPage"];
export type SeatSummary = components["schemas"]["SeatSummary"];
export type SeatDetail = components["schemas"]["SeatDetail"];
export type SeatOccupancy = SeatSummary["occupancy"];
export type SeatCardinality = SeatSummary["cardinality"];
export type TenureFact = components["schemas"]["TenureFact"];
export type ReportedOccupantFact = components["schemas"]["ReportedOccupantFact"];
export type SourcedVacancy = components["schemas"]["SourcedVacancy"];
export type Exclusivity = TenureFact["exclusivity"];
export type TenureStart = TenureFact["start"];
export type TenureEnd = TenureFact["end"];
export type FindingItem = components["schemas"]["FindingItem"];
export type Official = components["schemas"]["Official"];
export type SourcedOrganizationPage = components["schemas"]["SourcedOrganizationPage"];
export type OrganizationSummary = components["schemas"]["OrganizationSummary"];
export type OrganizationDetail = components["schemas"]["OrganizationDetail"];
export type ReportedMembership = components["schemas"]["ReportedMembership"];
export type OrganizationEstablishment = OrganizationSummary["establishment"];
export type EvidenceSummary = components["schemas"]["EvidenceSummary"];
/**
 * A fact's evidence, or a stated reason why none resolved. A DISCRIMINATED UNION on
 * `resolution`, never a list — see `schemas.py::EvidenceResolution`. "No evidence is linked"
 * and "the support chain could not be walked" are different claims, and rendering both as a
 * count of zero is what told readers that 346 supported facts were unsupported.
 */
export type Evidence = TenureFact["evidence"];
export type WireCanonicalProvenance = components["schemas"]["CanonicalProvenance"];

/**
 * The change stream — `GET /v1/changes` and the websocket's frames.
 *
 * THE FRAME TYPES COME FROM THE GENERATED SCHEMA LIKE EVERYTHING ELSE, which took a
 * deliberate step on the backend to achieve: OpenAPI 3.1 has no websocket channel
 * concept, so FastAPI emits nothing at all for a `@app.websocket` route, and
 * `api/main._openapi` injects the frame union into `components.schemas` for exactly this
 * reason. `openapi-typescript` emits every entry there whether or not a path references
 * it. Hand-writing them instead is what ADR-0015 §7 forbids, and the failure mode is the
 * one that argument names: a renamed field keeps compiling and starts rendering
 * `undefined`.
 *
 * Each of these is a DISCRIMINATED UNION and each discriminant is load-bearing:
 *
 *   `ChangeStreamFrame.type`     which frame arrived
 *   `FeedContinuity.status`      contiguous / accounted silence / something was missed
 *   `StreamCompleteness.status`  can this socket still account for everything?
 *   `StreamRead.state`           we looked and found nothing / we could not look
 *   `StreamOrigin.origin`        where the socket started, and what it did NOT deliver
 *
 * An `unhandled(value: never)` switch over any of them therefore stops compiling when the
 * backend adds a member, which is the only mechanism that keeps a new state from falling
 * through to whatever the previous branch happened to say.
 */
export type SourcedChangePage = components["schemas"]["SourcedChangePage"];
export type ChangePage = components["schemas"]["ChangePage"];
export type ChangeEntry = components["schemas"]["ChangeEntry"];
export type ChangeEvent = components["schemas"]["ChangeEvent"];
export type ChangePayload = ChangeEvent["payload"];
export type FeedPosition = components["schemas"]["FeedPosition"];
export type FeedContinuity = ChangeEntry["continuity"];
export type ChangeWindow = components["schemas"]["ChangeWindow"];
export type ChangeStreamFrame = components["schemas"]["ChangeStreamFrame"];
export type StreamOpened = components["schemas"]["StreamOpened"];
export type StreamChange = components["schemas"]["StreamChange"];
export type StreamHeartbeat = components["schemas"]["StreamHeartbeat"];
export type StreamClosed = components["schemas"]["StreamClosed"];
export type StreamOrigin = StreamOpened["origin"];
export type StreamCompleteness = StreamChange["completeness"];
export type StreamRead = StreamHeartbeat["read"];

/**
 * The four digest families — `GET /v1/digests`.
 *
 * Four SEPARATE types and no union over them, which mirrors the backend: they answer
 * different questions and a `{label, hash}` row is how that difference disappears into
 * one column headed "hash". There is deliberately no `Digest` alias here for a renderer
 * to reach for.
 */
export type SourcedDigestInventory = components["schemas"]["SourcedDigestInventory"];
export type DigestInventory = components["schemas"]["DigestInventory"];
export type ContentByteDigests = components["schemas"]["ContentByteDigests"];
export type RuleArtifactDigests = components["schemas"]["RuleArtifactDigests"];
export type RuleArtifactRegistration = components["schemas"]["RuleArtifactRegistration"];
export type ContentDerivedIdentity = components["schemas"]["ContentDerivedIdentity"];
export type ContentDerivedIdKind = components["schemas"]["ContentDerivedIdKind"];
export type StateFingerprints = components["schemas"]["StateFingerprints"];
export type ConfigurationFingerprint = StateFingerprints["configuration"];
export type GraphFingerprint = StateFingerprints["graph"];

/**
 * Build the client over the host's fetch.
 *
 * `host.fetch` — not the global — is the whole point. It closes over the admin token
 * (SPEC §15: UI memory only), applies the base URL and the timeout, and is the only route a
 * module has to the network. Passing the global `fetch` here would bypass authentication and
 * the limits in one line, so there is deliberately no overload that allows it.
 */
export function spineClient(host: ModuleHost): SpineClient {
  return createClient<paths>({ fetch: host.fetch });
}

/**
 * Compile-time proof that the paths this module names exist in the generated schema.
 *
 * `satisfies` rather than a runtime check: a path that the spine does not serve becomes a
 * TYPE ERROR at build time, which is the drift the generated client exists to catch. Add a
 * row here when this module starts owning an endpoint, and the compiler refuses if the
 * backend has not shipped it.
 *
 * ADR-0015 §7's shell carve-out keeps `/health/*` and `/v1/projection-status` with the shell;
 * **every other `/v1/` path belongs to a module**, and these four are the canonical read
 * surface this module owns. The graph slice, the fact inspector and the command routes are
 * still absent from the backend, so they are absent here — listing a path the spine does not
 * serve would not compile, which is exactly the drift guard this clause exists for.
 */
export const OWNED_PATHS = [
  "/v1/seats",
  "/v1/seats/{seat_id}",
  "/v1/officials",
  "/v1/organizations",
  "/v1/organizations/{organization_id}",
  "/v1/findings",
  "/v1/changes",
  "/v1/digests",
] as const satisfies readonly (keyof paths)[];

/**
 * The change stream's websocket channel. NOT in `OWNED_PATHS`, and it cannot be.
 *
 * `satisfies readonly (keyof paths)[]` is the drift guard above, and `paths` comes from
 * OpenAPI, which has no concept of a channel — so a websocket path is not a `keyof paths`
 * and never will be. Listing it there would not compile.
 *
 * What DOES guard this string is the pair it belongs to: the channel is `/v1/changes` plus
 * `/stream`, and `/v1/changes` is checked against the schema one line above. A backend
 * that removed the REST endpoint — the only honest reason the socket would move — breaks
 * the build there.
 *
 * Declared here rather than in the data layer because `src/api/` is the module's single
 * seam onto the spine's URL space (ADR-0015 §7 rule R5), and because the shell may not
 * contain a `/v1/` literal at all: `make check` greps `packages/web/src` for exactly
 * that. The host supplies the origin; this supplies the path.
 */
export const CHANGE_STREAM_PATH = "/v1/changes/stream" as const;
