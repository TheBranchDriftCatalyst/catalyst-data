---
adr: 19
title: "The congressional activity vocabulary: a two-level position, and what a roll call refuses to support"
aliases:
  - "ADR-0019"
status: Proposed
date: 2026-10-08
tags:
  - adr
  - domain-model
related:
  - "[[0008-source-archive-cdc]]"
  - "[[0010-proceedings-are-cross-institutional]]"
  - "[[0011-mvp-entity-scope]]"
  - "[[0013-congress-wtf-v0-dagster-ingestion]]"
  - "[[0014-event-kinds-and-person-activity]]"
  - "[[0016-seat-identity-and-cardinality]]"
  - "[[0017-per-directory-documentation-system]]"
  - "[[0018-scope-expansion-in-concentric-circles]]"
---

# ADR-0019 — The congressional activity vocabulary: a two-level position, and what a roll call refuses to support

**Related:** [[0008-source-archive-cdc|ADR-0008]] (stone/iron, completeness at intake), [[0010-proceedings-are-cross-institutional|ADR-0010]] (proceedings), [[0011-mvp-entity-scope|ADR-0011]] §0
(**political parties as Organizations — the other half of what a roll call carries**), [[0013-congress-wtf-v0-dagster-ingestion|ADR-0013]]
(ingestion urgency), [[0014-event-kinds-and-person-activity|ADR-0014]] (**the three event kinds — this ADR is an application of Decision 1
and Decision 5**), [[0016-seat-identity-and-cardinality|ADR-0016]] (seat identity — §2's no-dangling-Seat rule bites here), [[0017-per-directory-documentation-system|ADR-0017]] (the
guard-fires-on-its-own-documentation lesson, which recurs below), [[0018-scope-expansion-in-concentric-circles|ADR-0018]] §0 (the correction that
makes activity in-scope at all)

## Context

ADR-0018 §0's correction of 2026-10-08 admits **current activity**, observed as it happens, while
keeping historical reconstruction out. Congressional roll-call voting is the first activity to arrive
under that correction, and it is the one with a bulk archival feed.

Everything below was measured against fetched payloads on **2026-10-08**, not inferred from the
schema or from how roll calls are usually described:

| Retrieved | What it is |
| --- | --- |
| `clerk.house.gov/evs/2025/roll002.xml` | 119th Congress, 1st session, roll 2 — the Speaker election |
| `clerk.house.gov/evs/2025/roll100.xml` and 14 further 2025 rolls | the ordinary cases |
| `xml.house.gov/rollcall/vote.xsd` | the Clerk's declared schema for all of the above |
| `senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_00001.xml` | the Senate's unrelated format |
| `senate.gov/legislative/LIS/roll_call_lists/vote_menu_119_1.xml` and two prior sessions | Senate roll-call counts |

The sample is 16 House rolls — 2, 3, 4, 20, 40, 60, 80, 100, 120, 150, 180, 200, 240, 280, 320, 360
— totalling **6,937 `recorded-vote` rows**. Counts below that say "the sample" mean those 6,937 rows,
and nothing here extrapolates a vocabulary from them: the whole point of §3 is that a sample cannot
close a vocabulary, and §3 says what to do instead.

**Code line numbers below were read on 2026-10-08 and are anchored to a named symbol as well,
because `domain/predicates.py` moved by sixteen lines while this ADR was being written.** Where the
two disagree, the symbol is the citation and the number is a hint.

**Part of this design had already shipped by the time this ADR was written**, which is recorded
rather than smoothed over: `Predicate.RECORDED_POSITION`, `PositionKind` and the
`format_position` / `parse_position` encoding landed in the same sitting, from the same inventory.
This ADR is therefore the decision record **for code that exists**, and §1 and §4 cite it. Two
things the implementation decided that the inventory did not are called out where they appear: the
question travels as a **required qualifier** (§4), and `PRESENT` may not collapse into `NOT_VOTING`
(§1).

## Decision 1 — the position vocabulary is TWO-LEVEL, because the source field's range is OPEN

`Aye` / `No` / `Yea` / `Nay` / `Present` / `Not Voting` are **chamber spellings**, not spine concepts.
Observed across the sample:

