---
adr: 18
title: "Scope expansion in concentric circles, with gates between them"
aliases:
  - "ADR-0018"
status: Proposed
date: 2026-10-07
amended:
  - 2026-10-07
corrected:
  - 2026-10-08
tags:
  - adr
  - scope
related:
  - "[[0005-standards-aligned-semantic-layer]]"
  - "[[0011-mvp-entity-scope]]"
  - "[[0014-event-kinds-and-person-activity]]"
  - "[[0016-seat-identity-and-cardinality]]"
---

# ADR-0018 — Scope expansion in concentric circles, with gates between them

**Amended 2026-10-07 — see §0, which removes about half the volume** ·
**Corrected 2026-10-08 — see §0's correction, which admits CURRENT activity and withdraws one of
§0's four `OUT` lines in part**
**Related:** [[0005-standards-aligned-semantic-layer|ADR-0005]] (identifiers — **and the reason one decision here cannot wait**), [[0011-mvp-entity-scope|ADR-0011]] (MVP
scope), [[0014-event-kinds-and-person-activity|ADR-0014]] (observation versus tenure), [[0016-seat-identity-and-cardinality|ADR-0016]] (seat identity and cardinality)

## 0. Amendment — current state only. No historical backfill.

Owner direction, same day: *"we don't need historical figures for now, we are not going to analyse
the voting record of a politician or from 30 years ago — that sort of data is moot."*

This is a scope **reduction** and it removes roughly half the available rows. Recorded as an
amendment rather than folded in silently, because the original tables counted history and a reader
comparing them to the sources would otherwise find them wrong.

**The line, stated precisely, because it is easy to get backwards.** A current tenure's *start date*
is in scope — that is the extent of a present fact, not history. What is out of scope is
reconstructing tenures that have already **ended**, and anything about activity (votes, sponsorship)
rather than office-holding.

```
IN   current officeholder + the date their tenure began   ->  OCCUPIES [begin, continues)
IN   a position currently vacant, with its authority      ->  explicitly_vacant
OUT  people who have left office; ended tenures
OUT  voting records, sponsorship, past proceedings        ->  WITHDRAWN IN PART, see below
```

### Correction 2026-10-08 — CURRENT activity is IN. Reconstruction of past activity is not.

> **Corrected 2026-10-08.** The `OUT` line above read `voting records, sponsorship, past
> proceedings`, and the paragraph above it put "anything about activity (votes, sponsorship) rather
> than office-holding" out of scope. **The categorical exclusion of *activity* is withdrawn.** The
> reasoning that produced it is not withdrawn and is not weakened — it survives intact, because it
> was always an argument about **backfill**, never about activity. The correction is kept visible
> because the original line conflated two operations the owner's own words already distinguish, and
> because a reader who later found a vote in the graph while this table said votes were out of scope
> would reasonably conclude the scope had doubled in silence.

**Why the line was drawn there.** §0's whole subject is that history is not reconstructed, and the
sentence the owner gave for it names a voting record as the example: *"we are not going to analyse
the voting record of a politician from 30 years ago."* Taken as written, that sentence is about
**reaching backwards**, and "voting records" was the thing being reached for. The original line
promoted the example into a category and put *all* activity out — which is the conflation, and it is
exactly the same conflation §2 of this ADR records for the jurisdiction vocabulary: **adding and
changing are not the same operation**, and here **observing and reconstructing are not the same
operation.**

**What changed.** Owner direction, 2026-10-08: current activity is admitted **going forward**. A
vote cast from now on, observed as it happens, is in scope. Reconstructing a member's past voting
record is not. A 30-year-old voting record is still out — and it is out for the reason it was always
out, which is that it is history we did not observe, not because it is a vote.

**Where the line now sits.**

