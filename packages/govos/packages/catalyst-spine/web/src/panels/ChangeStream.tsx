/**
 * The operational change stream, and what the spine's digests actually mean.
 *
 * A SIBLING PANEL RATHER THAN A SECTION OF `SpineHome`, for three reasons and not because
 * that file is long. It answers a different question — `SpineHome` shows what the spine
 * KNOWS, this shows what it DID and how either can be checked. It owns a socket
 * lifecycle, which has nothing in common with four parallel reads and would be the only
 * long-lived resource in a panel otherwise made of fetches. And its honesty rules are its
 * own: the three states `SpineHome` keeps apart are about a READ, while the five below are
 * about a CONNECTION, and conflating "the read failed" with "we stopped listening" in one
 * component's state is how they end up rendered the same way.
 *
 * # THIS IS NOT A FEED, AND THE DISTINCTION IS LOAD-BEARING
 *
 * PRODUCT.md §6's anti-roadmap refuses **a feed**: an engagement loop, notifications about
 * politicians, outrage metrics. What is rendered here is an OPERATIONAL CHANGE STREAM for
 * the reviewer and the operator — "revision 348 published 1 fact of kind X". Concretely,
 * and these are constraints on this file rather than aspirations:
 *
 *   * No person is named anywhere. The events carry identifiers only (SPEC §10.2 keeps
 *     display text out of the projection, and the producer puts none in the payload), and
 *     nothing here resolves a `fact_id` to a name to make a row read like news.
 *   * Nothing is ordered by importance, recency-weighted, or highlighted for attention.
 *     The order is the feed's own `(revision, event_index)`, which is the only order that
 *     makes the continuity claims mean anything.
 *   * The counts are operational and deliberately unglamorous: revisions that announced
 *     nothing, intervals that could not be accounted for, entries not shown. There is no
 *     total of "changes today" for anybody to screenshot.
 *
 * # THE FOUR THINGS THIS COMPONENT MUST NOT DO
 *
 * 1. **Render a revision gap as a tidy list.** `GapNotice` is an interstitial ROW, not a
 *    tooltip: a jump from 348 to 351 puts a visible break in the table saying which
 *    revisions were skipped and whether that silence is accounted for. The two readings
 *    get different words and different glyphs — ACCOUNTED silence is the normal case
 *    (eighteen of twenty-two predicates emit no event), a LOSS is an incident.
 *
 * 2. **Render a dropped connection as a quiet system.** `livenessView` is an exhaustive
 *    switch over five states and `listening` versus `unheard` is the pair that matters.
 *    The server publishes its heartbeat cadence; silence past it is reported as silence
 *    from the SERVER, with the number of seconds it has been silent.
 *
 * 3. **Imply a completeness nobody proved.** The origin statement is rendered before the
 *    entries, always, and says what this socket did NOT deliver. The retained-entry cap is
 *    stated when it bites. `completenessView` has no "fine" branch — the best available
 *    answer is "complete since the origin", and the origin is named.
 *
 * 4. **Flatten the four digest kinds into a hash column.** Four blocks, four shapes, four
 *    questions, and three required `false` literals saying which verification this read
 *    did NOT perform. A content-derived id is IDENTITY and not integrity, and that sentence
 *    is rendered next to it rather than left in a docstring.
 *
 * Status is never conveyed by colour alone (SPEC §13.3): every state carries a glyph and a
 * word. The tables are real `<table>`s with captions and header scopes.
 *
 * NOTHING HERE INVENTS A ROW. No sample event, no placeholder revision, no demo digest.
 */

import { Fragment, useCallback, useEffect, useState } from "react";
import { Link } from "react-router";

import type { ModuleHost } from "@gov-os/web-contract";

import {
  type ChangeEntry,
  type ChangePayload,
  type ConfigurationFingerprint,
  type ContentByteDigests,
  type ContentDerivedIdentity,
  type DigestInventory,
  type FeedContinuity,
  type FeedPosition,
  type GraphFingerprint,
  type RuleArtifactDigests,
  type SpineClient,
  type StreamCompleteness,
  type StreamOrigin,
  type StreamRead,
} from "../api/client";
import {
  BACKFILL,
  RETAINED_ENTRIES,
  useChangeStream,
  type ChangeStreamState,
  type Liveness,
} from "../data/canonical/changeStream";
import {
  readChanges,
  readDigests,
  type ChangeFeedPage,
  type ReadResult,
} from "../data/canonical/reads";
import type { CanonicalProvenance } from "../provenance";

/** Rows on the REST fallback page. Bounded, as everywhere: an unbounded read is an outage. */
const PAGE_LIMIT = 25;

/**
 * Proof that a switch covered every member of a union.
 *
 * The parameter is `never`, so a status added to the backend's union and regenerated into
 * `schema.d.ts` makes every call site below fail to compile — ADR-0015 §7's requirement,
 * and the only mechanism that stops an unhandled state falling through to whatever the
 * previous branch happened to say.
 */
