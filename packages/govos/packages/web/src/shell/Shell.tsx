/**
 * The shell's chrome — ADR-0015 §1, §5, §7, §10.
 *
 * Owns: the admin token (in memory only), the platform status reads, the module registry's
 * instantiation, URL space, and the permanent SYNTHETIC DEMO DATA banner. Owns no domain
 * logic — every `/v1/` path other than `/v1/projection-status` belongs to a module.
 *
 * The honesty rules this file is responsible for (SPEC §13.3, ADR-0007):
 *   - status is never conveyed by COLOUR ALONE — a glyph and a word carry it too;
 *   - a read that FAILED is distinguished from a read that SUCCEEDED and reported a problem;
 *   - "unknown" renders as unknown, never as a value. An absent revision shows `—` and the
 *     lag line says it cannot be computed, rather than implying the graph is in sync;
 *   - if Neo4j is unavailable the canvas reports unavailable while search, inspection and
 *     commands keep working — never a substituted fake edge.
 */

import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BrowserRouter, useRoutes, type RouteObject } from "react-router";

import type { ModuleHost, WebModule } from "../../contract";
import { createHost } from "../platform/host";
import {
  isDemoDataset,
  isUnreachable,
  readPlatform,
  type GraphResponse,
  type ProjectionStatus,
  type Read,
  type ReadyResponse,
} from "../platform/status";
import { modules } from "../modules";

const POLL_MS = 5000;

