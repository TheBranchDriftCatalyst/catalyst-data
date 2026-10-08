---
adr: 6
title: "Deployment: colocated `k8s/`, ArgoCD to talos-homelab, Tilt for development"
aliases:
  - "ADR-0006"
status: Proposed
date: 2026-10-05
tags:
  - adr
  - deployment
related:
  - "[[0001-postgres-authority-neo4j-projection]]"
  - "[[0003-dedicated-spine-neo4j]]"
  - "catalyst-spine-handoff/SPEC.md §2.2, §15, §16, §17.1"
---

# ADR-0006 — Deployment: colocated `k8s/`, ArgoCD to talos-homelab, Tilt for development

**Related:** [[0001-postgres-authority-neo4j-projection|ADR-0001]], [[0003-dedicated-spine-neo4j|ADR-0003]], `catalyst-spine-handoff/SPEC.md` §2.2, §15, §16, §17.1

## Context

Owner direction: a colocated `k8s/` folder following the house pattern, deployed to
`../talos-homelab` via ArgoCD, with a `k8s/local` overlay for development, using cluster operators
to provision resources rather than hand-rolling manifests.

Verified against the actual cluster and the sister repos. The house pattern is real and specific,
and two owner intentions turned out to need adjusting on evidence.

## Decisions

### 1. PostgreSQL — use the `CatalystCNPGAppDB` claim, and state every defaulted field

The cluster has a Crossplane composite (`db.catalyst.io/v1alpha1`,
`talos-homelab/infrastructure/base/catalyst-cnpg-appdb/`) that renders a CNPG `Cluster`, its
barman `ObjectStore`, a `ScheduledBackup`, and the backup-credential `ExternalSecret` from one
namespaced CR. **Backup is deliberately not a parameter** — the XRD's header documents a database
that ran for months with no backup because the omission was silent.

`catalyst-data` hand-rolls all four objects, ~210 lines per database, twice. Both files carry
`Prune=false` annotations precisely *because* they are scheduled for replacement by this claim, and
they demonstrate the cost: `cnpg-postgres-knowledge.yaml` has `annotations:` **twice inside one
`metadata:` block** (lines 149 and 157) — a duplicate YAML mapping key where last-wins silently
discards the first set. That is the error class the composite removes. `gov-os` uses the claim.

**Non-obvious and load-bearing:** the XRD server-side-defaults `instances`, `storageSize`,
`storageClass`, `retentionPolicy`, `encoding`, `localeCollate`, `localeCType`, and the resource
requests. **Omit any one and the live object differs from git, and the ArgoCD Application reports
`OutOfSync` forever with no failing resource to point at.** Every defaulted field is written out
explicitly. This is not verbosity; three sister apps do it for exactly this reason.

Two one-shot decisions, both permanent because `initdb` runs once:

- **Collation `C`/`C`.** Matches the XRD default and every existing cluster. `catalyst-data` had to
  pin `en_US.utf8` retroactively (commit `ee0695e`); the spine instead handles locale-correct
  ordering in the application — NFKD + casefold search keys server-side, `Intl.Collator` in the UI.
  ICU is *not reachable through the claim* (no `localeProvider`/`icuLocale` fields), so this is the
  available choice, not merely the preferred one.
- **A backup slot that is actually free.** The fleet is staggered 02:00–04:15 to avoid concurrent
  streams to one MinIO. The audit found **three pre-existing collisions** — 03:00:00
  (homeassistant + secure-coms), 03:45:00 (boomtime + stash-box-postgres), 04:15:00 (guacamole +
  scene-engine-postgres). Pick an unoccupied second and say so in the manifest.

### 2. Neo4j — a hand-rolled StatefulSet, because nothing exists to claim

Verified by exhaustive search: **no graph-database operator, Helm chart, or house abstraction
exists anywhere in the cluster.** `infrastructure/base/operators/` has argo-workflows, clickhouse,
crossplane, dragonfly, keda, opensearch, rabbitmq; `infrastructure/base/databases/` has
cloudnative-pg, minio-operator, mongodb-operator, plugin-barman-cloud, dbgate. The only Neo4j in
the cluster is `catalyst-data`'s hand-written manifest.