function unhandled(value: never): never {
  throw new Error(`unhandled union member: ${JSON.stringify(value)}`);
}

type StatusView = { glyph: string; word: string; meaning: string };

type Loaded<T> = ReadResult<T> | null;

// ──────────────────────────────────────────────────────────────────────────────
// Views over the stream's unions
// ──────────────────────────────────────────────────────────────────────────────

/**
 * THE DROPPED-VERSUS-QUIET VIEW. Five states, and `listening` ≠ `unheard`.
 *
 * `listening` is a POSITIVE claim: the socket is open and the server spoke within the
 * cadence it promised, so "nothing is happening" is something the spine asserted rather
 * than something we inferred from silence. `unheard` is the opposite claim about the same
 * socket. A UI with "connected" and "disconnected" has to merge them, and merging them
 * means a dead connection renders as a calm government.
 */
function livenessView(value: Liveness): StatusView {
  switch (value.state) {
    case "connecting":
      return {
        glyph: "◌",
        word: "connecting",
        meaning:
          "The socket is open and the server's opening frame has not arrived. Nothing is " +
          "known about the feed yet — this is not an empty feed.",
      };
    case "failed":
      return {
        glyph: "⊘",
        word: "stream failed",
        meaning:
          `The connection could not be kept: ${value.reason} Nothing is known about ` +
          "changes after this point, which is different from there being none.",
      };
    case "closed":
      return {
        glyph: "◼",
        word: "closed by the server",
        meaning:
          `The spine closed the stream on purpose and said why: ${value.reason} This is ` +
          "an answer rather than a failure, and the interval is re-readable from " +
          "GET /v1/changes.",
      };
    case "listening":
      return {
        glyph: "●",
        word: "listening",
        meaning:
          `The server last spoke ${value.silentFor.toFixed(0)}s ago and promised to speak ` +
          `at least every ${value.heartbeatSeconds}s. Quiet here means the spine told us ` +
          "it has nothing new — not that we lost the connection.",
      };
    case "unheard":
      return {
        glyph: "⚠",
        word: "not heard from",
        meaning:
          `The socket is open but the server has said nothing for ${value.silentFor.toFixed(
            0,
          )}s, past the ${value.heartbeatSeconds}s cadence it promised. Treat this as a ` +
          "broken connection, NOT as a quiet system: changes may be committing unseen.",
      };
    default:
      return unhandled(value);
  }
}

/**
 * THE GAP VIEW. Three statuses, and the first two must never read alike.
 *
 * `revisions_without_events` is accounted silence and is the NORMAL case — most committed
 * revisions announce nothing, by decision. `undelivered` is an interval this stream cannot
 * account for. Giving the first the second's words would make the panel cry wolf
 * continuously; giving the second the first's words would hide a real hole.
 */
function continuityView(continuity: FeedContinuity): StatusView | null {
  switch (continuity.status) {
    case "contiguous":
      return null;
    case "revisions_without_events":
      return {
        glyph: "·",
        word:
          continuity.count === 1
            ? `revision ${continuity.from_revision} announced nothing`
            : `revisions ${continuity.from_revision}–${continuity.to_revision} announced nothing`,
        meaning:
          `${continuity.count} committed revision(s) hold no event. They are accounted ` +
          "for, not missing: most predicates map to no event type, so a revision that " +
          "changed published state without announcing it is the expected case.",
      };
    case "undelivered":
      return {
        glyph: "⚠",
        word: `unaccounted interval after revision ${continuity.after.revision}`,
        meaning:
          `Something between that position and this one was not delivered: ` +
          `${continuity.reason} Re-read the interval from GET /v1/changes.`,
      };
    default:
      return unhandled(continuity);
  }
}

/** Where the socket began, and — always — what it did not deliver. */
function originView(origin: StreamOrigin): string {
  switch (origin.origin) {
    case "live_head":
      return origin.starts_after === null
        ? `This socket requested ${origin.backfill_requested} event(s) behind the head and ` +
            "the window reached the beginning of the feed, so it has delivered every event " +
            "for this epoch."
        : `This socket began after ${positionText(origin.starts_after)}, ` +
            `${origin.backfill_requested} event(s) behind the head. Nothing at or before ` +
            "that position is delivered here.";
    case "resumed":
      return (
        `This socket resumed after ${positionText(origin.starts_after)}. Nothing at or ` +
        "before that position is delivered here."
      );
    default:
      return unhandled(origin);
  }
}