| Spelling | Rows | Appears under `vote-type` |
| --- | ---: | --- |
| `Yea` | 2,973 | `YEA-AND-NAY`, `2/3 YEA-AND-NAY` |
| `Nay` | 2,076 | `YEA-AND-NAY`, `2/3 YEA-AND-NAY` |
| `No` | 740 | `RECORDED VOTE` |
| `Aye` | 524 | `RECORDED VOTE` |
| `Not Voting` | 189 | all three |
| `Present` | 1 | `YEA-AND-NAY` |
| `Johnson (LA)` / `Jeffries` / `Emmer` | 218 / 215 / 1 | `YEA-AND-NAY` — **roll 2, the Speaker election** |

**The canonical set cannot be a flat enum over the source field.** On a Speaker election the
`<vote>` element holds a candidate surname, and the set of surnames is not knowable in advance: roll
2 of the 119th carries `Johnson (LA)`, `Jeffries` and `Emmer`, and the next Speaker election will
carry different ones. An enum over the observed field would have to be migrated to accept a person's
name, which is both wrong and unbounded.

So normalisation is **two-level**:

```
PositionKind   CLOSED  { AFFIRMATIVE, NEGATIVE, PRESENT, NOT_VOTING, CANDIDATE_SELECTION }

Yea | Aye            -> AFFIRMATIVE
Nay | No             -> NEGATIVE
Present              -> PRESENT
Not Voting           -> NOT_VOTING
anything else        -> CANDIDATE_SELECTION + the clerk's string, verbatim, UNRESOLVED
```

This is ADR-0014's gate G4 applied literally — *"normalise to the SOURCE's vocabulary,
version-pinned, with an UNMAPPED sink. Never a substring guess."* The closed level is the spine's; the
open level stays the source's.

**Implemented as `PositionKind`** — `domain/enums.py:360-416`, with the five members exactly as
above. The encoding is one function pair and nothing else: `format_position` / `parse_position`
(`domain/enums.py:447`, `:477`) store a closed kind as its own value and a candidate selection as
`candidate_selection:<display>`, separated by a colon chosen because no `PositionKind` value
contains one, so the parser decides which level it is reading from the separator alone
(`domain/enums.py:419-428`). `CLOSED_POSITION_VALUES` is **derived from the enum**
(`domain/enums.py:433-435`) rather than retyped, so a sixth closed kind is covered the day it is
added — the same declared-not-derived discipline ADR-0012 §3 argues for, applied in the direction
that is actually safe.

**An unparseable literal RAISES** — `PositionValueError`, `domain/enums.py:438-444`. The reason is
worth keeping: defaulting to `NOT_VOTING` on a parse failure would publish *"the member did not
vote"* out of a bug, which is the manufactured-absence failure the whole project refuses.

### `PRESENT` may not collapse into `NOT_VOTING`

A distinction the inventory did not draw and the implementation does: answering `Present` **counts
toward a quorum**, and `Not Voting` does not. Collapsing them deletes the quorum fact
(`domain/enums.py:402-412`).

A third state sits outside both: **a member who does not appear in the roll at all gets no
assertion of any kind.** `NOT_VOTING` is something the clerk *asserted* about a named member;
absence from the document is something we observed nothing about. The rule as the code states it is
*"**Absence may only ever withhold**"* (`domain/enums.py:410-411`), and it is the same shape as
ADR-0014 Decision 3's `ended_date_unrecorded` and SPEC §6.2's "no occupant record means `unknown`,
not `explicitly_vacant`": when the honest answer is "no record", the schema has to be able to say so
instead of picking the nearest value.

### For `CANDIDATE_SELECTION` the payload is an unresolved display string, never an entity reference

`Johnson (LA)` is a surname and a state hint. SPEC §3.1 forbids resolving a person by name, and
ADR-0018 §6 states the rule for this project: *"use the circle's own key, never a name"* — with the
corollary that *"namesakes never merge on name similarity."* The House roll call does carry a
bioguide for the **voter** (`legislator@name-id`, e.g. `A000370`), but the **candidate** named in
`<vote>` is a bare string with no identifier anywhere in the document.

So a `CANDIDATE_SELECTION` position stores the string and points at nothing. It renders as text, it
joins to no `Person`, and it is not an assertion *about* the candidate at all — only about the voter.

### The closed table is consulted FIRST, and that ordering is load-bearing

The attractive implementation is "if the value is not one of the six known spellings, it is a
candidate." **That is wrong, and roll 2 shows why.** Its own `<vote-totals>` block lists the
abstentions as pseudo-candidates alongside the real ones:

```xml
<totals-by-candidate><candidate>Johnson (LA)</candidate><candidate-total>218</candidate-total>
<totals-by-candidate><candidate>Jeffries</candidate><candidate-total>215</candidate-total>
<totals-by-candidate><candidate>Emmer</candidate><candidate-total>1</candidate-total>
<totals-by-candidate><candidate>Present</candidate><candidate-total>0</candidate-total>
<totals-by-candidate><candidate>Not Voting</candidate><candidate-total>0</candidate-total>
```

Both totals are zero on this roll, so no row carries them — but on a Speaker election with
abstentions, `<vote>Present</vote>` is an abstention and not a vote for a person named Present. The
spelling table must therefore win over the fallback, and the fallback must never be reached by
elimination from a *context* rather than from a *value*.

## Decision 2 — key on the OBSERVED VALUE. `vote-type` does not determine the vocabulary.

This is the parser trap, and it is verified rather than hypothesised. Roll 2 of the 119th declares:

```xml
<vote-question>Election of the Speaker</vote-question>
<vote-type>YEA-AND-NAY</vote-type>
<vote-result>Johnson (LA)</vote-result>
<action-date>3-Jan-2025</action-date>
```

`vote-type` is `YEA-AND-NAY`, and not one of its 434 positions is a Yea or a Nay. `vote-result` is
not a disposition — it is **a person's surname**. Across the sample, `YEA-AND-NAY` carries
`{Yea, Nay, Present, Not Voting}` *and* `{Johnson (LA), Jeffries, Emmer}`; the declared type and the
actual range are independent.

**So a parser that switches on `vote-type` silently mishandles every Speaker election** — and
silently is the operative word: it would map surnames into whichever branch `YEA-AND-NAY` selects,
produce 218 affirmative votes on a question with no affirmative option, and raise nothing.

The rule: key the position mapping on the **observed value** of `<vote>`, with an explicit unmapped
sink that fails loudly and names the roll. Never on the declared type. The same applies to
`vote-result`, which is a disposition on an ordinary roll and a surname on a Speaker election, so a
reader of that field must branch on what it contains, not on what the document says it is.

## Decision 3 — the XSD pins exactly ONE field, and the one vocabulary it names, it does not enforce

The Clerk publishes a schema, and the natural move is to generate the vocabulary from it. The
schema does not support that move.

| Field | Declared as | Where in `vote.xsd` |
| --- | --- | --- |
| `vote-type` | `xsd:string` | `:617` |
| `vote-result` | `xsd:string` | `:646` |
| `<vote>` | `xsd:string` | `:1725` |
| `party` (element) | `xsd:string` | `:1238` |
| `legislator@party` | `xsd:string`, optional | `:1690` |
| `legislator@state` | `xsd:string`, optional | `:1686` |
| `legislator@district` | `xsd:string`, optional | `:1688` |
| **`legislator@role`** | **`xsd:restriction` with 5 `xsd:enumeration`s** | `:1696-1706` |

`role` is the only one of them with a real enumeration: `legislator`, `chairman`, `speaker`,
`vice-chairman`, `ranking`. Every other field in the table is an unconstrained string, so the schema
constrains almost nothing a consumer would want constrained.

The document does carry 14 `xsd:enumeration` elements in total, which makes the omission a choice
rather than an oversight: 5 belong to `role`, and the other 9 pin two `display` attributes to
`yes`/`no` and an `amending-committee-num` to `1`–`5`. **The schema's author knew how to write a
restriction, and wrote one for a display flag and not for `<vote>`.**

### The schema names a party vocabulary in a COMMENT, and the data ignores it three ways

The one place `vote.xsd` appears to pin party values is **prose inside an `xsd:annotation`**, in a
documentation block describing a `party` attribute:

```
<allowed-values>democrat, republican, independent, other</allowed-values>
```

`vote.xsd:1661`. It is documentation, not a restriction — it binds nothing, and it matches **none**
of the three places party actually appears:

| Where | Spelling | Matches the annotation? |
| --- | --- | --- |
| `legislator@party` | `D`, `R` | no — not even the same alphabet of values |
| `totals-by-party/party` | `Republican`, `Democratic`, `Independent` | no — `Democratic`, not `democrat` |
| the annotation itself | `democrat, republican, independent, other` | — |

**This is a fresh instance of the repository's standing lesson that naming an enum does not pin its
members**, and it is the most extreme instance so far: ADR-0012 §3 recorded a *derived* segment
diverging from a *declared* one, and here the schema declared a vocabulary **in a comment** and the
payload disagrees with it in three different ways within the same document. The annotation is
strictly worse than silence, because it reads like a specification.

