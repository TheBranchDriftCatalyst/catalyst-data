# `k8s/` — what goes where

Three environments, each with exactly one job (ADR-0006 §3).

| Path | Defines | Applied by | Cluster-specific content |
|---|---|---|---|
| `base/` | the whole application topology: namespace, postgres, neo4j, spine-api, spine-projector, congress-wtf (webserver + daemon), web | nothing directly — it is a kustomize base | **none, and this is an invariant** |
| `local/` | `base` + resource trims + the dev-only live-reload relaxations | **Tilt**, via `make dev` → `k8s_yaml(kustomize('k8s/local'))` | k3d only; no secrets, no ingress |
| `talos00/` | `base` + `CatalystCNPGAppDB` + `CatalystWebSecureIngress`, with the base postgres scaled to 0 | **ArgoCD**, watching `path: k8s/talos00` | hostnames, Crossplane CRDs, CNPG secret refs |
| `argocd-application.yaml` | the ArgoCD `Application` itself | **nothing here** — reference copy; Flux applies it from `talos-homelab` | n/a |

## Rules that are checked, not just intended

**`base/` carries no cluster specifics.** `make check` builds it and greps the output
for `talos00`, `amberdark.net`, `cnpg.io` and `net.catalyst.io`. A hostname, a
Crossplane kind, or a secret reference in `base/` fails the build. Everything
cluster-shaped belongs in an overlay.

**There is no `k8s/kustomization.yaml`, deliberately.** ADR-0006 §4: `catalyst-data`
has one, and its own header calls it a back-compat shim recommending the move to
`path: k8s/talos00`. A new repo has no back-compat consumer, so creating one would
reproduce the only reason `catalyst-data` has the problem. `make check` does not
currently assert its absence; the ADR does.

**All three overlays must build.** `kustomize build k8s/base`, `k8s/local` and
`k8s/talos00` all succeed. `talos00` references CRDs that exist only on that cluster;
`kustomize build` does not validate against a cluster, so it builds anyway — which is
the point, because it means the overlay is reviewable before it is ever deployed.

## Things that bit us, so they do not bite again

**`enableServiceLinks: false` on every pod.** Kubernetes injects legacy Docker-link
env vars for every ClusterIP Service in the namespace. The Service named `neo4j`
produced `NEO4J_PORT_7687_TCP_PORT`, the neo4j entrypoint turns any `NEO4J_*` variable
into a config setting, and the server refused to boot on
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

**`readOnlyRootFilesystem` and live reload are incompatible.** `base/` sets it `true`
on both spine containers, which is right for the cluster. Tilt's `live_update` writes
synced files *into* the running container, so `local/` patches it to `false` — and only
`local/`.

## Local access

`make dev` port-forwards to 127.0.0.1 only (SPEC §15). Database ports are shifted so
the Tilt stack and `make dev-db`'s compose databases can run at the same time:

| Service | Tilt (k3d) | compose (`make dev-db`) |
|---|---|---|
| spine API | `8000` | — |
| Dagster UI | `3000` | — |
| web | `5173` | — |
| PostgreSQL | `55432` | `5432` |
| Neo4j HTTP | `17474` | `7474` |
| Neo4j Bolt | `17687` | `7687` |

Neo4j has no ingress in any overlay, on purpose: the cluster's `bolt` Traefik
entrypoint is already exclusively claimed by `catalyst-data`'s wildcard
`IngressRouteTCP`, and ADR-0003 confines writes to the projector — one fewer external
endpoint is one fewer way to violate that.
