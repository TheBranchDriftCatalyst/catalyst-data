---
adr: 14
title: "Three event kinds, and the Person-activity predicates"
aliases:
  - "ADR-0014"
status: Proposed
date: 2026-10-05
tags:
  - adr
  - domain-model
related:
  - "[[0007-spine-as-view-layer]]"
  - "[[0008-source-archive-cdc]]"
  - "[[0009-datalog-derivation-layer]]"
  - "[[0010-proceedings-are-cross-institutional]]"
  - "[[0011-mvp-entity-scope]]"
  - "[[0012-layer-vocabulary]]"
  - "[[0013-congress-wtf-v0-dagster-ingestion]]"
---

# ADR-0014 — Three event kinds, and the Person-activity predicates

**Related:** [[0007-spine-as-view-layer|ADR-0007]] (view layer), [[0008-source-archive-cdc|ADR-0008]] (stone/iron), [[0009-datalog-derivation-layer|ADR-0009]] (derivation — **already decided half of this**), [[0010-proceedings-are-cross-institutional|ADR-0010]] (proceedings), [[0011-mvp-entity-scope|ADR-0011]] (MVP scope), [[0012-layer-vocabulary|ADR-0012]] (layers), [[0013-congress-wtf-v0-dagster-ingestion|ADR-0013]] (congress-wtf v0)

## Context

Owner request: an event stream showing *what congress people are doing over time* —
joining and leaving committees, proposing amendments — with the observation that *"we
are sort of reifying this in adjacent ways."*

That diagnosis was correct. Three different event-shaped things had accumulated across
the ADRs without being distinguished, and a fourth problem was hiding behind them: SPEC
§4's registry has **no assertable Person → Organization predicate**, so a legislator's
committee membership had nowhere to live.

## Decision 1 — the three event kinds are separate, and one is deliberately inert

| | **① Source action** | **② Iron difference** | **③ Spine domain event** |
|---|---|---|---|
| Records | what a source *asserts happened* | that a source's *representation* differs between two observations | that the spine's *published canonical state* changed |
| Authority | the source, named and evidenced | **nobody** — a diff has no actor, no policy, no review | the spine, after acceptance and derivation |
| Time | **effective** (`occurred_on`) | **observation** (two `retrieved_at`s) | **revision** order `(dataset_epoch, revision, event_index)` |
| Storage | PG gold — `InstitutionalAction` + `Assertion` + `EvidenceRecord` | `iron/` key in `congress-wtf` — **unconstructable today**, ADR-0012 §1 | `domain_events`, same transaction as the change |
| Writers | the command API only | `congress-wtf` | **the R4 diff only** — never hand-emitted |
| Readers | timeline, stage derivation, state panel | a review queue *inside* `congress-wtf` | `GET /v1/changes`, the projector |
| Namespace | the source's own action vocabulary | `eco://` refs — no event namespace at all | `spine.*` CloudEvents |

**The category error, named:** ②'s output is not an event. A difference between two
representations is a *difference*. Calling it an event is what made all three collapse
together, and it is what would let "the roster changed" render as "the member left."

Two of the three are implementable today. The third is **named, type-blocked, and
unspecified** — ADR-0012 §1 rejects `IRON` *at construction*, which is a stronger guard
than any convention. So the three-way confusion is **separated**, not closed.

### The promotion path, with every gate

A representation change becomes a committed `spine.*` event only by passing all ten:

```
① STONE      G1  (population_scope, window) stated or REJECTED AT INTAKE
② BRONZE     G2  record boundary DECLARED, recorded as an assumption
③ IRON       G3  hard error at construction today. If specified: keyed
                 (source_identity, source_version). Output is a DIFFERENCE and
                 never leaves this layer as anything but candidate evidence.
④ SILVER     G4  normalise to the SOURCE's vocabulary, version-pinned, with an
                 UNMAPPED sink. Never a substring guess.
═══ COMMAND BOUNDARY ═══
             G5  congress-wtf PROPOSES, the command API DECIDES. No external
                 writer touches canonical tables (INGESTION_AND_AGENTS §5).
⑤ INTAKE     G6  enters as claim_kind = reported_observation. NEVER
                 institutional_event. publication_mode set by POLICY, not the submitter.
⑥ POLICY     G7  registered identity, policy version, recorded checks. No roster
                 difference may auto-accept as a tenure change — or a tenure END.
⑦ DERIVE     G8  only `accepted` supplies support (§7.1 R1).
⑧ PUBLISH    G9  §7.3 — no inference hop promotes an observation to a tenure.
⑨ R4 DIFF    G10 ONLY actual domain changes. A representation change that moved no
                 published fact emits NOTHING.
⑩ FEED           ordered (dataset_epoch, revision, event_index)
```

