---
adr: 8
title: "Source acquisition is change-data-capture over an immutable response archive"
aliases:
  - "ADR-0008"
status: Accepted
date: 2026-10-05
tags:
  - adr
  - ingestion
related:
  - "[[0002-gov-os-monorepo-strangler-fig]]"
  - "[[0005-standards-aligned-semantic-layer]]"
  - "[[0012-layer-vocabulary]]"
  - "[[0013-congress-wtf-v0-dagster-ingestion]]"
  - "catalyst-spine-handoff/SPEC.md §5.1, §12.3"
---

# ADR-0008 — Source acquisition is change-data-capture over an immutable response archive

**Status:** **Accepted**, with corrections. Architecture stands and is sharpened by the operator
clarification (the **stone** layer — a raw dump); **three claims I made were wrong** and are corrected under
"Verification outcome". Remaining open items carry an explicit status.
**Related:** [[0002-gov-os-monorepo-strangler-fig|ADR-0002]], [[0005-standards-aligned-semantic-layer|ADR-0005]], [[0012-layer-vocabulary|ADR-0012]] (supersedes §2 here as the citable layer authority),
[[0013-congress-wtf-v0-dagster-ingestion|ADR-0013]] (runs the capture), `catalyst-spine-handoff/SPEC.md` §5.1, §12.3

## Context

The existing upstream polls Congress.gov on a watermark, parses responses into Pydantic DTOs,
and **discards the raw response**. The parsed output is all that survives.

The owner's reframing: that polling loop *is* a change-data-capture pattern, and it should be
formalized as one — raw responses written straight to object storage, accruing a historical
record, and only then normalized into the controlled vocabularies Congress.gov itself uses.
Target: roughly a year of full data to derive conclusions from.

This is the right shape, and it closes a real gap in the current design. The spine's
`EvidenceRecord` is deliberately **compact**:

```text
id, dataset_id, source_system_id, source_record_id, source_version,
source_url, source_published_at?, source_updated_at?, retrieved_at,
content_sha256?, artifact_ref?, excerpt?, locator?, source_kind
```

`SPEC.md` §5.1 is explicit that full artifacts live elsewhere: *"Retain compact provenance in
PostgreSQL. Full source artifacts remain in the ingestion/research store or local fixtures.
Each changed response has a separate content version. **A URL is not an immutable
snapshot.**"*

So `artifact_ref` and `content_sha256` already presuppose an archive. Today there isn't one —
which means the evidence chain currently bottoms out in a URL that may since have changed.
An archive is not an enhancement; it is the missing floor under the evidence model.

Three further requirements converge on the same answer:

- **§7.4 / §10.3** — rebuilds must not re-run models. *(Corrected: I also claimed the spec
  requires archived source state for replay. It does not — see "Verification outcome" item 2.)*
- **§6** — bitemporality. The archive separates *when we observed* from *what it said*, at the
  source boundary where the distinction originates.
- **§12.3** — *"Snapshot completeness is an explicit field"* and *"Never interpret missing
  entities in an incomplete/paginated response as departures."*

## Decision

### 1. Name it correctly: poll-based change detection, not true CDC

Congress.gov is a REST API with `fromDateTime`/`toDateTime` filters and `updateDate` fields. It
is **not** a transaction log. Calling the pattern CDC is useful shorthand for the *intent* —
capture changes, not just current state — but the implementation is **polled change detection**,
and the difference has teeth:

- Intermediate states between polls are **lost**, not queued.
- **Deletions and retractions are invisible.** Absence from a response carries no information.
- `updateDate` monotonicity and coverage are **assumptions until verified**.

Documenting this honestly is what prevents the catastrophic misreading: *a record that stops
appearing has not been deleted, and an officeholder absent from a roster has not departed.*
§12.3 and §6.2 both forbid that inference, and polled capture is exactly the mechanism that
would otherwise invite it.

### 2. Named layers, with the spine's authority starting only at the last

> **Citable authority:** ADR-0012 now owns layer names, addressing, and ownership, and
> supersedes this section as the thing to cite. The ladder below is retained as the original
> reasoning; where the two differ, ADR-0012 governs.