/** The socket's own completeness claim. There is no "all good" branch, by construction. */
function completenessView(completeness: StreamCompleteness): StatusView {
  switch (completeness.status) {
    case "complete_since_origin":
      return {
        glyph: "●",
        word: "complete since the origin",
        meaning:
          completeness.delivered_through === null
            ? "No event has been delivered yet. The claim covers nothing so far."
            : `Every event after the origin, up to ${positionText(
                completeness.delivered_through,
              )}, arrived on this socket. It says nothing about events before the origin, ` +
              "or about events committed since the last poll.",
      };
    case "incomplete":
      return {
        glyph: "⊗",
        word: "incomplete",
        meaning:
          `This socket is not a complete record and cannot become one. The record stopped ` +
          `being whole at ${positionText(completeness.first_discontinuity)}: ` +
          `${completeness.reason}`,
      };
    default:
      return unhandled(completeness);
  }
}

/** Whether the server's last poll of the table succeeded. Blind is not quiet. */
function readView(read: StreamRead): StatusView {
  switch (read.state) {
    case "ok":
      return {
        glyph: "●",
        word: "last poll read the feed",
        meaning:
          read.authoritative_revision === null
            ? "The poll succeeded and read no dataset_state row, so the committed revision " +
              "is unknown. Unknown, not revision 0."
            : `The poll succeeded. PostgreSQL's committed revision was ` +
              `${read.authoritative_revision} at that moment.`,
      };
    case "failed":
      return {
        glyph: "⊘",
        word: "last poll FAILED",
        meaning:
          `The stream is alive and blind, which is not the same as quiet: ${read.reason} ` +
          "No revision is reported, because a stale head rendered as a current one is " +
          "exactly the failure this state exists to prevent. Nothing is lost — the " +
          "cursor did not advance.",
      };
    default:
      return unhandled(read);
  }
}

/** What an event announced. Identifiers only — never resolved to a name. */
function payloadView(payload: ChangePayload): { summary: string; detail: string } {
  switch (payload.shape) {
    case "published_fact_change":
      return {
        summary: `${payload.change} · ${payload.predicate}`,
        detail:
          `fact ${short(payload.fact_id)} · publication ${short(payload.publication_id)} · ` +
          `subject ${payload.subject_id}` +
          (payload.publication_mode === null
            ? " · no publication mode (a withdrawal has none)"
            : ` · ${payload.publication_mode}`),
      };
    case "unrecognised":
      return {
        summary: "payload not readable",
        detail:
          `${payload.reason}` +
          (payload.payload_keys.length > 0
            ? ` Keys carried: ${payload.payload_keys.join(", ")}.`
            : " The envelope carried no keys."),
      };
    default:
      return unhandled(payload);
  }
}

function positionText(position: FeedPosition): string {
  return `revision ${position.revision}, event ${position.event_index}`;
}

/** A digest, shortened for display, with the full value available on hover and in the DOM. */
function short(value: string): string {
  const digest = value.slice(value.lastIndexOf(":") + 1);
  return digest.length > 16 ? `${digest.slice(0, 12)}…` : digest;
}

// ──────────────────────────────────────────────────────────────────────────────
// The panel
// ──────────────────────────────────────────────────────────────────────────────

export function ChangeStream({ client, host }: { client: SpineClient; host: ModuleHost }) {
  const { state, liveness, reconnect } = useChangeStream(host);
  const [digests, setDigests] = useState<Loaded<DigestInventory>>(null);
  const [fallback, setFallback] = useState<Loaded<ChangeFeedPage>>(null);

  useEffect(() => {
    let cancelled = false;
    void readDigests(client).then((result) => {
      if (!cancelled) setDigests(result);
    });
    return () => {
      cancelled = true;
    };
  }, [client]);

  // THE DEGRADATION PATH. When the socket is not delivering, the REST endpoint is read
  // instead — the stream falls back to the same feed rather than to silence, which is one
  // of the reasons the server polls a cursor rather than pushing notifications. Read ONLY
  // in that case: a healthy socket already has the events, and reading both would show the
  // same change twice with two different continuity claims.
  const degraded = liveness.state === "failed" || liveness.state === "closed";
  const loadFallback = useCallback(() => {
    if (!degraded) {
      setFallback(null);
      return undefined;
    }
    let cancelled = false;
    void readChanges(client, { limit: PAGE_LIMIT }).then((result) => {
      if (!cancelled) setFallback(result);
    });
    return () => {
      cancelled = true;
    };
  }, [client, degraded]);
  useEffect(loadFallback, [loadFallback]);

  const connection = livenessView(liveness);

  return (
    <section>
      <h2 style={S.h2}>Change stream</h2>
      <p style={S.lead}>
        What the spine has <em>done</em>, in the order it did it:{" "}
        <code>domain_events</code>, read. One entry per announced change, positioned by{" "}
        <code>(revision, event_index)</code> — the feed&rsquo;s own order and the only one
        its continuity claims mean anything in.
      </p>
      <p style={S.note}>
        This is an operational record for a reviewer and an operator, not a timeline. It
        names no person, ranks nothing by importance, and carries no total of activity:
        events hold identifiers only, and a change to the published map is not news about
        anybody.{" "}
        <Link to="" style={S.link}>
          ← Institutional map
        </Link>
      </p>

      <Badge view={connection} />

      <StreamHeader state={state} />

      <h3 style={S.h3}>Arriving now</h3>
      <EntryTable state={state} />

      {degraded ? (
        <>
          <h3 style={S.h3}>The feed from the beginning — the stream is not delivering</h3>
          <p style={S.note}>
            The socket is not carrying events, so this is <code>GET /v1/changes</code>{" "}
            instead: the first {PAGE_LIMIT} entries of the feed for this epoch, oldest
            first. It is the same record read a different way — not a continuation of what
            the socket delivered, and not the whole feed.
          </p>
          <FallbackTable result={fallback} />
          <p>
            <button type="button" style={S.button} onClick={reconnect}>
              Reconnect the stream
            </button>{" "}
            <span style={S.muted}>
              A new socket starts at a new origin. Nothing fills the interval between the
              two automatically — read it from <code>GET /v1/changes</code>.
            </span>
          </p>
        </>
      ) : null}

      <h3 style={S.h3}>Digests — four kinds, four questions</h3>
      <Digests result={digests} host={host} />
    </section>
  );
}

