# k8s — architecture

`README.md` says what goes where. This says why the shape is what it is, and the one thing in it
that is a safety invariant rather than a convention.

## The safety invariant: a production cluster is one context switch away

**This machine's kubeconfig holds a production cluster alongside the dev one**:
`admin@catalyst-cluster`, the live homelab Talos cluster, and `k3d-catalyst-dev`, the only context
permitted for development. An accidental `kubectl apply` or `tilt up` under the former would
deploy this stack into a live cluster.

The `Tiltfile` and the `preflight` target both overstate it, as "the default context is the
production cluster". Measured at the time of writing, `kubectl config current-context` returns
`k3d-catalyst-dev` — production is not the standing default, it is what you get after someone has
switched, and `kubectl config use-context` moves it back without warning. Nothing pins the current
context to dev: the guards exist because the state is mutable, not because production is
permanently selected.

Three guards fire in order:

```mermaid
flowchart TD
    Dev["make dev"] --> PF{"make preflight"}
    PF -->|"context is not k3d-catalyst-dev"| S1["exits non-zero, naming make kube-context"]
    PF -->|"ok"| TF{"Tiltfile explicit comparison, at evaluation"}
    TF -->|"mismatch"| S2["stops with a readable message, also naming make kube-context"]
    TF -->|"ok"| AL{"allow_k8s_contexts allow-list, at deploy time"}
    AL -->|"not named"| S3["Tilt refuses, generic message"]
    AL -->|"ok"| Go["deploy into k3d-catalyst-dev"]
```

`make preflight` is a prerequisite of `make dev`, so `tilt` is never reached if it fails. It checks
`kubectl config current-context` against the dev context alongside the tool and docker-daemon
checks and a `k3d cluster list` check; verified to exit non-zero on a mismatch.
`allow_k8s_contexts` is belt and braces for the explicit comparison above it: it names only the
dev context, so if that comparison is ever edited away the allow-list is still there. The
`Tiltfile`'s own header counts those two as "two independent guards"; `preflight` is the third and
the earliest, and because it names the fix (`make kube-context`, which switches to the dev
cluster) in its own error text, the failure a developer most often hits is also the one with the
most actionable message.

## Why base / overlay rather than one set of manifests

`base/` is the whole application topology and carries **no cluster-specific content** — no
hostname, no custom resource kind, no secret reference. ADR-0006 is the authority for that
invariant. `make check` enforces it on the rendered output of `k8s/base` with three greps: one for
cluster hostnames (`talos00`, `amberdark.net`), one for cluster-only CRD groups (`cnpg.io`,
`db.catalyst.io`, `net.catalyst.io`), and one structural grep for `secretKeyRef` and `secretName`.
Each grep's failure branch does exit non-zero.

Two gaps were measured and closed. Both were invisible from outside, which is why the history
stays:

- `db.catalyst.io` was **missing** from the CRD pattern — the group of `CatalystCNPGAppDB`, the
  composite for the authoritative database, i.e. precisely the cluster-only CRD the rule exists to
  keep out. Dropping `talos00/appdb.yaml` into `base/` built cleanly and matched nothing, while a
  positive control (a `talos00` hostname) did fire — the gate looked healthy while missing the
  case that mattered most. Re-measured on a scratch copy of the base with `appdb.yaml` added: the
  current pattern catches it.
- Secret references were claimed by `k8s/base/kustomization.yaml` and `k8s/README.md` to "fail the
  build"; nothing checked them. A `secretKeyRef` is structural, not a string, which is why it
  needed its own grep rather than another pattern in the first.

Enforce it mechanically rather than by review because a hostname in the base is invisible until
someone deploys to a second cluster, and by then it has been copied. Keeping the base genuinely
portable is what lets the dev overlay be a trim rather than a fork.

The two overlays differ in kind, not degree.