```text
STONE   raw HTTP responses            immutable, content-addressed, append-only
          ↓                            NO interpretation whatsoever
BRONZE  typed records                 exploded per record, source field names kept
          ↓
(IRON)  reserved — see below          cross-response reconciliation / change events
          ↓
SILVER  normalized records            against THE SOURCE'S OWN vocabularies
          ↓                            (CRS subject terms, action codes, bioguide IDs)
GOLD    spine assertions              canonical institutional identity, via the
                                       typed command API only
```

Stone → bronze → iron → silver → gold, which is both the metallurgical order and the order in which
assumptions accumulate. Each step adds exactly one class of assumption:

| Step | Assumption introduced |
|---|---|
| stone → bronze | the record boundary and the field set |
| bronze → iron | which records across responses are *the same record* |
| iron → silver | the controlled vocabulary, and its version in force |
| silver → gold | canonical institutional identity, and acceptance policy |

**The silver→gold step crosses the command boundary** and is where the spine's authority begins.
`INGESTION_AND_AGENTS.md` §5 is unambiguous: the asset I/O manager *"must not write the spine's
canonical `assertions`, `published_facts`, or `dataset_state` tables directly"* (SPEC §12.3 states
the same rule: canonical row writes remain inside spine services). Stone through silver are owned
by `congress-wtf`; gold is owned by the spine.

(`catalyst-data` uses *platinum* above gold for cross-source entity resolution — the
responsibility ADR-0002 dispositions as `supersede`, because that is the spine's job. The
platinum↔gold mapping is stated authoritatively in ADR-0012 §5.)

#### Iron is reserved, deliberately unspecified

Iron exists as a name because we know a step belongs between bronze and silver, but **not yet what
it looks like** — which is the operator's own point about the CDC design being unsettled. Reserving
the name now costs nothing and prevents the work being crammed into bronze or silver later.

The candidates it would absorb, in rough order of likelihood:

1. **Per-source-identity version chains.** Bronze is records-per-response, so the same bill appears
   in many responses over time. Iron would hold the version chain per source identity and the
   current best-known record, with history retained.
2. **Change-event derivation — the actual CDC step.** Diffing successive versions of one record to
   emit what changed. This is the part whose design is open, and it is also the part that most wants
   to be recomputable rather than captured.
3. **Sub-resource stitching.** A bill's full picture spans `/bill/{...}`, `/actions`, `/cosponsors`,
   `/subjects`, `/committees`, `/textVersions` — six response families. Iron would assemble the
   per-bill document.

**Iron is not entity concordance** — and this distinction stands on the spec **alone**, not on
consistency with `catalyst-data`. Iron is keyed exclusively by the source's own identifier
(`119-hr-1234`, `bioguideId`, a committee system code), a value the upstream reissues identically on
every future response. Equality of a source key is an **equivalence relation, not an inference**: no
actor, no policy, no review, no confidence score, because there is nothing to be uncertain about.
SPEC §3.1 draws exactly this line — *"source locators and process ordinals may identify records
rather than people"* — and §12.3 keeps anything needing evidence or an acceptance decision behind the
command boundary, i.e. in gold.

Verified: `catalyst-data` does **not** separate a deterministic stage from a judgment stage, so there
is no upstream distinction to mirror. All five of its concordance signals are surface similarity
(`exact_name`, `speaker_profile`, `substring`, `embedding`, `jaccard`); its `external_ids` field is
never read by any comparison; and its own `PROJECTION_LAYERS.md` claim of a gold/platinum
within-source vs cross-source split is **stale documentation** — the code runs both phases at
`layer: platinum`.

