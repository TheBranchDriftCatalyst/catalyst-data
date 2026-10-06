# Status — where the project is

**Updated:** 2026-10-05
**Phase:** scaffold running. The health/projection-status contract, the stone-capture path, the k8s
topology and the architectural invariants are real and tested; the domain model, the seed import, the
eight views and the projector's mapping are not written yet.

A follow-along index. For the architecture, read the [README](../README.md); for decisions, read
[`adr/`](adr/).

## Settled

| | |
|---|---|
| **Repo shape** | `gov-os` monorepo, `packages/` layout (ADR-0002) |
| **Storage** | PostgreSQL authoritative, Neo4j a disposable projection (ADR-0001) |
| **Neo4j** | Dedicated instance for the spine; `catalyst-data`'s extraction graph untouched (ADR-0003) |
| **P0 shape** | Domain-full, protocol-thin (ADR-0004) |
| **Product** | The spine is also the view layer — an institutional state explorer (ADR-0007) |
| **First scope** | SPEC Milestones A–C, ending at the first acceptance gate |
| **Seed reconciliation** | Complete — all 232 nodes and 166 arrows dispositioned with evidence |
| **MVP publish scope** | The main machinery: charts 00–04 + 07. Independent agencies, government corporations, the Cabinet, and taxonomy deferred to phase 2 (ADR-0011) |
| **Grounding method** | Subagents propose with citations; the owner accepts |
| **Derivation** | Rule-based from the start — declarative rule files, not hand-written Python (ADR-0009) |
| **Processes** | `Proceeding` generalized and cross-institutional; nomination implemented in P0, bills P1 (ADR-0010) |
| **Upstream** | Strangler-fig; no `catalyst-data` dependency in P0 (ADR-0002) |
| **Local dev** | Tilt against `k8s/local`; databases-only Compose for CI and host debugging (ADR-0006) |
| **Deployment** | Colocated `k8s/`, ArgoCD `path: k8s/talos00`, operator-provisioned PG and ingress (ADR-0006) |
| **Source archive** | **stone** layer — raw HTTP responses, content-addressed, append-only; capture starts outside the P0 dependency set (ADR-0008) |
| **Identifiers** | `urn:catalyst:gov-os:<type>:<scope>:<slug>`. URLs derived at render time, never persisted (ADR-0005) |
| **Medallion layers** | stone → bronze → (iron, reserved) → silver → gold. Closed enum, missing layer is a hard error; stone is content-addressed, gold is PG rows (ADR-0012) |
| **Ingestion** | `congress-wtf` v0 now: Dagster runs the triggers + stone capture, **outside** the spine's dependency set (ADR-0013) |
| **Task runner** | Makefile canonical — SPEC §16 names the targets and §17.1 gates on them. No Taskfile |
| **Web UI shape** | Modular monolith: `packages/web` is the shell, a package's UI lives at `packages/<pkg>/web`, mounted by a typed registry. `catalyst-ui` from npm at an exact version, subpaths only. Typed API client generated from a committed OpenAPI schema (ADR-0015) |
| **Handoff dir** | To be retired after conversion ([migration plan](handoff-migration-plan.md)) |

## Completed

| Run | Agents | Outcome |
|---|---:|---|
| Activity event streams | 8 (1.76M tokens) | Three event kinds separated; `SERVES_ON`/`REPORTED_MEMBER_OF` added; ADR-0009's own rule corrected for joint committees; ADR-0014 written |
| Cross-ADR audit | 1 (Fable 5) | All 16 ADRs as one corpus. No CRITICAL findings. Caught a false cross-reference, a collapsed enum, an unscoped DB constraint, and a cluster of misattributed SPEC citations |
| Frontend architecture | 1 | ADR-0015 + design doc. Refuted the git-URL dependency on evidence; found the OpenAPI schema was untyped |
| Medallion consistency | 7 (1.31M tokens) | Iron ≠ concordance, on the spec alone — upstream has no such split. Makefile over Taskfile. ADR-0012 written; ADR-0008 contradiction fixed |
| Seed grounding | 14 (2.96M tokens) | All 398 occurrences dispositioned with evidence → [`grounding/REVIEW.md`](grounding/REVIEW.md). 307 on the MVP path, 11 decision classes awaiting the owner |
| Standards alignment | 14 (2.43M tokens) | `org:Post` confirmed as the Seat model; four ORG entailment traps found; ADR-0005 written |
| Datalog + CDC | 7 (1.20M tokens) | Engine settled (parameterized SQL, in-process); `end_openness` requirement found; ADR-0008/0009 corrected |

## Open — blocking nothing yet, but due

