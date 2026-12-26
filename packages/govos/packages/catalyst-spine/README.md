# catalyst-spine

The authoritative half of gov-os. It holds institutional truth **with its justification** —
stable identity, evidence, claims, review decisions, derived facts — behind the typed command
boundary every write goes through. It also owns the HTTP surface and the one-way projector
into Neo4j.

PostgreSQL is authoritative. Nothing authoritative is stored in Neo4j, so deleting the graph
loses no data — but **rebuilding it is not implemented yet**: `spine project --rebuild`
refuses, and the projector maps nothing. Disposability is a property of where the data lives,
not a demonstrated recovery path.

## Scaffold state, stated first

The two halves of this package are at different stages, and the modules say so themselves
(`src/catalyst_spine/api/main.py` and `src/catalyst_spine/projection/projector.py` both open
with a scaffold notice).

**Implemented:** the PostgreSQL schema and its Alembic migrations, the domain layer, the
command boundary's `execute()`, the rule-artifact loader, the four HTTP routes, and the
`openapi`, `serve`, `migrate postgres` and `migrate status` CLI commands.

**Not implemented, and refusing rather than no-opping:** `seed validate`, `seed plan`,
`seed apply`, `migrate neo4j`, `verify`, `project --rebuild`, `project --verify`.
`tests/test_cli_contract.py` asserts each of the seven exits non-zero — deliberately, because
these commands once printed a notice and exited 0, so every `make` target calling one reported
success for work that had not happened.

The HTTP surface is four GET routes — `/health/live`, `/health/ready`, `/health/graph`,
`/v1/projection-status`. The entity, fact and command endpoints are later milestones. Count
them in `openapi.json`.

## Running it

```
make bootstrap          # uv sync --all-packages, then yarn install in packages/web
make dev-db             # PostgreSQL + Neo4j via compose, bound to loopback
make migrate            # Alembic only — see below
uv run spine serve      # the API on 127.0.0.1:8000
```

`make migrate` runs `spine migrate postgres` only — Alembic, idempotent. The
`spine migrate neo4j` line is deliberately **absent rather than commented out**: it exits
non-zero, and the Makefile's `-e` shell flag would fail the whole target after the PostgreSQL
half had already succeeded. The target prints which half it skipped.

`make test` runs the offline suite — no databases, no network.
`tests/test_health_contract.py` skips itself when PostgreSQL is reachable on the default port:
every test in it asserts the both-databases-down contract, and a live database would make it
pass for the wrong reason.

`make test-integration` runs against a real PostgreSQL started by testcontainers
(`tests/conftest.py`). Despite the target's description and the
`testcontainers[postgres,neo4j]` dev dependency, **no test starts a Neo4j container** —
nothing in the suite exercises a real graph yet.

`make check` is the gate: ruff (lint and format), mypy over both packages, `tsc --noEmit` in
`packages/web`, the ADR-0015 frontend invariants, the six import-linter contracts declared in
`pyproject.toml`, the greps forbidding a `congress_wtf` import from the spine, and
`kustomize build` over `k8s/base` and both overlays, plus the base's refusal of a
cluster-specific hostname or CRD.

## Layout

| Path | Role |
| --- | --- |
| `src/catalyst_spine/domain/` | Pure logic. No I/O, no clock, no entropy source. |
| `src/catalyst_spine/application/` | The one command boundary. |
| `src/catalyst_spine/infrastructure/` | PostgreSQL persistence and the rule artifacts. |
| `src/catalyst_spine/api/` | The HTTP surface. |
| `src/catalyst_spine/projection/` | The one-way projector. |
| `src/catalyst_spine/migrations/` | Alembic owns the schema. |
| `src/catalyst_spine/cli.py` | The `spine` CLI the Makefile names. |
| `web/` | The spine's UI module. |

Every directory above carries its own README except `src/catalyst_spine/infrastructure/`, a
grouping whose children `src/catalyst_spine/infrastructure/db/` and
`src/catalyst_spine/infrastructure/rules/` carry theirs — a recorded decision, not an
omission: `docs/components.toml` declares it, and the documentation test fails on an
undeclared directory. Layering and the invariants spanning these directories are in
`ARCHITECTURE.md`.

## What it deliberately does not do

- **Never invents facts.** No officeholder, vacancy status, or date may come from anywhere but
  a cited source. The schema is built for it: `evidence_records`, and `assertion_evidence` as
  a real link table rather than a JSONB array of ids, so an evidence reference cannot dangle.
  But **no constraint requires an assertion to carry any evidence at all** — for now the
  derivation layer must keep that rule, not the database. What *is* enforced is the
  withholding default: with no standing accept decision an assertion reduces to `pending`.
  `tests/test_assessment.py` pins that, and the rule that an `accepted` result always names
  the decision that granted it.
- **Never treats absence as knowledge.** No occupant record means *unknown*, not vacant. So
  far that lives in the vocabulary: `OccupancyStatus` carries `unknown` and
  `explicitly_vacant` as separate members, and the `VACANCY_STATUS` predicate names that enum
  as its literal enum, so the generated CHECK admits the honest value.
  `tests/test_predicates.py` pins the member set and records why — deleting `unknown` broke no
  other test. No resolver reads it yet.
- **Never writes Neo4j from a command.** An import-linter contract forbids
  `catalyst_spine.application` from importing `neo4j`, `httpx`, `urllib`, `requests` or
  `socket` at all, so no command *can* reach them, including commands not written yet. A
  runtime tripwire in `tests/test_command_boundary_integration.py` patches the Neo4j driver,
  `httpx.Client.request` and both `Path` write methods and asserts none fires during a real
  command against a real database. `CommandContext` hands a body no driver, client or path.
- **Never lets the projector infer.** An import contract forbids `catalyst_spine.projection`
  from importing `catalyst_spine.application`, where derivation and publication live, and
  `make check` reports it kept. The projector does not yet copy anything either: it logs a
  no-op and reports `not_initialised`, and `spine project --once` exits non-zero on that
  rather than letting a caller read it as a completed projection.
- **No write route of any kind exists in the API** — no unrestricted SQL or Cypher route, no
  triple-write route. All four routes are GET, and the one that touches Neo4j probes it and
  reports an outage as a 200 body rather than failing the request.
