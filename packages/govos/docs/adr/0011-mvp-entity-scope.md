---
adr: 11
title: "MVP entity scope: the main machinery first"
aliases:
  - "ADR-0011"
status: Proposed
date: 2026-10-05
amended:
  - 2026-10-08
tags:
  - adr
  - domain-model
  - scope
related:
  - "[[0004-domain-full-protocol-thin-p0]]"
  - "[[0007-spine-as-view-layer]]"
  - "catalyst-spine-handoff/SPEC.md §11.2, §11.4"
  - "[[0014-event-kinds-and-person-activity]]"
  - "[[0018-scope-expansion-in-concentric-circles]]"
  - "[[0019-congressional-activity-vocabulary]]"
---

# ADR-0011 — MVP entity scope: the main machinery first

**Amended 2026-10-08 — see §0, which admits the first entity this ADR's own
forward note anticipated**
**Related:** [[0004-domain-full-protocol-thin-p0|ADR-0004]] (protocol-thin P0), [[0007-spine-as-view-layer|ADR-0007]] (view layer), `catalyst-spine-handoff/SPEC.md` §11.2, §11.4,
[[0014-event-kinds-and-person-activity|ADR-0014]] (a difference is not an event), [[0018-scope-expansion-in-concentric-circles|ADR-0018]] §0 (current activity), [[0019-congressional-activity-vocabulary|ADR-0019]] (the roll-call payload)

## 0. Amendment — a political party is an `EntityType.ORGANIZATION`

Owner direction, 2026-10-08: mint political parties as `EntityType.ORGANIZATION` entities.

**Recorded here rather than in a new ADR because this ADR already made the claim and this is its
first exercise** — the "Forward note on 'oligarchs'" below states that "`Organization` and `Person`
are already generic, and non-government actors need no new entity type", and a party is the first
non-government actor to arrive under it.

### The tension, stated rather than smoothed over

A political party is a **private voluntary association**. It holds no statutory authority, it has no
seat the government fills, and no retrieved federal authority constitutes it.

The enum itself does not forbid this. `domain/enums.py:39-61` defines `EntityType` and constrains
only what `INSTITUTIONAL_SCOPE` is *not* — nothing there says `ORGANIZATION` means an organ of
government. But **the convention is narrower than the type**, and it is visible in the corpus rather
than in a docstring: of the 142 distinct `org`-typed URN slugs across `docs/grounding/proposals/`,
every one is a federal body or a federally chartered or sponsored entity. The nearest thing to a private
association is chart 06 — `federal-national-mortgage-association`,
`federal-home-loan-mortgage-corporation`, `national-railroad-passenger-corporation`,
`corporation-for-public-broadcasting` — and this ADR **deferred that chart**, with the reason stated
<!-- The inline operator note below contests this deferral; the contradiction is held by gov_os-g2k. -->
in its own table: *"Chartered or sponsored entities, not organs of government. Several are **not
federal agencies at all**, which is why their `us-federal` namespace segment was flagged."*

| operator note: we a re goign to want to include these above

A party sits further outside that boundary than anything chart 06 contains. So this amendment is the
first time an `ORGANIZATION` in this repository is not an organ of government, and the convention it
bends is real even though no code enforced it.

