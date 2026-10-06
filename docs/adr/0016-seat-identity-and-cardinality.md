# ADR-0016 — Seat identity: `SEAT_OF` is mandatory, and collective bodies use cardinality

**Status:** Proposed
**Date:** 2026-10-06
**Resolves:** `docs/grounding/REVIEW.md` §4.2 and §4.11 — the first blocking MVP decisions
**Related:** ADR-0004 (domain-full), ADR-0011 (MVP scope), ADR-0014 (committee membership), SPEC §0, §3.3, §4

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
`urn:catalyst:seat:us-federal:associate-justice-of-the-supreme-court-of-the-united-states`, is
live in two assertions while the assertion's own qualifier says the number "is fixed by Congress
and currently eight." Under §3.3's one-occupant default that either throws eight overlapping-
occupancy conflicts or silently accepts eight occupants on one seat.

The corpus already contained **two incompatible treatments** — `chart-01:line-118` leaves the
object null as "an unenumerated Seat set pending an explicit seat-identity policy" — and
`cross-chart-identity.json` flagged the conflict and **declined to decide.** Correctly: it is a
policy question, not a reconciliation question. This ADR is the missing policy.

## Decision

### 1. Every Seat has at least one `SEAT_OF`, enforced

A Seat that is the subject of `LEADS`, or the object of `SEAT_OF`, `CONSENTS_FOR`,
`NOMINATES_FOR`, or `APPOINTS_TO`, **must** have at least one `SEAT_OF`. This is a validation rule
in the predicate registry, checked at seed `validate` and at command intake — not a review
convention.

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
| **Distinguished office** — Chief Justice, Chair, Ranking Member, Presiding Officer: an office with distinct statutory or procedural powers | A **real Seat**, with its own URN, `SEAT_OF` its body, and `LEADS` with a `leadership_kind` where applicable |
| **Undifferentiated membership** — the 8 Associate Justices, ordinary committee members, ordinary commissioners | **One Seat with cardinality N**, not N Seats. No per-position URNs |

**SPEC §3.3 line 179 already reserved space for exactly this**: *"Support **seat-level cardinality
policies** rather than a graph-wide one-person-per-organization rule. The default is one
unambiguous substantive occupant per seat. Different people with overlapping assertions must be
surfaced as a conflict unless a **reviewed, explicit seat/capacity policy** permits the overlap."*

This ADR is that reviewed, explicit policy. Concretely, `Seat` gains:

```text
cardinality            integer, default 1
cardinality_basis      the sourced authority fixing N, or null
cardinality_openness   fixed | unknown        (see below)
```

Occupancy exclusivity then scales per seat: eight accepted substantive occupants of the Associate
Justice seat is **correct**; a ninth is a surfaced conflict. The default of 1 preserves today's
behaviour for every singular office.

**Enforced as a PostgreSQL `EXCLUDE` constraint over a `daterange`**, scoped by the seat/capacity
policy — not in OWL and not in SHACL. ADR-0005's verification settled this: `owl:FunctionalProperty`
on an occupancy relation would entail that two occupants are the *same person* rather than
surfacing a conflict, and SHACL shapes are per-*class*, not per-*instance*, so they cannot express
a per-seat N at all. SHACL validates an effective-time **snapshot**, where the constraint collapses
to simple cardinality and becomes checkable.

**Why not mint eight numbered seats.** 28 U.S.C. §1 fixes the *number* of Associate Justices; it
does not confer identity on individual justiceships. The "Scalia seat → Gorsuch" lineage people
track is an analytical convention, not a statutory one. Minting eight numbered URNs would
manufacture exactly the identity §3.3 warns against, and it would be irreversible — IDs are
immutable after publication.

**`cardinality_openness` exists for the same reason `end_openness` does** (ADR-0009). "Eight,
fixed by statute" and "we have not established how many" are different states, and a bare integer
with a null collapses them. A commission whose size we have not sourced must be able to say so
rather than defaulting to 1 and silently throwing conflicts on its second occupant.

### 4. Apply §4.11's disposition

Withdraw the singular Associate Justice URN from chart-04's two assertions. The Chief Justice
remains a real Seat under §3 above. The Associate Justice seat becomes one Seat with
`cardinality_openness = unknown` until **28 U.S.C. §1 is actually retrieved** — the GOVMAN
sentence *"Currently, the total number of Associate Justices has been fixed at eight"* was verified
verbatim, but it is an edition's "currently", not the statute, and the row restated it as present
fact.

## Consequences

**This unblocks the MVP seed.** §4.2 was the first blocking decision; with the rule stated, the
remaining work is sourcing, which is parallelisable.

**One policy, not two.** ADR-0014 already concluded that committee Chair and Ranking Member are
real Seats while ordinary membership is a roster relation. §3 above is the same rule generalised,
so the spine has one answer to "is this a Seat?" rather than a judicial answer and a legislative
answer.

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
contradicting ADR-0014 — and chairs demonstrably hold distinct powers regardless of whether the
founding instrument enumerates the office.

**Mint N seats wherever a statute fixes N.** Enables per-seat occupancy history and the
seat-lineage view people actually want for the Supreme Court. Rejected: the numbering would be
ours, not the statute's, and immutable IDs make it unrecoverable. If per-justiceship lineage is
ever genuinely needed, it can be added later as a *derived* analytical view over occupancy
intervals — which is the honest place for an analytical convention.

**Leave `SEAT_OF` optional and rely on review.** Rejected on the evidence: the corpus produced 16
`LEADS` and one `SEAT_OF` under review, so review did not catch it. A rule that review was already
failing to enforce needs to be mechanical.
