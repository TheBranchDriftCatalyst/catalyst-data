---
adr: 16
title: "Seat identity: every office is PLACED, and collective bodies use cardinality"
aliases:
  - "ADR-0016"
status: Proposed
date: 2026-10-06
amended:
  - 2026-10-07
tags:
  - adr
  - foundational
  - domain-model
related:
  - "[[0004-domain-full-protocol-thin-p0]]"
  - "[[0011-mvp-entity-scope]]"
  - "[[0014-event-kinds-and-person-activity]]"
  - "SPEC §0, §3.3, §4"
resolves:
  - "docs/grounding/REVIEW.md §4.2 and §4.11"
---

# ADR-0016 — Seat identity: every office is PLACED, and collective bodies use cardinality

The title previously read "`SEAT_OF` is mandatory". It is not, and the correction is the substance
of §1: an office must be *placed* — inside an organization **or** inside an institutional scope.
Requiring `SEAT_OF` rejected the Vice President, whose office the US Government Manual gives no
parent organization at all.

**Resolves:** `docs/grounding/REVIEW.md` §4.2 and §4.11 — the first blocking MVP decisions
**Related:** [[0004-domain-full-protocol-thin-p0|ADR-0004]] (domain-full), [[0011-mvp-entity-scope|ADR-0011]] (MVP scope), [[0014-event-kinds-and-person-activity|ADR-0014]] (committee membership), SPEC §0, §3.3, §4

## Context

The seed grounding run surfaced two defects in the same family, and `REVIEW.md` lists §4.2 as the
**first** blocking decision because the Seat model is what the rest of the MVP hangs off. 148 of
307 MVP occurrences were waiting behind it.

**§4.2 — `LEADS` without `SEAT_OF`.** Corpus-wide: **16 `LEADS` assertions and exactly one
`SEAT_OF`** (`chart-03:line-412`, the Attorney General). SPEC §0's normative pattern is

```text
(Person) -- OCCUPIES --> (Seat) -- SEAT_OF --> (Organization)
                           |
                           +------ LEADS ----> (Organization)
```

`LEADS` is the *additional* leadership relation, not a substitute. Without `SEAT_OF`, *"what
offices belong to the Department of State?"* returns nothing while *"what offices lead it?"*
returns one. The Supreme Court is worse: its seats are objects of constitutional capabilities
while belonging to no institution, so **the Court would have no seats at all.**

**§4.2 — 24 dangling Seat IDs.** The 14 secretary Seat IDs are *referenced* by assertions but
*minted* by no node proposal. They would enter the spine with no ledger row, no evidence of their
own, and no reviewer — identity by accident.

**§4.11 — one URN for eight offices.** A single URN,
`urn:catalyst:gov-os:seat:us-federal:associate-justice-of-the-supreme-court-of-the-united-states`, is
live in two assertions while the assertion's own qualifier says the number "is fixed by Congress
and currently eight." Under §3.3's one-occupant default that either throws eight overlapping-
occupancy conflicts or silently accepts eight occupants on one seat.

The corpus already contained **two incompatible treatments** — `chart-01:line-118` leaves the
object null as "an unenumerated Seat set pending an explicit seat-identity policy" — and
`cross-chart-identity.json` flagged the conflict and **declined to decide.** Correctly: it is a
policy question, not a reconciliation question. This ADR is the missing policy.

## Decision

### 1. Every Seat must be PLACED — `SEAT_OF` **or** `IN_SCOPE`, enforced

> **Amended 2026-10-07.** This section originally required a `SEAT_OF` of every referenced Seat,
> and it was wrong twice. Both corrections are kept visible rather than silently rewritten,
> because the second one was found only by someone asking an ordinary question about the Vice
> President — and the shape of the mistake is worth more than a clean rule.