The official `neo4j/neo4j` Helm chart is rejected on house-consistency grounds: under the
dual-GitOps rule, Flux owns infrastructure HelmReleases out of `talos-homelab` while applications
are ArgoCD + kustomize out of their own repo. A `HelmRelease` in `gov-os/k8s` would need Flux to
watch a path it does not. Argo's native Helm support would need either a multi-source Application
or `--enable-helm` in the repo-server, which is not configured — a bad trade for a ~90-line
StatefulSet. Every sister repo ships plain kustomize.

**`StatefulSet`, not `Deployment`** — and this is a correctness point, not a preference.
`catalyst-data` uses a Deployment plus a separately-declared PVC, a shape that lets a rolling
update briefly run **two pods against one RWO volume**, which Neo4j will not survive cleanly. One
replica, a `volumeClaimTemplate`, `OrderedReady`.

**Accepted consequence, which must be operationalised rather than merely accepted:** Community
Edition has no replication, and `local-path` is `WaitForFirstConsumer` and therefore node-pinned.
A node loss **empties the graph** until `spine project --rebuild` runs. ADR-0001 makes that the
correct trade — the projection is disposable by design — but it only holds if the rebuild is
automatic or loudly alarmed. A silently empty graph that the UI reports as "no results" rather than
"projection lost" would convert a designed-for failure into a misleading one.

### 3. Local development — Tilt against `k8s/local`, with a databases-only Compose for CI

**Revised on operator note.** This section originally made Docker Compose the primary and only
supported loop. That was wrong, and two of its five arguments were wrong *specifically against
Tilt* — I had evaluated `k8s/local` as though it meant raw `kubectl`.

**The house pattern for local development is Tilt.** Verified: 14+ Tiltfiles across the workspace,
including a root `Tiltfile`, `catalyst-data/Tiltfile` + `Tiltfile.prod` + `tilt-ops/Tiltfile`,
`catalyst-llm/Tiltfile`, and — decisively — **`@git-repo-template/Tiltfile`**, so Tilt is in the
repo template every new project starts from. `catalyst-data/k8s/local/` is likewise an established
overlay with its own `SETUP.md`, `minio.yaml`, `ingressroute.yaml`, and `.env.example` files.

My earlier "every sister repo ships plain kustomize" was a claim about **deployment**, and it holds
there. For **development** the house is Tilt, and I conflated the two.

#### The two arguments that were wrong

- **"Loopback binding is a Compose concept."** False. Tilt's `port_forward` binds `127.0.0.1` —
  that *is* the loopback binding §15 asks for, and Tilt manages it as part of `tilt up` rather than
  leaving a standing manual `kubectl port-forward`.
- **"The shared k3d cluster's ports are already claimed."** Mostly moot. With `port_forward` you
  need no NodePort at all, so the 31379 / 31900–31901 contention never arises and no shared
  workspace-root file needs editing.

#### What Tilt buys that Compose cannot

- **Dev/prod parity.** You develop against the same manifests you deploy. Compose means two
  definitions of the application topology, and the one you don't run daily is the one that rots.
- **`k8s/local` is exercised continuously** rather than validated occasionally. This ADR originally
  gave `k8s/local` the job of "validating the manifests" — a job nobody does on a schedule. Tilt
  makes it the side effect of ordinary work.
- **Live reload** — file sync and fast rebuilds against running pods.
- One topology to maintain instead of two.

#### What Compose is still kept for — and it is deliberately tiny

`compose.yaml` defines **only the stateful dependencies**: PostgreSQL and Neo4j. No API, no
projector, no UI, no ingress, no secrets.

That is not splitting the difference, because the duplication cost of Compose is proportional to
how much it defines. Two off-the-shelf images with a port and a volume duplicate essentially
nothing; the application topology — which is where drift would actually hurt — lives only in
`k8s/`. It earns its place twice over:

1. **CI must not need a cluster.** SPEC §17.3 requires integration tests against *"real compatible
   PostgreSQL **and** Neo4j containers, not only mocked repositories"*, and §16 requires
   `.github/workflows/ci.yml`. Containers in CI; not a k3d cluster in CI. (`testcontainers` is the
   reasonable alternative here and worth evaluating at bootstrap — the spec names `compose.yaml`,
   which is the only reason it leads.)
2. **The fastest inner loop for backend work** is the API process on the host under a debugger,
   talking to containerised PostgreSQL and Neo4j. Tilt's loop is excellent for the integrated
   system; a host process is still better when you are stepping through a reducer.