/** The origin, completeness and poll state — BEFORE the entries, always. */
function StreamHeader({ state }: { state: ChangeStreamState }) {
  const opened =
    state.connection.phase === "open"
      ? state.connection.opened
      : state.connection.phase === "closed"
        ? state.connection.opened
        : null;

  return (
    <div style={S.panel}>
      <dl style={S.dl}>
        <dt style={S.dt}>What this socket covers</dt>
        <dd style={S.dd}>
          {opened === null
            ? "Not yet declared — the opening frame has not arrived."
            : originView(opened.origin)}
          {opened !== null ? (
            <>
              {" "}
              Read the rest from <code>{opened.backfill_endpoint}</code>.
            </>
          ) : null}
        </dd>

        <dt style={S.dt}>Completeness</dt>
        <dd style={S.dd}>
          {state.completeness === null ? (
            <span style={S.muted}>
              Not yet claimed. No frame carrying a completeness statement has arrived.
            </span>
          ) : (
            <Inline view={completenessView(state.completeness)} />
          )}
        </dd>

        <dt style={S.dt}>Server&rsquo;s last poll</dt>
        <dd style={S.dd}>
          {state.read === null ? (
            <span style={S.muted}>
              No heartbeat yet. Until one arrives, nothing is known about whether the
              server can read the feed.
            </span>
          ) : (
            <Inline view={readView(state.read)} />
          )}
        </dd>

        <dt style={S.dt}>Delivered here</dt>
        <dd style={S.dd}>
          {state.entries.length} entr{state.entries.length === 1 ? "y" : "ies"} ·{" "}
          {state.silentRevisions} revision(s) that announced nothing ·{" "}
          {state.undelivered} unaccounted interval(s)
          {state.discarded > 0 ? (
            <>
              {" "}
              ·{" "}
              <strong>
                {state.discarded} older entr{state.discarded === 1 ? "y" : "ies"} dropped
              </strong>{" "}
              from this view (it retains {RETAINED_ENTRIES}); they are still in the feed.
            </>
          ) : null}
        </dd>

        <dt style={S.dt}>Backfill requested</dt>
        <dd style={S.dd}>
          {BACKFILL} event(s) behind the head, so this view is not blank on arrival. A
          backfilled entry is an ordinary delivery — the server starts one position
          further back so every entry&rsquo;s continuity is exact.
        </dd>
      </dl>
    </div>
  );
}

/**
 * The entries, newest first, WITH a visible break wherever the sequence jumps.
 *
 * Newest first is a display choice and the continuity still belongs to the feed's own
 * order, so each entry's notice is rendered BELOW it — between the entry and its
 * predecessor, which is where the interval it describes actually is.
 */
function EntryTable({ state }: { state: ChangeStreamState }) {
  if (state.entries.length === 0) {
    return (
      <p style={S.muted}>
        {state.connection.phase === "connecting"
          ? "Reading…"
          : state.connection.phase === "open"
            ? "No change has been delivered on this socket yet. The badge above says " +
              "whether that is because the spine reports nothing new, or because we are " +
              "no longer hearing from it."
            : "Nothing was delivered before the stream stopped. This is not a statement " +
              "that the feed is empty."}
      </p>
    );
  }

  return (
    <table style={S.table}>
      <caption style={S.caption}>
        Announced changes, newest first. Each row is one <code>domain_events</code> entry;
        a break between rows is a reported discontinuity, never an omission.
      </caption>
      <thead>
        <tr>
          <th scope="col" style={S.th}>
            Position
          </th>
          <th scope="col" style={S.th}>
            Event type
          </th>
          <th scope="col" style={S.th}>
            What it published
          </th>
          <th scope="col" style={S.th}>
            Committed
          </th>
        </tr>
      </thead>
      <tbody>
        {state.entries.map((entry) => (
          <Fragment key={entry.event.event_id}>
            <EntryRow entry={entry} />
            <GapNotice continuity={entry.continuity} />
          </Fragment>
        ))}
      </tbody>
    </table>
  );
}

