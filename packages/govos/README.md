# gov-os

A persistent, evidence-backed map of the US federal government — what institutions and offices
exist, how they relate, who occupies each office, what supports those statements, and which
external systems should research them.

**Status: scaffold running.** The normative specification and the architecture decisions are in
place, and the full local stack comes up in Kubernetes — PostgreSQL, Neo4j, the API, the
projector, the Dagster ingestion plane, and the UI. What runs is a *scaffold*: the health and
projection-status contract, the stone-capture path, and the architectural invariants are real and
tested; the domain model, the seed import, the eight views and the projector's mapping are not
written yet. See [the first acceptance gate](#the-first-acceptance-gate) for the bar that still
has to be met.

**Start here:** [`SESSION_STATUS.md`](SESSION_STATUS.md) to resume · [`ROADMAP.md`](ROADMAP.md)
for the long arc · [`docs/adr/`](docs/adr/) for why anything is the way it is.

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
├── Tiltfile                  # the primary dev loop — `make dev` (ADR-0006 §3)
├── Makefile                  # canonical task runner (SPEC §16); no Taskfile — see docs/STATUS.md "Task runner"
├── compose.yaml              # DATABASES ONLY — for CI and host-process debugging
├── k8s/
│   ├── base/                 # the whole topology, with NO cluster specifics
│   ├── local/                # k3d overlay — what Tilt deploys
│   └── talos00/              # cluster overlay — CNPG claim + SSO ingress, ArgoCD only
└── packages/
    ├── catalyst-spine/       # the spine: API, projector, CLI
    ├── congress-wtf/         # v0 — Dagster ingestion triggers + stone capture (ADR-0013)
    └── web/                  # React + Cytoscape explorer — the central UI shell (ADR-0015)
```

See [`k8s/README.md`](k8s/README.md) for which overlay is applied by what, and for the
cluster-specific gotchas that are easier to read about than to rediscover.

`catalyst-spine-handoff/` is the specification as delivered. `SPEC.md` governs scope; its
`input/` files are preserved unchanged and are *source occurrences, not verified facts*.

## Decisions

| ADR | Decision | Status |
|---|---|---|
| [0001](docs/adr/0001-postgres-authority-neo4j-projection.md) | PostgreSQL is authoritative; Neo4j is a pure, disposable projection | Accepted |
| [0002](docs/adr/0002-gov-os-monorepo-strangler-fig.md) | `gov-os` monorepo; strangler-fig the congress domain out of `catalyst-data` | Accepted |
| [0003](docs/adr/0003-dedicated-spine-neo4j.md) | The spine owns a dedicated Neo4j instance | Accepted |
| [0004](docs/adr/0004-domain-full-protocol-thin-p0.md) | P0 is domain-full and protocol-thin | Accepted |
| [0005](docs/adr/0005-standards-aligned-semantic-layer.md) | Standards-aligned semantic layer, not a standards-based runtime | Accepted |
| [0006](docs/adr/0006-deployment-k8s-argocd.md) | Deployment: colocated `k8s/`, ArgoCD to talos-homelab, Tilt for dev | Proposed |
| [0007](docs/adr/0007-spine-as-view-layer.md) | The spine is also the view layer: an institutional state explorer | Accepted |
| [0008](docs/adr/0008-source-archive-cdc.md) | Source acquisition is CDC over an immutable response archive | Accepted (with corrections) |
| [0009](docs/adr/0009-datalog-derivation-layer.md) | Declarative Datalog-style derivation layer | Accepted (engine open) |
| [0010](docs/adr/0010-proceedings-are-cross-institutional.md) | Proceedings are first-class and cross-institutional | Proposed |
| [0011](docs/adr/0011-mvp-entity-scope.md) | MVP entity scope: the main machinery first | Proposed |
| [0012](docs/adr/0012-layer-vocabulary.md) | Layer vocabulary, addressing, and the upstream mapping | Proposed |
| [0013](docs/adr/0013-congress-wtf-v0-dagster-ingestion.md) | `congress-wtf` v0: Dagster runs the ingestion triggers | Proposed |
| [0014](docs/adr/0014-event-kinds-and-person-activity.md) | Three event kinds, and the Person-activity predicates | Proposed |
| [0015](docs/adr/0015-modular-frontend-architecture.md) | Modular-monolith web UI: `packages/web` is the shell, packages own `packages/<pkg>/web` | Proposed |
| [0016](docs/adr/0016-seat-identity-and-cardinality.md) | Seat identity: `SEAT_OF` is mandatory; collective bodies use cardinality | Proposed |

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

## Running it locally

### Prerequisite: a running k3d cluster

**This is a hard prerequisite, and ADR-0006 §3 requires it to be stated here rather than
discovered.** Tilt against `k8s/local` is the primary development loop, which buys dev/prod
parity — you develop against the same manifests you deploy — at the cost of needing a cluster.
The workspace fixture is `catalyst-devspace/infra/k3d`:

```sh
/Users/panda/catalyst-devspace/infra/k3d/k3d-up.sh     # idempotent
```

If the cluster exists but `kubectl config get-contexts` does not list `k3d-catalyst-dev`, its
kubeconfig entry is missing rather than the cluster:

```sh
k3d kubeconfig merge catalyst-dev --kubeconfig-merge-default
```

> **⚠ THE DEFAULT KUBE CONTEXT ON THIS MACHINE IS THE PRODUCTION TALOS CLUSTER.**
> `admin@catalyst-cluster` is a live homelab. `make dev` refuses to start against anything but
> `k3d-catalyst-dev` — `make preflight` checks it, and the `Tiltfile` fails with an actionable
> message and additionally calls `allow_k8s_contexts('k3d-catalyst-dev')`. Switch with
> `make kube-context`.

A genuinely cluster-free path exists for backend-only work: `make dev-db` starts just PostgreSQL
and Neo4j from `compose.yaml`, which is also what CI uses for SPEC §17.3's real-database
integration tests.

### The loop

```sh
direnv allow          # or: nix develop   — the devshell supplies GNU Make 4.x, uv, tilt, kustomize
make bootstrap        # uv sync --all-packages + yarn install
make preflight        # verify tools, docker, the cluster, and the kube context
make dev              # tilt up — the whole stack, with live reload
```

Edits to `packages/*/src` are **synced into the running pods** rather than rebuilding images:
the API reloads via `uvicorn --reload`, the projector and the Dagster processes via the
`watchfiles` CLI, and the UI via Vite HMR. Changing a `pyproject.toml`, a lockfile, or
`vite.config.ts` falls back to a real image rebuild, because those cannot be hot-applied.

| What | URL | Notes |
|---|---|---|
| Tilt UI | <http://localhost:10350> | resource status, logs, the manual `check` / `test` buttons |
| spine API | <http://localhost:8000/health/live> | also `/health/ready`, `/health/graph`, `/v1/projection-status`, `/docs` |
| Dagster | <http://localhost:13000> | the ingestion plane; materialise `stone_capture_smoke` here |
| explorer | <http://localhost:15173> | health + revision panel (deliberately not a mocked graph) |
| Neo4j | <http://localhost:17474> | Bolt on 17687 — shifted so `make dev-db` can keep 7474/7687 |
| PostgreSQL | `127.0.0.1:55432` | shifted so `make dev-db` can keep 5432 |

All port-forwards bind `127.0.0.1` only (SPEC §15). Nothing is LAN-reachable.

Every host port above except `8000` is shifted off the obvious value, by the convention
"prepend a digit": `3000 → 13000`, `5173 → 15173`, `7474 → 17474`, `5432 → 55432`. The
container-side ports are unchanged, so `k8s/base/` is identical between dev and cluster.
A dev stack that assumes it owns well-known host ports is one `brew services start` away
from a confusing failure — and on this machine both `3000` and `5173` already had other
claimants (`open-webui` on 3000; catalyst-data's own Vite on 5173).

### Quality gates

```sh
make check                  # ruff, ruff format, mypy --strict, the import guard, kustomize builds
make test                   # the full suite, including integration (needs real databases)
make test-spine-isolated    # ADR-0013 §5: the spine's tests pass with congress-wtf UNINSTALLED
make down                   # stop the stack; volumes are RETAINED
make reset-hard             # destroy local data — asks for confirmation
```

`uv run pytest -m "not integration"` is the offline run: it needs no network and no databases.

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
