# base

The whole application topology, and **nothing cluster-specific**. This is a kustomize base, never
applied directly: the only thing that reads it is `kustomize build`, from `make check` and the two
overlays.

| Path | Holds |
| --- | --- |
| `kustomization.yaml` | The resource list, the `gov-os` namespace, and the stack-wide `part-of` label. |
| `namespace.yaml` | The namespace, with its three pod-security labels written out explicitly — ArgoCD's `CreateNamespace=true` would otherwise create an unlabelled one. |
| `postgres/` | StatefulSet and headless Service. Scaled to zero by the production overlay, which supplies a managed database instead. |
| `neo4j/` | StatefulSet and Service. |
| `spine-api/` | Deployment, Service, and the `spine-config` ConfigMap that both spine pods read. |
| `spine-projector/` | Deployment only — no Service and no container ports; it is a watch loop, not a server. |
| `congress-wtf/` | **Two** Deployments, webserver and daemon, plus the webserver's Service, the `wtf-config` ConfigMap, and the two ReadWriteOnce PVCs (`dagster-home`, `stone`) both pods mount. The shared `dagster-home` is load-bearing: with a volume each, the daemon and the UI ran two unrelated Dagster instances. |
| `web/` | Deployment and Service. |

Seventeen resources build out of this directory: one Namespace, two StatefulSets, five Deployments,
five Services, two ConfigMaps, two PersistentVolumeClaims.

## The invariant

**No cluster-specific hostname, no cluster-only custom resource kind, no secret reference, no
cluster name belongs in this directory.** In-cluster Service names are the intended portable form,
not what this forbids — `SPINE_POSTGRES_HOST: postgres`, `bolt://neo4j:7687` and
`http://spine-api:8000` are all in the base and all correct; what must not appear is a name that
only resolves on one cluster.

`make check` builds this base and greps the output twice: for five cluster-specific patterns
(`talos00`, `amberdark.net`, `cnpg.io`, `db.catalyst.io`, `net.catalyst.io`), and for a
line-leading `secretKeyRef:` or `secretName:`. A match fails the gate: the recipe `exit 1`s out of
the shell, which was worth checking, because the trailing `|| true` on those lines looks like it
would swallow the failure and does not.

**Two of those checks exist because the gate once passed the cases that matter most**, and the
`Makefile` comments keep the record. A `talos00` hostname was always caught, so the gate was
running — just blind to these:

- `db.catalyst.io` was absent from the pattern list. It is the API group of `CatalystCNPGAppDB`, the
  Crossplane claim for the authoritative database, so the production overlay's database claim
  dropped straight into this directory built cleanly and matched nothing — measured against a
  scratch copy of this base. The ingress claim's group (`net.catalyst.io`) was covered; the
  database claim's was not, and the database is the one whose loss is permanent.
- Secret references were checked by nothing, while `k8s/base/kustomization.yaml` and
  `k8s/README.md` both claimed one in the base "fails the build".

So this stays a tripwire over the most likely copy-paste rather than a proof of portability: both
are string matches over rendered YAML, and a secret reference is structural, not a string.
Everything cluster-shaped goes in an overlay, because the failure is otherwise invisible until
someone deploys to a second cluster, and by then the value has been copied into something else.
See `../ARCHITECTURE.md`.

The gate's error messages read `ADR-0006: k8s/base must contain no cluster-specific hostname or
CRD`, and several manifest comments here cite ADR-0006 the same way, but ADR-0006 as written never
states that rule. The rule is real and is recorded in `../ARCHITECTURE.md`; the ADR citation is
not.

## Conventions that apply to every pod here

- **`enableServiceLinks: false`**, on all seven pod templates. Legacy Docker-link environment
  variables are injected for every Service in the namespace, and a Service name that prefixes a
  container's own configuration namespace turns them into configuration: the Service named `neo4j`
  produced `NEO4J_PORT_7687_TCP_PORT`, the neo4j entrypoint read it as the setting
  `PORT.7687.TCP.PORT`, and the server refused to boot. The full story, with the error text, is in
  `k8s/base/neo4j/statefulset.yaml`.
- **Non-root with an explicit user**, on all seven, with the rest of what the namespace's
  `restricted` profile requires: `allowPrivilegeEscalation: false`, all capabilities dropped, and
  `seccompProfile: RuntimeDefault` on every container. The user generally matches the image's own
  unprivileged account — spine `10001`, congress-wtf `10002`, web `1000`, neo4j `7474` all do.
  **`postgres` is the exception**: it runs as `999`, the Debian postgres image's uid, while
  `postgres:17.6-alpine` creates its `postgres` user as uid `70`. It boots anyway — `fsGroup: 999`
  gets the volume right and the mismatch surfaces only as a `chmod: /var/run/postgresql` warning —
  but the uid is not this image's user, and nothing here would catch it if it ever mattered.
- **Probes split by dependency.** `spine-api` is the only pod with a liveness probe, and it targets
  `/health/live`, which makes no dependency calls by contract (the handler returns a literal).
  Pointing it at `/health/ready` would get the pod killed for a database blip, which fixes nothing
  and loses in-flight work. The other pods are readiness-only —
  `neo4j` also has a startup probe that owns its slow first boot — and `spine-projector` and
  `congress-wtf-daemon` have no probes at all.

## Adding a service

Add a directory with its manifests, list it in `kustomization.yaml`, and keep every
environment-specific value out.

The pattern for a value that differs per cluster is a **working in-cluster default in a ConfigMap
read through `envFrom`, which the overlay overrides with an explicit `env` entry** — explicit `env`
beats `envFrom` in Kubernetes, so the overlay wins without the base needing a placeholder at all.
That is how the PostgreSQL credentials work: the base ConfigMap carries host `postgres` and
password `spine_dev_only` for local and CI, and `k8s/talos00/kustomization.yaml` patches both spine
Deployments with `secretKeyRef` entries that shadow them. A hostname with a comment saying to
change it is not the pattern.

Then run `make check`, which builds all three kustomizations — `k8s/base`, `k8s/local` and
`k8s/talos00` — before grepping the base. It did not always: three separate comments, in the
`Tiltfile`, in `k8s/talos00/kustomization.yaml` and in `k8s/ARCHITECTURE.md`, claimed the overlays
were built by this gate when only `k8s/base` was, so a YAML or patch-path error in either overlay
reached ArgoCD or Tilt instead of CI. `k8s/talos00` references custom resource kinds that exist
only on that cluster; `kustomize build` does not validate against a cluster, so it builds
regardless, which is the point — the overlay is reviewable before it is ever deployed.