**The alternative was a new entity type, and it was rejected.** `PARTY` as an `EntityType` member
would be a migration plus regenerated CHECK constraints (`domain/enums.py:14-17`: "Adding a member
is a migration"), and ADR-0018 §2 records that the URN `<type>` segment is the *closed* one — adding
a type is additive but not free. It would buy a distinction the predicate registry does not need:
the thing a party is the object of, `REPORTED_MEMBER_OF`, is typed `Person → Organization`, so a new
type would require widening it, which is the "one predicate answering two questions" that SPEC §4's
opening rule forbids. The honest record is one type with a boundary stated in prose, not a second
type that buys nothing.

### No schema change is required, and that was verified against the registry

Read in `PREDICATES[Predicate.REPORTED_MEMBER_OF]`, `domain/predicates.py` — line numbers as of
2026-10-08, where the entry begins at `:489`; the file is under concurrent edit and moved sixteen
lines while this amendment was being written, so the field name is the citation and the number is a
hint.

| Field | Value | Where |
| --- | --- | --- |
| `subject_types` | `_PERSON` | `:492`, alias at `:57` |
| `object_types` | `_ORG` | `:493`, alias at `:55` |
| `temporal_forms` | `_OBSERVATION_ONLY` — `observed_on` only | `:495`, alias at `:67` |
| `required_qualifiers` | `frozenset()` — none | `:499` |
| `required_source_kinds` | `None` | `:496` |
| `allowed_qualifiers` | `{scope, authority_ref, condition}` — **no slot for a party code** | `:498`, alias at `:71` |

So `REPORTED_MEMBER_OF(person → party)` type-checks exactly as written, and it is admissible at
intake without a list edit, because `admissible_predicates()` computes admissibility from
`temporal_forms == {observed_on}` rather than from an enumeration
(`domain/intake.py:99-116`).

### What it unlocks: a party switch becomes a DIFFERENCE

Every `<legislator>` element on a House roll call carries `party`. Measured 2026-10-08 over 16
archived 2025 rolls — 6,937 `recorded-vote` rows — the attribute is present on **6,937 of 6,937**
(`D` 3,424 · `R` 3,513), and the document is dated by its own `action-date`. A roll call is therefore
a **dated observation of party membership for every voting member of the chamber**, which is a far
better temporal grade than the committee rosters ADR-0014 had to work with: those carry *"zero date
keys of any kind."*

And because the observation is dated, **a party switch is visible as a difference between two
observations.**

**A difference is not an event**, and that is ADR-0014 Decision 1's category error, named: *"A
difference between two representations is a *difference*. Calling it an event is what made all three
collapse together."* The storage already enforces it here rather than leaving it to be remembered:
`EVENT_TYPE_BY_PREDICATE` maps `Predicate.REPORTED_MEMBER_OF` to `None`
(`application/publication.py:191`), so no party-membership change can reach `GET /v1/changes` at
all. That is a **declared gap** rather than a fall-through — the map is
total and `test_every_predicate_has_an_event_decision` fails if a predicate is added and forgotten
(`application/publication.py:132-144`).

### Three things this amendment does not license

**1. `party="D"` does not resolve itself.** The source's key for a party is a one-letter chamber
code, and SPEC §3.1 forbids resolving an entity by name — §6 of ADR-0018 states the rule for this
project as *"use the circle's own key, never a name."* No retrieved authority supplies a party
identifier at all. So the party entities are a **small reviewed minting decision**, each with its
own `authority_ref`, plus a declared code→URN crosswalk that is itself a recorded assumption
(`gov_os-8fz` — no party entity has been minted, so this decision is not yet load-bearing). This
is the opposite of the bioguide join that makes circle C0 cheap, and ADR-0018 §6's table gains a row
it cannot fill from a source.

**2. `Independent` is not a party.** Verified on the Senate's own payload
(`vote_119_1_00001.xml`, retrieved 2026-10-08): `party` is `I` for King (`lis_member_id` `S363`) and
Sanders (`S313`). "Independent" is the **absence** of party membership, not an association anyone
belongs to; minting an organization for it would fabricate an institution out of a null. The
institutionally meaningful fact about those two senators — which caucus they sit with — is **not in
the payload at all**, so it is not available and must not be inferred from the letter.

**3. Party spellings are not one vocabulary.** Five spellings across the retrieved sources, which is
why the code→entity crosswalk has to be declared rather than derived:

| Where | Spellings |
| --- | --- |
| House `legislator@party` | `D`, `R` |
| House `totals-by-party/party` | `Republican`, `Democratic`, `Independent` |
| House `vote.xsd` annotation prose (`allowed-values`) | `democrat, republican, independent, other` |
| Senate `member/party` | `D`, `R`, `I` |
| `congress-legislators/legislators-current.yaml` | `Democrat`, `Republican`, `Independent` |

The third row is prose inside an `xsd:annotation` and binds nothing — ADR-0019 records that finding
in full, because the schema named a vocabulary in a comment and the data ignores it three ways.

### Required follow-up, in code, which this ADR does not make

Tracked as `gov_os-8uy`. The reasoning below stays here because it is the reason the follow-up is
narrow — the docstring it amends is *correct*, and the amendment must not be mistaken for a reversal.

`infrastructure/intake/congress_legislators.py:30-34` states that the adapter *"does not read
`title`, `party` or `rank` into a claim"*, because *"`REPORTED_MEMBER_OF`'s registered qualifiers are
`scope`, `authority_ref` and `condition`; none of the three fits, and qualifiers are part of fact
identity (SPEC §7.2)."*

**That reasoning is correct and this amendment does not overturn it.** `party` is still not a
qualifier, and putting it there would still shatter fact identity. What changes is that `party`
becomes an **object** of its own separate assertion — a case that docstring does not contemplate,
and which therefore reads as a silent contradiction of this ADR until it is amended.

`legislators-current.yaml` then becomes a second party-membership source, with a scope limit
attached: it carries **2,791** `party:` values over its 539 members because the value sits on every
*term*, and under ADR-0018 §0 only the **current** term's party is in scope — the historical terms
are exactly the backfill §0 refuses.

## Context

The seed grounding run dispositioned all 398 source occurrences (232 nodes, 166 relations) against
citable federal authorities. Coverage is exact. But 119 occurrences need a human decision, and the
expensive ones cluster in parts of the graph that are **not the government's operating machinery**.

Owner direction: *"descope things that don't go to the MVP… that might be cabinet stuff, we will add
phase 2 entities later, eventually we will even add oligarchs but right now the main machinery."*

This does **not** retract the full-reconciliation decision. §11.2 requires every occurrence to carry
a disposition, and every one does. §11.4 separately anticipates exactly this split:

> *"Prioritize the main legislative/executive/judicial institutions, the source-chart departments,
> and selected agencies while retaining the full reconciliation ledger."*

So: **the ledger stays complete at 398; the MVP seed publishes a subset.** Nothing is discarded,
re-opened, or made unauditable.

## Decision

Define "the main machinery" as **the three constitutional branches and how authority moves between
them**. Everything else is phase 2.

### In the MVP seed

| Chart | Content | Why it is machinery |
|---|---|---|
| 00 | System map, branch scopes | The root. Without it there is no graph |
| 01 | Legislative institutions | Congress, both chambers, committees, support agencies |
| 02 | Executive leadership | President, VP, EOP, departmental leadership |
| 03 | Executive departments and components | The institutions that execute |
| 04 | Courts and judicial institutions | The judiciary |
| 07 | Cross-branch powers and process flow | **How authority actually moves** — arguably the most machinery of all |

### Deferred to phase 2

| Deferred | Occurrences | Why it is not machinery |
|---|---|---|
| Chart 05 — independent and semi-independent agencies | 53 | Real institutions, but a long tail. Mostly a *classification* exercise: 45 nodes, 8 arrows. They exercise delegated authority rather than constituting it |
| Chart 06 — government corporations and GSEs | 36 | Freddie, Fannie, Amtrak, CPB. Chartered or sponsored entities, not organs of government. Several are **not federal agencies at all**, which is why their `us-federal` namespace segment was flagged |
| The Cabinet as an entity | 2 nodes + the `MEMBER_OF` half of 15 relations | See below |
| The classification / taxonomy layer | — | See below |

### The Cabinet descope is surgical, not a deletion

All 15 `MEMBER_OF` assertions are `chart-02:line-205` … `line-221`, and each was already
dispositioned **`split`** into `LEADS; MEMBER_OF`. So:

- **Keep the `LEADS` half.** "The Secretary of State seat leads the Department of State" *is* the
  machinery, and it is what the derived `HEADS` rule (§7.1 R2) consumes.
- **Drop the `MEMBER_OF` half.** Cabinet membership is advisory. It confers no authority the
  departmental leadership relation does not already carry, and `INPUT_REVIEW.md` warns that an
  institution called "Cabinet" is not itself the individual office being filled.

This is the `split` disposition paying for itself: because the arrow was decomposed into two narrow
claims rather than one bundled edge, half can be published and half deferred **without re-opening
the occurrence**. A single `retained` edge would have forced an all-or-nothing choice.

### Accept the classification layer's absence rather than build it

The audit raised that zero `CLASSIFIED_AS` and zero `BROADER_THAN` assertions exist — "the
classification layer does not exist." Under this ADR that is **resolved by scope, not by work**:
taxonomy is deferred, so its absence is correct rather than a defect.

Two consequences worth stating:

- The 8 nodes typed `Taxon` need a decision anyway, and three of them —
  `U.S. Courts of Appeals`, `U.S. District Courts`, `Territorial Courts` — are **court-type
  classifications inside the judicial machinery**. Deferring the *taxonomy structure* must not
  silently delete them. They stay in MVP as whatever the §4 decision concludes they are; what is
  deferred is `BROADER_THAN` hierarchy and parallel legal-purpose schemes. The §4 decision about
  what the eight `Taxon` nodes *are* is still outstanding, and `domain/predicates.py:708-712`
  blocks on it (`gov_os-adn`).
- ADR-0005's SKOS alignment is unaffected. It reserves the mapping; it never required P0 to populate
  a concept scheme.

## Impact

| | Occurrences | Needs review | CRIT + HIGH findings |
|---|---:|---:|---:|
| **MVP** | **307** | **148** | **75** |
| Phase 2 | 91 | 46 | 50 |
| Total (ledger unchanged) | 398 | 194 | 125 |

**Forty percent of the severe findings leave the MVP critical path** — 50 of 125 — for 23% of the
occurrences. That asymmetry is the whole argument: the deferred charts were generating
disproportionate decision cost. Chart 05 alone carried 35 HIGH findings, overwhelmingly from
asserting statutory existence out of publication presence, which is a question about the long tail
of agencies rather than about the machinery.

Surviving MVP predicates: `COMPONENT_OF` 47 · `IN_SCOPE` 32 · `LEADS` 16 · `MEMBER_OF` 15 (dropping
to 0 published) · `CONSENTS_FOR` 8 · `REVIEWS_DECISIONS_OF` 6 · `NOMINATES_FOR` 5 · `APPOINTS_TO` 4 ·
`ADVISES` 2 · `GOVERNS` 1 · `FUNDS` 1 · `SEAT_OF` 1.

That set still exercises every mechanism the spine exists to prove: containment, scope membership,
leadership, the three appointment capabilities, and appellate review.

## Consequences

**Deferred is not hidden.** §11.2 requires unresolved and deferred items to remain inspectable and
to *not* become published edges by default. Phase-2 occurrences keep their dispositions and
evidence in the ledger, carry `mvp_scope=phase_2`, and the UI's coverage view reports them
honestly — "91 occurrences deferred to phase 2," never a silently smaller graph presented as
complete. ADR-0007's coverage panel is where this surfaces.

**The eight named views still work, with two reporting as deferred.** SPEC §13.2 lists
"Independent agencies by function" and "Government-related corporations" as views 6 and 7. Both
exist, both report zero published entities and a deferred count. That is the honest rendering and
it is better than removing the views, because it shows the shape of what is missing.

**Re-scoping is cheap by construction.** Promoting chart 05 to MVP later is a change to a scope
column plus working its 26 flagged decisions — not re-grounding. The evidence, URNs, and rationales
are already written and checksummed against a dated authority snapshot.

**Forward note on "oligarchs."** The owner flags private actors and influence networks as an
eventual direction. Nothing here forecloses it: `Organization` and `Person` are already generic, and
non-government actors need no new entity type. What they *would* need is new predicates (funding,
ownership, influence relations) with their own evidence standards, and a clear boundary so an
attributed allegation never renders as an established institutional fact — SPEC §15 already
requires that separation. Explicitly **not now**, and not a P0 design input.

## Alternatives considered

**Keep all 398 in the MVP seed,** per the earlier full-reconciliation decision. Rejected as a
*publication* scope while retained as a *reconciliation* scope — the distinction §11.4 draws. The
reconciliation is done and keeps its value; publishing the long tail would carry 50 severe findings
through the first acceptance gate for entities that do not constitute government authority.

**Defer charts 05 and 06 but keep the Cabinet.** Rejected: the Cabinet is the clearest case of a
node that looks structural and is not. It has no leadership seat of its own, confers no authority,
and `INPUT_REVIEW.md` explicitly warns against treating it as the office being filled. Keeping it
would mean publishing 15 `MEMBER_OF` edges whose institutional content is already carried by
`LEADS`.

**Defer chart 07 as well,** on the grounds that process flow is harder than structure. Rejected
firmly — chart 07 *is* the machinery. It carries `CONSENTS_FOR`, `NOMINATES_FOR`, and
`APPOINTS_TO`, which are the capabilities the spine's whole appointment model rests on, and ADR-0010
needs them to express proceedings at all. A structural graph with no authority flow would miss the
point of the project.
