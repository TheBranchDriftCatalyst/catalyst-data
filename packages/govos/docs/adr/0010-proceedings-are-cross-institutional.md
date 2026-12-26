---
adr: 10
title: "Proceedings are first-class and cross-institutional"
aliases:
  - "ADR-0010"
status: Proposed
date: 2026-10-05
tags:
  - adr
  - domain-model
related:
  - "[[0004-domain-full-protocol-thin-p0]]"
  - "[[0009-datalog-derivation-layer]]"
  - "[[0008-source-archive-cdc]]"
extends:
  - "catalyst-spine-handoff/SPEC.md §3.2, §8"
---

# ADR-0010 — Proceedings are first-class and cross-institutional

**Extends:** `catalyst-spine-handoff/SPEC.md` §3.2, §8
**Related:** [[0004-domain-full-protocol-thin-p0|ADR-0004]] (domain-full), [[0009-datalog-derivation-layer|ADR-0009]] (rule-based derivation), [[0008-source-archive-cdc|ADR-0008]] (action codes)

## Context

`SPEC.md` §3.2 lists `NominationCase` and `NominationItem` as domain entity types, and §8 defines
the appointment process contract around them. There is **no `Bill` entity type**, no legislative
process model, and §1 explicitly defers "more appointment, legislative, electoral, and court
processes" to P1.

The owner's observation: **bills span institutions.** A bill moves House → Senate → presentment
to the President → possibly veto → possibly override → enactment. It is not contained by either
chamber, and it is not owned by the legislative branch.

That breaks the obvious extension. Adding `Bill` beside `NominationCase` as another specific type
would duplicate the entire machinery — identity, action attribution, chronology reconstruction,
late-arrival handling, derived stage — once per process family. And modelling a bill as belonging
to Congress fails at presentment, which is precisely the interesting part.

Looked at structurally, a nomination and a bill are the **same shape**: (note form operator: technicaly a nomination is a sort of bill i.e., maybe a proceding???)

| | Nomination | Bill |
|---|---|---|
| Identity independent of any institution | yes | yes |
| Divisible into items | nominee/position items, parts | amendments, divided questions |
| Accumulates dated actions from several institutions | President, committee, Senate | House, Senate, President |
| Stage is a function of the action chronology | yes | yes |
| A late-arriving older action must not regress a known outcome | §8.1 | same hazard |
| Terminates in a distinct instrument | appointment / service | public law |

The spec already encodes the right primitive — `InstitutionalAction`, "an observed action
concerning a process or institution" — but then specializes the *process* side to nominations only.

## Decision

**Generalize the proceeding abstraction now; implement one kind now.**

### Entity model

- **`Proceeding`** — a particular process instance, with its own stable identity and a controlled
  `proceeding_kind`: `nomination`, `bill`, `treaty`, `impeachment`, `rulemaking`, `case`. Replaces
  `NominationCase`, which becomes `Proceeding(kind=nomination)`.
- **`ProceedingItem`** — the separately-resolvable unit within a proceeding. Replaces
  `NominationItem`. A nomination's nominee/position items; a bill's divided questions or
  amendments. Preserves §8.1's requirement that a case-level outcome must never be broadcast to
  every item in a partitioned proceeding.
- **`InstitutionalAction`** — unchanged from the spec, and now the *only* link between institutions
  and proceedings. Carries actor, target, action kind, occurrence date, source identity, and
  evidence.

### A proceeding is not contained by an institution

There is **no `COMPONENT_OF`, `MEMBER_OF`, or ownership relation from a proceeding to an
institution.** Institutions touch proceedings exclusively through actions:

```text
(Organization | Seat) --[ACTED_ON {action_kind, occurred_on, capacity}]--> (Proceeding | ProceedingItem)
```

This is what makes the cross-institutional case work rather than being a special case. The House
acting on a bill, the Senate acting on it, and the President acting on it are three actions by
three actors on one proceeding. No institution is privileged, and nothing has to be re-parented
when the bill crosses a branch boundary.

A new predicate is registered for this; it is **not** `RELATED_TO`, and it is not a containment or
authority relation. An action does not confer control over the proceeding.

### Stage is derived, never stored as a mutable field

A proceeding's stage is computed from its **eligible action set** by versioned rules — ADR-0009's
layer. Not a mutable column, not an incremental state machine applying deltas.

This is where ADR-0009 earns itself, and it is the owner's maintainability argument made concrete:

- §8.1 requires that *"a late-arriving older action must not regress a later known outcome."*
  Deriving stage from the whole eligible set makes that automatic. An incremental reducer applying
  a delta per arriving action has to actively defend against it, forever, in every reducer.
