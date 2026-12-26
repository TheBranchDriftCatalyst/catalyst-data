# Implementation-agent kickoff prompt — v0.2

You are implementing **Catalyst Spine** in the current greenfield Git repository.

Read `SPEC.md`, `POSTGRES_PROJECTION.md`, `INGESTION_AND_AGENTS.md`, `INPUT_REVIEW.md`, and `SOURCES.md`. `SPEC.md` governs scope. Version 0.2 replaces the earlier Neo4j-authoritative design; do not combine the two storage models.

## Build this first

Deliver a working, manually seeded **PostgreSQL-authoritative institutional spine**, a **pure Neo4j graph projection**, and an interactive **React web graph explorer**.

```text
Seed / manual updates
    -> typed command service
    -> PostgreSQL canonical state + evidence + decisions + outbox
    -> deterministic, one-way projector
    -> Neo4j graph read model
    -> API / web graph UI
```

The durable institutional model separates organizations, seats, people, processes, taxonomy, and evidence. A person occupies a seat; a leadership seat leads an organization. Never replace canonical seats with mutable head-name strings or invent a single head for a collective institution.

The spine is the **configuration and institutional-state authority** for future pipelines. Expected ingestion uses external **Dagster software-defined assets**. Those assets read a versioned control snapshot and submit observed/interpreted updates through spine services; they do not directly update graph edges or canonical SQL tables.

The research/OTEL platform remains external. The initial objective is constructing and exploring the spine—not deploying the surrounding agent/ingestion infrastructure.

## Stack

Use Python/Poetry, FastAPI/Pydantic, PostgreSQL with SQLAlchemy/Psycopg and Alembic, the official Neo4j driver, TypeScript/React/Vite/Cytoscape.js, and Docker Compose. Resolve compatible supported versions, pin them, and document the tested macOS-first/Linux/Windows-WSL workflow.

Use one backend codebase and a lightweight projector process from it. No mandatory broker, CDC service, live Dagster daemon, LLM, API key, or OTEL collector for P0.

## First actions

1. Inspect the actual checkout and existing instructions. Preserve unrelated files.
2. Inspect `../catalyst-data` **read-only**, if present. Record actual adapters, Dagster definitions if any, source IDs, schemas, pagination/completeness, artifacts, and retry/secrets conventions in `docs/integration-discovery.md`. Do not modify it or create required relative-path imports. If unavailable, record that and use fixtures.
3. Record the PostgreSQL-authority/Neo4j-projection ADR and follow milestones A–E in `SPEC.md`.
4. Implement the smallest synthetic **PG → Neo4j → API → UI** slice, then the reviewed federal structure. Do not stop at a plan or mock-data screenshot.

## Hard architectural constraints

- PostgreSQL owns IDs, evidence/claim/decision records, active configuration versions, state machines, published facts, receipts, and the durable outbox.
- Neo4j is a selected read model. The projector cannot invent facts, assess claims, call an LLM, scrape sources, or reverse-sync graph edits into PostgreSQL.
- Canonical changes commit atomically in **PostgreSQL only**. Neo4j publication happens in a separate transaction afterward; no two-database atomicity claim.
- A graph outage must not undo or falsely report failure of a committed PG mutation. Expose `authoritative_revision`, `projection_revision`, epoch, and pending graph visibility.
- Use the dataset-row lock, stable command receipts, and versioned reducers described in the spec. A command replay returns its original receipt before checking stale optimistic preconditions.
- Publish each small graph snapshot and its marker atomically. Fence stale snapshots; recover safely when the graph commits but PG acknowledgment fails.
- Graph rebuilds use stored PG state and interpretation output; they do not re-scrape or rerun models. Retain immutable publication explanations.
- Physical graph projection/checkpoint updates do not generate institutional domain changes or recursively trigger ingestion.

## Modeling and grounding constraints

- Every original diagram node/arrow occurrence needs a recorded disposition. Keep original source files unchanged; preserve provenance/aliases, not known false relations.
- Do not invent current heads, leadership offices, vacancy status, source contents, or verification dates.
- Unknown occupancy is not vacancy; a roster observation is not an exact service interval.
- Preserve multiple leadership roles, people occupying several seats, and acting/substantive capacity.
- Confirmation is not entry into service. Rejection does not remove an unrelated or independently supported acting tenure.
- Institutional capabilities and individual actions are different entities/relations. No arbitrary transitive authority inference.
- Every substantive graph edge must resolve to an immutable PG publication/evidence/derivation explanation.
- Multiple support paths remain distinct; retract unsupported derivations without deleting a fact still independently supported.
- Keep synthetic people/institutions in the explicitly isolated demo PG/Neo4j deployment with a permanent banner.

## Agent/inference and ingestion scope

Design the records now: interpretation runs, separate production method/claim kind/assessment/publication mode, human or policy decisions, source/asset bindings, versioned configuration snapshots, and ingestion batch receipts.

Do not require universal human verification. A registered policy can automatically accept a supported typed event. An agent cannot self-authorize by adding `accept=true` or emit raw database mutations. Provisional premises cannot become institutional facts merely through more inference hops.

P0 uses a small synthetic fixture harness to prove these boundaries. Live agent interpretation, generalized inference, exploratory/forecast UI, an MCP server, actual Dagster assets/schedules, daily research, and notification delivery are **P1**. Their documented contracts must not become blockers for the first graph.

## P0 delivery

Implement seed `validate/plan/apply`, real PostgreSQL and Neo4j migrations, a one-shot/watch/rebuild projector, eight graph views, search/filter/expand, entity/edge inspectors, evidence and coverage statuses, a minimal manual occupant editor, PG-backed configuration/research exports, and the ordered PG change feed.

Display actual save/projection outcomes. A manual update can be saved while its graph copy is pending. Do not resubmit the mutation with a new key just because the graph has not caught up.

Provide structured logging and optional OTEL export. Integration buttons without live implementations say **not connected**. No fake agent activity or invented research metrics.

## Tests and completion

Run real integration tests against **both PostgreSQL and Neo4j**. Test source/seed coverage, stable identity, temporal leadership, conflicts, command idempotency, outbox ordering, graph outage/catch-up, transaction rollback, acknowledgment gaps, stale-worker fencing, concurrent graph reads, and graph reconstruction from PG.

Run small synthetic interpretation/nomination/batch tests: automatic accepted known action, ambiguous proposal deferred, confirmation without occupancy, service-start occupancy, rejected nomination, provisional support isolation, source/attempt deduplication, and no feedback loop from projection status.

Use typed contracts, parameterized SQL/Cypher, finite predicates, explicit transactions, useful errors, and generated API schemas. Do not use arbitrary user executable code or introduce speculative infrastructure.

Report what actually works, exact setup/migration/seed/projection/test commands and their results, inventory/unresolved counts, real sibling interfaces or absence, recovery/rebuild results, limitations, and the next milestone. Never claim application tests passed merely because documentation/JSON fixtures were validated.

**First acceptance gate: a seeded, inspectable, rebuildable PG → Neo4j → web UI spine. Deliver that before the research machinery.**