export function Shell() {
  // THE TOKEN. React state, nowhere else. SPEC §15 permits UI memory and forbids embedding
  // in frontend assets; ADR-0015 §10 names localStorage, sessionStorage, cookies and
  // VITE_-prefixed variables as prohibited, the last because Vite inlines VITE_* into built
  // assets. A ref alongside the state so `createHost`'s callback reads the CURRENT value
  // without the host having to be rebuilt on every keystroke.
  const [token, setToken] = useState("");
  const tokenRef = useRef(token);
  tokenRef.current = token;
  const getToken = useCallback(() => tokenRef.current, []);

  const [ready, setReady] = useState<Read<ReadyResponse> | null>(null);
  const [graph, setGraph] = useState<Read<GraphResponse> | null>(null);
  const [projection, setProjection] = useState<Read<ProjectionStatus> | null>(null);

  const platformFetch = useMemo(() => createHost({ getToken, datasetId: "", isDemoDataset: false }).fetch, [getToken]);

  useEffect(() => {
    let cancelled = false;
    const poll = () => {
      void readPlatform<"/health/ready", ReadyResponse>("/health/ready", platformFetch).then(
        (r) => !cancelled && setReady(r),
      );
      void readPlatform<"/health/graph", GraphResponse>("/health/graph", platformFetch).then(
        (r) => !cancelled && setGraph(r),
      );
      void readPlatform<"/v1/projection-status", ProjectionStatus>(
        "/v1/projection-status",
        platformFetch,
      ).then((r) => !cancelled && setProjection(r));
    };
    poll();
    const timer = setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [platformFetch]);

  const datasetId =
    projection && !isUnreachable(projection) ? projection.dataset_id : null;

  // Built once per dataset identity. A module holds its host for its lifetime, so rebuilding
  // it on every poll would remount the whole module tree five times a second.
  const host = useMemo(
    () =>
      createHost({
        getToken,
        datasetId: datasetId ?? "",
        isDemoDataset: isDemoDataset(datasetId),
      }),
    [getToken, datasetId],
  );

  return (
    <BrowserRouter>
      <main style={S.page}>
        {isDemoDataset(datasetId) && (
          <div style={S.demoBanner} role="status">
            ⚠ SYNTHETIC DEMO DATA — not a record of the United States government
          </div>
        )}

        <header style={S.header}>
          <h1 style={S.h1}>gov-os · Catalyst Spine</h1>
          <p style={S.sub}>
            Evidence-backed institutional map. PostgreSQL is authoritative; Neo4j is a
            disposable projection.
          </p>
        </header>

        <PlatformStatus ready={ready} graph={graph} projection={projection} />

        <section style={S.panel}>
          <ModuleOutlet host={host} />
        </section>

        <TokenField token={token} onChange={setToken} />
      </main>
    </BrowserRouter>
  );
}

/**
 * Instantiate every registered module and mount it at the path the SHELL assigns.
 *
 * `lazy` per entry so a module is code-split out of the initial bundle. A module that fails
 * to load is REPORTED, never silently skipped — a missing module must not look like a module
 * with nothing in it.
 */
function ModuleOutlet({ host }: { host: ModuleHost }) {
  const [loaded, setLoaded] = useState<WebModule[] | null>(null);
  const [failures, setFailures] = useState<string[]>([]);

  useEffect(() => {
    let cancelled = false;
    void Promise.all(
      modules.map(async (entry) => {
        try {
          const mod = await entry.load();
          return { ok: true as const, module: mod.default(host), mountPath: entry.mountPath };
        } catch (error) {
          return {
            ok: false as const,
            reason: `${entry.mountPath}: ${error instanceof Error ? error.message : String(error)}`,
          };
        }
      }),
    ).then((results) => {
      if (cancelled) return;
      setLoaded(results.flatMap((r) => (r.ok ? [r.module] : [])));
      setFailures(results.flatMap((r) => (r.ok ? [] : [r.reason])));
    });
    return () => {
      cancelled = true;
    };
  }, [host]);

  const routes: RouteObject[] = useMemo(() => {
    if (!loaded) return [];
    return modules.flatMap((entry, index) => {
      const module = loaded[index];
      if (!module) return [];
      return [{ path: entry.mountPath, children: module.routes }];
    });
  }, [loaded]);

  const element = useRoutes(routes);

  if (failures.length > 0) {
    return (
      <p style={S.error} role="alert">
        {failures.length} UI module(s) failed to load: {failures.join("; ")}. The shell is
        reporting this rather than rendering an empty page, because a module that failed to
        load and a module with nothing in it look identical otherwise.
      </p>
    );
  }
  if (!loaded) return <p style={S.muted}>Loading modules…</p>;
  return <Suspense fallback={<p style={S.muted}>Loading…</p>}>{element}</Suspense>;
}

function PlatformStatus({
  ready,
  graph,
  projection,
}: {
  ready: Read<ReadyResponse> | null;
  graph: Read<GraphResponse> | null;
  projection: Read<ProjectionStatus> | null;
}) {
  // THREE states, not two. `null` is "not yet read", Unreachable is "API not reachable", and
  // a successful read may still report a dependency down. Collapsing the first two into
  // "down" told an operator to investigate the database when the API was the problem.
  const pg = ready === null ? "pending" : isUnreachable(ready) ? "unreachable" : ready.postgres.ok ? "ok" : "down";
  const gr = graph === null ? "pending" : isUnreachable(graph) ? "unreachable" : graph.graph.available ? "ok" : "down";

  return (
    <>
      <section style={S.grid}>
        <Card
          title="PostgreSQL — authoritative"
          state={pg}
          detail={
            pg === "ok"
              ? "Canonical reads and commands available."
              : pg === "pending"
                ? "Not yet probed."
                : pg === "unreachable"
                  ? `API not reachable: ${ready && isUnreachable(ready) ? ready.reason : ""}`
                  : `Unavailable — mutations are refused without a receipt (SPEC §15).${
                      ready && !isUnreachable(ready) && ready.postgres.host
                        ? ` Host: ${ready.postgres.host}`
                        : ""
                    }`
          }
        />
        <Card
          title="Neo4j — projection"
          state={gr}
          detail={
            gr === "ok"
              ? "Graph canvas available."
              : gr === "pending"
                ? "Not yet probed."
                : gr === "unreachable"
                  ? `API not reachable: ${graph && isUnreachable(graph) ? graph.reason : ""}`
                  : "Unavailable. Search, inspection and commands keep working; the canvas shows unavailable rather than substituting fake edges."
          }
        />
      </section>

      <section style={S.panel}>
        <h2 style={S.h2}>Revisions</h2>
        {projection && !isUnreachable(projection) ? (
          <>
            <dl style={S.dl}>
              <Row k="dataset" v={projection.dataset_id} />
              <Row k="dataset_epoch" v={fmt(projection.dataset_epoch)} />
              <Row k="authoritative_revision" v={fmt(projection.authoritative_revision)} />
              <Row k="projection_revision" v={fmt(projection.projection_revision)} />
              <Row k="projection_state" v={projection.projection_state} />
              <Row k="lag" v={fmt(projection.lag)} />
            </dl>
            {projection.lag === null || projection.lag === undefined ? (
              <p style={S.muted}>
                Graph lag cannot be computed — a revision is absent. That is{" "}
                <strong>unknown</strong>, not zero.
              </p>
            ) : null}
          </>
        ) : (
          <p style={S.muted}>
            {projection === null
              ? "Not yet read."
              : `API not reachable: ${isUnreachable(projection) ? projection.reason : ""}`}
          </p>
        )}
        <p style={S.note}>
          These are storage revisions, not institutional dates. A saved-but-unprojected update
          is <em>pending graph visibility</em>, never a pending institutional action
          (SPEC §6.3).
        </p>
      </section>
    </>
  );
}

/**
 * The token input. `type="password"` and `autoComplete="off"` so a browser password manager
 * does not offer to PERSIST it — which would reintroduce the storage SPEC §15 forbids by a
 * route the code does not control.
 */
function TokenField({ token, onChange }: { token: string; onChange: (v: string) => void }) {
  return (
    <section style={S.panel}>
      <h2 style={S.h2}>Admin token</h2>
      <input
        type="password"
        autoComplete="off"
        value={token}
        onChange={(e) => onChange(e.target.value)}
        placeholder="held in memory only"
        aria-label="Admin token"
        style={S.input}
      />
      <p style={S.note}>
        Held in memory for this tab only (SPEC §15). Never written to localStorage,
        sessionStorage, a cookie, or a build-time variable — reloading clears it, and that is
        the intended behaviour rather than a gap.
      </p>
    </section>
  );
}

const fmt = (v: string | number | null | undefined) =>
  v === null || v === undefined ? "—" : String(v);

function Row({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt style={S.dt}>{k}</dt>
      <dd style={S.dd}>{v}</dd>
    </>
  );
}

type CardState = "ok" | "down" | "unreachable" | "pending";

function Card({ title, state, detail }: { title: string; state: CardState; detail: string }) {
  // Status is never conveyed by colour alone (SPEC §13.3) — the glyph and the word carry it
  // too, and the four states are visually distinct without relying on hue.
  const glyph = { ok: "●", down: "○", unreachable: "⊘", pending: "◌" }[state];
  const word = { ok: "available", down: "unavailable", unreachable: "api unreachable", pending: "probing" }[state];
  const edge = { ok: "#2f9e5f", down: "#b4553f", unreachable: "#8a6d3b", pending: "#9b9ba3" }[state];
  return (
    <div style={{ ...S.card, borderLeft: `3px solid ${edge}` }}>
      <div style={S.cardHead}>
        <span aria-hidden>{glyph}</span>
        <strong>{title}</strong>
        <span style={S.badge}>{word}</span>
      </div>
      <p style={S.muted}>{detail}</p>
    </div>
  );
}

/** Lazily-loaded module boundary helper, kept so `lazy` is used rather than imported unused. */
export const lazyModule = lazy;

const S: Record<string, React.CSSProperties> = {
  page: {
    fontFamily: "ui-sans-serif, system-ui, -apple-system, sans-serif",
    maxWidth: 820,
    margin: "0 auto",
    padding: "2.5rem 1.5rem 4rem",
    color: "#1c1c1f",
    lineHeight: 1.5,
  },
  demoBanner: {
    background: "#fff4e5",
    border: "1px solid #e0b070",
    borderRadius: 6,
    padding: ".6rem .9rem",
    marginBottom: "1.5rem",
    fontSize: ".85rem",
    fontWeight: 600,
  },
  header: { marginBottom: "2rem" },
  h1: { fontSize: "1.5rem", margin: "0 0 .35rem", letterSpacing: "-0.01em" },
  h2: {
    fontSize: ".95rem",
    margin: "0 0 .75rem",
    textTransform: "uppercase",
    letterSpacing: ".06em",
    color: "#6b6b73",
  },
  sub: { margin: 0, color: "#6b6b73", fontSize: ".92rem" },
  grid: {
    display: "grid",
    gap: "1rem",
    gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
    marginBottom: "2rem",
  },
  card: { background: "#fafafa", borderRadius: 6, padding: "1rem 1.1rem" },
  cardHead: {
    display: "flex",
    alignItems: "center",
    gap: ".5rem",
    marginBottom: ".4rem",
    fontSize: ".92rem",
  },
  badge: {
    marginLeft: "auto",
    fontSize: ".72rem",
    color: "#6b6b73",
    textTransform: "uppercase",
    letterSpacing: ".05em",
  },
  panel: { background: "#fafafa", borderRadius: 6, padding: "1.1rem 1.2rem", marginBottom: "1.25rem" },
  dl: {
    display: "grid",
    gridTemplateColumns: "auto 1fr",
    gap: ".3rem 1rem",
    margin: "0 0 .8rem",
    fontSize: ".88rem",
  },
  dt: { color: "#6b6b73", fontFamily: "ui-monospace, monospace" },
  dd: { margin: 0, fontFamily: "ui-monospace, monospace" },
  muted: { margin: 0, color: "#6b6b73", fontSize: ".85rem" },
  error: { margin: 0, color: "#8a3d2b", fontSize: ".85rem" },
  input: {
    width: "100%",
    maxWidth: 360,
    padding: ".45rem .6rem",
    borderRadius: 4,
    border: "1px solid #d6d6da",
    fontFamily: "ui-monospace, monospace",
    fontSize: ".85rem",
  },
  note: {
    marginTop: ".9rem",
    marginBottom: 0,
    fontSize: ".8rem",
    color: "#6b6b73",
    borderTop: "1px solid #e8e8ea",
    paddingTop: ".7rem",
  },
};
