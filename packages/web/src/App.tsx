/**
 * Scaffold shell for the institutional state explorer (ADR-0007).
 *
 * What this renders is deliberately a HEALTH AND REVISION panel rather than a fake
 * graph, because the one thing ADR-0007 insists on is that the UI never implies
 * knowledge it does not have. A canvas full of placeholder nodes would be exactly
 * the "mock-data screenshot" the spec warns against.
 *
 * The two-store, two-revision reality is visible from the first commit:
 *
 *   graph canvas  -> Neo4j projection        at projection_revision
 *   state panel   -> PostgreSQL (canonical)  at authoritative_revision
 *
 * SPEC §13.1 requires both revisions labelled whenever they can differ, and forbids
 * mixing them into one apparently-single-revision result.
 */

import { useEffect, useState } from "react";

type Probe = { ok?: boolean; available?: boolean; error?: string };
type Ready = { status: string; postgres: Probe };
type Graph = { graph: Probe & { projection_state?: string } };
type Projection = {
  dataset_id: string;
  authoritative_revision: number | null;
  projection_revision: number | null;
  projection_state: string;
  detail?: string;
};

async function getJson<T>(path: string): Promise<T | { __error: string }> {
  try {
    const res = await fetch(path);
    return (await res.json()) as T;
  } catch (e) {
    return { __error: e instanceof Error ? e.message : String(e) };
  }
}

export function App() {
  const [ready, setReady] = useState<Ready | { __error: string } | null>(null);
  const [graph, setGraph] = useState<Graph | { __error: string } | null>(null);
  const [proj, setProj] = useState<Projection | { __error: string } | null>(null);

  useEffect(() => {
    const poll = () => {
      void getJson<Ready>("/health/ready").then(setReady);
      void getJson<Graph>("/health/graph").then(setGraph);
      void getJson<Projection>("/v1/projection-status").then(setProj);
    };
    poll();
    const t = setInterval(poll, 5000);
    return () => clearInterval(t);
  }, []);

  const pgOk = ready && !("__error" in ready) && ready.postgres?.ok === true;
  const graphOk = graph && !("__error" in graph) && graph.graph?.available === true;

  return (
    <main style={S.page}>
      <header style={S.header}>
        <h1 style={S.h1}>gov-os · Catalyst Spine</h1>
        <p style={S.sub}>
          Evidence-backed institutional map. PostgreSQL is authoritative; Neo4j is a
          disposable projection.
        </p>
      </header>

      <section style={S.grid}>
        <Card
          title="PostgreSQL — authoritative"
          state={pgOk ? "ok" : "down"}
          detail={
            pgOk
              ? "Canonical reads and commands available."
              : "Unavailable — mutations are refused without a receipt (SPEC §15)."
          }
        />
        <Card
          title="Neo4j — projection"
          state={graphOk ? "ok" : "down"}
          detail={
            graphOk
              ? "Graph canvas available."
              : "Unavailable. Search, inspection and commands keep working; the canvas shows unavailable rather than substituting fake edges."
          }
        />
      </section>

      <section style={S.panel}>
        <h2 style={S.h2}>Revisions</h2>
        {proj && !("__error" in proj) ? (
          <dl style={S.dl}>
            <Row k="dataset" v={proj.dataset_id} />
            <Row k="authoritative_revision" v={fmt(proj.authoritative_revision)} />
            <Row k="projection_revision" v={fmt(proj.projection_revision)} />
            <Row k="projection_state" v={proj.projection_state} />
          </dl>
        ) : (
          <p style={S.muted}>API not reachable yet.</p>
        )}
        <p style={S.note}>
          These are storage revisions, not institutional dates. A saved-but-unprojected
          update is <em>pending graph visibility</em>, never a pending institutional
          action (SPEC §6.3).
        </p>
      </section>

      <section style={S.panel}>
        <h2 style={S.h2}>Not built yet</h2>
        <ul style={S.ul}>
          <li>Eight named views, search, bounded expansion — Milestone C</li>
          <li>Entity / seat / fact inspectors with evidence — Milestone C</li>
          <li>Per-institution state panel: occupancy, conflicts, coverage, freshness — ADR-0007</li>
          <li>Manual occupant editor — Milestone D</li>
        </ul>
        <p style={S.note}>
          Deliberately empty rather than mocked. An unresearched seat must read{" "}
          <strong>unknown</strong>, never vacant — and a placeholder graph is the one
          thing the acceptance gate explicitly does not accept.
        </p>
      </section>
    </main>
  );
}

const fmt = (n: number | null) => (n === null ? "—" : String(n));

function Row({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt style={S.dt}>{k}</dt>
      <dd style={S.dd}>{v}</dd>
    </>
  );
}

function Card({ title, state, detail }: { title: string; state: "ok" | "down"; detail: string }) {
  const ok = state === "ok";
  return (
    <div style={{ ...S.card, borderLeft: `3px solid ${ok ? "#2f9e5f" : "#b4553f"}` }}>
      <div style={S.cardHead}>
        {/* Status is never conveyed by colour alone (SPEC §13.3) — the glyph and
            the word carry it too. */}
        <span aria-hidden>{ok ? "●" : "○"}</span>
        <strong>{title}</strong>
        <span style={S.badge}>{ok ? "available" : "unavailable"}</span>
      </div>
      <p style={S.muted}>{detail}</p>
    </div>
  );
}

const S: Record<string, React.CSSProperties> = {
  page: {
    fontFamily: "ui-sans-serif, system-ui, -apple-system, sans-serif",
    maxWidth: 820,
    margin: "0 auto",
    padding: "2.5rem 1.5rem 4rem",
    color: "#1c1c1f",
    lineHeight: 1.5,
  },
  header: { marginBottom: "2rem" },
  h1: { fontSize: "1.5rem", margin: "0 0 .35rem", letterSpacing: "-0.01em" },
  h2: { fontSize: ".95rem", margin: "0 0 .75rem", textTransform: "uppercase", letterSpacing: ".06em", color: "#6b6b73" },
  sub: { margin: 0, color: "#6b6b73", fontSize: ".92rem" },
  grid: { display: "grid", gap: "1rem", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", marginBottom: "2rem" },
  card: { background: "#fafafa", borderRadius: 6, padding: "1rem 1.1rem" },
  cardHead: { display: "flex", alignItems: "center", gap: ".5rem", marginBottom: ".4rem", fontSize: ".92rem" },
  badge: { marginLeft: "auto", fontSize: ".72rem", color: "#6b6b73", textTransform: "uppercase", letterSpacing: ".05em" },
  panel: { background: "#fafafa", borderRadius: 6, padding: "1.1rem 1.2rem", marginBottom: "1.25rem" },
  dl: { display: "grid", gridTemplateColumns: "auto 1fr", gap: ".3rem 1rem", margin: 0, fontSize: ".88rem" },
  dt: { color: "#6b6b73", fontFamily: "ui-monospace, monospace" },
  dd: { margin: 0, fontFamily: "ui-monospace, monospace" },
  ul: { margin: 0, paddingLeft: "1.1rem", fontSize: ".9rem", color: "#3c3c43" },
  muted: { margin: 0, color: "#6b6b73", fontSize: ".85rem" },
  note: { marginTop: ".9rem", marginBottom: 0, fontSize: ".8rem", color: "#6b6b73", borderTop: "1px solid #e8e8ea", paddingTop: ".7rem" },
};