### The consequence for testing: pin `role` from the XSD, pin everything else by a CORPUS SCAN

Two different mechanisms, because two different kinds of guarantee exist:

- **`role`** — pinned from the XSD's enumeration. The schema is the authority and a new value there
  is a schema change we can see.
- **`vote`, `vote-type`, `vote-result`, `party`, `state`** — pinned by a **corpus scan over archived
  rolls that fails loudly on a new spelling and names the roll number that introduced it.** Not by a
  hand-written list, which would go stale, and not by a permissive fallback, which is the silent
  failure Decision 2 refuses.

Naming the roll number is the part that makes the failure actionable: "an unmapped position spelling"
is a bug report nobody can act on, and "roll 2 of the 119th introduced `Johnson (LA)`" is a finding.

**The scan is evidence about the past, never a closed vocabulary.** It can say that no archived roll
in the scanned range carries a seventh spelling; it cannot say the next one will not. That is why
the unmapped sink is a permanent part of the design rather than scaffolding to be removed once the
scan is green — the same reason ADR-0014's gate G4 requires one.

> One caution, from ADR-0017's recorded failure mode: **a guard that matches the vocabulary of the
> thing it forbids will fire on the documentation of its own rule.** A corpus scan that greps
> archived payloads for unmapped position spellings must scan the **payloads**, not the repository —
> or this ADR's own tables of spellings will fail it, which is the fourth instance of a shape already
> written down three times.

## Decision 4 — a per-member position is an ASSERTION and never an EVENT

**Chamber-level disposition is the event-worthy fact. One member's position is not.**

The argument is the one ADR-0014 Decision 1 already makes, applied to a new case. A single member's
Yea changes no published institutional state: nothing about any seat, organization, tenure or
proceeding outcome differs because of it. Under ADR-0014's gate G10 — *"ONLY actual domain changes. A
representation change that moved no published fact emits NOTHING"* — it emits nothing, structurally,
with no suppression rule needed.

The volume makes the boundary matter rather than being a nicety. Measured 2026-10-08 by probing for
the last roll number each archive year serves:

| Chamber · year | Roll calls | Rows per roll | Per-member rows per year |
| --- | ---: | ---: | ---: |
| House 2023 | 724 | ~433 | **~313,500** |
| House 2024 | 517 | ~433 | **~223,900** |
| House 2025 | 362 | ~433 | **~156,700** |
| Senate 119th·1st (2025) | 659 | ~99 | **~65,200** |
| Senate 118th·1st (2023) | 352 | ~99 | ~34,800 |
| Senate 118th·2nd (2024) | 339 | ~99 | ~33,600 |

A generic event type carrying these would put a quarter of a million non-changes a year into the
domain-change feed. **ADR-0014 Decision 5 already refused exactly that**: a proposed
`spine.institutional_action.recorded.v1` *"would emit events for actions whose permitted effect is
explicitly nil, putting non-changes into the domain-change feed and inverting G10."* This ADR adds
the measured magnitude to that refusal and does not reopen it.

**One number here corrects a claim in the code.** `PREDICATES[Predicate.RECORDED_POSITION]`'s note
gives the volume as *"roughly 220k–300k House rows a year plus ~66k Senate"*
(`domain/predicates.py`, in the entry at `:872`). The Senate figure checks out — 659 roll calls on
the 119th's first session at ~99 members is ~65,200. The House range does **not** cover the spread:
it fits 2023 and 2024 and overstates 2025 by about 40%, because the House took 362 roll calls that
year against 724 two years earlier. The order of magnitude is right and the argument is unaffected;
the range should read ~155k–315k.

### The predicate is registered, and the registry decided two things this inventory did not

`Predicate.RECORDED_POSITION` landed while this ADR was being written
(`domain/enums.py:186`; `PREDICATES` entry at `domain/predicates.py:872`). Recording its shape here
because an ADR that described an unregistered predicate would be describing something that no longer
exists:

| | Value | Why it matters |
| --- | --- | --- |
| `value_kind` | `LITERAL` | the position is the **value**, so `object_types` is empty |
| `literal_enum` | `PositionKind` | §1's closed level, enforced by the registry |
| `temporal_forms` | `_OBSERVATION_ONLY` | a vote is an act at a point, never an interval — and this is what makes a clerk's row **admissible at intake** without a hand promotion, since `admissible_predicates()` keys on exactly that (`domain/intake.py:99-116`) |
| `required_source_kinds` | `{CONGRESSIONAL_RECORD, OFFICIAL_PUBLICATION, OFFICIAL_API}` | `MANUAL_ENTRY` is **excluded** — `domain/predicates.py:90-99` |
| `required_qualifiers` | `{proceeding_item}` | the question put, and it is required |
| event type | `None` | `application/publication.py:215` |

