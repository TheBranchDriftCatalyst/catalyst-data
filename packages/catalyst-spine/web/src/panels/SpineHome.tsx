/**
 * The spine module's only route today.
 *
 * It states what the spine can and cannot answer, and it is deliberately NOT a mocked graph.
 * SPEC §13.3's acceptance gate does not accept a placeholder, and ADR-0007's honesty
 * constraints are explicit: an unresearched seat shows `unknown`, never vacant, and never an
 * invented name; counts and statuses are actual, with "no invented agent activity, no
 * synthetic research metrics".
 *
 * So this panel reports the real state of the surface — which endpoints exist, which do not —
 * rather than rendering an empty graph that reads as "nothing to see". Those are different
 * claims and the second one would be false.
 *
 * `src/panels/` may read `data/canonical/` only, never `data/graph/` (ADR-0015 §7's directory
 * table, enforced by dependency-cruiser R4). It currently reads neither, because the spine
 * serves no domain endpoint yet.
 */

import type { ModuleHost } from "@gov-os/web-contract";

import { OWNED_PATHS, type SpineClient } from "../api/client";

/** SPEC §13.1's seventeen routes, and which of them the spine actually serves. */
const SPEC_ROUTES: readonly { path: string; owner: "shell" | "module"; served: boolean }[] = [
  { path: "/health/live", owner: "shell", served: true },
  { path: "/health/ready", owner: "shell", served: true },
  { path: "/health/graph", owner: "shell", served: true },
  { path: "/v1/projection-status", owner: "shell", served: true },
  { path: "/v1/views", owner: "module", served: false },
  { path: "/v1/graph", owner: "module", served: false },
  { path: "/v1/entities", owner: "module", served: false },
  { path: "/v1/entities/{id}", owner: "module", served: false },
  { path: "/v1/facts/{id}", owner: "module", served: false },
  { path: "/v1/seats/{id}/occupancy", owner: "module", served: false },
  { path: "/v1/source-bindings", owner: "module", served: false },
  { path: "/v1/asset-bindings", owner: "module", served: false },
  { path: "/v1/configuration-snapshot", owner: "module", served: false },
  { path: "/v1/research-targets", owner: "module", served: false },
  { path: "/v1/changes", owner: "module", served: false },
  { path: "/v1/commands/preview", owner: "module", served: false },
  { path: "/v1/commands", owner: "module", served: false },
];

export function SpineHome({
  client: _client,
  host,
}: {
  client: SpineClient;
  host: ModuleHost;
}) {
  // `_client` is constructed and threaded but unused, and that is honest rather than dead:
  // the module owns no endpoint yet (`OWNED_PATHS` is empty), so there is nothing to call.
  // Keeping the wiring real means the first endpoint is a one-line change rather than a
  // retrofit of the whole seam.
  const pending = SPEC_ROUTES.filter((r) => r.owner === "module" && !r.served);
  const served = SPEC_ROUTES.filter((r) => r.served);

  return (
    <section>
      <h2 style={S.h2}>Institutional map</h2>
      <p style={S.lead}>
        The spine serves <strong>{served.length}</strong> of SPEC §13.1&apos;s{" "}
        {SPEC_ROUTES.length} routes. The institutional map needs{" "}
        <strong>{pending.length}</strong> that do not exist yet, so there is nothing to draw —
        and an empty canvas would read as &ldquo;nothing to see&rdquo;, which is a different
        and false claim.
      </p>

      <h3 style={S.h3}>This module owns no endpoint yet</h3>
      <p style={S.muted}>
        {OWNED_PATHS.length === 0
          ? "All four served routes are the shell's platform surface (ADR-0015 §7's carve-out). Every /v1/ domain path belongs to this module and none is implemented."
          : `Owned: ${OWNED_PATHS.join(", ")}`}
      </p>

      <h3 style={S.h3}>Awaiting a backend endpoint</h3>
      <ul style={S.ul}>
        {pending.map((r) => (
          <li key={r.path}>
            <code>{r.path}</code>
          </li>
        ))}
      </ul>

      <p style={S.note}>
        Dataset <code>{host.datasetId}</code>
        {host.isDemoDataset ? " — synthetic demo data" : ""}. This panel reports the actual
        surface rather than a projected one: SPEC §13.3 requires P0 metrics to be &ldquo;actual
        counts/statuses, not invented agent activity&rdquo;, and the same rule applies to
        reporting our own readiness.
      </p>
    </section>
  );
}

const S: Record<string, React.CSSProperties> = {
  h2: { fontSize: "1.1rem", margin: "0 0 .6rem" },
  h3: {
    fontSize: ".82rem",
    margin: "1.4rem 0 .5rem",
    textTransform: "uppercase",
    letterSpacing: ".06em",
    color: "#6b6b73",
  },
  lead: { margin: 0, fontSize: ".92rem", color: "#3c3c43" },
  muted: { margin: 0, color: "#6b6b73", fontSize: ".85rem" },
  ul: {
    margin: 0,
    paddingLeft: "1.1rem",
    fontSize: ".85rem",
    color: "#3c3c43",
    columns: 2,
  },
  note: {
    marginTop: "1.4rem",
    marginBottom: 0,
    fontSize: ".8rem",
    color: "#6b6b73",
    borderTop: "1px solid #e8e8ea",
    paddingTop: ".7rem",
  },
};