```
IN   a vote cast FROM NOW ON, observed as the system observes it
IN   current officeholder + the date their tenure began   ->  OCCUPIES [begin, continues)
IN   a position currently vacant, with its authority      ->  explicitly_vacant
OUT  people who have left office; ended tenures
OUT  past proceedings
OUT  sponsorship — not admitted here; a separate decision, not yet made
OUT  ANY activity predating the system's own observation of it, a member's
     prior voting record included
```

**What stays OUT, enumerated, so the correction cannot be read as opening everything.** Ended
tenures. People who have left office. Past proceedings. Sponsorship — which this correction does
**not** admit and does not decide; it stays out until someone decides it separately. And
reconstruction of any activity predating our own observation of it, which is the general rule the
voting-record example was an instance of.

**The discipline is the one §0 already states, applied to a second axis.** *"History starts accruing
at first capture; it is never reconstructed."* That sentence was written about officials and it
governs activity too: from the first capture onward the activity record grows forward, and we do not
reach backwards. So admitting current activity adds an **urgency**, not a backfill — ADR-0013's
argument, extended a second time.

One caveat, because the urgency is not identical for every activity. The rule above is at its
strictest for a source that publishes *state* and overwrites it — the Senate nomination buckets, the
committee rosters — where an uncaptured day is gone. A **House roll call is archived and immutable**,
so a roll we did not capture on the day can still be fetched afterwards; what the scope rule forbids
is reaching back past the point where the system started observing at all. ADR-0019's Consequences
states this distinction for roll calls specifically.

**What this does not change.** The circles and their gates (§1) are about office-holding populations
and are untouched; activity is a different axis crossing them, the way §1b's military layer is a
cross-cut rather than a ring. Bitemporality is unaffected for the same reason as before — ADR-0004
keeps effective and recorded time from the first row regardless. And §3's coverage rule now has a
second denominator to be honest about: a partial activity feed presented without one reads as *the*
record of what a legislature did.

The design for the first activity in scope — congressional roll-call voting — is **ADR-0019**, which
also records what those payloads refuse to support.

### What this changes

| | Original | Current-state only |
| --- | --- | --- |
| Plum Book usable rows | 18,051 | **9,780** (6,942 filled + 2,838 vacant) |
| C1 — PAS | 1,684 | **1,063** (695 filled + 368 vacant) |
| C2 — full appointee layer | 18,051 | **9,780** |
| `congress-legislators/executive.yaml` | 80 historical executives | **out of scope** |
| C3 — judiciary | every judge since the founding | **sitting judges only** — a far smaller acquisition |

**Bitemporality is unaffected.** ADR-0004 keeps effective time and recorded time from the first row
as a non-negotiable, and that stands. The decision here is about what we *backfill*, not about what
the schema records.

### History starts accruing at first capture; it is never reconstructed

This is the same discipline `ROADMAP.md` already states for the Senate nomination buckets — *"state,
not history: the file **is** the current state and resets at sine die, so every uncaptured day is
permanently lost."* Applied to officials: from the first capture onward, a succession produces a
closed predecessor tenure and an open successor one, and the record grows forward. We simply do not
reach backwards.

### A correction to this ADR's own Consequences

The original text said the backfill would exercise the `ended_date_unrecorded` machinery at volume,
citing **8,232 historical tenures with a start and no end**. Those rows are now out of scope, so
that claim is withdrawn: the exclusion-constraint defect fixed on 2026-10-07 will **not** be
exercised 8,232 times on day one.

It is still required, and the reason is worth keeping. The first succession after first capture
produces exactly that shape — a predecessor whose end date no source recorded — and without the fix
it would block its successor on the same seat. So the defect moves from "fires immediately at
volume" to "fires on the first real change", which is a better place for it to have been found than
in production.

The `01/01/0001` sentinel finding is unaffected: **49 rows** carry it, the schema refuses sentinel
dates outright, and they must become `started_date_unrecorded` (`gov_os-2bm` — the enum value ships
at `migrations/versions/7589d912a344_baseline_domain_schema.py:469`; the rows were never converted).

## Context

Owner direction: *"I want to track every single public official, starting with the core of the
government and expanding outward in circles from there."*

