---
adr: 7
title: "The spine is also the view layer: an institutional state explorer"
aliases:
  - "ADR-0007"
status: Accepted
date: 2026-10-05
corrected:
  - 2026-10-08
tags:
  - adr
  - interface
related:
  - "[[0001-postgres-authority-neo4j-projection]]"
  - "[[0004-domain-full-protocol-thin-p0]]"
extends:
  - "catalyst-spine-handoff/SPEC.md §13.2, §13.3"
---

# ADR-0007 — The spine is also the view layer: an institutional state explorer

**Extends:** `catalyst-spine-handoff/SPEC.md` §13.2, §13.3
**Related:** [[0001-postgres-authority-neo4j-projection|ADR-0001]], [[0004-domain-full-protocol-thin-p0|ADR-0004]]

## Context

`SPEC.md` specifies eight named views, search, bounded expansion, and an entity inspector. It
treats the UI primarily as a way to *inspect the structural graph and its evidence* — which
institutions exist, how they relate, and what supports each statement.

The owner has stated a stronger requirement: the spine is also a **view layer**. The product
is an interactive graph of the system where you click an institution — Congress, then House,
Senate, CBO — and get **the current state of that part of the machine**: what is in flight,
what is vacant, what is pending, what is contested.

That is a meaningful extension. "Show me the Department of Justice and its evidence" and "show
me the Department of Justice's *current operational state*" are different products built on the
same spine. The second is the one asked for.

## Decision

The UI is an **institutional state explorer**, not only a structure browser. Selecting any
institution or seat yields its live state, not just its static relationships.

### What "current state of the machine" resolves to

All of this already exists in the spine's domain model; this decision is that the UI must
surface it as a first-class per-node panel rather than leaving it to be reconstructed by hand:

| Shown for a selected institution | Source in the spine |
|---|---|
| Leadership seats and their current occupants, with capacity (acting vs substantive) | derived `HEADS` via `OCCUPIES` ∩ `LEADS` (§7.1 R2) |
| Per-seat occupancy status: `occupied`, `reported_occupied`, `explicitly_vacant`, `unknown`, `disputed`, `inactive` | §6.2 — and **`unknown` is never rendered as vacant** |
| Per-seat freshness: `fresh`, `stale`, `not_checked` | §6.2 |
| Pending nomination items targeting its seats, with proceeding stage | §8 `NominationCase` / `NominationItem` reducer state |
| Open conflicts — incompatible occupancy claims awaiting a decision | §5.5 |
| Evidence coverage and unresolved source-inventory items for this subtree | §11.2 coverage ledger (`gov_os-9ai`) |
| Component organizations and distinct leadership roles | `COMPONENT_OF`, `LEADS` with `leadership_kind` |
| Source and asset bindings, with last-observation status | §12.1, §12.2 |
| Claims in review, by assessment and publication mode | §5.2 |

Drill-down is a first-class interaction: Congress → House / Senate / CBO / GAO / LoC, each
level showing the same state panel scoped to that node. Expansion stays bounded per §13.1
(two hops default, node/edge caps, truncation rather than unbounded work).

### The architectural consequence, stated explicitly

**One screen reads two stores at two revisions, and both must be labelled.**

```text
graph canvas  ── reads ──▶ Neo4j projection        at projection_revision
state panel   ── reads ──▶ PostgreSQL (authoritative) at authoritative_revision
```

The canvas draws the projection because bounded traversal is what Neo4j is for. The state panel
reads PostgreSQL because process state, conflicts, coverage, and freshness are canonical and
must not wait on projection lag — and because some of it is deliberately not projected at all
(§10.2: do not project every raw payload, receipt, or the full research corpus).

`SPEC.md` §13.1 already authorizes exactly this — *"Canonical inspectors can deliberately show
newer state, but must label both revisions"* — and forbids the failure mode: *"Never silently
mix old graph edges with current PostgreSQL leadership fields into a supposedly
single-revision result."*

So:

1. Every graph response declares `authoritative_revision`, `projection_revision`,
   `publication_serial`, `projection_state`, dataset epoch, and `effective_on`.
2. The state panel declares the revision it read.
3. When they differ, the UI **says so** — the panel may legitimately show a seat as filled
   while the canvas has not yet drawn the edge. That is correct, and it is labelled, not hidden.
