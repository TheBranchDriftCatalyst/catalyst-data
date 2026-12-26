---
adr: 4
title: "P0 is domain-full and protocol-thin"
aliases:
  - "ADR-0004"
status: Accepted
date: 2026-10-05
tags:
  - adr
  - foundational
  - scope
  - domain-model
deviates_from:
  - "catalyst-spine-handoff/SPEC.md §17.3"
---

# ADR-0004 — P0 is domain-full and protocol-thin

**Deviates from:** `catalyst-spine-handoff/SPEC.md` §17.3 — deliberately and in a named, bounded way

## Context

`SPEC.md` specifies a demanding P0: roughly 30 regression areas including dataset epochs,
stale-worker fencing, acknowledgment-gap recovery, snapshot isolation, outbox cursor
ordering, and graph read-consistency retry under concurrent projection.

Every one of those requirements is individually well-argued. Together, for an initial dataset
of 232 source node occurrences and 166 arrows running on a single-node homelab with one
projector process, they represent a large amount of distributed-systems protocol relative to
the institutional modelling that is the actual point of the project.

The two halves also differ sharply in how expensive they are to add later:

- **The domain model** — identity, seats, the evidence/assertion/decision separation,
  bitemporality, derivation-versus-projection — is load-bearing for every stored record. Get
  it wrong and every row written before the correction has to be migrated, re-evidenced, or
  thrown away. There is no cheap retrofit for "we did not record recorded-time" or "we stored
  a mutable head name instead of a seat".
- **The protocol machinery** — fencing, epoch mismatch recovery, crash-ack reconciliation —
  is load-bearing only when a second concurrent writer or a real crash actually exists. It can
  be added later *without touching stored data*, provided the seams are present.

## Decision

**Full spec fidelity on the domain model.** No abbreviation, no "we will add evidence later":

- Stable application-owned immutable IDs; aliases; namespaced external identifiers.
- `Organization` / `InstitutionalScope` / `Seat` / `Person` / `Taxon` / `NominationCase` /
  `NominationItem` / `InstitutionalAction` / `SourceSystem` as distinct types.
- The full typed predicate registry with domain/range, temporal behaviour, and evidence
  requirements per predicate.
- `EvidenceRecord` → `Assertion` → `ReviewDecision` → `Derivation` → `PublishedFactVersion`,
  append-only, with `fact_id` separate from `publication_id`.
- All four independent status dimensions: `production_method`, `claim_kind`, `assessment`,
  `publication_mode`.
- Bitemporality: effective time **and** recorded time, both retained, from the first row.
- `InterpretationRun` records, so a stored interpretation replays without a model call.
- Every hard invariant in §3–§8: unknown is not vacant; observation is not tenure; namesakes
  do not merge; confirmation is not occupancy; no transitive authority closure.

**Deliberately thin on the first pass**, with the seams built and the fields present:

| Spec requirement | First pass | Seam kept |
|---|---|---|
| Dataset epochs | Column exists, validated on import, single epoch per deployment | Epoch is in every receipt, cursor, and projection marker |
| Stale-worker fencing | Single projector; advisory lock prevents a second | `:GraphProjectionState` holds revision + digest, so fencing is a comparison added later |
| Acknowledgment-gap recovery | Detected and reported; manual `project --verify` + rebuild to resolve | Graph revision/digest already committed atomically, so recovery is derivable |
| Snapshot isolation | Explicit `REPEATABLE READ` for the export transaction | Correct from the start; cheap |
| Outbox cursor ordering | Ordered feed, polling consumer, no coalescing | `(dataset_epoch, revision, event_index)` ordering is already the key |
| Graph read-consistency retry | Revisions labelled on every response; no automatic retry | Caller can compare and re-read |

**Non-negotiable even in the thin pass**, because these are data-integrity rather than
distributed-systems concerns: the one-transaction canonical commit, the dataset-row lock and
revision counter, durable command receipts with payload-hash conflict detection, the outbox
written in the same transaction as the change, atomic graph snapshot publication, and
`project --rebuild` / `--verify`.

## Consequences

**The P0 acceptance gate stays reachable.** A seeded, inspectable, rebuildable
PG → Neo4j → web UI spine is the goal; the thin items are the ones that do not move that gate.

**The deviation is explicit and reviewable.** This ADR is the record. Each thin item names its
seam, so completing it is a scoped addition rather than a redesign. The honest completion
report §17.4 requires must list these as unfinished, not quietly omit them.

**Correctness risk is bounded to the operational layer.** A missed fencing case can corrupt a
*projection*, which is disposable by construction (ADR-0001). It cannot corrupt canonical
state, because canonical state is protected by the non-negotiable list above. This asymmetry
is the entire justification for the split.

**Trigger conditions for completing the thin items** — any one of these makes the deferred
work due:
- A second projector process or replica is introduced.
- The spine is deployed anywhere beyond loopback / single-node.
- A real acknowledgment gap or epoch mismatch is observed in practice.
- `project --verify` reports a digest mismatch that is not explained by a known cause.

## Alternatives considered

**Full P0 as specified.** Maximum correctness and no deviation to track. Rejected: it
front-loads crash-recovery and concurrency engineering ahead of the institutional modelling,
for a single-writer single-node deployment, and materially delays the first inspectable graph —
which is the thing that will actually reveal whether the domain model is right.

**Thinnest vertical slice first** (Milestone A only, then decide). Fastest feedback. Rejected:
the greatest risk in this project is baking in a domain model that cannot carry the evidence
and temporal requirements. A thin slice that skips bitemporality or the decision record would
need its storage rewritten, which is precisely the expensive retrofit this ADR is structured
to avoid.