**The question is a required qualifier and the position is the literal value, rather than the
reverse** — a choice with a reason worth preserving, because the reverse arrangement looks equally
natural. `ConflictKind.CONTRADICTORY_LITERAL` is defined as *"two literal-valued assertions
asserting different values of the same status over overlapping time"* (`domain/enums.py:344-348`).
Put the
question in the value and the position in a qualifier, and two sources disagreeing about **how a
member voted** would carry the *same* literal value, agree by construction, and both publish side by
side with nothing to reconcile them. The disagreement has to live in the value for the conflict
machinery to see it.

**And `proceeding_item` has to be required, for an identity reason rather than a completeness one.**
A chamber routinely puts several questions on one measure on one day — a procedural motion and final
passage. Without the question in the fact's identity, two of that day's roll calls a member voted
the same way on collapse into **one `fact_id`** under SPEC §7.2, and the second clobbers the first.

**A tally is not evidence of an individual position**, which the evidence note states and which is
the same shape as ADR-0014 Decision 6's finding that a committee `<ratio>` is the *authorized* size
rather than the filled count: an aggregate cannot establish a fact about a named member.

**The refusal survives the registration.** `EVENT_TYPE_BY_PREDICATE` maps `RECORDED_POSITION` to
`None` (`application/publication.py:215`), and the map is **total** with a test that fails on a
forgotten member (`application/publication.py:132-144`) — so the "assertion, never event" boundary is
structural here rather than remembered, which is the property ADR-0014's gate G10 was built for.

## Decision 5 — one snapshot per roll call, `as_of = action-date`. No port change, no new temporal form.

`domain/intake.py` derives the observation date at **snapshot** level, preferring the source's own
`as_of` when it states one:

```python
if self.as_of is not None:
    return Observation(observed_on=self.as_of)
return Observation(observed_on=self.retrieved_at.date())
```

`domain/intake.py:252-254`, with the field at `:204` and the reasoning at `:232-251`.

A roll call's `action-date` **is** a legitimate `as_of`, on the definition the module already uses —
*"the SOURCE's own statement about its currency"* (`domain/intake.py:187`). It is the date the
content describes, it is stated inside the document, and a roll call is **immutable after the
fact**: the Clerk's archived roll 2 of 2025 will not acquire new votes.

So **one snapshot per roll call, with `as_of = action-date`**, makes the date exactly right:

- no change to the intake port or to `SourceSnapshot`;
- no new `TemporalKind` — `observed_on` is correct, and the observation genuinely is dated to the day
  the chamber voted rather than to the day we downloaded the file;
- the `retrieved_at` fallback never fires for roll calls, so the one date in the pipeline that does
  not come from the source stops being load-bearing here.

The cost is **granularity**: one snapshot per roll call is 362–724 snapshots per year for the House
and 339–659 for the Senate, against one snapshot per bulk download. That is an **acquisition
decision and it sits upstream** — in how the adapter batches its pulls, not in the domain model. It
also interacts with ADR-0008 §6's requirement that every batch state its completeness: a
per-roll-call snapshot's `population_scope` is *"all recorded votes on this roll call"*, which is a
far easier completeness claim to make honestly than *"every roll call of the session"*.

### Rejected: `rollcall-num` as a QUALIFIER

The alternative that looks cheaper is to keep one bulk snapshot and date each row by carrying
`rollcall-num` as a qualifier. **It is wrong, and it is wrong for a reason this repository has
already paid for once.**

Qualifiers are part of **fact identity** — SPEC §7.2, and ADR-0014 Decision 6 records what follows:
putting a varying value in qualifiers means *"re-observing the same row with a different
completeness verdict would mint a different `fact_id`, destroying the `fact_id`/`publication_id`
separation ADR-0004 calls non-negotiable."*

Applied here the damage is arithmetic. Party membership is a **standing** fact — roughly 435 of them
in the House, one per voting member, re-observed on every roll call. Qualify it by `rollcall-num` and
every observation mints a distinct `fact_id`: 435 standing facts become `435 × the number of roll
calls`, which is **~313,500 at 2023's 724 rolls**. The system would hold a third of a million
one-shot facts expressing 435 memberships, and the one question it exists to answer — *is this
member still in this party?* — would have no fact to answer it with.