So three environments, each with one job:

| | Defines | For |
|---|---|---|
| `compose.yaml` | PostgreSQL + Neo4j only | CI integration tests; host-process debugging |
| `k8s/local` + `Tiltfile` | the full stack | the primary development loop |
| `k8s/talos00` | the full stack + cluster specifics | production, via ArgoCD |

#### The one real cost, stated plainly

**The acceptance gate's "clean checkout" claim weakens.** SPEC §17.1 wants a clean checkout to
start the whole stack with documented commands; with Tilt primary, a running k3d cluster becomes a
prerequisite. That is acceptable here — `infra/k3d/k3d-config.yaml` is already a workspace fixture
and every sister project assumes it — but it must be **stated in the README as a prerequisite**
rather than discovered. The databases-only Compose keeps a genuinely cluster-free path available
for anyone who only needs the backend.

**Federal/demo isolation costs more than it did under Compose.** `docker compose -p gov-os-demo`
was one flag; in Kubernetes it is a second namespace with its own `CatalystCNPGAppDB` and Neo4j
StatefulSet. Mitigated by the Tiltfile being Starlark and therefore parameterisable
(`tilt up -- --dataset=demo`), but it is real added surface and ADR-0003 point 4 still requires the
isolation to be genuine, not nominal.

### 4. ArgoCD — `path: k8s/talos00`, and no `k8s/kustomization.yaml` at all

`catalyst-data.yaml` uses `path: k8s`, but `catalyst-data`'s own `k8s/kustomization.yaml` header
states it is a back-compat shim and **recommends migrating to `path: k8s/talos00`**. Every other
application already does: catalyst-llm, fchat-bouncer, and bt-radar's reference copy all point at
`k8s/talos00`.

A new repo has no back-compat consumer, so `path: k8s/talos00` is correct **and
`gov-os/k8s/kustomization.yaml` should not exist** — creating one reproduces the only reason
`catalyst-data` has the problem.

The `Application` manifest itself lives in
`talos-homelab/infrastructure/base/argocd/applications/gov-os.yaml` (Flux applies it; ArgoCD then
watches `gov-os`), with a reference copy at `gov-os/k8s/argocd-application.yaml` carrying a
"DEPLOY TO TALOS-HOMELAB: copy this to …" header — the convention catalyst-llm, bt-radar, and
fchat-bouncer all follow.

### 5. Secrets — `gov-os` authors exactly one ExternalSecret

PostgreSQL credentials are **not** an ExternalSecret. Leaving `credentialsSecret` unset makes CNPG
mint `gov-os-spine-postgres-app` with username, password, dbname, host, port, uri, and jdbc-uri,
read via `secretKeyRef`. This replaces the pattern `catalyst-data` is still unwinding — plaintext
passwords committed to git in every consumer Deployment.

Per SPEC §15, **P0 needs no API keys at all**: no LLM, no Congress.gov key, no object store. The
local admin token is held in UI memory and never committed. So the ExternalSecret surface is
near-empty by design, and that is a property worth preserving rather than a gap.

**One conscious decision required.** The `reflect-cnpg-app-secrets` Kyverno ClusterPolicy
auto-annotates every `*-app` Secret carrying the `cnpg.io/cluster` label so emberstack/reflector
mirrors it into the shared `databases` namespace for dbgate auto-connect. That puts the
**authoritative institutional store's credentials in a namespace shared with every other
database.** Convenient, and defensible for a homelab — but it is a decision, and SPEC §15 wants
deployment limitations recorded. Opt out unless dbgate access is actually wanted.

### 6. Ingress — the house claim, with `lan-only` ahead of Authentik

`CatalystWebSecureIngress` (`net.catalyst.io/v1alpha1`) renders the websecure IngressRoute with
its middleware chain, the `:80` → HTTPS redirect, **and** the NetworkPolicy. There is no
`networkPolicy: false`, deliberately: the 2026-09 east-west sweep found that forward-auth is
**perimeter only**, so a compromised pod in any namespace reaches a backend directly and bypasses
SSO. Hand-writing the pair is how two existing tools ended up with no NetworkPolicy at all.

**Middleware order is load-bearing.** `lan-only` goes **first**, so the IP allowlist is evaluated
before the SSO redirect. Reversing it still authenticates, but makes the login page itself
internet-reachable — and SPEC §15 says *"Do not publicly deploy the local-token MVP without
authentication/authorization hardening."*