The destination in `ROADMAP.md` says "the US federal government". This widens it to **every public
official**, which is a different order of magnitude and a different sourcing problem, and the
roadmap already carries the warning this ADR has to answer:

> **Scope growth into the long tail.** The grounding run showed the deferred charts carried **40% of
> the severe findings for 23% of the occurrences.** The machinery is a much better investment than
> the agency tail, and that ratio will recur.

That warning is correct, and it is the argument *for* circles rather than against them. A circle is
not a slice of the same work repeated — each one is defined by **the machinery it needs that the
previous one did not**. The gate between two circles is that machinery.

### What is already on disk, verified

Measured from `docs/grounding/authorities/`, all checksummed in `MANIFEST.json`:

| Source | `as_of` | Verified content |
| --- | --- | --- |
| `opm-plum-all.csv` | 2026-06-15 | 18,051 rows · 9,780 current (6,942 filled + 2,838 vacant) · 1,684 PAS · 762 distinct PAS titles · 7,139 distinct titles · 12,072 distinct person ids · 174 agencies · 1,243 organizations |
| `congress-legislators/legislators-current.yaml` | — | **539 current members · 539 of 539 carry a `bioguide` id** |
| `congress-legislators/committees-current.yaml` | — | 49 committees · 230 committee and subcommittee rosters |
| `congress-legislators/executive.yaml` | — | 80 historical executives |
| `federal-register-agencies.json` | — | 473 agencies with `parent_id` / `child_ids` |
| `govman/GOVMAN-2025-12-31.xml` | 2025-12-31 | 105 top-level entities · 7 `Category` values · `LegalAuthority` · `LeaderShipTables` |

**Circles 0 through 2 are fully sourceable from data already retrieved.** Everything beyond them
requires new acquisition, and that is the single most useful line in this document.

### What is NOT verified

Stated as estimates because no retrieved source backs them yet, and this project does not publish
numbers it has not counted: Article III judgeships, state legislators, Senior Executive Service
size, and total US elected officials. Each is an acquisition task before it is a scope figure.

## Decision

### 1. Seven circles, each gated on the machinery it introduces

| Circle | Population | Source | The gate that must land first |
| --- | --- | --- | --- |
| **C0 — constitutional core** | 539 Congress + SCOTUS + Cabinet + President/VP | on disk | **none** — see §2; the scope convention is advisable, not blocking |
| **C1 — Senate-confirmed executive** | 762 distinct PAS titles · 1,063 current | on disk (Plum) | the appointment-process reducers |
| **C2 — full political appointee layer** | 9,780 current | on disk (Plum) | **coverage accounting** (§3) |
| **C3 — federal judiciary** | unverified | needs acquisition | historical tenure at volume |
| **C4 — federal senior career service** | unverified | partly Plum | person identity without an appointment record |
| **C5 — state** | unverified | needs ~50 adapters | **evidence standard per jurisdiction** (§4) · the scope convention, before fifty adapters arrive |
| **C6 — local** | unverified, very large | **no authoritative source exists** | a decision this ADR does not make (§5) |

A circle is not started until its gate is closed. The gate is the deliverable; the rows are the
easy part.

### 1b. The military is a CROSS-CUT, not a ring

**Amended 2026-10-07** on owner direction ("add military layer as well").

It does not sit at a distance from the core, so numbering it C7 would be wrong. It intersects C0 (a
service department is a department; the Secretary of Defense is Cabinet), intersects C1 (32 current
PAS positions sit in military departments), and needs machinery none of the civilian circles do.

**The gate is one distinction: a rank is not a billet.**

| | Is | Models as |
| --- | --- | --- |
| **Billet** — "Commander, U.S. Indo-Pacific Command" | a distinguished office with statutory or command authority, held by one officer at a time | a **Seat**, exactly as ADR-0016 §3 treats a distinguished office |
| **Rank** — "General", "Admiral" | a grade held by the *person*, carried between assignments, conferred by a separate process | **not an office at all** — a property of the person's service record |