**The distinction worth keeping, because it is subtle, and the registry now demonstrates both
halves of it.** Roll-call identity in a qualifier is not forbidden *per se*. A per-member
**position** genuinely is a one-shot fact, so the question it was taken on legitimately belongs to
its identity — which is exactly why `RECORDED_POSITION` **requires** `proceeding_item` (§4). What is
forbidden is attaching the same thing to a **standing** fact, where it converts a re-observation
into a new fact — which is why `REPORTED_MEMBER_OF` has **no** such qualifier available
(`allowed_qualifiers = _SCOPE_AND_AUTHORITY`, `domain/predicates.py:498`).

The test is whether the qualified value varies across observations of something that did not change.
Two predicates, one registry, opposite answers, same rule.

## Decision 6 — `role="speaker"` reaches the event feed. The Speaker ELECTION RESULT does not.

**Recorded here rather than in ADR-0016 because nothing below changes a Seat's identity or its
cardinality** — ADR-0016 §2's existing rule ("a referenced Seat is a minted Seat") applies unchanged
to a new reference, and what follows is a finding about the roll-call payload, which is this ADR's
subject.

This is the inventory's strongest finding, and it is an **asymmetry inside one document**.

### The fact that qualifies

`role="speaker"` is, uniquely among everything in the payload:

- **enum-constrained by the publisher** — `vote.xsd:1696-1706`, one of five permitted values;
- **bioguide-keyed** — it sits on a `<legislator>` element whose `name-id` is a bioguide
  (`A000370`-shaped), so the person resolves by the circle's own key, not by name;
- **dated** — by the document's own `action-date`;
- **actually present** — 12 occurrences across the 16-roll sample, against 6,925 `legislator`.

That is a dated, keyed, enum-constrained observation of who occupies an office, which is exactly
`REPORTED_OCCUPANT`: `Person → Seat`, `observed_on` only, no required qualifiers
(`PREDICATES[Predicate.REPORTED_OCCUPANT]`, `domain/predicates.py:430`). And `REPORTED_OCCUPANT` is
one of the predicates that reach the change feed — `EVENT_TYPE_BY_PREDICATE` maps it to
`OCCUPANCY_EVENT` (`application/publication.py:178`), which is `"spine.occupancy.changed.v1"`
(`application/publication.py:154`).

**So it is the only roll-call-derived fact that legitimately reaches the event feed.** Everything
else in the document maps to a predicate the map sends to `None`, or to no predicate at all.

### The blocker, which is ADR-0016 §2 and not a new rule

**There is no Speaker Seat.** The seed corpus mints exactly 20 `seat`-typed URN slugs across
`docs/grounding/proposals/` — the President, the Vice President, the Chief Justice, an Associate
Justice, the Attorney General, 14 department secretaries, the Architect of the Capitol — and none is
a Speaker, nor any other officer of either chamber. The
Speaker appears in the corpus only inside evidence prose, as an *appointing authority* for CBO, GAO
and the Civil Rights Commission.

ADR-0016 §2 forbids asserting against a Seat nobody minted: *"Every Seat ID referenced by any
assertion must have its own node proposal, carrying its own evidence and its own ledger row."* So the
Seat must be minted first, with its own `authority_ref`, and the observation is `unresolved` until it
is.

**The good news, and it distinguishes this from the 24 unsourced secretary seats:** the authority is
already on disk. `docs/grounding/proposals/chart-07.json`, occurrence `chart-07:line-819`, carries
Art. I §2 cl. 5 **verbatim** — *"The House of Representatives shall chuse their Speaker and other
Officers; and shall have the sole Power of Impeachment."* ADR-0016 §2 leaves 24 seats unresolved
precisely because *"the organic statute establishing each secretary's office was not retrieved per
department"*; here it was retrieved, for a different purpose, in a chart that is in MVP scope. The
minting is sourcing work that is already done, not acquisition.

### The fact that is refused

The **Speaker election result** is unresolvable. Roll 2's `vote-result` is `Johnson (LA)` — a
surname and a parenthesised state, with no bioguide and no identifier of any kind. Every candidate in
`<totals-by-candidate>` is the same: `Johnson (LA)`, `Jeffries`, `Emmer`.

SPEC §3.1 forbids resolving a person by name. So **the election of the Speaker emits no event**, and
`vote-result` is retained as an unresolved display string under Decision 1's
`CANDIDATE_SELECTION` treatment.

