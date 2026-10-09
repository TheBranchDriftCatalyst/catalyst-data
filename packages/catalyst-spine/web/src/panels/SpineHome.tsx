/**
 * The institutional map — real rows from PostgreSQL, or an honest statement of why there are
 * none.
 *
 * `src/panels/` may read `data/canonical/` only, never `data/graph/` (ADR-0015 §7's directory
 * table). It reads the canonical layer and nothing else, which is also why nothing here knows
 * about projection lag: the state panel reads authoritative PostgreSQL and the shell reports
 * the graph separately, so the two revisions are never merged into one apparently-single
 * answer (SPEC §13.1).
 *
 * # THE THREE THINGS THIS COMPONENT MUST NOT DO, AND HOW EACH IS PREVENTED
 *
 * 1. **Render `unknown` as vacant.** `occupancyView` is an EXHAUSTIVE switch over the six
 *    members of the `SeatOccupancy` union with a `never` fallthrough, so a seventh status is a
 *    compile error rather than a silent default. There is no `default:` branch that could
 *    absorb one, and `unknown` has no occupant field to render as empty.
 *
 * 2. **Render an unevaluated exclusivity check as verified.** `exclusivityView` gives
 *    `not_evaluated` its own word — "not checked" — plus the server's reason as a tooltip and
 *    inline note. An evidence-backed claim shows its method and support, "not a misleading
 *    generic 'verified' badge" (ADR-0007).
 *
 * 3. **Turn a failed read into an empty table.** The data layer returns a discriminated
 *    `ReadResult`, and the three states — not yet read, read failed, read succeeded and is
 *    empty — are three different renders. Collapsing them tells an operator the government has
 *    no offices when the database is down.
 *
 * Status is never conveyed by colour alone (SPEC §13.3): every status carries a glyph and a
 * word, and the table is a real `<table>` with header cells and a caption so the non-graph
 * accessible view §13.3 requires exists from the start.
 *
 * NOTHING HERE INVENTS A ROW. There is no placeholder officeholder, no sample seat and no
 * demo count anywhere in this file. If the dataset is empty the panel says so and says which
 * kind of empty it is.
 */

import { Fragment, useCallback, useEffect, useState } from "react";
import { Link } from "react-router";

import type { ModuleHost } from "@gov-os/web-contract";

import {
  OWNED_PATHS,
  type Evidence,
  type Exclusivity,
  type FindingItem,
  type Official,
  type OrganizationDetail,
  type OrganizationEstablishment,
  type OrganizationSummary,
  type SeatCardinality,
  type SeatOccupancy,
  type SeatSummary,
  type SpineClient,
  type TenureEnd,
  type TenureFact,
  type TenureStart,
} from "../api/client";
import {
  readFindings,
  readOrganization,
  readOrganizations,
  readOfficials,
  readSeats,
  type Page,
  type ReadResult,
} from "../data/canonical/reads";
import type { CanonicalProvenance } from "../provenance";

/** Rows per table. Bounded because an unbounded first render is how a page becomes an outage. */
const PAGE_LIMIT = 25;

/**
 * Proof that a switch covered every member of a union.
 *
 * The parameter is `never`, so adding a status to the backend's discriminated union and
 * regenerating the client makes every call site below fail to compile. That is ADR-0015 §7's
 * requirement — "adding a status without handling it is a compile error" — and it is the only
 * mechanism that stops an unhandled status falling through to whatever the default branch
 * happened to say.
 */
function unhandled(value: never): never {
  throw new Error(`unhandled union member: ${JSON.stringify(value)}`);
}

// ── status presentation ───────────────────────────────────────────────────────

type StatusView = {
  glyph: string;
  word: string;
  /** What the status MEANS, in the words of the rule that produced it. */
  meaning: string;
};