Host is `spine.talos00`. Never `*.amberdark.net` — a Kyverno ClusterPolicy ENFORCE-denies that
outside two namespaces, and §15 forbids public deployment regardless.

## The material gap: three PostgreSQL roles are not provisionable

SPEC §15 requires *"separate PostgreSQL roles for migrations, canonical application writes, and
the projector's canonical reads plus narrowly scoped operational checkpoint writes."* The
`CatalystCNPGAppDB` XRD exposes `database`, `owner`, and `credentialsSecret` — **nothing else
role-related.**

This is the one place the house abstraction does not reach a spec requirement, and it is a real
security boundary, not a nicety: it is what stops the projector from writing canonical domain rows
(ADR-0001 point 3) at the database level rather than only by convention.

Options, in order of preference:

1. **An Alembic migration creates the roles and grants**, run by the owner role the claim provides.
   Keeps everything in the repo, no XRD change, and the roles are version-controlled alongside the
   schema they protect. Role *passwords* then need somewhere to live — the one real ExternalSecret.
2. **Extend the XRD** with a `managedRoles` passthrough to CNPG's native support. The right
   long-term fix, but it changes shared infrastructure for one consumer.
3. **Accept one role for P0** and record it as a deviation. Defensible only because P0 is
   loopback-bound and single-operator; it must not survive to any shared deployment.

Recommendation: option 1, with option 2 proposed upstream separately.

## Other gaps worth recording

- **The ingress claim cannot carry annotations** onto the generated IngressRoute, and the house
  homepage dashboard is driven entirely by `gethomepage.dev/*` annotations on it. No tile unless
  the XRD gains a passthrough or the route is hand-written — which would forfeit the NetworkPolicy.
- **The `bolt` Traefik entrypoint is already exclusively claimed.** `catalyst-data`'s
  `IngressRouteTCP` matches `HostSNI(*)` on it — the wildcard required for non-TLS TCP — so a
  second wildcard route has no SNI to discriminate on and cannot coexist. The spine's Neo4j is
  **port-forward only** for ad-hoc Cypher. This is fine, and arguably good: ADR-0003 confines
  writes to the projector, and no external Bolt endpoint is one fewer way to violate that.
- **Authentik SSO registration is not provisionable from `gov-os`,** and its omission fails as a
  **404, not an error.** Authentik loads blueprints from a fixed helm `configMaps` list with no
  directory discovery, so two `talos-homelab` edits are mandatory.
- **No node affinity, PDB, or resource-pressure control** is expressible through either claim.
- **Image pins are deliberately unresolved here.** SPEC §2.2 requires recorded, pinned versions
  *and digests* with no `latest`. Resolve at bootstrap against the real registry, not from this
  document.

## Consequences

Four of the spine's six infrastructure needs are satisfied by existing cluster abstractions —
PostgreSQL with enforced backups, ingress with SSO and an enforced NetworkPolicy, secrets, and
namespace policy. Two are not: Neo4j (hand-rolled, accepted) and role separation (the gap above).

The Tilt-primary decision means `k8s/local` is load-bearing rather than decorative, and that the
k3d prerequisite must be documented in the README. The databases-only `compose.yaml` must stay
databases-only — the moment it grows an API service, the dev/prod parity argument is lost and two
topologies exist again.

## Alternatives considered

**Hand-roll the CNPG Cluster like `catalyst-data`.** Rejected: it is a documented migration
liability with a live YAML defect, and it makes backup omission silent again.

**Compose as the primary dev loop,** which is what this ADR originally decided. Reversed on
operator note and on evidence: Tilt is the house pattern for local development (it is in the repo
template), and two of the original arguments against `k8s/local` did not survive contact with what
Tilt actually does.

**Tilt only, no `compose.yaml` at all.** Tempting for single-topology purity. Rejected because CI
would then need a cluster to satisfy §17.3's real-database integration tests, and because a
host-process debugging path is worth two lines of YAML.

**Deploy nothing; keep the spine local-only.** Genuinely tenable for P0, since §15 forbids public
deployment of the local-token MVP and nothing in the acceptance gate needs a cluster. Rejected
because the manifests are cheap to write alongside the application and expensive to retrofit — and
writing them now surfaced the role-separation gap, which is a P0 security requirement that would
otherwise have been found at deploy time.
