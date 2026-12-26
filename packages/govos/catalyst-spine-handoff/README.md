# Catalyst Spine — agent handoff v0.2

A greenfield **PostgreSQL-authoritative institutional spine**, a **pure Neo4j graph projection**, and a first-release web graph explorer.

This package is a **specification and input inventory**, not an implemented application or verified government dataset. Version 0.2 supersedes the previous Neo4j-authoritative storage model.

## Start here

Give the coding agent `AGENT_PROMPT.md` and this complete directory. `SPEC.md` governs scope; preserve existing instructions and unrelated files when copying it into a repository.

The first useful result is:

```text
reviewed seed / manual update
    -> PostgreSQL canonical spine
    -> one-way Neo4j projection
    -> API / interactive web graph
```

PostgreSQL owns configuration, identity, evidence/claims/decisions, typed institutional state, publication records, and outbox. Neo4j can be discarded and rebuilt. Future Dagster assets and agents submit updates through the spine command boundary; the graph is not a second authority.

## Package contents

| File | Purpose |
|---|---|
| `SPEC.md` | Normative architecture, domain model, release scope, API/UI, tests, and milestones |
| `AGENT_PROMPT.md` | Coding-agent kickoff prompt |
| `POSTGRES_PROJECTION.md` | SQL authority, transaction protocol, snapshot/retry/fencing/rebuild behavior |
| `INGESTION_AND_AGENTS.md` | Dagster asset feedback, interpretation/acceptance, uncertainty, future MCP contracts |
| `CHANGELOG.md` | v0.2 decisions, breaking changes, preserved material, deferred work |
| `INPUT_REVIEW.md` | Unchanged chart-by-chart reconciliation checklist |
| `SOURCES.md` | Technical/process sources and verification limits |
| `input/original-government-charts.md` | Owner's original text, unchanged |
| `input/source-nodes.csv` | 232 node/subgraph definition occurrences, initially unreviewed |
| `input/source-relations.csv` | 166 explicit arrow occurrences, initially unreviewed |
| `input/inventory-manifest.json` | Original checksum, counts, extraction status |
| `examples/` | Updated synthetic contract examples, not production seed files |
| `tools/validate_handoff.py` | Package-only checks; not application tests |
| `HANDOFF_CHECKS.json` | Actual handoff validation results |
| `SHA256SUMS` | Package-file integrity hashes |

## Scope

P0 constructs/seeds the spine, exposes the basic graph UI, supports manual heads, and provides configuration/target/change exports. Source/asset and AI/MCP interfaces are described without requiring their live infrastructure.

Daily research, research artifacts/OTEL, live Dagster orchestration, an MCP deployment, autonomous interpretation, notification delivery, and rich hypotheses/forecast views remain outside the initial release.

The sibling `../catalyst-data` has not been inspected here. The implementation agent must inspect it read-only locally or continue with fixtures.

## Validate this handoff

```sh
python tools/validate_handoff.py
```

This checks package files, examples, references, and original-input preservation. It does not start databases, run the proposed application, or verify government officeholders.