function EntryRow({ entry }: { entry: ChangeEntry }) {
  const payload = payloadView(entry.event.payload);
  return (
    <tr>
      <td style={S.td}>
        <code>
          {entry.event.position.revision}.{entry.event.position.event_index}
        </code>
      </td>
      <td style={S.td}>
        <code>{entry.event.event_type}</code>
      </td>
      <td style={S.td}>
        {payload.summary}
        <div style={S.sub} title={payload.detail}>
          {payload.detail}
        </div>
      </td>
      <td style={S.td}>
        <span title={entry.event.created_at}>{entry.event.created_at.slice(0, 19)}Z</span>
      </td>
    </tr>
  );
}

/**
 * THE GAP, AS A VISIBLE ROW. Not a tooltip, not a badge, not a smoothed-over jump.
 *
 * A reader scanning revision numbers down a column should not have to notice that 349 and
 * 350 are missing. The break is drawn, named, and told which of the two things it is.
 */
function GapNotice({ continuity }: { continuity: FeedContinuity }) {
  const view = continuityView(continuity);
  if (view === null) return null;
  const loss = continuity.status === "undelivered";
  return (
    <tr>
      <td colSpan={4} style={loss ? S.gapLoss : S.gap} role={loss ? "alert" : undefined}>
        <span aria-hidden>{view.glyph} </span>
        <strong>{view.word}</strong> — {view.meaning}
      </td>
    </tr>
  );
}

/** The REST fallback's three states, by hand: a failed read is not an empty feed. */
function FallbackTable({ result }: { result: Loaded<ChangeFeedPage> }) {
  if (result === null) return <p style={S.muted}>Reading…</p>;
  if (!result.ok) {
    return (
      <p style={S.error} role="alert">
        <span aria-hidden>⊘ </span>
        Canonical read failed
        {result.status === null ? " (no response)" : ` (HTTP ${result.status})`}:{" "}
        {result.reason}. Nothing is displayed, because an empty table would claim this
        spine has never changed anything.
      </p>
    );
  }
  const page = result.value.data;
  if (page.items.length === 0) {
    return (
      <p style={S.muted}>
        The feed holds no event for this epoch. Read with revision{" "}
        {result.value.provenance.authoritative_revision ?? "unknown"} — a null revision
        would mean no <code>dataset_state</code> row was read at all, which is a different
        kind of empty.
      </p>
    );
  }
  return (
    <>
      <p style={S.note}>
        Covering{" "}
        {page.window.after === null
          ? "the beginning of the feed"
          : `after ${positionText(page.window.after)}`}{" "}
        through{" "}
        {page.window.through === null ? "nothing" : positionText(page.window.through)} ·{" "}
        {page.window.revisions_without_events} revision(s) in this window announced nothing
        ·{" "}
        {page.next_cursor === null
          ? "this is the last page as of this read"
          : "more pages follow"}
        .
      </p>
      <table style={S.table}>
        <caption style={S.caption}>
          <code>GET /v1/changes</code>, oldest first.
        </caption>
        <thead>
          <tr>
            <th scope="col" style={S.th}>
              Position
            </th>
            <th scope="col" style={S.th}>
              Event type
            </th>
            <th scope="col" style={S.th}>
              What it published
            </th>
            <th scope="col" style={S.th}>
              Committed
            </th>
          </tr>
        </thead>
        <tbody>
          {page.items.map((entry) => (
            <Fragment key={entry.event.event_id}>
              <GapNotice continuity={entry.continuity} />
              <EntryRow entry={entry} />
            </Fragment>
          ))}
        </tbody>
      </table>
    </>
  );
}

// ──────────────────────────────────────────────────────────────────────────────
// The digests — FOUR BLOCKS, FOUR SHAPES, FOUR QUESTIONS
// ──────────────────────────────────────────────────────────────────────────────