**G10 is what makes the invariant structural rather than remembered.** Measured over a
real 49-day window of the roster file: 41 row-level differences, of which **20 are `rank`
±1 caused by other people's movements.** Under G10 all 20 emit nothing — because `rank`
is not a published fact. No suppression rule needed.

## Decision 2 — `ServesOn` and `REPORTED_MEMBER_OF`, adopting ADR-0009's name

**ADR-0009 is Accepted and already contains the predicate.** Its worked example is titled
*"A person does not inherit their predecessor's committee assignments"* and names
`ServesOn(person, committee, m_interval, membership_id)` with `EffectiveMembership` as its
intersection with `Occupancy`. The research streams missed this and proposed a
`SEAT_VACATED` cascade that ADR-0009 explicitly rejects — *"No cleanup function. No
`on_member_departure` handler."* **Side with the accepted ADR.**

Two registry additions, mirroring the existing `OCCUPIES` / `REPORTED_OCCUPANT` pair:

| Predicate | Domain → range | Temporal | Evidence required |
|---|---|---|---|
| `SERVES_ON` | Person → Organization | dated interval, with `end_openness` | **an adopted resolution or equivalent dated authority** |
| `REPORTED_MEMBER_OF` | Person → Organization | `observed_on` only — a dated observation, never an interval | a retrieved roster with its observation date |