function occupancyView(occupancy: SeatOccupancy): StatusView {
  switch (occupancy.status) {
    case "occupied":
      return {
        glyph: "●",
        word: "occupied",
        meaning: "A published tenure supports a current occupant on the effective date.",
      };
    case "reported_occupied":
      return {
        glyph: "◍",
        word: "reported occupied",
        meaning:
          "A dated observation names an occupant. An observation is not a tenure: it cannot establish when service began (SPEC §6.1).",
      };
    case "explicitly_vacant":
      return {
        glyph: "○",
        word: "vacant — sourced",
        meaning:
          "A published vacancy statement covers the effective date. Vacancy requires a supported statement, never the absence of an occupant (SPEC §6.2).",
      };
    case "unknown":
      return {
        glyph: "?",
        word: "unknown",
        meaning: occupancy.detail,
      };
    case "disputed":
      return {
        glyph: "⚠",
        word: "disputed",
        meaning: occupancy.detail,
      };
    case "inactive":
      return {
        glyph: "⊘",
        word: "inactive",
        meaning: occupancy.detail,
      };
    default:
      return unhandled(occupancy);
  }
}

function establishmentView(establishment: OrganizationEstablishment): StatusView {
  switch (establishment.state) {
    case "established":
      return {
        glyph: "\u25c6",
        word: "established",
        meaning: "an establishing instrument was retrieved for this organization.",
      };
    case "unestablished":
      return {
        glyph: "!",
        word: "NOT established",
        meaning: establishment.note,
      };
    default:
      return unhandled(establishment);
  }
}

function cardinalityView(cardinality: SeatCardinality): string {
  switch (cardinality.openness) {
    case "fixed":
      return `${cardinality.count} (fixed: ${cardinality.basis})`;
    case "fixed_basis_unretrieved":
      return `${cardinality.count} (instrument not retrieved)`;
    case "unknown":
      // No count is shown because none is served. The stored column defaults to 1 and that 1
      // means nothing (ADR-0016 §3).
      return "unknown — not sourced";
    default:
      return unhandled(cardinality);
  }
}

function startView(start: TenureStart): string {
  switch (start.kind) {
    case "dated":
      return start.on;
    case "open":
      return `— (${start.openness.replaceAll("_", " ")})`;
    default:
      return unhandled(start);
  }
}

function endView(end: TenureEnd): string {
  switch (end.kind) {
    case "dated":
      return end.on;
    case "open":
      // The reason is shown rather than hidden behind an em dash. "continues" and
      // "end_unknown" are different claims and only the first supports a current tenure.
      return `— (${end.openness.replaceAll("_", " ")})`;
    default:
      return unhandled(end);
  }
}

function exclusivityView(exclusivity: Exclusivity): StatusView {
  switch (exclusivity.state) {
    case "enforced_by_database":
      return {
        glyph: "◆",
        word: "exclusivity enforced by database",
        meaning: "A published tenure row exists and the exclusion constraint covers it.",
      };
    case "enforced_by_application":
      return {
        glyph: "◇",
        word: "exclusivity checked by application",
        meaning: "Checked under the dataset lock, because the database constraint cannot cover it.",
      };
    case "not_evaluated":
      return {
        glyph: "!",
        word: "exclusivity NOT CHECKED",
        meaning: exclusivity.note,
      };
    default:
      return unhandled(exclusivity);
  }
}

/**
 * Evidence, rendered so that the two ABSENCES cannot read as each other.
 *
 * THIS FUNCTION REPLACES `{fact.evidence.length} evidence record(s)`, and that expression is
 * the reason the union upstream exists. `evidence` was a list, so a fact whose support cites
 * no source and a fact whose support chain could not be resolved AT ALL both rendered as
 * "0 evidence record(s)" — which a reader takes as "this claim is unsupported". Nothing wrote
 * the derivation ledger, so the second case was EVERY published fact: 346 of them declaring
 * themselves unsupported while 1,340 evidence links sat in the same database. An absence
 * rendering as a finding, which is the failure this product exists to refuse.
 *
 * `unresolvable` therefore shows NO COUNT. There is no number that would be honest.
 */
function evidenceView(evidence: Evidence): StatusView {
  switch (evidence.resolution) {
    case "linked":
      return {
        glyph: "◆",
        word: `${evidence.records.length} evidence record${evidence.records.length === 1 ? "" : "s"}`,
        meaning: "Resolved through this fact's eligible support paths to its retrieved sources.",
      };
    case "none_linked":
      return {
        glyph: "◇",
        word: "no evidence linked",
        meaning: evidence.reason,
      };
    case "unresolvable":
      return {
        glyph: "!",
        word: "evidence NOT RESOLVABLE",
        meaning: evidence.reason,
      };
    default:
      return unhandled(evidence);
  }
}