Conflating them is the modelling error this layer exists to avoid, and it is the attractive mistake:
a roster says "General Smith, USINDOPACOM" and the obvious reading collapses a grade and an office
into one fact. An officer keeps the rank when the billet changes, and a billet outlasts every officer
who holds it.

**Scope boundary.** Flag and general officers, Senate-confirmed positions, and the command structure
as organizations. **Not every service member** — roughly a million-plus uniformed personnel are not
public office-holders in the sense this project tracks, and pretending otherwise would make the
coverage denominator meaningless.

**Senate-confirmed promotions arrive EN BLOC, and the proceedings model already fits.** A single
nomination can cover hundreds of officers, where civilian PAS is one nomination per position. That is
precisely ADR-0010's `Proceeding` with many `ProceedingItem`s — and ADR-0010's §8.1 requirement that
"a case-level outcome must never be broadcast to every item in a partitioned proceeding" stops being
hypothetical here, because a bulk military list is the partitioned case.

**Sourcing: nothing on disk.** Verified — the Plum Book is the civilian political-appointee book and
contains no uniformed billets (the 59 titles matching a command-billet shape are all civilian boards
and commissions). GOVMAN carries only three defense entities at top level. The Federal Register has
23. So the civilian DoD structure is sourced and the uniformed structure is not.

**Civilian control is itself an institutional relation worth publishing** — Secretary of Defense,
service secretaries, the chain of command — and it is expressible with `LEADS` and `COMPONENT_OF`
without any new predicate.

### 1c. The seed's first real continuity decision, found in the data

Two retrieved authorities, six months apart, name the same institution differently:

| Source | `as_of` | Name |
| --- | --- | --- |
| `govman/GOVMAN-2025-12-31.xml` | 2025-12-31 | **Department of Defense** |
| `opm-plum-all.csv` | 2026-06-15 | **OFFICE OF THE SECRETARY OF WAR** (908 rows) |

This ADR does not decide which is right, and that is the point: SPEC §3.1 requires an **explicit
sourced identity/continuity decision**, and ADR-0005 §3 supplies the rule — a rename keeps one
identifier and gets no change event; an abolition-with-successor mints a new identifier and gets one.
Two official sources disagreeing is a `conflicts` row, not a name to pick.

It is worth noting because it lands on the most prominent department in the executive branch, in the
first circle, in data already on disk — so the continuity machinery is exercised immediately rather
than theoretically.

### 2. The jurisdiction vocabulary is OPEN and stays open. Only the convention is worth writing down.

> **Corrected 2026-10-08.** This section previously read "The jurisdiction vocabulary is decided
> NOW, before C0 publishes anything", called itself "the one decision in this ADR that cannot wait",
> and described it as irreversible and blocking C0. **That was wrong, and it was wrong by conflating
> two different operations.** The correction is kept visible because the conflation is an easy one
> and the original framing would have manufactured a blocker that does not exist.

**Adding a value and changing a value are not the same operation.**

| Operation | Cost | Available |
| --- | --- | --- |
| **Adding** a new jurisdiction — `us-state-ca` alongside `us-federal` | **none.** No existing identifier changes, no code change, no migration | **always, forever** |
| **Changing** the grammar, or re-spelling a jurisdiction already published | rewrites identifiers other parties and the graph already hold | expensive, and only this one is near-irreversible |

Only the second is what ADR-0005's lock-in warning is about. The first is free.

**Verified by execution, 2026-10-08.** The scope segment is validated against **no closed vocabulary
at all** — `Urn.__post_init__` checks it only against the segment charset (lowercase alphanumerics
with single internal hyphens). There is no scope enum, and nothing to extend. Every one of these
minted and round-tripped through `parse()` with **zero code changes**:

```
urn:catalyst:gov-os:seat:us-federal:some-office
urn:catalyst:gov-os:seat:us-state-ca:some-office
urn:catalyst:gov-os:seat:us-county-ca-alameda:some-office
urn:catalyst:gov-os:seat:us-city-ca-oakland:some-office
urn:catalyst:gov-os:seat:us-school-district-ca-oakland-unified:some-office
```

So the existing grammar already expresses every jurisdiction level in C0 through C6, and C5 and C6
need no decision from C0 to proceed. **Nothing here blocks anything.**

#### What is actually worth doing early, and it is small

Not a decision — a **convention**, plus a test. The real risk is not irreversibility, it is **drift**:
three spellings of one jurisdiction (`us-state-ca`, `california`, `ca-us`) arriving from three
different adapters, which is the same failure ADR-0012 §3 records upstream where a derived segment
diverged from a declared one. A convention plus a test that new scopes conform costs almost nothing
and can be **tightened later** — tightening a convention is additive too, because it constrains what
arrives next rather than rewriting what already exists.

The one thing a convention cannot fix retroactively is a jurisdiction already published under a
spelling we later regret. That is the whole residual risk, and it argues for writing the convention
down before C5 brings fifty adapters — not for blocking C0, which uses exactly one scope.

#### The closed segment is `<type>`, and it is still additive

For contrast, since the two are easy to mix up: the **type** segment *is* closed — `parse()` resolves
it through `EntityType`, so an unknown type is refused. Adding an entity type therefore needs a code
change and a migration, because the database CHECK constraints are generated from the enum. That is
still **adding**, in a reviewed diff. It is not irreversible either.

**`<scope>` is a jurisdiction, not a dataset.** That distinction already exists and must survive
widening: `us-federal` is the jurisdiction, `federal`/`demo` is which database.

**The genuinely hard case is not the vocabulary.** It is a jurisdiction that *changes shape* — a
redistricted legislative district. ADR-0005 §3's rename-versus-successor rule governs it (a rename
keeps the identifier; an abolition-with-successor mints a new one), and a redistricted seat is
arguably a successor. That is a C5 question and it can be answered at C5.

### 3. Coverage becomes a published number, not a footnote

At C0 the denominator is known and small. At C2 it is 9,780. Beyond that the denominator is itself
an estimate. So coverage stops being a ledger detail and becomes **a first-class, honest, per-circle
figure the UI must show**: *"1,063 of 9,780 current positions in this circle; this circle is one of
seven, and circles 3 through 6 are not started."*

This is the existing honesty rule applied to the new axis. SPEC §11.2 already requires unresolved
items to stay inspectable and unpublished, and ADR-0007 already forbids a silently smaller graph
presented as complete. Widening makes that failure far easier and far more damaging: a map showing
1,063 officials with no denominator reads as *the* map of American public office.

**The denominator must be sourced like any other claim.** An estimate with no retrieved authority is
reported as unknown, not as a number someone remembers.

### 4. The evidence standard degrades by circle, and must say so

Federal sources are official: GPO, OPM, the Federal Register. State sources are fifty different
authorities in varying formats. Local sources are mostly not machine-readable and often not
published at all.

So `required_source_kinds` becomes **per-predicate and per-jurisdiction**, and the publication-mode
boundary matters more the further out a circle sits. A claim about a county clerk sourced to a
newspaper is not the same kind of record as a PAS appointment sourced to the Federal Register, and
the system must not render them identically.

### 5. C6 is not authorised by this ADR

Local office is the only circle with **no authoritative source at all**. Reaching it means either
adopting a non-government source class as sufficient for publication, or not going there. That is a
decision about what this project is willing to assert, and it is deferred deliberately rather than
left as an implied "eventually".

### 6. Person identity: use the circle's own key, never a name

Identity resolution degrades with the circles and the project's rules already forbid the convenient
fix. SPEC §3.1: names are not identity keys and **namesakes never merge on name similarity**.