**But the positive consistency argument is stronger than a mirrored split would have been: iron's
mechanism already exists upstream, unnamed and in the wrong place.** `AppendIOManager` writes
append-only `events-{run_id}.jsonl` deduped on a source-keyed `id`, over assets whose partition key
*is* the source identity; `bills_manifest` is a latest-wins per-source-identity register; and the
bill sensor does NEW/UPDATED classification in a side-channel JSON cursor. That is precisely the
"crammed into bronze" outcome this section warns about, **observed in production code** — and because
it lives in an IO manager and a sensor rather than a layer, it is unversioned, unreplayable, and
invisible in lineage. Reserving the name is what prevents gov-os repeating it.

Two upstream failures to inherit the discipline from but not the implementation: its dedupe key
drops records whose model has no `id` field at all, and its `Action.id` hash excludes the action
code, time, committees, and recorded votes — so a correction that adds a recorded vote hashes
identically and is **silently discarded** under first-seen-wins. Iron keys on
`(source_identity, source_version)` with an explicit supersession chain instead.

All three are **recomputable from stone**, which is the property that makes getting iron wrong cheap
and is the whole argument for capturing stone first. If none of the three turns out to need its own
materialization, iron stays an empty name and nothing is lost.

### 3. The archive is content-addressed, and an unchanged re-fetch is a new observation of the same artifact

One artifact per distinct response **body**, keyed by `content_sha256`. Re-fetching an unchanged
response produces **a new observation of an existing artifact**, not a second artifact. This
falls directly out of §5.1's "each *changed* response has a separate content version" combined
with its requirement to retain observation dates separately.

Each observation records at minimum: the full request URL including query parameters, the
retrieval timestamp, HTTP status, relevant response headers, the API version, the client version,
the pagination position, and **whether this response was part of a complete enumeration**.

Consequence: dedup is free, storage grows with *change* rather than with poll frequency, and
"this response has not changed in six weeks" becomes a recorded fact rather than an absence.

### 4. Reify the source's own vocabularies — and version them

Congress.gov publishes controlled vocabularies the spine should adopt rather than re-invent:
CRS Legislative Subject Terms, policy areas, bill and nomination action codes with their source
systems, committee system codes, and bioguide IDs.

This matters beyond tidiness. `SPEC.md` §8.1 forbids classifying actions by text matching —
*"A word such as 'confirmed' appearing somewhere in text is not a valid classifier."* A real
enumerable **action-code vocabulary is what makes deterministic action classification legitimate
instead of a heuristic.** It is the difference between a tested structured mapping and a
substring guess.

These vocabularies change over time, and a normalized record's meaning depends on the version
in force when it was normalized. **The vocabularies are therefore archived and versioned
alongside the responses**, and the version in force is part of the normalization record — not
an ambient assumption.

CRS subject terms, if hierarchical, are a direct `skos:ConceptScheme` candidate under ADR-0005,
with `skos:broader` — a concrete instance of that ADR's taxonomy alignment rather than a
hypothetical one.

### 5. P0 compatibility: same contract, no network

P0 must run from a clean checkout with no API key, no network, and no external services. So:

- **P0** uses local filesystem fixtures under **the identical addressing contract** — content
  hash, observation metadata, completeness field. The `artifact_ref` resolver is an interface
  with a local implementation.
- **P1** swaps in S3/MinIO behind that same interface.

The archive is a P1 *deployment*; its *contract* is P0, because `EvidenceRecord.artifact_ref`
and `content_sha256` are P0 fields and must mean something from the first row written.

### 6. Completeness is explicit and non-defaulting

A batch that cannot state its completeness is **rejected at intake**, not accepted as complete.
Whether bulk data (govinfo BILLSTATUS and similar) makes completeness *provable* where a
paginated REST API can only *assert* it is a live question under verification — if so, bulk
becomes the preferred acquisition path for exactly that reason.

## Consequences

**The evidence chain gets a real floor.** `content_sha256` becomes verifiable and `artifact_ref`
resolves to immutable bytes. Without this, every evidence record's deepest claim is "a URL said
so once."

**Replay becomes real.** Derivations can be re-run against historical source state without
re-fetching — which is what §7.4 and §10.3 require, and which is currently impossible.

**The archive is the only way to measure what the spec warns about.** §8.1 cautions that a
late-arriving older action must not regress a later known outcome. With an archive that becomes
a *measurable rate* rather than a guess, and the reconciliation/lookback policy can be set from
observation instead of intuition.