**The asymmetry is the finding, and it is worth stating plainly because it looks like an error.** On
3 January 2025 the Clerk published two facts about the same person on the same day: *who is
presiding as Speaker* — bioguide-keyed, enum-constrained, publishable — and *who was elected
Speaker* — a surname. We publish the first and refuse the second. A reader who sees an occupancy
observation appear with no election event behind it has not found a gap in ingestion; they have found
the point at which this project declines to guess.

## Decision 7 — what the data refuses to support, with the reason for each refusal

**`state` alone is never evidence toward a Seat.** A House seat is `(state, district)`. `district`
*is* declared in the schema — `vote.xsd:1688`, an optional attribute — and it is **absent from
6,937 of 6,937 rows** in the sample. So the payload names the chamber-member's state and never their
district, which is not enough to identify a seat. The declared-but-absent shape is worth noting on
its own: a consumer reading the XSD would reasonably build a `(state, district)` key and find the
second half always null.

**`state="XX"` is a sentinel, not a state.** Six distinct members carry it across the sample, and all
six are non-state delegates: Norton (`N000147`), Plaskett (`P000610`), Radewagen (`R000600`), Moylan
(`M001219`), King-Hinds (`K000404`), Hernández (`H001103`). A pipeline that treats `state` as a
jurisdiction would mint a jurisdiction `XX` — which, under ADR-0018 §2, would mint it *irreversibly*
into published URNs, since the URN scope segment is validated only against its charset and would
accept it without complaint.

**`majority` is an editorial summary the document does not evidence.** `<majority>R</majority>`
appears at `roll002.xml:4`, and the string `majority` does not occur **anywhere** in `vote.xsd` — the
element is in the payload and absent from the schema. It is a one-letter party code with no date
range, no authority reference, and no relation to any seat or organization. There is no fact here to
assert: which party holds the majority of a chamber is a real institutional fact, and this is not
evidence for it.

**The Senate uses `lis_member_id`, so the free join does not exist there.** Verified on
`vote_119_1_00001.xml`: each `<member>` has exactly `{member_full, last_name, first_name, party,
state, vote_cast, lis_member_id}` — e.g. Alsobrooks / `S428`, King / `S363`, Sanders / `S313`. **No
bioguide anywhere.** ADR-0018 §6 records that bioguide coverage is what makes circle C0 cheap (539
of 539 legislators); that property does not extend to Senate roll calls. A `lis_member_id` →
bioguide crosswalk is **new acquisition**, with its own authority and its own evidence, and until it
exists Senate positions resolve to no `Person` in the spine. Nothing may bridge the gap by matching
`last_name`.

## Consequences

**The two-level position is a shape, not two columns of convenience.** It is the same pattern
`end_openness`, `start_openness` and `cardinality_openness` instantiate elsewhere — ADR-0009's
principle that *"when a value can be absent, the absence carries its own discriminator saying why."*
Here the thing that can be absent is a **mapping**, and `CANDIDATE_SELECTION` plus a retained raw
string is the discriminator that lets "we have the value and it is not a position" be said at all.

**Every roll call is a party-membership observation, and the party entities do not exist yet.** The
`party` attribute is on 6,937 of 6,937 rows. ADR-0011 §0 is the decision that makes them
`EntityType.ORGANIZATION`, and it records why `party="D"` is a reviewed crosswalk rather than a free
join. Those entities are a prerequisite for using this half of the payload at all.

**Activity ingestion is urgent in the way ADR-0013 describes, and in only one direction.** ADR-0018
§0's correction admits activity **going forward**, so every roll call that passes uncaptured is
permanently outside scope — not merely unsynced. The House archive makes this milder than for the
roster files, because an archived roll call is immutable and can be fetched later for any date the
archive still serves; what cannot be recovered is a decision not to be ingesting at all.