function coverageWord(coverage: TenureFact["covers_effective_on"]): string {
  switch (coverage) {
    case "yes":
      return "covers today";
    case "no":
      return "does not cover today";
    case "unknown":
      return "coverage undetermined";
    default:
      return unhandled(coverage);
  }
}

// ── the panel ─────────────────────────────────────────────────────────────────

type Loaded<T> = ReadResult<T> | null;

export function SpineHome({ client, host }: { client: SpineClient; host: ModuleHost }) {
  const [seats, setSeats] = useState<Loaded<Page<SeatSummary>>>(null);
  const [officials, setOfficials] = useState<Loaded<Page<Official>>>(null);
  const [organizations, setOrganizations] = useState<Loaded<Page<OrganizationSummary>>>(null);
  const [findings, setFindings] = useState<Loaded<Page<FindingItem>>>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [roster, setRoster] = useState<Loaded<OrganizationDetail>>(null);

  const load = useCallback(() => {
    let cancelled = false;
    void readSeats(client, { limit: PAGE_LIMIT }).then((r) => !cancelled && setSeats(r));
    void readOfficials(client, { limit: PAGE_LIMIT }).then((r) => !cancelled && setOfficials(r));
    void readOrganizations(client, { limit: PAGE_LIMIT }).then(
      (r) => !cancelled && setOrganizations(r),
    );
    void readFindings(client, { limit: PAGE_LIMIT }).then((r) => !cancelled && setFindings(r));
    return () => {
      cancelled = true;
    };
  }, [client]);

  useEffect(load, [load]);

  // The roster is read ON DEMAND rather than with the list: 49 committees would otherwise
  // mean 49 detail requests for rosters nobody has asked to see.
  useEffect(() => {
    if (selected === null) {
      setRoster(null);
      return;
    }
    let cancelled = false;
    setRoster(null);
    void readOrganization(client, selected).then((r) => !cancelled && setRoster(r));
    return () => {
      cancelled = true;
    };
  }, [client, selected]);

  return (
    <section>
      <h2 style={S.h2}>Institutional map</h2>
      <p style={S.lead}>
        Offices and published officeholders, read from <strong>PostgreSQL</strong> — the
        authoritative store. Neo4j is a disposable projection and is not consulted here, so
        nothing below waits on graph lag (ADR-0001, ADR-0015 §7).
      </p>
      <p style={S.crossLink}>
        What the spine <em>knows</em> is here. What it has <em>done</em> — the ordered
        record of every announced change, and what the digests behind it mean — is at{" "}
        <Link to="changes" style={S.link}>
          Change stream →
        </Link>
      </p>

      <Provenance result={seats} host={host} />

      <h3 style={S.h3}>Offices</h3>
      <Resulting
        result={seats}
        empty="This dataset contains no seat rows. That is an absence of data, not a finding that the government has no offices."
      >
        {(page) => <SeatTable page={page} />}
      </Resulting>

      <h3 style={S.h3}>Published officeholders</h3>
      <Resulting
        result={officials}
        empty="No person has a published OCCUPIES fact in this dataset. People named only by a roster observation are deliberately absent: an observation cannot establish a tenure (SPEC §6.1)."
      >
        {(page) => <OfficialTable page={page} />}
      </Resulting>

      <h3 style={S.h3}>Organizations</h3>
      <Resulting
        result={organizations}
        empty="This dataset contains no organization rows. That is an absence of data, not a finding that no such bodies exist."
      >
        {(page) => (
          <OrganizationTable
            page={page}
            selected={selected}
            onSelect={(id) => setSelected((current) => (current === id ? null : id))}
            roster={roster}
          />
        )}
      </Resulting>

      <h3 style={S.h3}>Review queue — oldest outstanding first</h3>
      <Resulting
        result={findings}
        empty="Nothing is outstanding. The findings table is a current-state projection, so an empty queue means no finding is being re-derived — not that no pass has ever found one."
      >
        {(page) => <FindingTable page={page} />}
      </Resulting>

      <p style={S.note}>
        {/* One `<code>` per path. A `join` of markup would render the tags as TEXT — JSX
            escapes strings, which is the correct default and was caught in the browser. */}
        This module owns{" "}
        {OWNED_PATHS.map((path, index) => (
          <span key={path}>
            {index > 0 ? ", " : ""}
            <code>{path}</code>
          </span>
        ))}
        . The graph slice, the fact inspector and the command routes are not implemented, so
        they are absent rather than stubbed — an empty canvas would read as &ldquo;nothing to
        see&rdquo;, which is a different and false claim.
      </p>
    </section>
  );
}

