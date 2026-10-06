# ADR-0011 — MVP entity scope: the main machinery first

**Status:** Proposed
**Date:** 2026-10-05
**Related:** ADR-0004 (protocol-thin P0), ADR-0007 (view layer), `catalyst-spine-handoff/SPEC.md` §11.2, §11.4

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
  deferred is `BROADER_THAN` hierarchy and parallel legal-purpose schemes.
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