- Actors vary by proceeding kind, so a rule over actions generalizes where per-institution
  reducers would not.
- Ambiguous chronology stays flagged rather than being resolved by arrival order.
- Adding a proceeding kind means adding an action vocabulary and rules — not a new subsystem.

### Enactment produces a distinct instrument, not a mutated bill

An enacted bill does not *become* a public law by mutation. The law is a separate instrument with
its own identity, related to the proceeding by an explicit, sourced continuity record — the same
class of problem as §3.1's rename-versus-abolition-with-successor, and handled the same way.

And §8.2's existing warning governs what follows, verbatim from SPEC line 446: *"Passing a bill is
not permission to automatically reorganize the government graph: the relevant enacted instrument,
effective date, and interpretation must first be established."* Enactment is **not** authority to
restructure institutions. An enacted law that reorganizes an agency requires a separate,
explicitly interpreted, separately accepted institutional change.

### The presentment loop — why stage must be set-derived, not delta-applied

The owner's follow-on point: once both chambers pass a bill, the Executive must sign or veto, and
**that is an entire loop**. Article I §7 produces four outcomes, and the proceeding can return to
the legislature:

```text
          House passes ──▶ Senate passes ──▶ presented to President
                                                      │
          ┌───────────────────────────────────────────┼──────────────┬────────────────┐
          │                      │                    │              │                │
       signed            returned with           no signature,   no signature,   (never presented)
          │               objections             Congress in     adjournment
          ▼                      │                 session,       prevents
        becomes law              │                 10 days        return
                                 ▼               (Sundays exc.)       │
                   originating chamber reconsiders      │             ▼
                                 │                      ▼        pocket veto —
                        2/3 agree │                 becomes law   does NOT become law
                                 ▼                 WITHOUT a
                      other chamber reconsiders    signature
                                 │
                        2/3 agree │
                                 ▼
                      becomes law without signature
```

Three consequences, each of which the ADR's shape already handles — but for reasons worth stating
rather than assuming:

**1. The action graph cycles, and that is explicitly allowed.** A bill can be acted on by the
Senate twice: once on passage, once on an override vote. SPEC §4 (line 224) says *"Do not prohibit
all cycles in the overall graph; cross-institutional powers need not form a tree."* §7.3 (line 398)
says *"The institutional graph itself may contain cycles."*

This does **not** conflict with ADR-0009's requirement that the derivation dependency graph be
acyclic. They are **different graphs**: the loop is in the *data* (actions accumulating over time),
not in the *rules*. A rule deriving stage from a set of actions contains no cycle even when those
actions trace a loop through three institutions.

**2. An actor no longer implies a position in a sequence** — which kills delta-based reducers
outright. "The Senate acted, therefore advance to the next stage" is wrong: the Senate's second
action is an override vote, not re-passage. This is the strongest available argument for ADR-0009's
set-based derivation, and it is the owner's maintainability case in its sharpest form. A
delta-applying reducer has to special-case "which Senate action is this?" forever; a rule over the
whole eligible action set simply reads the set.

**3. Override is a conjunctive condition across institutions.** Two-thirds in *both* chambers;
neither alone suffices and the order matters (originating chamber first). That is a rule with two
premises from two institutions — not a state transition either chamber can perform.

### Absence-based outcomes must come from the source, never from inferred inaction

The sharpest trap in the loop. Two of the four outcomes are produced by what **did not** happen plus
elapsed time:

- No signature + Congress in session + 10 days elapse → **becomes law without a signature**.
- No signature + adjournment prevents return → **pocket veto, does not become law**.

The spine must **not** derive either. Doing so would require concluding "no veto was recorded"
implies "no veto occurred" — the exact inference the unknown-is-not-vacancy invariant forbids. An
unobserved action is not an absent action. Compounding it, a time-triggered conclusion needs a
scheduled evaluator, and SPEC §9.4 (line 525) states that *"time-bound notifications later require a
scheduled evaluator; read-time temporal filtering is not notification delivery"* — deferred, by
design.

**The rule: enactment is only ever recorded from a source asserting it.** Congress.gov does assert
it, which makes this cheap as well as correct — ADR-0008's verification found a `BecameLaw`-typed
action in the actual data. The spine records the source's assertion; it never computes enactment
from a missing veto plus a date calculation.

This also explains why ADR-0008's enactment-boundary finding matters here rather than being a
curiosity. The source emits code `36000` **twice on the same date** — once for "Signed by
President." and once for "Became Public Law No: 119-21." Those are **two different facts**: an action
by the President, and the existence of an instrument. Keep them as two actions with two evidence
records. The proposed dedupe key `(subject, occurred_on, normalized_action_kind)` would collapse
them and silently delete the presidential signature from the record.