/**
 * THREE STATES, NEVER TWO. `null` is "not yet read", a failure is "we could not look", and a
 * successful read with no rows is "we looked and there is nothing". Collapsing the first two
 * into the third is how a database outage renders as a government with no offices.
 */
function Resulting<T extends { items: readonly unknown[] }>({
  result,
  empty,
  children,
}: {
  result: Loaded<T>;
  empty: string;
  children: (value: T) => React.ReactNode;
}) {
  if (result === null) return <p style={S.muted}>Reading…</p>;
  if (!result.ok) {
    return (
      <p style={S.error} role="alert">
        <span aria-hidden>⊘ </span>
        Canonical read failed
        {result.status === null ? " (no response)" : ` (HTTP ${result.status})`}:{" "}
        {result.reason}. Nothing is displayed, because an empty table would claim this dataset
        holds no rows.
      </p>
    );
  }
  if (result.value.data.items.length === 0) return <p style={S.muted}>{empty}</p>;
  return <>{children(result.value.data)}</>;
}

/**
 * The labelled revision ADR-0007 requires of every canonical read.
 *
 * A NULL `authoritative_revision` is shown as `—` with its own sentence, because "no dataset
 * row was read" and "revision 0" are different states and the second would make an
 * uninitialised deployment look like a freshly seeded one.
 */
function Provenance({
  result,
  host,
}: {
  result: Loaded<{ items: readonly unknown[] }>;
  host: ModuleHost;
}) {
  const provenance: CanonicalProvenance | null = result && result.ok ? result.value.provenance : null;
  return (
    <div style={S.provenance}>
      <dl style={S.dl}>
        <dt style={S.dt}>store</dt>
        <dd style={S.dd}>{provenance ? provenance.store : "—"}</dd>
        <dt style={S.dt}>dataset</dt>
        <dd style={S.dd}>{provenance?.dataset_id ?? (host.datasetId || "—")}</dd>
        <dt style={S.dt}>dataset_epoch</dt>
        <dd style={S.dd}>{provenance?.dataset_epoch ?? "—"}</dd>
        <dt style={S.dt}>authoritative_revision</dt>
        <dd style={S.dd}>{provenance?.authoritative_revision ?? "—"}</dd>
        <dt style={S.dt}>effective_on</dt>
        <dd style={S.dd}>{provenance?.effective_on ?? "—"}</dd>
      </dl>
      {provenance && provenance.authoritative_revision === null ? (
        <p style={S.muted}>
          No <code>dataset_state</code> row was read, so there is no authoritative revision.
          That is <strong>unknown</strong>, not revision 0 — this deployment may be migrated
          but never seeded.
        </p>
      ) : null}
      {host.isDemoDataset ? (
        <p style={S.muted}>
          This is the synthetic demo dataset. Every row below is demo data (SPEC §13.3).
        </p>
      ) : null}
    </div>
  );
}

