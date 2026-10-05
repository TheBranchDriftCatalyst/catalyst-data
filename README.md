# gov-os

A persistent, evidence-backed map of the US federal government — what institutions and offices
exist, how they relate, who occupies each office, what supports those statements, and which
external systems should research them.

**Status: pre-implementation.** The normative specification and the integration/architecture
decisions are in place. No application code has been written yet.

## What this is

The repository hosts **Catalyst Spine**: a PostgreSQL-authoritative institutional spine, a
disposable Neo4j graph projection, and an interactive graph explorer that doubles as a
state dashboard for each part of the machine.

```text
     seed / manual edits          later: congress-wtf, agents, MCP
              │                              │
              └──────────────┬───────────────┘
                             ▼
                  typed spine command API
                             │
              validation · policy · typed reducers
                             ▼
      ┌──────────────────────────────────────────────┐
      │  PostgreSQL — AUTHORITATIVE                  │
      │  identity · seats · evidence · assertions    │
      │  decisions · derivations · published facts   │
      │  configuration · process state · outbox      │
      └───────┬──────────────────────────┬───────────┘
              │                          │
    config / target / change      one-way projector
         exports                         ▼
                            ┌────────────────────────┐
                            │  Neo4j — READ MODEL    │
                            │  disposable, rebuildable│
                            └───────────┬────────────┘
                                        ▼
                             FastAPI  +  React / Cytoscape
                      graph canvas (projection) + state panel (canonical)
```

The distinction the project exists to maintain: **what a source said**, **what someone or
something inferred**, **what policy accepted**, and **what a rule derived** are four different
things, and each is stored separately with its own provenance. An office is a durable seat that
persists while occupants change. Unknown occupancy is not vacancy. Confirmation is not entry into
service. A path through the org chart is not proof of control.

## Layout

```text
gov-os/
├── catalyst-spine-handoff/   # normative spec — preserved byte-for-byte, do not edit
│   ├── SPEC.md               #   governs scope and architecture
│   ├── POSTGRES_PROJECTION.md#   storage/projection protocol
│   ├── INGESTION_AND_AGENTS.md
│   ├── INPUT_REVIEW.md       #   chart-by-chart grounding checklist
│   └── input/                #   232 node + 166 arrow source occurrences, unreviewed
├── docs/
│   ├── adr/                  # decision records
│   └── integration-discovery.md   # strangler-fig disposition ledger vs ../catalyst-data
├── k8s/{base,local,talos00}  # planned — ADR-0006
└── packages/
    ├── catalyst-spine/       # planned — the spine
    └── congress-wtf/         # v0 — Dagster ingestion triggers + stone capture (ADR-0013)
```

`catalyst-spine-handoff/` is the specification as delivered. `SPEC.md` governs scope; its
`input/` files are preserved unchanged and are *source occurrences, not verified facts*.

## Decisions

| ADR | Decision | Status |
|---|---|---|
| [0001](docs/adr/0001-postgres-authority-neo4j-projection.md) | PostgreSQL is authoritative; Neo4j is a pure, disposable projection | Accepted |
| [0002](docs/adr/0002-gov-os-monorepo-strangler-fig.md) | `gov-os` monorepo; strangler-fig the congress domain out of `catalyst-data` | Accepted |
| [0003](docs/adr/0003-dedicated-spine-neo4j.md) | The spine owns a dedicated Neo4j instance | Accepted |
| [0004](docs/adr/0004-domain-full-protocol-thin-p0.md) | P0 is domain-full and protocol-thin | Accepted |
| [0005](docs/adr/0005-standards-aligned-semantic-layer.md) | Standards-aligned semantic layer, not a standards-based runtime | Proposed |
| [0006](docs/adr/0006-deployment-k8s-argocd.md) | Deployment: colocated `k8s/`, ArgoCD to talos-homelab, Compose for dev | Proposed |
| [0007](docs/adr/0007-spine-as-view-layer.md) | The spine is also the view layer: an institutional state explorer | Accepted |
| [0008](docs/adr/0008-source-archive-cdc.md) | Source acquisition is CDC over an immutable response archive | Proposed |
| [0009](docs/adr/0009-datalog-derivation-layer.md) | Declarative Datalog-style derivation layer | Accepted (engine open) |
| [0010](docs/adr/0010-proceedings-are-cross-institutional.md) | Proceedings are first-class and cross-institutional | Proposed |
| [0011](docs/adr/0011-mvp-entity-scope.md) | MVP entity scope: the main machinery first | Proposed |
| [0012](docs/adr/0012-layer-vocabulary.md) | Layer vocabulary, addressing, and the upstream mapping | Proposed |
| [0013](docs/adr/0013-congress-wtf-v0-dagster-ingestion.md) | `congress-wtf` v0: Dagster runs the ingestion triggers | Proposed |

`Proposed` means the direction is settled but named specifics await verification; each such ADR
lists its open items.

## Relationship to `catalyst-data`

The sibling `../catalyst-data` runs a Dagster extraction platform with a working Congress.gov
acquisition layer. It is **not** an earlier version of the spine — it is an *extraction plane*
that finds entities in text and merges them by name similarity. It has no institutional identity,
no seats, no bitemporality, and no acceptance policy.

The two planes are complementary and meet at exactly one typed seam:

```text
catalyst-data / congress-wtf                  catalyst-spine
  acquire → archive → normalize    envelope    command API → PostgreSQL → Neo4j → UI
  (proposes claims, resolves nothing)          (owns identity, policy, acceptance, time)
```

Every upstream interface carries an explicit `adopt | adapt | reimplement | reject | defer |
supersede` verdict in [`docs/integration-discovery.md`](docs/integration-discovery.md).
**An interface absent from that ledger is not cleared for adoption** — that ledger is how the
project keeps "no baggage carried over unknowingly" enforceable rather than aspirational.

P0 has **no dependency** on `catalyst-data` or `catalyst-llm`: no relative import, no path
dependency, no required sibling checkout.

## The first acceptance gate

A clean checkout starts PostgreSQL, Neo4j, the API, the projector, and the UI with documented
commands. A reviewed structural seed persists in PostgreSQL and appears through real Neo4j
queries in the web graph. It survives restarts. All eight named views report their coverage and
unresolved items honestly. An entity, its seats, and an edge's evidence are inspectable. An
unresearched seat reads `unknown`, not vacant. Graph lag is visible. Rebuilding Neo4j from
PostgreSQL restores the same semantic graph **without fetching a source or invoking a model**.

No LLM, API key, network, running Dagster, or object store is required to reach it.

## Grounding policy

No real current officeholder is supplied by the handoff, and none may be added from model memory.
An institution may carry `leadership_mapping_status=unreviewed` rather than a fabricated head.
Synthetic people and institutions exist only in the demo dataset, behind a permanent
**SYNTHETIC DEMO DATA** banner and in separate database volumes.

Every one of the 232 node and 166 arrow source occurrences requires a recorded disposition before
the source inventory can be called reconciled. `unresolved` is a legitimate documented outcome;
silently dropping a row is not.