**Coverage gains a second denominator, and it is harder than the first.** ADR-0018 §3 requires
per-circle coverage as a published number. An activity feed needs the same, and the honest
denominator is "roll calls in this session", which is knowable — the Senate publishes a vote menu
(659 entries for the 119th's first session), and the House's last roll number is discoverable by
probe. A feed showing some votes with no denominator reads as the record of what a chamber did.

**Two fields are deliberately dropped**, named so their absence is not mistaken for an oversight:
`sort-field` and `unaccented-name` are presentation artifacts of the Clerk's own rendering of a
member's display name, and neither is an identifier. A third, `vote-desc`, is **retained but
optional** — it carried a bill or question description on 12 of the 16 sampled rolls and was an
empty element on the other 4, including roll 2, so a pipeline that requires it will refuse real
documents.

### Required follow-up, in code, which this ADR does not make

Tracked as beads, not here — an ADR names a follow-up and points at it; it is not the tracker.

| # | Follow-up | Bead |
|---|---|---|
| 1 | A `Seat` for the Speaker of the House, `authority_ref` = Art. I §2 cl. 5, sourced from `chart-07:line-819`. Until it exists, Decision 6's observation has nowhere to land | `gov_os-zp6` |
| 2 | The House-volume range in `PREDICATES[Predicate.RECORDED_POSITION]`'s note reads "220k–300k House rows a year"; the measured spread is ~155k–315k (§4) | `gov_os-72y` |
| 3 | The corpus-scan test of Decision 3, keyed on observed values with the roll number in its failure message | `gov_os-8tv` |
| 4 | A `ProceedingItem` per roll-call question, since `proceeding_item` is a required qualifier on `RECORDED_POSITION` | `gov_os-e9v` |
| 5 | `infrastructure/intake/congress_legislators.py` needs a party-as-object paragraph rather than a contradiction of ADR-0011 §0 | `gov_os-8uy` |

Item 3's reason is the one worth keeping in front of a reader: `PositionKind` closes the spine's
level of the vocabulary, and a members test already pins it. Nothing guards the **mapping** from the
clerk's spellings into it, which is where a seventh spelling would land silently.

## Alternatives considered

**A flat enum over the `<vote>` field, migrated when a new value appears.** The obvious design, and
it survives contact with every ordinary roll. Rejected on roll 2: the migration would be "accept a
person's surname as an enum member", repeated every Speaker election, and the enum would accumulate
the names of candidates for an office — which is not a vocabulary, and which `domain/enums.py`'s
generated CHECK constraints would carry into the database.

**Branch the parser on `vote-type`, since the chamber declares which vocabulary it used.** The
reading the schema invites, and it is what `vote-type` looks like it is for. Rejected on measurement:
roll 2 declares `YEA-AND-NAY` and contains no Yea, no Nay, and a surname in `vote-result`. The
declared type and the actual range are independent, and a parser trusting the declaration fails
**silently** on precisely the highest-profile vote the chamber takes.

**Generate the vocabulary from `vote.xsd`.** Rejected on Decision 3's measurement: every field worth
constraining is `xsd:string`, and the single vocabulary the schema names it names in an
`xsd:annotation` comment that the data contradicts three ways. One field — `role` — genuinely is
pinned, and that one *is* generated from the schema. Generating from a schema that constrains nothing
would produce a test that passes vacuously, which is worse than no test.

**Emit a `spine.*` event per member position so the activity feed is visible immediately.** Rejected
twice over: it is ADR-0014 Decision 1's category error (a per-member position changes no published
state, so under G10 it emits nothing), and ADR-0014 Decision 5 already refused the generic event type
that would carry it. Decision 4 adds only the magnitude — ~157,000 to ~313,500 House rows a year —
which makes the refusal cheaper to keep than to revisit.

**Qualify party membership by `rollcall-num` and keep one bulk snapshot.** Rejected in Decision 5:
qualifiers are part of fact identity (SPEC §7.2 / ADR-0014 Decision 6), so it would turn ~435
standing membership facts into ~313,500 one-shot facts and leave the standing question unanswerable.
Per-roll-call snapshots cost granularity instead, and granularity is an acquisition concern rather
than a modelling one.

**Resolve the Speaker election winner by matching `vote-result` against the member list.** Tempting,
and on roll 2 it would even work — `Johnson (LA)` matches exactly one sitting member's `sort-field`.
Rejected: SPEC §3.1 forbids resolving a person by name, and the failure mode is a namesake, which
ADR-0018 §6 states will *"look like a data-quality defect"* and must be left unresolved anyway. A
match that works on the case in front of you is how a name-based join gets shipped.

**Treat `(state, district)` from the roll call as evidence toward a House member's Seat.** Rejected
on the payload: `district` is declared at `vote.xsd:1688` and absent from all 6,937 rows, and
`state="XX"` covers six delegates who hold no state's seat. Whether a House district is a Seat or a
cardinality-N membership under ADR-0016 §3 is a live question; this ADR does not answer it, because
the roll call supplies no evidence either way.