And when no signature is recorded at all, the honest derived state is *"became law; no signing
action observed"* — not *"became law without signature per Article I §7"*, which asserts a legal
mechanism the action data does not establish. The constitutional mechanics themselves, when seeded
as capability predicates, require their own sourcing to Article I §7 like any other institutional
fact.

### P0 versus P1 — the split that makes this cheap

A `yes` is this ADR's **plan**. The third column is the verified state, so the plan cannot be read
as a claim about the code.

| | P0 | P1 | Built? |
|---|---|---|---|
| `Proceeding` / `ProceedingItem` tables and identity | yes | | Entity types exist — `domain/enums.py:58-59` |
| `ACTED_ON` predicate registered, with domain/range and tests | yes | | No — `gov_os-jlj` |
| Stage derived by rules from the eligible action set | yes | | No — `gov_os-jlj` |
| `proceeding_kind = nomination` implemented, with synthetic fixtures | yes | | No — the `proceeding_kind` vocabulary itself does not exist (`gov_os-jlj`) |
| `proceeding_kind = bill` — action vocabulary, reducer rules, ingestion | | yes | Deferred by this ADR |
| Treaty, impeachment, rulemaking, case kinds | | yes | Deferred by this ADR |

P0 implements exactly what SPEC §1 and ADR-0004 already scope: nomination reducers as synthetic
fixtures. Nothing about bills is built. What changes is that the **table shape and the predicate
are general**, so adding bills later is new rows and new rules rather than a schema migration of
stored institutional history.

That asymmetry is the whole argument, and it is ADR-0004's reasoning applied again: the storage
shape is expensive to retrofit, the rules are cheap to add.

## Consequences

**Three spec entity types collapse into two generalized ones.** `NominationCase` → `Proceeding`,
`NominationItem` → `ProceedingItem`. A deliberate, documented deviation from §3.2. Every §8
guarantee is preserved — confirmation is not occupancy, rejection does not remove unrelated or
acting service, case-level outcomes do not broadcast to items, cloture and committee votes and
full-chamber disposition stay distinct — because those live in the action vocabulary and the
rules, not in the type name.

**Upstream already supports this, which is corroboration rather than coincidence.**
`catalyst-data/congress-data` models `Bill`, `Action`, `Amendment`, `Cosponsor`, `PublicLaw`,
`RollCallVote` separately from members and committees. More to the point, ADR-0008's verified
finding is that Congress.gov bill actions carry a **`sourceSystem`** distinguishing House, Senate,
and Library of Congress codes — the source data *already* attributes each action to the institution
that took it. The cross-institutional attribution this ADR requires is available in the authority,
not something the spine has to infer.

**The eight views need a process dimension eventually.** SPEC §13.2's view 8 is "cross-institutional
powers and process relationships," which is where bill and nomination proceedings surface. ADR-0007's
state panel already commits to showing pending nominations per institution; the same panel shows
pending bills once the kind is implemented. The panel reads *actions targeting proceedings that this
institution has acted on* — not "proceedings owned by this institution," which would be the wrong
query and would return nothing for a bill at presentment.

**One real risk: the abstraction could over-generalize.** A court case, a rulemaking, and a bill
have genuinely different structures, and a `Proceeding` table with a `kind` discriminator plus a
JSONB blob for kind-specific fields would recreate the unvalidated-document problem §10.1 warns
about. Mitigation: kind-specific fields go in kind-specific tables keyed to the proceeding, with
only genuinely shared fields on `Proceeding` itself. If a kind does not share identity, items,
actions, and derived stage, it is not a proceeding and should not be forced into this shape.

## Alternatives considered

**Keep `NominationCase`/`NominationItem`, add `Bill`/`BillAction` separately.** What the spec
implies. Rejected: it duplicates identity, action attribution, chronology reconstruction,
late-arrival defence, and stage derivation per family — five times over for the five process kinds
already foreseen. The second implementation is where the first one's invariants get quietly
dropped.

**Model a bill as owned by Congress, with presentment as a special case.** Rejected outright, and
it is the specific error the owner's observation identifies. Presentment is not exceptional; it is
the normal path for every enacted bill. A model needing a special case for the ordinary flow is
the wrong model.

**Defer the whole question to P1 with nominations hardcoded now.** Consistent with SPEC §1's
deferral and genuinely tempting under ADR-0004's scope discipline. Rejected on the same ADR's
reasoning: generalizing two table definitions and one predicate costs almost nothing today, while
migrating stored proceedings, actions, evidence, and derived publications later is exactly the
expensive retrofit ADR-0004 exists to avoid. The *implementation* is deferred; the *shape* should
not be.