| Question | Where | Why it matters |
|---|---|---|
| SHACL vs ShEx | ADR-0005 item 4 | Pick one; maintaining both is explicitly rejected |
| **Three PostgreSQL roles are not provisionable** | ADR-0006 | SPEC §15 requires separate migration/app/projector roles; the CNPG claim exposes only `database`/`owner`. This is the DB-level boundary stopping the projector writing canonical rows |
| Stage vocabularies: fold into ADR-0010 or file under **the next free ADR number** | open question to owner | Mechanism is settled (versioned definition + rule artifact + config activation); only the filing is open. 0011 is MVP scope, **0015 is the frontend architecture**, 0016 is seat identity — so the earmark in this row is stale and the number must be re-picked when it is filed |
| **Every API endpoint needs a Pydantic response model** | ADR-0015 §6 | All four scaffold handlers return `dict[str, Any]`, so `app.openapi()` emits zero component schemas and the generated TS client would be `Record<string, unknown>`. Due with Milestone B's endpoints; gated by `make check` |
| **`make check` type-checks no TypeScript** | ADR-0015 §8 | `packages/web` has a `lint` script that no gate invokes, and there is no `.github/workflows/` yet. Until both are wired, the UI is unchecked in CI |

**Resolved 2026-10-05:** derivation engine (parameterized SQL in-process, no engine in P0 — ADR-0009);
interval arithmetic (pushed to the stored layer via `end_openness`); the §9.2 atomicity question
(the real constraint is MVCC, so in-process is the only correct answer).

## Citable authorities for the federal seed

Verified against primary sources. These are why grounding is registry alignment rather than 398
independent judgements.

| Authority | Gives | Caveat |
|---|---|---|
| **Federal Register `/agencies.json`** | Stable integer IDs, `parent_id`/`child_ids` hierarchy, abolished agencies with establishing authority | Listing an agency is not proof it currently operates |
| **US Government Manual** bulk XML, 2011–2025 | Official handbook: statutory authority, officials heading major units, all three branches | Annual snapshots |
| **OPM PLUM Reporting** | Appointed **positions** with incumbents and vacancies, back to 2021-01-20. Statutory: PLUM Act 2022, 5 U.S.C. 3330f | OPM disclaims accuracy to agencies; a dated observation, not current truth |
| **`unitedstates/congress-legislators`** | Legislative seats, terms with start/end, `leadership_roles`, bioguide keys. CC0 | The project itself warns the current/historical split lags departures |

**Rejected: Open Civic Data IDs.** They deliberately re-point to the latest boundaries, so one ID
spans different jurisdictions across a redraw — the exact failure SPEC §3.3 forbids. Minted by a
volunteer committer process, and there is no OCD registry of federal officeholders.

Also verified: **no government RDF/SKOS/OWL ontology of US federal structure exists.** The spine
is not duplicating one.

## Not started

- **The domain model.** No schema, no Alembic migrations, no `rules/`, no `rule_registry`,
  no `derivations` table. This is Milestone B and it is the next real work.
- `packages/catalyst-spine/web/` — the spine's UI module (ADR-0015 approved, not built).
- The TS boundary enforcement (eslint + dependency-cruiser) — **vacuous until a second web
  module exists**, so it must land in the same change that creates one.
- `congress-wtf` beyond the stone smoke test: no live acquisition, no senate.gov sweep.
- `.github/workflows/` — **there is no CI at all.** Every guard runs only via `make check`.

## What exists and works

| | |
|---|---|
| `make dev` | 7 pods green in k3d: postgres, neo4j, spine-api, spine-projector, congress-wtf ×2, web. Tilt on `:10350` |
| API | 4 endpoints, 7 OpenAPI component schemas, schema committed and byte-stable offline |
| Guards | 5 import-linter contracts, the openapi gate, 108 offline tests, `make check` green |
| Grounding | 398/398 occurrences dispositioned with evidence; 307 on the MVP path |
| Stone | content-addressed capture proven end-to-end through Dagster |

## Hard-won lessons worth not relearning

Three guards in this repo were written, passed, and were **checking nothing**:

1. `make test-spine-isolated` — a uv workspace shares one `.venv`, so the "isolated" run still
   imported `congress_wtf`.
2. Every API handler returned `dict[str, Any]` — the schema had **zero** component schemas and a
   generated client would have been `Record<string, unknown>`.
3. The import-contract fire-tests themselves — `python -m importlinter.cli` has no `__main__`
   guard, so it imported cleanly and exited 0.

Each looked green. The discipline that caught them: **deliberately break the thing the guard
guards, and confirm it fails.** Applied to every guard added since.

## The gate we are building toward

A clean checkout starts PostgreSQL, Neo4j, the API, the projector, and the UI. A reviewed
structural seed persists in PostgreSQL and appears through real Neo4j queries in the web graph. It
survives restarts. All eight views report coverage and unresolved items honestly. An entity, its
seats, and an edge's evidence are inspectable. An unresearched seat reads `unknown`, not vacant.
Graph lag is visible. Rebuilding Neo4j from PostgreSQL restores the same semantic graph without
fetching a source or invoking a model.

No LLM, API key, network, running Dagster, or object store required to reach it.