**Accrual starts paying off immediately, not in a year.** Replay, dedup, and change-rate
measurement work from day one. A full year specifically buys seasonality — a complete
congressional session cycle, recess patterns, and end-of-session surges. The minimum useful
accrual period is under verification; the archive should start before the spine needs it either
way, since history cannot be backfilled by wishing.

**Storage is a non-issue at this scale** — compressed JSON, deduplicated by content hash, for
one legislative source. Volume estimates pending, but no tiering policy is anticipated.

**New compliance question.** Terms of use for archiving and potentially redistributing
Congress.gov responses must be checked before publishing any archive. Flagged, under
verification, and treated as a real question rather than a formality.

## The stone layer — a raw, assumption-free dump

**Operator note:** *"we want the data dumped pretty much raw as [a stone-layer] asset into the s3 so we
can avoid pulling etc… not sure what the CDC change is going to look like so we can replay from
pretty much the RAW source directly."*

This sharpens the intent and the reasoning deserves to be explicit, because it **justifies the
archive on a ground this ADR had not made**: the downstream design is not settled yet.

If the normalization and change-detection design were fixed, you could argue for storing parsed
output. It is not fixed. So the capture has to be **maximally faithful and assumption-free**,
because you cannot know today which field, header, or ordering you will need once the CDC shape
settles.

The owner named this layer **stone** — the stone age, before bronze. The name is better than
"pre-bronze" for a substantive reason: a layer defined as *not yet bronze* invites being treated as
a staging area to pass through, whereas **stone is a durable layer in its own right** and the
permanent source of record. It is also stricter than bronze:

| Layer | Content | Assumptions baked in |
|---|---|---|
| **stone** | the HTTP response exactly as received, plus full request/response context | **none** |
| bronze | one typed record per row, exploded from the response | the record boundary, the field set |
| (iron) | reserved — cross-response reconciliation / change events | which records across responses are the same record |
| silver | normalized against the source's own controlled vocabularies | the vocabulary, its version |
| gold | spine assertions against canonical institutional identity | identity resolution, policy |

So the full progression is **stone → bronze → (iron) → silver → gold**, matching §2's ladder. Each
step adds exactly one class of assumption. (The platinum mapping is stated once, in ADR-0012 §5 —
not repeated here.)

Exploding a response into records is **already a transformation**. A parser bug or a
newly-noticed field becomes unrecoverable for all history the moment you store only its output.
Raw bytes are re-parseable forever. **Stone is never rewritten and never garbage-collected** — it is
append-only by construction, since a content-addressed object cannot be updated in place, only
added alongside.

### What that requires concretely

- **One object per HTTP response**, not per record. The response is what actually came back and is
  the unit the API serves. This fits the verified finding that `source_version` must be
  per-*record* while the artifact is per-*response*: the artifact is the page, and a record's
  version is its subtree digest within that page.
- **Bytes unmodified.** No reformatting, no re-serializing JSON — re-serializing changes key order
  and whitespace and therefore the digest. Store the **decoded representation** (independent of
  transport) while *recording* the `Content-Encoding` it arrived in.
- **Full request context**: method, URL with every query parameter, headers sent, timestamp.
- **Full response metadata**: status, all response headers, HTTP version.
- **Enumeration context**: pagination position, and the `(population_scope, window)` completeness
  pair. Without it you can replay an individual response but not *the state of the world at time
  T*, which is the thing that actually has value.

### "Avoid pulling" is a first-class reason, not a side benefit

Worth naming separately because it is a practical constraint the provenance argument obscures. At
roughly 5,000 requests/hour, re-pulling the corpus every time the normalization schema changes is
both slow and impolite to a public API. With a raw archive, schema iteration is a **local
recompute** over stored bytes. The whole 119th BILLSTATUS corpus is 245 MB — the entire source of
record for a Congress fits on a laptop, so there is no reason to ever fetch the same bytes twice.

### Replay, stated precisely