Qualifiers: `role` (from the source's own vocabulary), `capacity`, `scope`.
`MEMBER_OF` is **not widened** — §4's opening rule is that every relationship answers one
specific question, and `MEMBER_OF` is institution-to-institution.

### Why the `REPORTED_*` variant is not optional

The decisive evidence is a **dating asymmetry inside one authority**. Verified across all
3,895 rows of `committee-membership-current.yaml`, the complete member key set is exactly
`{name, party, rank, bioguide, title, chamber}` — **zero date keys of any kind.** The
publisher's own README says the file is current "as of the date of the last update," an
as-of date *not in the content*; our `MANIFEST.json` records `as_of: null`.

Yet the **same publisher, in the same snapshot**, dates everything person-level: 2,787
terms with `start` and `end` on every one, and 127 `leadership_roles` with independent
start/end. Same source, opposite temporal grade. One predicate cannot hold both without
fabricating a `valid_from` for 3,895 rows — the fabrication §6.1 forbids.

So a roster row is §6.1 form 2 (`observed_on`), and §6.1's rule applies verbatim: *"A
roster observation can establish reported occupant as of this observation. It cannot
establish the legal appointment date or the beginning of the person's tenure."*

### `rank` is a source locator, not a fact

Verified: the Clerk's `MemberData.xml` contains **zero** occurrences of "Ranking Member"
(the leadership census is Chair 79, Chairman 51, Vice Chair 36, Vice Chairman 7,
Chairwoman 4, Vice Chairwoman 1). The upstream `committee_membership.py` *synthesizes*
ranking member from `rank == 1` with the comment `#xml doesn't contain ranking member
titles`, and assigns `rank` as a per-party counter in "rough seniority order that ignores
party."

`rank` is therefore a **derived artifact of someone else's script**, not a source fact.
It is never published, which is also why the 20 rank-churn differences above emit nothing.

## Decision 3 — absence never produces a date. `ended_date_unrecorded` does.

This is the correction with the sharpest evidence, and it is ADR-0009's `end_openness`
enum earning its existence on a case nobody designed it for.

A proposed rule — *"when a new committee slate is adopted, end any non-listed
`SERVES_ON` at the action date"* — was tested against real resolutions:

> `S.Res.38` (2025-01-24) lists **"Mr. Graham"** on the majority Judiciary and EPW slates.
> `S.Res.810` (2026-07-21) replaces both and lists **"Ms. Graham."**
> **Lindsey Graham died 2026-07-11.**
> The rule dates his Judiciary and EPW departures to **2026-07-21 — ten days post-mortem.**

The root cause is representational, not logical: with only an open-or-closed interval,
"it ended but we lack the date" is inexpressible, so the rule *must* invent an endpoint.
ADR-0009's `end_openness` (`continues | end_unknown | ended_date_unrecorded`) is exactly
what makes the honest answer sayable.

**So: any departure licensed by absence from a later slate yields
`end_openness = ended_date_unrecorded`, never a date.** Delete "end at the action date."
The same applies to a `SEAT_VACATED` cascade — the Clerk's vacate date is an authority
about the **seat**, not about the committee.

And absence has at least three different causes in a single snapshot. Of 539 current
legislators, **8 have zero committee rows**: five are House leadership (a genuine
convention), three were seated 33–83 days before the snapshot, two by appointment or
special election. Nothing in the file marks which. Two subcommittee rosters (`SSCM39`,
`SSJU27`) are **empty lists, not absent keys** — which must render `unknown`, because a
diff against a later non-empty snapshot would otherwise read as "the subcommittee was
constituted."

**And the authority itself is demonstrably stale.** The Clerk's feed was missing 11 House
subcommittee seats for three named representatives who appeared on the committees' own
pages. A roster-diff-as-departure rule *would have been wrong about three named
legislators against the authoritative government feed.*

## Decision 4 — dated committee-membership history is not obtainable

| Source | Verdict |
|---|---|
| Congress.gov API v3 | **No membership endpoint exists.** `openapi.json` has exactly 108 paths and none expose committee membership; `CommitteeEndpoint.md` contains **zero** occurrences of "member". Only `/member/{id}/sponsored-legislation` and `/cosponsored-legislation` |
| `congress-legislators` roster | current-only, undated (above) |
| **CDIR** (Congressional Directory) | **Rejected** — the 2026/2024 HTML and 2022 XML all 302 |
| Adopted resolutions (`S.Res`, `H.Res`) | **The only dated committee-service authority.** Prose, requiring person resolution — deferred |

So membership history must be **accrued by differencing stone snapshots over time**, which
is another thing lost every day capture does not run (ADR-0013's urgency argument,
extended).

## Decision 5 — the bus is the outbox

`GET /v1/changes` over the PostgreSQL `domain_events` outbox, polled. No broker in P0 —
§1 forbids a mandatory one and ADR-0004 is protocol-thin. Escalation triggers, named:
a consumer that cannot tolerate poll latency; more than one external consumer; or a
genuine fan-out requirement. SSE from the API is the next step after that, before any
broker.

**No new `spine.*` event type is added.** A proposed generic
`spine.institutional_action.recorded.v1` would emit events for actions whose permitted
effect is explicitly nil, putting non-changes into the domain-change feed and inverting
G10.

## Decision 6 — the completeness tuple goes on the receipt, not the qualifiers

Putting `(population_scope, window)` in a predicate's **qualifiers** collides with §7.2,
where qualifiers are part of **fact identity** — so re-observing the same row with a
different completeness verdict would mint a different `fact_id`, destroying the
`fact_id`/`publication_id` separation ADR-0004 calls non-negotiable.

It belongs on the **batch receipt** (§12.3) and the **observation record** (ADR-0008).

Related: a clerk `<ratio>` is the **authorized** committee size, not the filled count.
Reconciling it against the roster gives 106 reconcile / 30 fail / 94 with no ratio at all.
`authorized − filled` is a vacancy *signal*, and under §6.2 that is **`unknown`**, never
`explicitly_vacant`. It must not be a rejecting gate.

## Deferred, with reasons

- **Bill-kind action vocabulary** stays P1 per ADR-0010. A committee-assignment resolution
  *is* `proceeding_kind = bill`; registering its action kinds in P0 would invert ADR-0010's
  own split.
- **Minting a Seat class for committee leadership.** Folding `Chairman|Chair|Chairwoman|
  Cochairman → chair` yields 496 `(committee, leadership_kind)` slots and one real
  collision: `SCNC` has **two rows titled "Chairman"** (Cornyn and Whitehouse — actually
  Chairman and Co-Chairman). §3.3 requires a surfaced conflict or a reviewed seat-level
  cardinality policy. Do not fold `Cochairman` into `chair`, and do not mint 496 Seats
  while `REVIEW.md` §4.2 — *"14 department-secretary Seats: `LEADS` with no `SEAT_OF`"* —
  was still the first blocking MVP decision (since resolved by **ADR-0016**, which sets the
  distinguished-office-versus-cardinality policy; the minting itself stays deferred on the
  `SCNC` collision and the response bound). 496 new Seats also approaches §17.3's 500-node
  response bound. *(`ROADMAP.md` now schedules this as C0 work while this ADR still defers it —
  `gov_os-mok` holds that tension.)*
- **`ex_officio` as one flag.** The source's header text carries **six** distinct rules on
  only 10 of 27 committees, two of which are attendance rights ("may attend … except for
  voting and being counted for a quorum"), not membership. §3.2 forbids that collapse.
- **Resolution-prose person resolution.** Also: a verified committee-id transposition in
  `S.Res.26` (`SSSB00` labelled "Special Committee on Aging", `SPAG00` labelled "Small
  Business" — swapped), which a House-only comcode validation cannot catch.

## P0 versus P1 — ADR-0004's reasoning applied

A tick is this ADR's **plan**, not a claim that the thing exists. The third column is the verified
state, so the two cannot drift apart silently.

| | P0 (schema — expensive to retrofit) | P1 (data — needs live ingestion) | Built? |
|---|---|---|---|
| `SERVES_ON` / `REPORTED_MEMBER_OF` registered with full §4 entries | ✓ | | **Done** — `domain/predicates.py:458`, `:489` |
| `end_openness` on every interval-bearing relation | ✓ | | **Done** — `domain/enums.py:541-543` |
| `EffectiveMembership` rule with the qualification condition | ✓ | | No — `gov_os-53l` |
| Timeline read endpoint, effective-ordered, both revisions labelled | ✓ | | No — `gov_os-wqg` |
| Roster review queue in `congress-wtf` | ✓ (empty) | populated | No — `gov_os-e61` |
| Actual committee memberships | | ✓ | Blocked on ingestion — `gov_os-zq2` |
| Iron layer | — type-blocked — | if specified | Deliberately unspecified (ADR-0012 §1) |

The P0 gate has no live ingestion, so the **shape** ships and almost none of the **data**
does. That is the honest split, and it is the same asymmetry ADR-0010 relies on.

## Consequences

**The timeline is a PostgreSQL read, not a graph read.** §10.2's projection is selective,
so activity history is canonical-only — consistent with ADR-0007's two-store screen, where
the canvas reads the projection and the panel reads PostgreSQL, both labelled.

**Default ordering is effective time**, with recorded time reachable. A backfilled older
action must not regress a later known outcome (§8.1), and two same-day events render at
day precision rather than implying an invented sequence (§6.1).

**UI honesty constraints**, specific to this view (`gov_os-mri` for the two rendering ones):
absence of activity is not inactivity —
we may simply not have ingested it; a gap is not a departure; an unassessed claim must not
render identically to an accepted one; and a roster observation must be *visually distinct*
from a dated tenure.

## Alternatives considered

**Widen `MEMBER_OF` to accept a Person domain.** Rejected: it would make one predicate
answer two questions, which §4's opening rule forbids. Worth noting it would also have been
*convenient* — ADR-0011 drops all 15 `MEMBER_OF` occurrences to zero published edges, so
there is no running machinery the widening would have disturbed. Convenience is not the test.

**One predicate with a nullable interval, instead of the `SERVES_ON` / `REPORTED_*` pair.**
Rejected on the dating asymmetry: a nullable interval cannot distinguish "undated
observation" from "interval with an open end," and the spine already pays for that
distinction once in `OCCUPIES` / `REPORTED_OCCUPANT`. Mirroring an existing pair is cheaper
than inventing a third temporal convention.

**Emit iron differences as `spine.source.changed.v1` so the stream is visible immediately.**
Rejected — it is the category error this ADR exists to name. The differences are visible in
`congress-wtf`'s own review queue, which is where candidate evidence belongs.