**The rule, as implemented:** a Seat referenced by any assertion must have at least one `SEAT_OF`
**or** at least one `IN_SCOPE`. An office must be *locatable in the government*; "locatable" does
not have to mean "inside an organization". Computed from the predicate registry rather than from a
hand-written list of predicates, and checked at seed `validate` and at command intake — not a
review convention.

#### Correction 1 — "the object of `SEAT_OF`" cannot occur

The original text required a `SEAT_OF` of "a Seat that is … the object of `SEAT_OF`". SPEC §4 types
`SEAT_OF` as `Seat → Organization`, so a Seat is its **subject**, where the rule would be a
tautology. The intent is stated correctly in §2 below — *every* referenced Seat needs its own node
proposal — so the implementation derives the reference positions from the registry, which also means
a predicate added later is covered without anyone remembering to extend a list.

#### Correction 2 — the original rule REJECTED THE VICE PRESIDENT

This is the consequential one. The rule demanded a `SEAT_OF` of every Seat that is the subject of
`LEADS`. Art. I §3 cl. 4 — *"The Vice President of the United States shall be President of the
Senate"* — makes the VP's seat the subject of `LEADS(→ Senate, presiding_officer)`. And the US
Government Manual gives that office no parent organization at all:

```xml
<Entity EntityId="97" ParentId="0" SortOrder="15">
    <Category>Executive Branch: The President</Category>
    <AgencyName>The Vice President</AgencyName>
```

So a validation rule whose entire purpose is catching dangling seats would have failed seed import
on the second-most-prominent office in the federal government. **The Presidency is likely worse:**
GOVMAN's *"The President is the administrative head of the executive branch"* is not a `LEADS` at
all, because a branch is an `InstitutionalScope` and `LEADS` is typed `Seat → Organization` — so the
Presidency may have **neither** `SEAT_OF` nor `LEADS`, and nothing but placement-by-scope locates it.

Corroborating evidence, all retrieved: the Federal Register's 473 agencies contain **no** record for
the President, the Vice President, or "Executive Branch" — only the EOP and bodies under the
President. *Franklin v. Massachusetts*, 505 U.S. 788, holds the President is not an "agency", which
is why. And `SEAT_OF(President → Executive Office of the President)` is anachronistic: EO 8248
created the EOP in **1939**, 150 years after the Presidency, and 3 U.S.C. §105 — titled "Assistance
and services for the President" — makes the President the appointing authority over EOP staff, not
a member of it.

**The placement rule is exactly GOVMAN's own data model**: a `Category` (scope) plus `ParentId="0"`
(no owning organization). We are not inventing a shape; we are adopting the authoritative
publication's.

#### The scope link is multi-valued, and must be

`IN_SCOPE` was typed `Organization → InstitutionalScope` by SPEC §4; admitting a Seat subject is a
recorded deviation (see `domain/predicates.py`). It is multi-valued because **the Vice Presidency is
genuinely contested**, not merely unmodelled:

| Authority | Says |
|---|---|
| GOVMAN 2025 | files the VP under `Executive Branch: The President` |
| **senate.gov** | files the VP under the Senate's own "Officers & Staff" |
| CRS RL30842 | *"the Vice President soon came to be regarded as a legislative branch official"* |
| **The OVP itself, 2007** | asserted it is *"not an entity within the executive branch"* |

An executive office formally denying its own branch membership is as direct as contestation evidence
gets. A single-scope model would force us to pick a side four authorities dispute; the honest record
is both placements, each with its own evidence, and the disagreement surfaced rather than resolved.

#### "101 senators" does not arise

| Question | Predicate | Answer |
|---|---|---|
| What offices belong to the Senate? | `SEAT_OF → Senate` | 100 member seats + its own officers |
| Who presides over the Senate? | `LEADS → Senate` | the VP's seat, and the President pro tempore's |

