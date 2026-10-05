# Changelog

## 0.2 — 2026-10-05

### Owner-directed architecture changes

**PostgreSQL is authoritative; Neo4j is a pure projection.** Moved identity, evidence, assertions, decisions, active configuration, institutional/process state, publication records, command receipts, and outbox to PostgreSQL. Neo4j holds selected copied nodes/relationships plus its own projection checkpoint.

**The spine is the configuration and institutional-state authority.** External pipelines read versioned controls and feed typed observations/interpretations back into spine services. It is not just an org chart, and it is not the ingestion scheduler.

**Dagster software-defined assets are the expected future ingestion pattern.** Added asset-binding/configuration-snapshot/update-batch contracts, source-versus-run identity, completeness handling, acceptance boundaries, and controls against circular feedback. No actual `catalyst-data` interfaces were invented or inspected.

**Agent interpretation and automatic acceptance are supported by design.** Added separate method, claim kind, assessment, and publication mode; interpretation-run provenance; policy-service decisions; multiple derivation supports; explicit assumptions; and replay without model calls. Human verification is not universal, and provisional inference does not silently become institutional structure.

**MCP is a thin future interface.** Documented scoped tools/resources over the same command/query services. No arbitrary Cypher/SQL agent tool or alternative write path.

### Correctness changes required by the new database boundary

- Removed the single-Neo4j-transaction canonical-write assumption. Canonical atomicity is within PG; graph publication is eventual and independently transactional.
- Added dataset epochs, canonical/configuration/projected revisions, save-versus-visibility responses, durable polling/outbox, retry/fencing, checkpoint acknowledgment recovery, and graph-only reconstruction.
- Added PostgreSQL snapshot isolation requirements and explicit graph read-consistency checks. A transaction label alone is not a cross-database snapshot guarantee.
- Added immutable publication IDs so a lagging graph edge can still be explained from its actual original support set.
- Moved research/configuration exports to authoritative PG reads. Graph lag does not silently change research configuration.
- Separated operational graph checkpoints from domain events so projection cannot trigger an infinite ingestion loop.

### MVP narrowed and staged

The first demonstration is **seed → PostgreSQL → Neo4j → web UI**. Manual heads and small synthetic policy/nomination/batch fixtures follow. Live Dagster, LLMs, MCP deployment, comprehensive state machines, notification delivery, and advanced exploratory/forecast UI remain P1.

### Files revised or added

Revised `SPEC.md`, `AGENT_PROMPT.md`, `README.md`, `SOURCES.md`, and existing synthetic examples. Added `POSTGRES_PROJECTION.md`, `INGESTION_AND_AGENTS.md`, this changelog, additional synthetic contracts, and a package-validation script. Regenerated handoff checks and hashes.

### Preserved unchanged

`INPUT_REVIEW.md` and all files under `input/` are retained byte-for-byte from v0.1. The original government source text, extracted occurrence IDs, chart inventory counts, and unreviewed status remain unchanged.

No real current officeholder was added, no government factual audit was rerun, and no existing project code was edited or executed. This is documentation revision, not application implementation.

### Migration note

This is a greenfield handoff change. If an agent has already started v0.1, it must reconcile any authoritative Neo4j data into the new PG schema through an explicit evidence-preserving migration before switching writes. Do not delete the only canonical copy by applying a graph-reset command to a v0.1 database. Verify PG import/backup first; only then designate Neo4j disposable.

## 0.1 — 2026-10-05

Initial Neo4j-authoritative greenfield specification, graph/source inventory, temporal/evidence rules, manual-head MVP, and synthetic contracts. Retained as the prior artifact, superseded by v0.2 for new implementation.