| Circle | Available key | Consequence |
| --- | --- | --- |
| C0 Congress | `bioguide`, verified **539 of 539** | solved; no matching needed |
| C1–C2 | OPM `Individual Unique ID`, 12,072 distinct | solved within Plum; an OPM-internal id, so it belongs in `external_identifiers`, never in the URN |
| C3–C4 | partial | per-source |
| C5–C6 | typically none | **duplicates will persist, correctly** |

The last row is the one to internalise. Without an external key, two officials with the same name
stay two unresolved records — which is the correct behaviour and will look like a data-quality
defect. The coverage view has to distinguish "unresolved identity" from "missing data", or someone
will eventually fix it by merging on name.

## Consequences

**TWO design decisions get made earlier than their circle — not three.** Coverage-as-a-number (§3)
and the identity policy (§6), because both are baked into what the UI claims. The jurisdiction
vocabulary was listed here as a third and **it does not belong**: §2's correction shows the scope
segment is already open, so adding a jurisdiction is free and nothing is front-loaded. What remains
of it is a drift-avoiding convention, which is cheap and can be tightened later.

**The recomputation model will be outgrown, and the trigger is named.** ADR-0009 chose bounded
snapshot recomputation for a 398-occurrence dataset and listed its own revisit triggers, including
"latency problems at federal scale". C2 at 9,780 current positions plus historical tenures is past
that design point. The revisit is a C2 gate, not a surprise.

**The backfill validates machinery built for much less data — but see §0, which withdraws half of
this paragraph.** As originally written: **8,232 historical tenures have a start date and no end
date**, so every one is `ended_date_unrecorded` — the value whose exclusion-constraint interaction
was a live defect until 2026-10-07 and would otherwise have blocked a successor on essentially every
position that has ever changed hands. **Those rows are now out of scope**, so that volume claim is
withdrawn; the shape still arrives on the first succession after first capture, which is why the fix
is still required. The second example stands unchanged: **49 rows carry a `01/01/0001` begin date**,
a sentinel the schema refuses outright, which must become `started_date_unrecorded` (`gov_os-2bm`).

**2,838 sourced vacancies are a genuinely new capability.** This is the first legitimate source for
`explicitly_vacant` rather than `unknown`. The project's most emphasised invariant — unknown is
never vacant — has only ever had the withholding side implemented; this is the other side, and it
arrives with an authority behind it.

**ROADMAP's Phase 4 is superseded in part.** Its "Scope expansion" table is about charts and
predicates deliberately descoped from the MVP. That work is still real and still ordered, but it is
*inside* C0–C2 rather than a separate phase, and the roadmap now carries the circles explicitly.

## Alternatives considered

**One big widening: ingest the Plum Book and congress-legislators in full, now.** Everything needed
is on disk and it would produce roughly 10,000 officials in one pass. Rejected on the roadmap's own
measured ratio — the long tail carried 40% of the severe findings for 23% of the occurrences — and
because it would mint tens of thousands of immutable identifiers under a scope vocabulary that has
not been decided. The expensive mistakes here are the irreversible ones.

**Circles by branch rather than by distance from the core** (all legislative, then all executive,
then all judicial). Tempting, and it matches how sources are organised. Rejected: it puts the
hardest sourcing problems in the first circle, because "all legislative" includes every state
legislature, and it provides no natural place for the gates — the machinery a state legislature
needs is nothing like what Congress needs.

**Defer the jurisdiction vocabulary until C5.** Originally rejected here "outright", on the grounds
that it was "the one choice that is irreversible". **That rejection was wrong and is withdrawn** —
see §2's correction. The scope segment is open, sub-federal jurisdictions already mint and parse with
no code change, and adding a value touches nothing already published. Deferring the *vocabulary* is
therefore fine. What should not be deferred until fifty state adapters are being written is the
**convention**, and that is a different and much smaller thing.

**Skip the circles and model only offices, never people.** Sidesteps identity resolution entirely
and most of the volume. Rejected — "who occupies each office" is in the project's own destination
statement, and the appointment process is most of what the predicate registry exists to express.
