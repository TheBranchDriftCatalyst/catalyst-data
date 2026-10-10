# `k8s/` — what goes where

One base, two overlays, and a reference copy of the ArgoCD `Application`. (ADR-0006 §3's
"three environments, each with one job" are `compose.yaml`, `k8s/local` + `Tiltfile`, and
`k8s/talos00` — `base/` is not an environment, it is what the two overlays share.)

| Path | Defines | Applied by | Cluster-specific content |
|---|---|---|---|
| `base/` | the whole application topology: namespace, postgres, neo4j, spine-api, spine-projector, congress-wtf (webserver + daemon), web | nothing directly — it is a kustomize base | **none, and this is an invariant** |
| `local/` | `base` + resource trims + the dev-only live-reload relaxations | **Tilt**, via `make dev` → `k8s_yaml(kustomize('k8s/local'))` | k3d only; no secrets, no ingress |
| `talos00/` | `base` + `CatalystCNPGAppDB` + `CatalystWebSecureIngress`, with the base postgres scaled to 0 | **ArgoCD**, watching `path: k8s/talos00` | hostnames, Crossplane CRDs, CNPG secret refs |
| `argocd-application.yaml` | the ArgoCD `Application` itself | **nothing here** — reference copy; Flux applies it from `talos-homelab` | n/a |

## Rules, and exactly how much of each one is checked

**`base/` carries no cluster specifics.** The invariant is ADR-0006's; the gate over it is
narrower. `make check` builds `k8s/base` and fails on two things in the rendered output:
five literal patterns — `talos00`, `amberdark.net`, `cnpg.io`, `db.catalyst.io`,
`net.catalyst.io` — and any line declaring a `secretKeyRef` or `secretName`. So the secure
ingress is caught twice over (API group `net.catalyst.io`, host `spine.talos00`),
`CatalystCNPGAppDB` by its `db.catalyst.io` group, and the CNPG credential wiring by its
secret refs.

Both were holes until recently: `db.catalyst.io` — the group of the composite that
provisions the *authoritative* database, precisely the CRD the rule exists to exclude — was
missing from the pattern list, and the no-secret-reference rule was stated in
`k8s/base/kustomization.yaml` and here with nothing checking it. Measured, not read:
`k8s/talos00/appdb.yaml` dropped into a scratch copy of `base/` still builds clean, and now
produces exactly one grep hit, on `db.catalyst.io`, where before it produced none.

It still does **not** catch everything the rule forbids: an IP, a registry path, a hostname
containing neither `amberdark.net` nor `talos00`, or a cluster-only CRD from another API
group all pass. `k8s/base/kustomization.yaml`'s header claims the whole invariant ("NO
hostname, IP, registry path, secret reference, or cluster-only CRD") is checked; only the
secret-reference half is structural, and the rest is a tripwire the width of that literal
list. Everything cluster-shaped belongs in an overlay.

**There is no `k8s/kustomization.yaml`, deliberately.** ADR-0006 §4: `catalyst-data` has
one, and its own header calls it a back-compat shim recommending the move to
`path: k8s/talos00`; a new repo has no back-compat consumer, so creating one would reproduce
the only reason `catalyst-data` has the problem. This absence *is* asserted, though not by
`make check`: `docs/components.toml` declares the path in `k8s`'s `absent_refs` — which is
what lets this sentence name a file that does not exist — and
`test_every_declared_absent_reference_is_still_absent` in
`packages/catalyst-spine/tests/test_documentation_system.py` fails the day the file appears.
That test runs under `make test`, not `make check`.

**All three kustomizations build, and the gate builds all three.** `kustomize build`
succeeds for `k8s/base`, `k8s/local` and `k8s/talos00`, and `make check` runs all three in a
loop, so a YAML or patch-path error in an overlay fails CI instead of surfacing in ArgoCD or
Tilt. It built `k8s/base` alone until the gate was widened, and several comments in the tree
asserted overlay coverage during that window. `talos00` references CRDs that exist only on
that cluster; `kustomize build` does not validate against a cluster, so it builds anyway —
which is the point: the overlay is reviewable before it is ever deployed.

## Things that bit us, so they do not bite again

**`enableServiceLinks: false` on every pod.** Kubernetes injects legacy Docker-link env
vars for every ClusterIP Service in the namespace. The Service named `neo4j` produced
`NEO4J_PORT_7687_TCP_PORT`, the neo4j entrypoint turns any `NEO4J_*` variable into a config
setting, and the server refused to boot on
`No declared setting with name: PORT.7687.TCP.PORT`. Set stack-wide, because the next
Service whose name prefixes a container's own config namespace reintroduces it.

**A crash-looping StatefulSet pod blocks its own fix.** `neo4j` uses
`podManagementPolicy: OrderedReady`, so the controller will not roll a new pod template
while the existing pod is not Ready. Editing the StatefulSet is not enough:

```sh
kubectl -n gov-os delete pod neo4j-0     # then the new revision comes up
```

Tilt cannot work around this either — it updates the StatefulSet and waits.

**`NEO4J_*` underscore mapping.** The entrypoint maps `_` → `.` and `__` → `_`. So
`server.memory.heap.max_size` is `NEO4J_server_memory_heap_max__size` (doubled), but
`server.memory.pagecache.size` is `NEO4J_server_memory_pagecache_size` (single). The
inconsistency is in Neo4j's own setting names, not in the mapping.

**`readOnlyRootFilesystem` and live reload are incompatible.** `base/` sets it `true` on
both spine containers, which is right for the cluster. Tilt's `live_update` writes synced
files *into* the running container, so `local/` patches it to `false` — and only `local/`.

## Local access

`make dev` port-forwards to 127.0.0.1 (SPEC §15: "bind local services to loopback").
No `port_forwards` entry in the `Tiltfile` names a host, so this rests on Tilt's default
binding rather than on anything this repo states — unlike `compose.yaml`, which spells the
`127.0.0.1:` prefix out on every published port. Database ports are shifted so the Tilt
stack and the compose databases can run at the same time:

| Service | Tilt host port | container port | compose (`make dev-db`) |
|---|---|---|---|
| spine API | `8000` | `8000` | — |
| Dagster UI | `13000` | `3000` | — |
| web | `15173` | `5173` | — |
| PostgreSQL | `55432` | `5432` | `5432` |
| Neo4j HTTP | `17474` | `7474` | `7474` |
| Neo4j Bolt | `17687` | `7687` | `7687` |

Only the HOST side is shifted; the container ports stay plain, which is what keeps
`k8s/base/` identical between dev and the cluster. `13000` and `15173` exist because
`3000` and `5173` are the two most contested ports on a developer laptop — on this
machine `3000` is held by an unrelated long-running `open-webui serve --port 3000`, and
`5173` is taken by catalyst-data's own Vite dev server when both stacks run together
(`tilt up` from the catalyst-data root include()s this project's Tiltfile).

Neo4j has no ingress in any overlay, on purpose: the cluster's `bolt` Traefik entrypoint is
already exclusively claimed by `catalyst-data`'s wildcard `IngressRouteTCP`, and ADR-0003
confines writes to the projector — one fewer external endpoint is one fewer way to violate
that.
