---
adr: 1
title: "PostgreSQL is authoritative; Neo4j is a pure projection"
aliases:
  - "ADR-0001"
status: Accepted
date: 2026-10-05
tags:
  - adr
  - storage
  - foundational
required_by:
  - "catalyst-spine-handoff/AGENT_PROMPT.md First Action 3"
---

# ADR-0001 — PostgreSQL is authoritative; Neo4j is a pure projection

**Required by:** `catalyst-spine-handoff/AGENT_PROMPT.md` First Action 3

## Context

`catalyst-spine-handoff` v0.1 made Neo4j the authoritative store. v0.2 reversed this on
owner direction. This ADR records acceptance of the v0.2 architecture for `gov-os` and is a
precondition the handoff names explicitly.

The spine's job is to hold *institutional truth with its justification*: stable identity,
evidence, claims, decisions, typed state transitions, and configuration. That workload is
relational and transactional. It needs foreign keys, finite discriminator checks,
uniqueness constraints, append-only history, snapshot isolation, and one atomic commit per
accepted mutation.

The spine's *other* job is to be traversed and drawn. That workload is a graph read model.

These are different jobs with different storage shapes, and v0.1 conflated them.

## Decision

PostgreSQL owns: canonical entity IDs, seat definitions, aliases, external identifiers,
evidence records, assertions, interpretation runs, review decisions, derivations, immutable
fact versions, current published-fact pointers, source/asset bindings, view definitions,
active configuration versions, typed process state, command receipts, and the durable
outbox.

Neo4j holds **selected copies only**, written exclusively by a one-way projector. It is
disposable and rebuildable from PostgreSQL without network access, an LLM, or a government
API.

Specifically:

1. A canonical mutation commits in **one PostgreSQL transaction**. No business transaction
   spans both databases. There is no two-phase commit, no CDC requirement, no broker.
2. Graph publication is a **separate, later, independently transactional** step. A
   PostgreSQL commit is successful even when Neo4j is down.
3. The projector may not infer facts, assess claims, call a model, fetch a source, or write
   canonical PostgreSQL domain rows. It may only record projection acknowledgments and
   diagnostics.
4. No reverse sync. A Neo4j edit is not an input to canonical state; it is damage to be
   repaired by a rebuild.
5. Responses expose `authoritative_revision`, `projection_revision`, dataset epoch, and
   projection state so graph lag is always visible rather than silently papered over.

## Consequences

**Accepted costs.** Eventual graph consistency is now a first-class UI concern: every write
path must distinguish "saved" from "visible in the graph", and the UI must say so. Two
schema-migration systems exist (Alembic for PostgreSQL, a small separate set for the
projection). A committed mutation can be invisible on the canvas for a moment, and that is
correct behaviour, not a bug to be hidden.

**What this buys.** Evidence, decisions, and provenance survive in a store with real
referential integrity. Neo4j can be deleted at any time with zero data loss — which makes
graph schema changes, layout experiments, and projection-shape rewrites cheap and
reversible. Graph outages degrade the product instead of breaking it.

**Forbidden shortcut.** Never make a graph write a precondition for acknowledging a
PostgreSQL commit, and never resubmit a mutation under a new idempotency key because the
graph has not caught up. Both convert a visibility delay into data corruption.

## Alternatives considered

**Neo4j-authoritative (v0.1).** Rejected by the owner. It would have put evidence chains and
decision history in a store without foreign keys or cross-record constraints, and made the
only canonical copy of institutional provenance live in the component most likely to be
rebuilt.

**PostgreSQL only, with recursive CTEs for traversal.** Genuinely viable for a dataset of
this size and it would remove a whole database. Rejected because the product is a graph
explorer: bounded multi-hop expansion with per-edge metadata is the core interaction, and
Cytoscape-shaped queries are what Neo4j is for. Revisit only if the projector proves to be
more operational burden than the traversal is worth.

**A single store with a graph extension (Apache AGE, pgRouting).** Rejected for P0: it
couples the authoritative store's availability to the experimental query layer and the
spec's stack is already pinned. Worth revisiting at P1 as a way to delete the projector.