function Digests({
  result,
  host,
}: {
  result: Loaded<DigestInventory>;
  host: ModuleHost;
}) {
  if (result === null) return <p style={S.muted}>Reading…</p>;
  if (!result.ok) {
    return (
      <p style={S.error} role="alert">
        <span aria-hidden>⊘ </span>
        Canonical read failed
        {result.status === null ? " (no response)" : ` (HTTP ${result.status})`}:{" "}
        {result.reason}. No digest is displayed, because a blank digest panel would read as
        &ldquo;nothing is digested&rdquo;.
      </p>
    );
  }
  const data = result.value.data;
  return (
    <>
      <p style={S.note}>
        Four different kinds of digest exist in this system and they answer four different
        questions. They are shown as four separate blocks on purpose: put in one column
        headed &ldquo;hash&rdquo;, a matching <code>fact_id</code> reads as a verified
        download, and it is not one.{" "}
        <strong>None of them is verified by this read</strong> — each block says which
        check it did not perform and where that check actually happens.
      </p>
      <ContentBytes block={data.content_bytes} />
      <RuleArtifacts block={data.rule_artifacts} />
      <ContentDerivedIds block={data.content_derived_ids} />
      <StateFingerprintsBlock
        configuration={data.state_fingerprints.configuration}
        graph={data.state_fingerprints.graph}
      />
      <Provenance provenance={result.value.provenance} host={host} />
    </>
  );
}

/** 1 of 4 — INTEGRITY of retrieved bytes. */
function ContentBytes({ block }: { block: ContentByteDigests }) {
  return (
    <div style={S.panel}>
      <h4 style={S.h4}>
        <code>content_sha256</code> — are these the bytes the manifest declared?
      </h4>
      <p style={S.sub}>
        An INTEGRITY claim about a retrieved source document. Computed at intake, where the
        digest is recomputed from the bytes on disk and a mismatch is refused outright. It
        says nothing about what the document means, and nothing about whether the claim
        derived from it is right.
      </p>
      <dl style={S.dl}>
        <dt style={S.dt}>Evidence records</dt>
        <dd style={S.dd}>{block.evidence_records}</dd>
        <dt style={S.dt}>Carrying a digest</dt>
        <dd style={S.dd}>{block.with_digest}</dd>
        <dt style={S.dt}>With none</dt>
        <dd style={S.dd}>
          {block.without_digest}
          {block.without_digest > 0 ? (
            <span style={S.sub}>
              The column is nullable, so these are records whose bytes were never digested
              — not records that failed a check.
            </span>
          ) : null}
        </dd>
      </dl>
      <p style={S.denial}>
        <span aria-hidden>⊘ </span>
        Not recomputed by this read ({String(block.recomputed_at_read)}). The spine stores
        an artifact reference and does not resolve it, so the bytes are not re-fetched
        here. Algorithm: <code>{block.algorithm}</code>.
      </p>
    </div>
  );
}