This ADR earlier overclaimed what replay the spec requires, and the correction stands (see item 2
below). The accurate statement of what the raw archive enables:

| Replay | Needs | Enabled by |
|---|---|---|
| Graph rebuild | current PostgreSQL only | **not the archive** — SPEC §17 |
| Re-derivation (rules changed) | PostgreSQL + rule artifacts | not the archive |
| **Re-normalization (parser or vocabulary changed)** | **raw responses** | **the archive** |
| **Re-interpretation (new extraction of old sources)** | **raw responses** | **the archive** |

Rows three and four are the archive's actual job, and they are exactly the two that matter while
the CDC design is still open.

### Sequencing — this does not contradict the P0 object-store prohibition

SPEC §1 names "object store" in the P0 forbidden list, and that stands. The resolution is
sequencing, not disagreement:

- **The capture starts now, as a standalone concern outside the spine's dependency set.** This ADR
  originally proposed a cron job writing content-addressed objects; **ADR-0013 supersedes that
  form** — the capture runs as Dagster-triggered `congress-wtf` v0 assets, still with zero spine
  coupling. The spine does not import it, depend on it, or fail without it.
- **The spine's P0 reads local fixtures** through the `ArtifactStore` protocol, under the identical
  key layout and `eco://sha256/<hex>` refs.
- Because the contract is the same, P1 is a **copy, not a migration**, and no `EvidenceRecord`
  written in P0 becomes invalid.

The urgency is real and independent of the spine's schedule: senate.gov's nomination buckets are
**state, not history** — the file *is* the current state and it resets at sine die, so every day
without capture is permanently lost. Backfill is impossible for those. Bills can wait; the Senate
buckets cannot.

**One gate before any of it is published:** Congress.gov's terms of use regarding retention and
redistribution could not be read (the page returns 403 to automated clients). Capturing for private
use is one question; republishing an archive is another. Needs a human read first.

## Verification outcome

Verified 2026-10-05 against primary sources. The layering, content addressing, and
observation-vs-artifact model all stand. Three of my claims did not.

### 1. An object store is explicitly forbidden in P0 — strike S3 from this ADR's P0

SPEC §1 names **"object store"** verbatim in the list of things P0 must not require, and §1 also
defers a "data lake". I had S3/MinIO as a P1 deployment, which is right, but the ADR read as though
the archive program could start alongside P0. It cannot be in the P0 dependency set at all.

**P0 form, unchanged contract:** an `ArtifactStore` protocol with a `LocalFsArtifactStore`
implementation writing under `fixtures/` using the **production key layout**
`cas/sha256/<h0h1>/<h2h3>/<hex>[.zst]`, with logical refs `artifact_ref = eco://sha256/<hex>` —
never `s3://`. RFC 6901 JSON Pointer locators. Hash-verify-on-read with hard failure. P1 is then a
**copy, not a migration**, and every P0 `EvidenceRecord` row stays valid.

One real subtlety: digest the **decoded representation**, not the wire bytes. A wire-byte digest is
a function of `Accept-Encoding` and whatever CDN is in front, so it is not stable.

### 2. The spec does not require a raw-byte archive for replay — I imported that

My claim that §7.4/§10.3 require archived source state for replay was **not in the spec**. SPEC §17
says `project --rebuild` reconstructs from **current PostgreSQL**; §5.1 says full artifacts live
"in the ingestion/research store or local fixtures". The archive enables *normalization replay* and
*re-interpretation* — both genuinely valuable — but it is **not** what satisfies the replay
invariant. Rebuild correctness rests on PostgreSQL.

