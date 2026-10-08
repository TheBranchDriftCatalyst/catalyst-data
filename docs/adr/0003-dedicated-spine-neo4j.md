---
adr: 3
title: "The spine owns a dedicated Neo4j instance"
aliases:
  - "ADR-0003"
status: Accepted
date: 2026-10-05
tags:
  - adr
  - storage
related:
  - "[[0001-postgres-authority-neo4j-projection]]"
  - "[[0006-deployment-k8s-argocd]]"
  - "catalyst-spine-handoff/POSTGRES_PROJECTION.md §5"
---

# ADR-0003 — The spine owns a dedicated Neo4j instance

**Related:** [[0001-postgres-authority-neo4j-projection|ADR-0001]], [[0006-deployment-k8s-argocd|ADR-0006]], `catalyst-spine-handoff/POSTGRES_PROJECTION.md` §5

## Context

`catalyst-data` already runs a Neo4j instance and writes to it directly from Dagster assets.
`GraphDBResource.sync_entities_to_neo4j` / `sync_alignment_edges_to_neo4j` /
`sync_assertions_to_neo4j` MERGE `:Entity`, `:Statement`, `:ASSERTS`, `:Negated`, and
`:NovelPredicate` nodes and relationships, with runtime `_ensure_*_schema(cur)` DDL and a
per-record `session.run()` loop.

The spine's projection protocol requires considerably more than "also writes to Neo4j":

- All copied objects carry a managed label namespace (`:SpineProjected`).
- Exactly one `:GraphProjectionState` node per dataset holds the graph epoch, applied
  revision, schema version, and digest — and backs the projector lock.
- Each snapshot and its revision marker are published **atomically in one transaction**.
- Stale or out-of-order snapshots are **fenced**: an older worker must never regress the
  graph.
- `project --rebuild` **replaces the managed projection wholesale** from a PostgreSQL
  snapshot.
- `project --verify` asserts the graph's semantic digest matches PostgreSQL.
- A crash between the graph commit and the PostgreSQL acknowledgment must be recoverable
  from the graph's own revision and digest.

Every one of those guarantees is a statement about **the whole database's contents**. None of
them survives a second, independent writer.

## Decision

The spine provisions and owns **its own Neo4j Community instance**, separate from
`catalyst-data`'s. `catalyst-data`'s extraction graph is left entirely alone.

Within the spine's instance:

1. The projector module is the **only** writer. Neo4j credentials are not available to the
   API process, to seed import, or to any adapter.
2. All projected objects carry `:SpineProjected`.
3. `:GraphProjectionState` is the single checkpoint/fence record per dataset.
4. Federal and demo datasets are isolated **per instance**, because Community Edition does not
   provide multiple application databases in one DBMS. Import refuses to mix declared datasets.
   How that isolation is expressed depends on the environment (ADR-0006 §3): separate Compose
   projects locally, separate namespaces under Tilt/`k8s/local` and on the cluster. The requirement
   is that the isolation be genuine — two stores — not merely a label.

## Consequences

**Two Neo4j instances exist in the homelab.** Accepted. The resource cost is real but modest;
the correctness cost of sharing is not modest.

**Rebuild is genuinely safe.** `project --rebuild` can delete and repopulate the managed
projection without coordinating with any other system, which is what makes the graph truly
disposable — the central claim of ADR-0001.

**Fencing is meaningful.** Revision regression can only come from the spine's own workers,
which is exactly the case the fencing protocol is designed for and tested against.

**No cross-graph queries.** A query spanning the spine's institutional graph and
`catalyst-data`'s extraction graph is not possible in one Cypher statement. This is correct
for now: the two planes are supposed to meet at the typed ingestion seam (ADR-0002), not by
joining graphs. If cross-plane traversal is ever genuinely needed, the right answer is to
project the relevant extraction output *through* the spine, not to merge the databases.

**Community Edition constraints hold.** No Enterprise-only property-existence/type/key
constraints, no fine-grained role-based access control, no multi-database. Driver read-mode
is **not** an authorization boundary and must not be described as one; write confinement is
achieved by not giving other components credentials.

## Alternatives considered

**Share one Neo4j, spine owns it, `catalyst-data` stops writing.** The cleanest end state —
one graph, one writer. Rejected for now: it requires retiring `GraphDBResource`'s `sync_*`
methods and re-routing the platinum layer through the spine's command API, which is a
substantive change to a cold repo that is scheduled for strangler-fig retirement anyway. Doing
that work now would mean modifying `catalyst-data`, which ADR-0002 deliberately avoids. This
becomes the natural end state at strangler-fig step 4.

**Share one instance with separate label namespaces** (`:SpineProjected` vs
`:Entity`/`:Statement`). Cheapest to stand up. **Rejected outright**: it silently voids three
guarantees at once. `project --rebuild` could not honestly claim to replace only the managed
projection; `project --verify`'s digest comparison would be meaningless; and fencing could not
distinguish a stale spine worker from a concurrent Dagster write. The spec's recovery
procedures assume sole ownership, and a shared instance would make them quietly wrong rather
than loudly broken — the worst failure mode available.

**No Neo4j; serve the graph from PostgreSQL recursive CTEs.** See ADR-0001's alternatives.
Still the most interesting way to simplify the system later; out of scope for P0, whose stack
is pinned by the spec.