/** 2 of 4 — INTEGRITY of the rule that ran. */
function RuleArtifacts({ block }: { block: RuleArtifactDigests }) {
  return (
    <div style={S.panel}>
      <h4 style={S.h4}>
        <code>artifact_digest</code> — is the rule that ran the rule that was reviewed?
      </h4>
      <p style={S.sub}>
        An INTEGRITY claim about a derivation rule&rsquo;s <code>.sql</code> artifact. The
        registered digest is frozen by a trigger, which is what makes the comparison worth
        anything: if the row were editable, the check would be run against a number
        somebody had just changed to match, and it would always pass. An honest limit — for
        R1 the artifact is a premise fetch, so a matching digest certifies premise
        selection and not the rule&rsquo;s behaviour.
      </p>
      {block.registrations.length === 0 ? (
        <p style={S.muted}>
          No rule artifact is registered for this dataset. That is an unbootstrapped
          registry, not a rule that failed its check — a publication pass refuses to write
          its support ledger under an unregistered rule.
        </p>
      ) : (
        <table style={S.table}>
          <caption style={S.caption}>Registered rule artifacts.</caption>
          <thead>
            <tr>
              <th scope="col" style={S.th}>
                Rule
              </th>
              <th scope="col" style={S.th}>
                Digest
              </th>
              <th scope="col" style={S.th}>
                Active
              </th>
              <th scope="col" style={S.th}>
                Registered
              </th>
            </tr>
          </thead>
          <tbody>
            {block.registrations.map((registration) => (
              <tr key={`${registration.rule_id}.${registration.rule_version}`}>
                <td style={S.td}>
                  <code>
                    {registration.rule_id}.{registration.rule_version}
                  </code>
                </td>
                <td style={S.td}>
                  <code title={registration.artifact_digest}>
                    {registration.artifact_digest.slice(0, 12)}…
                  </code>
                </td>
                <td style={S.td}>
                  <span aria-hidden>{registration.active ? "● " : "○ "}</span>
                  {registration.active ? "active" : "inactive"}
                </td>
                <td style={S.td}>{registration.registered_at.slice(0, 10)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p style={S.denial}>
        <span aria-hidden>⊘ </span>
        Not compared to disk by this read ({String(block.compared_to_disk_at_read)}). The
        rule loader compares the registered digest against the artifact&rsquo;s bytes{" "}
        <em>when a rule runs</em> and refuses to load a mismatch. This lists what is
        registered; it opens no file.
      </p>
    </div>
  );
}

/** 3 of 4 — IDENTITY, and not integrity at all. The one that is routinely misread. */
function ContentDerivedIds({ block }: { block: ContentDerivedIdentity }) {
  return (
    <div style={S.panel}>
      <h4 style={S.h4}>
        Content-derived identifiers — is this the <em>same proposition</em>?
      </h4>
      <p style={S.sub}>
        <strong>IDENTITY, NOT INTEGRITY.</strong> These are not checks on anything. A
        fact&rsquo;s identity covers its dataset, subject, predicate, value, qualifiers and
        temporal extent — run timestamps are provenance, not identity — so the same
        proposition asserted twice, by two sources, a year apart, gets the{" "}
        <em>same identifier</em>. That is what makes one published pointer per fact
        meaningful. A matching identifier is evidence that two claims are the same claim,
        and evidence of nothing whatsoever about bytes.
      </p>
      <table style={S.table}>
        <caption style={S.caption}>
          Every identifier family the spine mints, and whether it is a permanent promise.
        </caption>
        <thead>
          <tr>
            <th scope="col" style={S.th}>
              Kind
            </th>
            <th scope="col" style={S.th}>
              Prefix
            </th>
            <th scope="col" style={S.th}>
              Permanence
            </th>
          </tr>
        </thead>
        <tbody>
          {block.kinds.map((kind) => (
            <tr key={kind.segment}>
              <td style={S.td}>
                <code>{kind.segment}</code>
              </td>
              <td style={S.td}>
                <code>{kind.urn_prefix}</code>
              </td>
              <td style={S.td}>
                {kind.permanence === "permanent" ? (
                  <>
                    <span aria-hidden>◆ </span>permanent
                    <div style={S.sub}>
                      An outside consumer may hold one forever; there is no migration that
                      fixes a wrong one.
                    </div>
                  </>
                ) : (
                  <>
                    <span aria-hidden>◇ </span>recomputable
                    <div style={S.sub}>
                      Identifies a row a pass recomputes, so a re-run recognises what it
                      already wrote. Not a promise to anyone outside.
                    </div>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p style={S.denial}>
        <span aria-hidden>⊘ </span>
        Establishes no integrity ({String(block.establishes_integrity)}). Algorithm:{" "}
        <code>{block.algorithm}</code> — the same function as{" "}
        <code>content_sha256</code>, over an entirely different question.
      </p>
    </div>
  );
}

/** 4 of 4 — STATE FINGERPRINTS, at two different revisions. */
function StateFingerprintsBlock({
  configuration,
  graph,
}: {
  configuration: ConfigurationFingerprint;
  graph: GraphFingerprint;
}) {
  return (
    <div style={S.panel}>
      <h4 style={S.h4}>
        <code>configuration_digest</code> / <code>graph_digest</code> — is the state the
        one I last saw?
      </h4>
      <p style={S.sub}>
        Two fingerprints of two different things at two different revisions, and
        deliberately not merged. A configuration revision changes when control
        configuration changes, so an ontology activation does not look like a domain
        mutation to the feed; a graph digest describes the disposable projection, whose
        revision is not an institutional date and is not PostgreSQL&rsquo;s.
      </p>
      <dl style={S.dl}>
        <dt style={S.dt}>Configuration</dt>
        <dd style={S.dd}>
          {configuration.state === "recorded" ? (
            <>
              <code title={configuration.configuration_digest}>
                {configuration.configuration_digest.slice(0, 12)}…
              </code>{" "}
              at configuration revision {configuration.configuration_revision}
            </>
          ) : (
            <span style={S.muted}>
              <span aria-hidden>○ </span>
              none to report — {configuration.reason}
            </span>
          )}
        </dd>
        <dt style={S.dt}>Graph projection</dt>
        <dd style={S.dd}>
          {graph.state === "recorded" ? (
            <>
              <code title={graph.graph_digest}>{graph.graph_digest.slice(0, 12)}…</code> at
              applied revision {graph.applied_revision}
            </>
          ) : (
            <span style={S.muted}>
              <span aria-hidden>○ </span>
              none to report — {graph.reason}
            </span>
          )}
        </dd>
      </dl>
    </div>
  );
}

/** Where the digest read came from, and as of when. */
function Provenance({
  provenance,
  host,
}: {
  provenance: CanonicalProvenance;
  host: ModuleHost;
}) {
  return (
    <div style={S.provenance}>
      <dl style={S.dl}>
        <dt style={S.dt}>store</dt>
        <dd style={S.dd}>{provenance.store}</dd>
        <dt style={S.dt}>dataset</dt>
        <dd style={S.dd}>{provenance.dataset_id ?? "—"}</dd>
        <dt style={S.dt}>dataset_epoch</dt>
        <dd style={S.dd}>{provenance.dataset_epoch ?? "—"}</dd>
        <dt style={S.dt}>authoritative_revision</dt>
        <dd style={S.dd}>
          {provenance.authoritative_revision ?? "—"}
          {provenance.authoritative_revision === null ? (
            <span style={S.sub}>
              Unknown, not revision 0: no <code>dataset_state</code> row was read.
            </span>
          ) : null}
        </dd>
        <dt style={S.dt}>effective_on</dt>
        <dd style={S.dd}>{provenance.effective_on ?? "—"}</dd>
      </dl>
      {host.isDemoDataset ? (
        <p style={S.error}>SYNTHETIC DEMO DATA — not a claim about any real government.</p>
      ) : null}
    </div>
  );
}

function Badge({ view }: { view: StatusView }) {
  return (
    <p style={S.badge} role={view.glyph === "⚠" || view.glyph === "⊘" ? "alert" : undefined}>
      <span aria-hidden>{view.glyph} </span>
      <strong>{view.word}</strong>
      <span style={S.sub}>{view.meaning}</span>
    </p>
  );
}

function Inline({ view }: { view: StatusView }) {
  return (
    <>
      <span aria-hidden>{view.glyph} </span>
      <strong>{view.word}</strong>
      <div style={S.sub}>{view.meaning}</div>
    </>
  );
}

const S: Record<string, React.CSSProperties> = {
  h2: { fontSize: "1.3rem", margin: "0 0 0.35rem", color: "#1c1c1f" },
  h3: { fontSize: "1rem", margin: "1.6rem 0 0.5rem", color: "#1c1c1f" },
  h4: { fontSize: "0.9rem", margin: "0 0 0.3rem", color: "#1c1c1f" },
  lead: { margin: "0 0 0.5rem", color: "#3c3c43", maxWidth: "62ch", lineHeight: 1.5 },
  note: {
    margin: "0 0 0.9rem",
    color: "#6b6b73",
    fontSize: "0.8rem",
    maxWidth: "72ch",
    lineHeight: 1.5,
  },
  muted: { color: "#6b6b73", fontSize: "0.85rem" },
  error: { color: "#8a3d2b", fontSize: "0.85rem", lineHeight: 1.5 },
  sub: { display: "block", color: "#6b6b73", fontSize: "0.75rem", lineHeight: 1.45 },
  link: { color: "#3c3c43" },
  badge: {
    margin: "0 0 0.9rem",
    padding: "0.5rem 0.7rem",
    border: "1px solid #d6d6da",
    borderLeft: "3px solid #9b9ba3",
    background: "#fafafa",
    fontSize: "0.85rem",
    lineHeight: 1.5,
  },
  panel: {
    margin: "0 0 1rem",
    padding: "0.7rem 0.8rem",
    border: "1px solid #e8e8ea",
    background: "#fafafa",
  },
  provenance: {
    margin: "0 0 1rem",
    padding: "0.6rem 0.8rem",
    background: "#f4f4f6",
    fontSize: "0.78rem",
  },
  denial: {
    margin: "0.5rem 0 0",
    color: "#6b6b73",
    fontSize: "0.75rem",
    lineHeight: 1.45,
  },
  dl: { display: "grid", gridTemplateColumns: "minmax(10rem, auto) 1fr", gap: "0.3rem 0.8rem", margin: 0 },
  dt: { color: "#6b6b73", fontSize: "0.78rem" },
  dd: { margin: 0, color: "#1c1c1f", fontSize: "0.82rem", lineHeight: 1.5 },
  table: { borderCollapse: "collapse", width: "100%", fontSize: "0.8rem" },
  caption: {
    captionSide: "bottom",
    textAlign: "left",
    color: "#6b6b73",
    fontSize: "0.72rem",
    padding: "0.3rem 0",
  },
  th: {
    textAlign: "left",
    borderBottom: "1px solid #d6d6da",
    padding: "0.3rem 0.5rem",
    color: "#3c3c43",
    fontWeight: 600,
  },
  td: {
    borderBottom: "1px solid #e8e8ea",
    padding: "0.3rem 0.5rem",
    verticalAlign: "top",
    color: "#1c1c1f",
  },
  gap: {
    padding: "0.35rem 0.5rem",
    background: "#f4f4f6",
    borderBottom: "1px solid #e8e8ea",
    borderLeft: "3px solid #9b9ba3",
    color: "#3c3c43",
    fontSize: "0.75rem",
    lineHeight: 1.45,
  },
  gapLoss: {
    padding: "0.35rem 0.5rem",
    background: "#faf1ee",
    borderBottom: "1px solid #e8e8ea",
    borderLeft: "3px solid #8a3d2b",
    color: "#8a3d2b",
    fontSize: "0.75rem",
    lineHeight: 1.45,
  },
  button: {
    font: "inherit",
    padding: "0.25rem 0.6rem",
    border: "1px solid #d6d6da",
    background: "#fff",
    cursor: "pointer",
  },
};