Different questions, different predicates. The President pro tempore **is** a separate Seat (Art. I
§3 cl. 5, chosen by the Senate, existing for the VP's absence) with both a `SEAT_OF` and a `LEADS`.
Two seats both leading as presiding officer is fine: SPEC §3.3 permits several leadership roles, and
`LEADS` is a **capability**, not an activity — who actually presides on a given day is a fact about
proceedings.

#### One office, two roles — not two seats

The VP is **not** two seats. The test: *two seats that can never diverge in occupancy are one seat
with two roles.* Art. I §3 cl. 4 says the VP **shall be** President of the Senate — *ex officio*,
inseparable, never separately confirmed. Two seats would have to be kept in occupancy lockstep
forever, and any divergence would be a data bug representing nothing real. GOVMAN agrees in its own
label: **"Vice President/President of the Senate"**.

The pattern generalises. 20 U.S.C. §41 constitutes the Smithsonian with *"the President, the Vice
President, the Chief Justice and the heads of executive departments"* as members, so the **Chief
Justice is ex officio a Smithsonian regent** — a judicial officer inside a quasi-official body. The
chart-02 seed proposal already flags the consequence: *"any branch-scope assignment is therefore a
reviewed decision, not a derivation."*

#### Placement is NOT an escape hatch for the 24 unsourced seats

The obvious misreading, foreclosed here because it would quietly undo §2. ADR-0014 records that
`REVIEW.md` §4.2 found *"14 department-secretary Seats: `LEADS` with no `SEAT_OF`"*. Those are
**not** resolved by the new rule, and must not be.

A department secretary **does** have an owning organization — the department. What is missing is the
retrieved organic statute, not the relationship. So the honest fix is still to source
`SEAT_OF(secretary → department)`, and those 14 stay `unresolved` until someone does (`gov_os-77f`).

Placement by scope is for offices that genuinely belong to **no** organization, and the evidence bar
is identical: an `IN_SCOPE` assertion needs its own `authority_ref` like any other — Art. II §1 for
the Presidency, Art. I §3 cl. 4 for the Vice Presidency. Satisfying the rule by asserting a scope
you cannot cite is the same fabrication as asserting an organization you cannot cite; the rule
checks that an office is *placed*, and the evidence chain checks that the placement is *supported*.
Nothing here lowers that bar.

#### The cycle check is the same shape, and lives in the same module

SPEC §4 requires acyclicity validation on the predicates that need it — `COMPONENT_OF`
(immediate administrative containment) and `BROADER_THAN` (taxonomy) — and forbids doing it
globally: *"Do not prohibit all cycles in the overall graph; cross-institutional powers need
not form a tree."* A global check would report the Appointments Clause as a data defect, since
the President nominates to seats in a Senate that consents for them.

A containment cycle means **two sources disagree about which body contains which**, so it is a
conflict to surface rather than a write to refuse — the same disposition as an unplaced seat.
See ADR-0009 for why this validation lives in the spine rather than in the rule engine.

#### The violation outcome: store and mark unresolved, never refuse

A placement violation produces a **finding**, not a raised exception. SPEC §11.2 keeps unresolved
items inspectable and unpublished, and §2 below leaves 24 referenced Seats `unresolved` rather than
unminted. Refusing the command would make the seed unimportable until all 24 organic statutes are
retrieved — trading 24 honest gaps for zero data, which is the opposite of what the ledger is for.
`domain/validation.py` has a test pinning the report-not-raise contract.

**Rejected: deriving `SEAT_OF` from `LEADS` at projection time.** §4 defines the two predicates to
mean different things. `LEADS` is a *role*; `SEAT_OF` is *belonging*. **A seat can belong without
leading** — every Associate Justice, every ordinary commissioner — so deriving one from the other
would both fabricate belonging where only a role was asserted and miss belonging wherever no role
exists. It would also put inference in the projector, which ADR-0001 point 3 forbids outright.

### 2. No dangling Seat IDs. A referenced Seat is a minted Seat.

Every Seat ID referenced by any assertion must have its own node proposal, carrying its own
evidence and its own ledger row. 24 currently do not.

The honest consequence: the organic statute establishing each secretary's office **was not
retrieved per department**, so the `authority_ref` for the new `SEAT_OF` rows is unsourced. Those
24 seats are therefore `unresolved` until sourced — they do not get minted on the strength of a
chart drawing them. Sourcing them is tracked work, not a blocker on this decision.

### 3. Collective bodies: distinguished offices are Seats; the rest is cardinality

| | Treatment |
|---|---|
| **Distinguished office** — Chief Justice, Chair, Presiding Officer: an office with distinct statutory or procedural powers. (**Not** "Ranking Member" — ADR-0014 verified the phrase appears zero times in the Clerk's source and is synthesized upstream from `rank == 1`) | A **real Seat**, with its own URN, `SEAT_OF` its body, and `LEADS` with a `leadership_kind` where applicable |
| **Undifferentiated membership** — the 8 Associate Justices, ordinary committee members, ordinary commissioners | **One Seat with cardinality N**, not N Seats. No per-position URNs |

**SPEC §3.3 line 179 already reserved space for exactly this**: *"Support **seat-level cardinality
policies** rather than a graph-wide one-person-per-organization rule. The default is one
unambiguous substantive occupant per seat. Different people with overlapping assertions must be
surfaced as a conflict unless a **reviewed, explicit seat/capacity policy** permits the overlap."*

This ADR is that reviewed, explicit policy. Concretely, `Seat` gains:

```text
cardinality            integer, default 1
cardinality_basis      the sourced authority fixing N, or null
cardinality_openness   fixed | fixed_basis_unretrieved | unknown
```

Occupancy exclusivity then scales per seat: eight accepted substantive occupants of the Associate
Justice seat is **correct**; a ninth is a surfaced conflict. The default of 1 preserves today's
behaviour for every singular office.

**Enforced as a PostgreSQL `EXCLUDE` constraint over a `daterange`** — **on the published-tenure
table only, never on assertion storage.** This scoping is load-bearing: SPEC §10.1 requires
occupancy exclusivity to apply to *"eligible published institutional tenures"* and explicitly says
*"do not reject storage of conflicting candidate assertions."* A constraint on the assertion table
would reject the write; the spine must **store the conflicting candidate and surface a conflict**
(§5.5). So candidate assertions store freely, and exclusivity bites only at publication, where the
application converts a violation into a conflict record rather than letting the database raise.
Not in OWL and not in SHACL. ADR-0005's verification settled this: `owl:FunctionalProperty`
on an occupancy relation would entail that two occupants are the *same person* rather than
surfacing a conflict, and SHACL shapes are per-*class*, not per-*instance*, so they cannot express
a per-seat N at all. SHACL validates an effective-time **snapshot**, where the constraint collapses
to simple cardinality and becomes checkable.

**Why not mint eight numbered seats.** 28 U.S.C. §1 fixes the *number* of Associate Justices; it
does not confer identity on individual justiceships. The "Scalia seat → Gorsuch" lineage people
track is an analytical convention, not a statutory one. Minting eight numbered URNs would
manufacture exactly the identity §3.3 warns against, and it would be irreversible — IDs are
immutable after publication.

**`cardinality_openness` exists for the same reason `end_openness` does** (ADR-0009), and it is
**three-valued for the same reason too.** *(Corrected 2026-10-06: an earlier draft had two values,
which collapsed exactly the state the pattern was invented to separate.)*

| Value | Meaning |
|---|---|
| `fixed` | N is fixed, and the authority fixing it has been retrieved |
| `fixed_basis_unretrieved` | We believe N is fixed but have not retrieved the instrument — **the Associate Justice case** |
| `unknown` | We do not know whether N is fixed at all |

The middle value is the whole point, and a two-valued enum loses it: "eight, per a statute we have
not read" and "we have no idea how many" would both land on `unknown`. That is the same collapse
`end_openness` avoids by distinguishing `end_unknown` from `ended_date_unrecorded`.

A commission whose size we have not sourced must be able to say so rather than defaulting to 1 and
silently throwing conflicts on its second occupant.

### 4. Apply §4.11's disposition

Withdraw the singular Associate Justice URN from chart-04's two assertions (`gov_os-0mx` — still
present at `docs/grounding/proposals/chart-04.json:1002` and `:1079`). The Chief Justice
remains a real Seat under §3 above. The Associate Justice seat becomes one Seat with
`cardinality_openness = unknown` until **28 U.S.C. §1 is actually retrieved** — the GOVMAN
sentence *"Currently, the total number of Associate Justices has been fixed at eight"* was verified
verbatim, but it is an edition's "currently", not the statute, and the row restated it as present
fact.

## Consequences

**This unblocks the MVP seed.** §4.2 was the first blocking decision; with the rule stated, the
remaining work is sourcing, which is parallelisable.

**One policy, not two — but ADR-0014 did not already decide it.** *(Corrected 2026-10-06: an
earlier draft claimed ADR-0014 "already concluded that committee Chair and Ranking Member are real
Seats." It did not.* ADR-0014 **deferred** minting a Seat class for committee leadership, on two
grounds this ADR must respect: folding `Chairman|Chair|Chairwoman|Cochairman → chair` yields 496
slots with a real collision — `SCNC` carries **two rows titled "Chairman"** — and it declined to
load that while §4.2 was unresolved.*)

So §3 above is the **first** statement of the policy, not a generalisation of an existing one. It
is nonetheless compatible with ADR-0014's reasoning: that ADR's objection was to minting 496 Seats
*before this decision existed and before §4.2 was settled*, not to the principle that a
distinguished office is a Seat. §4.2 is now settled, so the blocker it named is gone — but the 496
slots and the `SCNC` collision are not, and ADR-0014's deferral stands until the fold table and a
seat-level cardinality policy are worked through.

**"Ranking Member" is a poor exemplar and is dropped from §3's list.** ADR-0014 verified that the
Clerk's `MemberData.xml` contains **zero** occurrences of the phrase — upstream *synthesizes* it
from `rank == 1`. An office that exists only as another script's derivation cannot be the example
of "an office with distinct statutory or procedural powers."


**Cardinality is a published, sourced fact — not a convenience.** `cardinality_basis` is an
evidence reference like any other. A seat whose N is asserted without a source is
`cardinality_openness = unknown`, which is honest, rather than a number someone typed.

**The 24 unsourced seats are visible, not hidden.** They stay in the ledger as `unresolved` with
their dangling-reference flag, and the coverage view reports them. §11.2 requires exactly this —
unresolved items remain inspectable and do not become published edges by default.

**A validation rule can reject a legitimate historical state.** A Seat that genuinely belonged to
an abolished organization has a `SEAT_OF` whose object is `historical`. The rule must check that
*a* `SEAT_OF` exists, not that its object is currently active — otherwise abolishing an agency
would retroactively invalidate its seats.

## Alternatives considered

**Always unenumerated unless an instrument names the specific office.** The strictest reading of
§3.3. Rejected because it would make a committee Chair not a Seat unless its charter names it,
in tension with ADR-0014's treatment of ordinary membership as a roster relation — and chairs
demonstrably hold distinct powers regardless of whether the founding instrument enumerates the
office.

**Mint N seats wherever a statute fixes N.** Enables per-seat occupancy history and the
seat-lineage view people actually want for the Supreme Court. Rejected: the numbering would be
ours, not the statute's, and immutable IDs make it unrecoverable. If per-justiceship lineage is
ever genuinely needed, it can be added later as a *derived* analytical view over occupancy
intervals — which is the honest place for an analytical convention.

**Leave `SEAT_OF` optional and rely on review.** Rejected on the evidence: the corpus produced 16
`LEADS` and one `SEAT_OF` under review, so review did not catch it. A rule that review was already
failing to enforce needs to be mechanical.