```mermaid
flowchart TD
    Base["k8s/base — full application topology, no cluster-specific content"]
    Local["k8s/local — mostly subtracts"]
    Talos["k8s/talos00 — adds"]

    Base --> Local
    Base --> Talos

    Tilt["Tilt, launched by make dev"] -->|"applies"| Local
    Argo["ArgoCD Application — reference copy, not applied by this repo"] -.->|"would apply"| Talos

    Local --> L1["two memory requests trimmed"]
    Local --> L2["readOnlyRootFilesystem relaxed on both spine containers"]
    Local --> L3["watch-mode commands, so live reload works"]
    Local --> L4["no secrets, no ingress"]

    Talos --> T1["CatalystCNPGAppDB database claim"]
    Talos --> T2["CatalystWebSecureIngress, secured"]
    Talos --> T3["secretKeyRef wiring to the CNPG-minted spine-postgres-app"]
    Talos --> T4["base PostgreSQL StatefulSet scaled to zero, cluster provides a managed one"]
```

`talos00/` is *meant* to be reconciled by ArgoCD watching `path: k8s/talos00`, and
`k8s/argocd-application.yaml` is the `Application` that would do it — but that file is a reference
copy, not a live manifest. Its own header says nothing in this repo applies it: it has to be
copied into the cluster repository, and it lists three out-of-repo preconditions that each fail
quietly. Until then, "applied by a GitOps controller" is the design, not the current state.

## All three kustomizations build, and all three are gated

`make check` builds `k8s/base`, `k8s/local` and `k8s/talos00`, and all three succeed — checked
independently by running them. The production overlay references custom resource kinds that exist
only on that cluster, and `kustomize build` does not validate against a live cluster, so it builds
regardless. **That is the point**: the overlay is reviewable in a pull request before it is ever
deployed.

It did not always build all three. Three separate comments — in the `Tiltfile`, in
`k8s/talos00/kustomization.yaml` and in this document — disagreed about it while only `k8s/base`
was built, so a YAML or patch-path error in either overlay reached ArgoCD or Tilt instead of CI.
Do not narrow that loop back to the base alone.

## No root kustomization, deliberately

A sibling repository has one, and its own header calls it a backwards-compatibility shim
recommending callers move to the explicit overlay path. A new repository has no such consumer, so
creating one would reproduce the only reason that repository has the problem. ADR-0006 §4 is the
authority; no gate asserts the absence of `k8s/kustomization.yaml`, though the documentation
registry does declare it absent, so a document claiming it does not exist fails the day it
appears.

## The projection topology follows from the authority model

PostgreSQL is authoritative and Neo4j is a disposable projection, and the deployment shape is
asymmetric to match: the projector is a separate `Deployment` from the API, running the same image
with a different command, and losing the graph degrades the product rather than breaking it.
A readiness probe that ANDed graph availability into API readiness would take the whole service
down for a projection outage — exactly backwards.

The health endpoints are split so that cannot happen, and the split is tested, not merely
intended: `packages/catalyst-spine/tests/test_health_contract.py` monkeypatches the Neo4j probe to
raise and asserts `/health/ready` still answers, and asserts `/health/graph` returns 200 with the
graph down. One caveat — the whole module skips itself when PostgreSQL is reachable, so the
enforcement only runs in an offline suite.

`k8s/base/spine-api/deployment.yaml` points liveness at `/health/live` and readiness at
`/health/ready`; neither probe consults the graph.

## Two operational traps already paid for

**Legacy service-link environment variables.** Kubernetes injects Docker-link variables for every
service in the namespace. A service name that prefixes a container's own configuration namespace
turns those variables into configuration, and the container refuses to boot: the Service named
`neo4j` produced `NEO4J_PORT_7687_TCP_PORT`, which the Neo4j entrypoint read as the setting
`PORT.7687.TCP.PORT` and rejected. `enableServiceLinks` is a pod-spec field, so it cannot
be set anywhere but per pod; what matters is that it is set to `false` on **all seven** pod
templates in `base/` rather than only on the one that broke, because the next service whose name
collides would reintroduce it. `k8s/base/neo4j/statefulset.yaml` carries the full account.

**An ordered StatefulSet pod blocks its own fix.** `neo4j` sets
`podManagementPolicy: OrderedReady`, and with ordered pod management the controller will not roll a
new template while the existing pod is not ready — so editing the StatefulSet is not enough, and
the crash-looping pod must be deleted for the new revision to come up. `README.md` carries the
command.