4. If Neo4j is unavailable, the canvas reports unavailable while **search, inspection, state
   panels, and manual commands keep working** (§15). The state explorer degrades to a list/table
   view rather than going dark — which also satisfies the accessible non-graph view §13.3
   requires.

### Honesty constraints on the display

These follow from the spec's grounding rules and are non-negotiable in the UI layer:

- An unresearched seat shows **`unknown`**, never vacant, and never an invented name.
- A roster observation is labelled as a dated observation, not a tenure interval.
- An institution with `leadership_mapping_status=unreviewed` says so rather than showing a
  fabricated head. *(The field does not exist, so this constraint is currently inert —
  `gov_os-7xh`.)*
- Evidence-backed inference shows its **method and support**, not a generic "verified" badge.
- Counts and statuses are actual — no invented agent activity, no synthetic research metrics.
- Demo datasets carry a permanent **SYNTHETIC DEMO DATA** banner.
- Status is never conveyed by colour alone.

## Consequences

**The API surface is already sufficient.** `GET /v1/entities/{id}`,
`GET /v1/seats/{id}/occupancy`, `GET /v1/facts/{id}`, `GET /v1/graph`, and
`GET /v1/projection-status` cover this between them. The extension is a **composite
state-panel read** for a selected entity — one call that assembles occupancy, conflicts,
coverage, freshness, and pending process state — rather than new authority or a new store.
Adding one canonical read endpoint is well inside P0's shape.

> **Correction, 2026-10-08 — the sufficiency claim above was false when written, and is kept
> visible rather than rewritten.** Four of the five routes it names do not exist. The API serves
> `/v1/projection-status` (`api/main.py:127`) plus `/v1/seats`, `/v1/seats/{seat_id}`,
> `/v1/officials`, `/v1/organizations`, `/v1/organizations/{organization_id}` and `/v1/findings`
> (`api/main.py:273,333,397,478,534,585`). There is no `/v1/entities/{id}`, no
> `/v1/seats/{id}/occupancy`, no `/v1/facts/{id}` and no `/v1/graph` — `/health/graph` is a probe,
> not a graph read.
>
> **Why the error matters rather than being a typo:** the paragraph's whole argument is that the
> composite panel is a cheap *extension* of a surface that already exists. With four of five routes
> absent, it is not an extension — the surface has to be built underneath it, and `/v1/graph` in
> particular cannot exist until there is a projection to read (the projector is a scaffold:
> `gov_os-dhe`). The conclusion "well inside P0's shape" may still hold, but it no longer follows
> from this premise.
>
> Tracked: `gov_os-llf` (the composite state-panel read), `gov_os-dfh` (the route names disagree
> with SPEC §13.1), `gov_os-dhe` (no projection to serve a graph read from).

**Process state becomes visible early, which raises its priority.** ADR-0004 keeps the
nomination reducers as synthetic fixtures in P0. That stays true, but the UI must render
reducer state from day one, so the fixture path and the display path are built together rather
than the UI being retrofitted later.

**Not projected means not drawn.** Anything the state panel shows that is deliberately absent
from Neo4j (§10.2) exists only in the panel. That is intended — but it means the canvas is never
a complete picture of the machine, and the UI must not imply that it is.

**This is the better demo, and that matters.** A graph that answers "who runs this, is the post
filled, what is in flight, and how do we know" is the thing that demonstrates whether the
domain model is right. It is also what makes an incorrect model visible early, which is exactly
what ADR-0004 optimizes for.

## Alternatives considered

**Project everything into Neo4j so one store serves the whole screen.** Removes the two-revision
problem entirely. Rejected: it contradicts §10.2's selective projection, would put evidence,
receipts, and review state into a disposable store, and would make the state panel silently
stale whenever the projector lags — converting a labelled inconsistency into an unlabelled one.

**Read the canvas from PostgreSQL too, dropping Neo4j from the read path.** Consistent single
revision, and genuinely tempting. Rejected for P0: bounded multi-hop expansion with per-edge
metadata is the core interaction and is what the projection exists to serve. Noted alongside
ADR-0001's alternatives as the direction that would most simplify the system later.

**Keep the UI structural only, per the spec as written.** Smaller P0. Rejected — it is not the
product the owner asked for, and it defers the feedback that most efficiently validates the
domain model.