This weakens the urgency argument, not the archive. The evidence-floor argument (§5.1's "a URL is
not an immutable snapshot") is untouched and remains the real justification.

### 3. CRS Legislative Subject Terms have no hierarchy — do not fabricate `skos:broader`

I speculated these might be a hierarchical `skos:ConceptScheme`. Verified: the Legislative Subject
Terms publish **three flat facets with no broader/narrower relations**. Deriving `skos:broader`
from `policyArea` would be inventing a hierarchy the source does not assert — the taxonomy analogue
of the transitive-authority closure §4 forbids. ADR-0005's SKOS alignment must reflect this: flat
`skos:Concept`s in a scheme, no hierarchy.

Also verified: the vocabulary is **discontinuous** — LIV terms for the 93rd–110th Congresses
(1973–2008), CRS terms from the 111th on. A term's meaning depends on which vocabulary was in
force, which is exactly why §8 of this ADR versions the vocabularies.

### 4. Action codes: real, citable, but not a single rule — and not machine-retrievable

| Finding | Consequence |
|---|---|
| The Library of Congress action-code list is documented as **authoritative** for `sourceSystem` 9 | Deterministic classification is legitimate for that stream |
| `https://www.congress.gov/help/field-values/action-codes` returns **HTTP 403** to automated fetch | Capture by human browser, version-pin with a capture date, **never scrape on a schedule**. Exact code count remains **unverified** (one capture says 75, secondary sources ~98) |
| For `sourceSystem` 2 (House), the docs state verbatim that an authoritative list **does not exist** | House codes cannot be deterministically classified. `H*`/`E*`/`Intro-S` sit outside any list |
| **Nomination actions carry no `sourceSystem` field at all** | A `sourceSystem == 9` gate would disqualify *every* nomination action and make §8.2's reducers unimplementable. **The rule must be per-stream, not global.** The Senate `S0xxxx` codes are unpublished — hand-curate, version, fixture-test, and route everything else to UNMAPPED/review |

**The sharpest finding, and it matters for ADR-0010's bills work:** there is **no deterministic
enactment boundary** in the LOC codes. On `BILLSTATUS-119hr1.xml`, `sourceSystem` 9 emits code
`36000` **twice on the same date** — once for "Signed by President." and once for "Became Public
Law No: 119-21." — both typed `BecameLaw`, and code `29000` never appears. Only unlisted
`E30000`/`E40000` separate them.

So LOC codes are usable for referral, committee, and floor staging, but **not** for the
signature-versus-enactment boundary. And a dedupe key of `(subject, occurred_on,
normalized_action_kind)` would **silently delete the presidential signature**. Do not use one.

### 5. Volumes are far smaller than assumed; a year is the wrong unit

The entire 119th Congress BILLSTATUS corpus is **245 MB**. Bills accrue roughly 0.2–0.4 GB/year
compressed. At that scale a directory or a PostgreSQL `bytea` column would do — the object store is
justified by *operational separation*, not by volume. My earlier "storage is a non-issue" was right
for the wrong reason.

On accrual, "one year" was my framing and it is wrong. Honest buckets:

- **Available today, no accrual needed** — the action-code census, the field-population census, and
  the current state of all history (8 ZIP requests, ~33 minutes).
- **Genuinely lost every day it is not captured** — senate.gov's nine nomination buckets, where
  **state *is* the file** and the set resets at sine die; event-to-API arrival lag; the
  retroactive-amendment rate that should set reducer quarantine windows from data rather than
  intuition; and whether `updateDate` is ever backdated or non-monotonic, which decides whether a
  watermark can permanently skip a record.
- **Minimum useful accrual: ~6–8 weeks** for arrival lag and monotonicity; **through one sine die**
  for Rule XXXI returns; **~2 years** for any Congress-transition claim. A year is a milestone, not
  a prerequisite.

Cost to start: a scheduled capture writing to a local content-addressed directory (per ADR-0013,
Dagster schedules rather than the cron job originally proposed here), plus nine conditional
GETs per hour using **`If-Modified-Since`, not `If-None-Match`** — senate.gov serves an ETag but
does not honour it.

### 6. Two design corrections before this ships

- **Replace `absence_is_informative` with an explicit `(population_scope, window)` pair.** Every
  incremental poll is a complete *window*, so a boolean licenses "missing ⇒ departed" as the
  default operating mode, which §12.3 and §6.2 both forbid.
- **`source_version` must be per-record, not per-response.** 250 records share one response body,
  so a response digest cannot version an individual record. Use a record-subtree digest, or the
  record's own `updateDate` combined with the artifact digest.

### Still unverified — not smoothed over

Every `/help/field-values` count (403 to automated clients); the Senate `S0xxxx` list (unpublished);
whether `sort=updateDate+asc` works on `/bill` and whether the API returns `ETag`/`Last-Modified`
(needs a real key); whether `updateDate` is ever backdated; Congress.gov terms of use for retaining
and redistributing responses (the page 403s — **needs a human read before any archive is
published**); and the govinfo GOVMAN/CDIR schemas, never inspected and plausibly **more on-point
for an institutional map than bills are**.

**Update — GOVMAN has since been inspected, and the guess was right.** It is retrieved and in use as
an authority at `docs/grounding/authorities/govman/GOVMAN-2025-12-31.xml`, cited from
`docs/grounding/coverage-ledger-relations.csv:129`. **CDIR is still never inspected** (`gov_os-2o5`).
The action-code and CRS vocabularies named above are tracked as `gov_os-b5n`; the three questions
needing a real key are `gov_os-dy8`; the terms-of-use read is `gov_os-3dr`.

## Open items — status after verification

Items 1–8 were raised when this ADR was Proposed. Current status. **The still-open ones name
their bead; the reason each matters stays here, because that is reasoning rather than an
instruction.**

| # | Item | Status |
|---|---|---|
| 1 | `updateDate` semantics — monotonic? ever backdated? | **Still open** (`gov_os-dy8`). Only an accrued archive answers it, and a watermark past a backdated record skips it permanently |
| 2 | Are action-code systems enumerable, citable vocabularies? | **Answered** — LoC list is authoritative but HTTP 403 to automated fetch; no House list exists; nomination actions carry no `sourceSystem` at all. See item 4 below |
| 3 | Are CRS subject terms a hierarchical authority file? | **Answered: no hierarchy.** Three flat facets. Correction in item 3 below |
| 4 | Bulk data vs REST for provable completeness; nominations bulk | **Partly answered** — bulk exists for BILLSTATUS/BILLS/PLAW; nominations bulk **unconfirmed** (`gov_os-dy8`) |
| 5 | Real rate limit; backfill feasibility | **Answered** — the whole 119th BILLSTATUS corpus is 245 MB; backfill is 8 ZIP requests, ~33 min |
| 6 | Does Congress.gov return `ETag`/`Last-Modified`? | **Still open** (`gov_os-dy8`) — needs a real API key. Separately verified: senate.gov serves an ETag but **does not honour it**, so use `If-Modified-Since` — and that half is implemented at `packages/congress-wtf/src/congress_wtf/fetch.py:138-140` |
| 7 | Terms of use for archival and redistribution | **Still open and gating** (`gov_os-3dr`). The page 403s; needs a human read before anything is published |
| 8 | Is USLM XML served, and does parsing it beat text? | **Answered** — USLM 2.1.0 is live for bills; it is a **document-text schema only**, modelling no status, actions, sponsors, votes, or nominations |

## Alternatives considered

**Keep parse-and-discard.** Simplest, and what upstream does. Rejected: it makes
`content_sha256` unverifiable, makes replay impossible, and leaves the evidence chain resting
on a mutable URL — which §5.1 explicitly calls out as not a snapshot.

**Archive parsed records instead of raw responses.** Smaller and easier to query. Rejected: it
bakes today's parser into the historical record. A parser bug, or a newly-noticed field,
becomes unrecoverable for all history. Raw bytes are re-parseable forever; parsed output is
not.

**Put the archive in PostgreSQL as `bytea` or JSONB.** One store, transactional. Rejected:
§10.1 warns against one giant unvalidated document, and §5.1 deliberately separates compact
provenance from bulk artifacts. Object storage is the correct tool, and keeping the authoritative
database small keeps backup and restore fast.

**Rely on congress.gov remaining stable and re-fetch on demand.** Rejected outright: it assumes
a URL is an immutable snapshot, which is the exact assumption §5.1 names as false.
