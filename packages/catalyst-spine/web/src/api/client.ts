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

import type { paths } from "./schema";

/** The spine's API, typed from the committed schema. */
export type SpineClient = ReturnType<typeof createClient<paths>>;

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
 * The list is EMPTY, and that is the honest state. ADR-0015 §7's shell carve-out gives the
 * shell `/health/*` and `/v1/projection-status`; **every other `/v1/` path belongs to a
 * module**, and the spine serves none of them yet (SPEC §13.1 lists seventeen routes; four
 * exist, and all four are the shell's). So this module currently owns no endpoint — stated
 * as an empty list rather than left unsaid, because a reader needs to be able to tell
 * "nothing yet" from "nobody wrote it down".
 */
export const OWNED_PATHS = [] as const satisfies readonly (keyof paths)[];