function SeatTable({ page }: { page: Page<SeatSummary> }) {
  return (
    <>
      <table style={S.table}>
        <caption style={S.caption}>
          {page.returned} office{page.returned === 1 ? "" : "s"}, each with the occupancy status
          its published facts support.
        </caption>
        <thead>
          <tr>
            <th style={S.th} scope="col">
              Office
            </th>
            <th style={S.th} scope="col">
              Lifecycle
            </th>
            <th style={S.th} scope="col">
              Seats
            </th>
            <th style={S.th} scope="col">
              Occupancy
            </th>
            <th style={S.th} scope="col">
              Freshness
            </th>
          </tr>
        </thead>
        <tbody>
          {page.items.map((seat) => {
            const status = occupancyView(seat.occupancy);
            return (
              <tr key={seat.seat_id}>
                <td style={S.td}>
                  {seat.canonical_name}
                  <div style={S.sub}>
                    <code>{seat.seat_id}</code>
                  </div>
                  <div style={S.sub}>selection: {seat.selection_method}</div>
                </td>
                <td style={S.td}>{seat.lifecycle_status}</td>
                <td style={S.td}>{cardinalityView(seat.cardinality)}</td>
                <td style={S.td}>
                  <span aria-hidden>{status.glyph} </span>
                  <strong>{status.word}</strong>
                  <div style={S.sub}>{status.meaning}</div>
                  <Occupancy occupancy={seat.occupancy} />
                </td>
                <td style={S.td}>
                  {seat.freshness}
                  <div style={S.sub}>{seat.freshness_note}</div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {page.next_cursor ? (
        <p style={S.muted}>
          More offices exist beyond this page of {page.limit}. Paging is cursor-bound to the
          dataset epoch; a snapshot change restarts it rather than merging pages.
        </p>
      ) : null}
    </>
  );
}

/**
 * The per-status detail. An EXHAUSTIVE switch, so a new status cannot fall through into a
 * branch that renders an occupant list that is not there.
 */
function Occupancy({ occupancy }: { occupancy: SeatOccupancy }) {
  switch (occupancy.status) {
    case "occupied":
      return <Tenures tenures={occupancy.occupants} />;
    case "disputed":
      return (
        <>
          <Tenures tenures={occupancy.occupants} />
          {occupancy.sourced_vacancies.length > 0 ? (
            <div style={S.sub}>
              {occupancy.sourced_vacancies.length} published vacancy statement(s) cover the same
              date and are kept with their evidence rather than resolved (SPEC §5.5).
            </div>
          ) : null}
        </>
      );
    case "reported_occupied":
      return (
        <ul style={S.ul}>
          {occupancy.observations.map((observation) => (
            <li key={observation.fact_id}>
              {observation.person_name} — <strong>observed on {observation.observed_on}</strong>,
              not a tenure
            </li>
          ))}
        </ul>
      );
    case "explicitly_vacant":
      return (
        <ul style={S.ul}>
          {occupancy.sourced_by.map((statement) => (
            <li key={statement.fact_id}>
              sourced by <code>{statement.fact_id}</code> — {coverageWord(statement.covers_effective_on)},{" "}
              <span title={evidenceView(statement.evidence).meaning}>
                <span aria-hidden>{evidenceView(statement.evidence).glyph} </span>
                {evidenceView(statement.evidence).word}
              </span>
            </li>
          ))}
        </ul>
      );
    case "unknown":
      // Prior tenures are shown WITHOUT the status claiming anything about today. An empty
      // list here is the honest render of "nothing has ever been published about this office".
      return occupancy.prior_tenures && occupancy.prior_tenures.length > 0 ? (
        <>
          <div style={S.sub}>Prior published tenures, none establishing a current occupant:</div>
          <Tenures tenures={occupancy.prior_tenures} />
        </>
      ) : null;
    case "inactive":
      return null;
    default:
      return unhandled(occupancy);
  }
}

function Tenures({ tenures }: { tenures: readonly TenureFact[] }) {
  return (
    <ul style={S.ul}>
      {tenures.map((tenure) => {
        const exclusivity = exclusivityView(tenure.exclusivity);
        const evidence = evidenceView(tenure.evidence);
        return (
          <li key={tenure.publication_id}>
            {tenure.person_name} — capacity{" "}
            <strong>{tenure.capacity ?? "not recorded"}</strong>, {startView(tenure.start)} →{" "}
            {endView(tenure.end)}, {coverageWord(tenure.covers_effective_on)}
            <div style={S.sub} title={exclusivity.meaning}>
              <span aria-hidden>{exclusivity.glyph} </span>
              {exclusivity.word} — {exclusivity.meaning}
            </div>
            <div style={S.sub} title={evidence.meaning}>
              <span aria-hidden>{evidence.glyph} </span>
              {evidence.word} · <code>{tenure.fact_id}</code>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function OfficialTable({ page }: { page: Page<Official> }) {
  return (
    <table style={S.table}>
      <caption style={S.caption}>
        {page.returned} person/people with at least one published OCCUPIES fact.
      </caption>
      <thead>
        <tr>
          <th style={S.th} scope="col">
            Person
          </th>
          <th style={S.th} scope="col">
            Published holdings
          </th>
        </tr>
      </thead>
      <tbody>
        {page.items.map((official) => (
          <tr key={official.person_id}>
            <td style={S.td}>
              {official.person_name}
              <div style={S.sub}>
                <code>{official.person_id}</code>
              </div>
            </td>
            <td style={S.td}>
              <ul style={S.ul}>
                {official.holdings.map((holding) => {
                  const exclusivity = exclusivityView(holding.exclusivity);
                  return (
                    <li key={holding.publication_id}>
                      {holding.seat_name} — {holding.capacity ?? "capacity not recorded"},{" "}
                      {startView(holding.start)} → {endView(holding.end)},{" "}
                      {coverageWord(holding.covers_effective_on)}
                      <div style={S.sub}>
                        <span aria-hidden>{exclusivity.glyph} </span>
                        {exclusivity.word}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function OrganizationTable({
  page,
  selected,
  onSelect,
  roster,
}: {
  page: Page<OrganizationSummary>;
  selected: string | null;
  onSelect: (organizationId: string) => void;
  roster: Loaded<OrganizationDetail>;
}) {
  return (
    <table style={S.table}>
      <caption style={S.caption}>
        {page.returned} organization(s). Select one to read the memberships observed for it.
        The count is of OBSERVATIONS held, not of members — no source retrieved so far states
        a body&rsquo;s full roster.
      </caption>
      <thead>
        <tr>
          <th style={S.th} scope="col">
            Organization
          </th>
          <th style={S.th} scope="col">
            Establishment
          </th>
          <th style={S.th} scope="col">
            Memberships observed
          </th>
        </tr>
      </thead>
      <tbody>
        {page.items.map((organization) => {
          const establishment = establishmentView(organization.establishment);
          const open = selected === organization.organization_id;
          return (
            <Fragment key={organization.organization_id}>
              <tr>
                <td style={S.td}>
                  <button
                    type="button"
                    style={S.disclose}
                    aria-expanded={open}
                    onClick={() => onSelect(organization.organization_id)}
                  >
                    <span aria-hidden>{open ? "\u25be" : "\u25b8"} </span>
                    {organization.canonical_name}
                  </button>
                  <div style={S.sub}>
                    <code>{organization.organization_id}</code>
                  </div>
                </td>
                <td style={S.td}>
                  <span aria-hidden>{establishment.glyph} </span>
                  {establishment.word}
                  <div style={S.sub}>{establishment.meaning}</div>
                </td>
                <td style={S.td}>
                  {organization.observed_member_count}
                  <div style={S.sub}>observed, not the roster size</div>
                </td>
              </tr>
              {open ? (
                <tr>
                  <td style={S.td} colSpan={3}>
                    <Roster result={roster} />
                  </td>
                </tr>
              ) : null}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

/**
 * The memberships observed for one body. THREE STATES, as everywhere else: reading, a read
 * that failed, and a read that succeeded with nothing. A spinner that never resolves and an
 * empty roster are different claims.
 */
function Roster({ result }: { result: Loaded<OrganizationDetail> }) {
  if (result === null) return <p style={S.sub}>Reading the roster\u2026</p>;
  if (!result.ok) {
    return (
      <p style={S.sub}>
        {"\u2298"} Could not read this roster
        {result.status === null ? "" : ` (HTTP ${result.status})`}: {result.reason}. Nothing is
        listed, because an empty list would claim the body has no observed members.
      </p>
    );
  }
  const detail = result.value.data;
  if (detail.reported_members.length === 0) {
    return (
      <p style={S.sub}>
        No membership is published for this body. That is an absence of published facts, not a
        finding that nobody serves on it.
      </p>
    );
  }
  return (
    <ul style={S.ul}>
      {detail.reported_members.map((member) => (
        <li key={member.fact_id}>
          {member.person_name}{" "}
          <span style={S.sub}>
            reported {member.observed_on} {"\u00b7"}{" "}
            <span title={evidenceView(member.evidence).meaning}>
              <span aria-hidden>{evidenceView(member.evidence).glyph} </span>
              {evidenceView(member.evidence).word}
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

function FindingTable({ page }: { page: Page<FindingItem> }) {
  return (
    <table style={S.table}>
      <caption style={S.caption}>
        {page.returned} outstanding finding(s), ordered by the revision each was first seen at.
      </caption>
      <thead>
        <tr>
          <th style={S.th} scope="col">
            Kind
          </th>
          <th style={S.th} scope="col">
            Age
          </th>
          <th style={S.th} scope="col">
            Assertion
          </th>
          <th style={S.th} scope="col">
            Detail
          </th>
        </tr>
      </thead>
      <tbody>
        {page.items.map((finding) => (
          <tr key={finding.finding_id}>
            <td style={S.td}>{finding.kind}</td>
            <td style={S.td}>
              {/* NULL, not 0, when the authoritative revision is unknown: an uncomputable age
                  must not read as "raised by the command you just ran". */}
              {finding.age_in_revisions === null || finding.age_in_revisions === undefined
                ? "unknown"
                : `${finding.age_in_revisions} revision${finding.age_in_revisions === 1 ? "" : "s"}`}
              <div style={S.sub}>first seen at revision {finding.first_seen_revision}</div>
            </td>
            <td style={S.td}>
              <code>{finding.assertion_id}</code>
            </td>
            <td style={S.td}>{finding.detail}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const S: Record<string, React.CSSProperties> = {
  h2: { fontSize: "1.1rem", margin: "0 0 .6rem" },
  h3: {
    fontSize: ".82rem",
    margin: "1.6rem 0 .5rem",
    textTransform: "uppercase",
    letterSpacing: ".06em",
    color: "#6b6b73",
  },
  lead: { margin: 0, fontSize: ".92rem", color: "#3c3c43" },
  muted: { margin: ".2rem 0 0", color: "#6b6b73", fontSize: ".85rem" },
  error: { margin: ".2rem 0 0", color: "#8a3d2b", fontSize: ".85rem" },
  sub: { color: "#6b6b73", fontSize: ".76rem", marginTop: ".15rem" },
  disclose: {
    background: "none",
    border: "none",
    padding: 0,
    font: "inherit",
    color: "inherit",
    cursor: "pointer",
    textAlign: "left" as const,
    textDecoration: "underline dotted",
  },
  ul: { margin: ".35rem 0 0", paddingLeft: "1.1rem", fontSize: ".8rem" },
  provenance: {
    background: "#f4f4f6",
    borderRadius: 6,
    padding: ".8rem 1rem",
    marginTop: "1rem",
    fontSize: ".82rem",
  },
  dl: {
    display: "grid",
    gridTemplateColumns: "auto 1fr",
    gap: ".25rem .9rem",
    margin: 0,
  },
  dt: { color: "#6b6b73", fontFamily: "ui-monospace, monospace" },
  dd: { margin: 0, fontFamily: "ui-monospace, monospace" },
  table: {
    width: "100%",
    borderCollapse: "collapse",
    fontSize: ".84rem",
    textAlign: "left",
  },
  caption: {
    captionSide: "bottom",
    textAlign: "left",
    color: "#6b6b73",
    fontSize: ".76rem",
    paddingTop: ".45rem",
  },
  th: {
    borderBottom: "1px solid #d6d6da",
    padding: ".35rem .5rem",
    fontSize: ".74rem",
    textTransform: "uppercase",
    letterSpacing: ".05em",
    color: "#6b6b73",
  },
  td: {
    borderBottom: "1px solid #e8e8ea",
    padding: ".45rem .5rem",
    verticalAlign: "top",
  },
  link: { color: "#3c3c43" },
  crossLink: { margin: "0 0 0.9rem", fontSize: ".8rem", color: "#6b6b73", lineHeight: 1.5 },
  note: {
    marginTop: "1.6rem",
    marginBottom: 0,
    fontSize: ".8rem",
    color: "#6b6b73",
    borderTop: "1px solid #e8e8ea",
    paddingTop: ".7rem",
  },
};
