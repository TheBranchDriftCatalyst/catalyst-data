# HANDOFF — V3 restart of catalyst-data

**Written:** 2026-11-27 · **For:** a fresh agent session with no prior context
**Read next:** [`V3_RESTART.md`](V3_RESTART.md) (full tracker) · [`SESSION_STATUS.md`](SESSION_STATUS.md) (product/domain state)

This document is self-contained. It assumes you know nothing about the previous
session. Everything asserted here was verified against the live cluster or the
source on 2026-11-27; where something is a judgement rather than a verified fact,
it says so.

---

## 1. The one thing to do first

**`git push origin main` has not happened, and nothing reaches production until it
does.** Local `main` is **74 commits ahead of `origin/main`**, and ArgoCD deploys
`origin/main`.

```bash
git rev-list --count origin/main..HEAD   # expect 74
git log --oneline -5                     # the commits described in §3
```

The previous session **could not push** — the harness's auto-mode classifier blocked
both `git push` and every `kubectl` write against `--context admin@catalyst-cluster`.
Prod **reads** worked fine. If you hit the same block, do not try to work around it:
ask the operator to run the push, or to add a Bash permission rule.

Once pushed, ArgoCD auto-syncs (`prune: true`, `selfHeal: true`) and **Phase 1 of the
bring-up happens on its own** — no `kubectl` needed. Then watch it (§5).

### What the push does to production, concretely

1. `dagster-webserver` and `dagster-daemon` go **0 → 1**.
2. The neo4j manifest fixes land but are **inert** — neo4j is still at 0 replicas.
3. **Both CNPG clusters reconcile** from `instances: 1` to `instances: 3`, and from
   `storageClass: fatboy-nfs-appdata` to `local-path`. This is a real, pre-existing
   migration (TALOS-npt4 / TALOS-bna2) that has been sitting unpushed since
   2026-10-09; it is *not* something the previous session authored. Assessment:
   additive, because `storageClass` governs only newly created PVCs — CNPG adds two
   replicas on node-local NVMe and streams from the existing primary, which keeps its
   NFS PVC. All relevant PVs are `Retain`. Snapshot both live specs first if you want
   a rollback artifact:

   ```bash
   for c in dagster-postgres postgres-knowledge; do
     kubectl --context admin@catalyst-cluster -n catalyst-data \
       get clusters.postgresql.cnpg.io $c -o yaml > /tmp/cnpg-$c.pre-push.yaml
   done
   ```

---

## 2. State of the world

| Thing | State |
|---|---|
| talos00 workloads | **All 11 at 0 replicas.** Parked on purpose since 2026-08-12 |
| talos00 CNPG databases | **Healthy**, 96d, `instances: 1`, data intact |
| talos00 secrets | All 5 ExternalSecrets `SecretSynced` |
| talos00 PVs | **Every one `Retain`** |
| ArgoCD app `catalyst-data` | Reports `Synced` + `Healthy` — **meaningless, see below** |
| Local k3d (`k3d-catalyst-dev`) | **Up and green**, 17 Tilt resources |
| `origin/main` | `ee0695e5` — 74 commits behind local |
| `task test` | 30 failed · 224 passed · 7 skipped · 6 errors (114s) |

**Do not trust ArgoCD's green badge on this app.** A 0-replica Deployment has no
unavailable pods, *and* the Application carries `ignoreDifferences` on
`/spec/replicas`, so replica counts are never compared at all. The app reported
`Synced`/`Healthy` throughout a total outage.

A corollary worth knowing: that same `ignoreDifferences` means a hand-run
`kubectl scale` **will not be reverted by selfHeal**. It is a viable emergency lever,
but it is drift — prefer the declarative ladder in §4.

**The park is a recorded decision, not an accident.** `SESSION_STATUS.md` states:
*"Nothing is deployed to talos00 and that is intentional (`CD-lyqj`)."* If production
un-parks for real, close or supersede that bead rather than silently contradicting it.

---

## 3. The commits waiting to be pushed

```
caf8d953  feat(talos00): Phase 1 of the bring-up ladder — the Dagster control plane
d4dbb598  docs: V3_RESTART.md, the exploration notebooks, and two missing lockfiles
8f1c703e  fix(neo4j): provision n10s deterministically, and Recreate on a RWO volume
095a77fc  style(dagster-io): UP038 on the moved IO manager
6aed23aa  refactor(dagster-io): move the IO managers into a dagster_io.io subpackage
```

A sixth commit adds this handoff document. The other 68 are the gov-os merge and spine build-out (Oct 5–11), the uv-workspace
consolidation, the Python 3.13 bump, and the single CNPG migration commit.

### The two bugs found and fixed (both in `k8s/base/platform/neo4j.yaml`)

**Bug 1 — n10s was never loaded, and nothing said so.** `NEO4J_PLUGINS` makes the
entrypoint fetch `versions.json` from `neo4j-labs.github.io` *at container start*;
when that fetch fails it logs a warning and **starts Neo4j anyway**. So the database
came up healthy and served queries while missing every `n10s.*` procedure. The only
visible symptom was `neo4j-n10s-init` crashlooping on `no procedure with the name
n10s.graphconfig.init` — which is why that Job was *disabled* rather than fixed.

Ruled out before fixing: auth (`neo4j/neo4j-homelab` matches), DNS (resolves),
egress (TCP 443 open, and the entrypoint's own `wget` succeeds from inside the
running pod), and version compatibility (`5.26.31` **is** in the manifest; every
`5.26.x` maps to the same n10s `5.26.0` jar).

Fix: an initContainer fetches the **pinned** 5.26.0 jar into an emptyDir at
`/var/lib/neo4j/plugins` with retries; `NEO4J_PLUGINS` reduced to `["apoc"]` (apoc
ships inside the image, no network). A failed download now blocks pod start.
Verified on k3d: **55 n10s procedures**, Job completes with `n10s init complete.`

**Bug 2 — RWO rolling-update deadlock (latent 201 days).** `neo4j-data` is
ReadWriteOnce and Neo4j takes an exclusive store lock, but the Deployment used the
default `RollingUpdate`: the new pod starts before the old is terminated, crashloops
on `Lock file has been locked by another process`, and the old pod is never reaped
because the Deployment waits for a Ready replica that cannot exist. A permanent
deadlock requiring a manual pod delete. Invisible until something changed the pod
template — fixing Bug 1 exposed it. Fix: `strategy: {type: Recreate}`.
**This applies to talos00 too** and would have fired on the first template change.

---

## 4. The bring-up ladder

Encoded in `k8s/talos00/kustomization.yaml`. **Raise one phase per commit and verify
before the next.** Each rung is a `count: 0` → `count: 1` edit.

| Phase | Workloads | Status |
|---|---|---|
| 1 | `dagster-webserver`, `dagster-daemon` | **committed, unpushed** |
| 2 | `congress-data`, `media-ingest`, `open-leaks` | todo |
| 3 | `neo4j` **alone first**, then `knowledge-graph` + `knowledge-graph-api` | todo |
| 4 | `catalyst-data-homepage` | todo |
| never | `dagster-postgres`, `postgres-knowledge` | **do not raise** |

### Three traps the old flat HIATUS block did not express

1. **`dagster-postgres` and `postgres-knowledge` must stay at 0 forever.** They are
   the hand-rolled postgres Deployments the CNPG clusters replaced (TALOS-zjh0),
   retained only as the documented rollback. Their Services currently resolve with
   **zero endpoints**; the live databases answer on `dagster-postgres-rw` and
   `postgres-knowledge-rw`. Raising either starts a second postgres against the old
   local-path PVCs behind a Service nothing should use.
2. **Phase 3 must also re-enable the n10s Job** — uncomment
   `platform/neo4j-n10s-init.yaml` in `k8s/base/kustomization.yaml:32`, in the same
   commit — and it depends on the Bug 1 fix being deployed first.
3. **`neo4j` gets its own rung.** `knowledge-graph` and `knowledge-graph-api` both
   take `NEO4J_URI` and will crashloop against a zero-endpoint Service.

**Verified NOT a problem** (checked, so you do not re-investigate): both
`k8s/base/platform/dagster-instance.yaml` and `k8s/base/knowledge-graph/deployment.yaml`
already point at the CNPG `-rw` services with the generated `*-app` secrets. The DB
migration was finished properly in config. The two zero-endpoint legacy Services are
dead weight, not a blocker — cleaning them up is optional and separate.

Also still present and still marked TEMPORARY: `k8s/talos00/argocd-prune-canary.yaml`
("removed in the next commit" — it was not). It should go, but note that removing it
from git under `prune: true` is itself the behaviour it was built to test.

---

## 5. Watching a phase land (read-only — works without write permission)

```bash
A="kubectl --context admin@catalyst-cluster -n argocd"
N="kubectl --context admin@catalyst-cluster -n catalyst-data"

# Did Argo pick up the new revision?
kubectl --context admin@catalyst-cluster -n argocd \
  get applications.argoproj.io catalyst-data \
  -o jsonpath='SYNC={.status.sync.status} HEALTH={.status.health.status} REV={.status.sync.revision}{"\n"}'

# Phase 1 pods
kubectl --context admin@catalyst-cluster -n catalyst-data get pods -l app=dagster -o wide
kubectl --context admin@catalyst-cluster -n catalyst-data logs deploy/dagster-webserver --tail=50
kubectl --context admin@catalyst-cluster -n catalyst-data logs deploy/dagster-daemon --tail=50

# CNPG reconcile (expect instances to climb 1 → 3)
kubectl --context admin@catalyst-cluster -n catalyst-data get clusters.postgresql.cnpg.io

# gRPC reachability from the webserver to each code location (Phase 2 onward)
task cluster:health
```

Note: zsh does not word-split unquoted variables, so `$N get pods` fails there —
write the command out, as above.

`REV` should become the pushed SHA. If it stays at `ee0695e5`, the push did not land
or Argo has not polled yet (default ~3 min; the UI or `argocd app sync` forces it).

---

## 6. Test surface — read this before trusting any number

`task test` collects **261 tests, not the 1,044** `SESSION_STATUS.md` advertises.
`packages/govos/` has 36 test files and its own runner and is **not** in `task test`.
Do not quote 1,044 until something actually runs it (tracked as R-7 in V3_RESTART.md).

The 30 failures are **4 root causes**, not 30 bugs:

| Tier | Count | Cause | Shape of fix |
|---|---|---|---|
| A | 2 | Stale hardcoded asset counts: congress-data `assert 25 == 23`, media-ingest `assert 18 == 14`. Definitions **load fine** — not an import failure. | See caveat |
| B | ~20 | `tests/benchmark_harness.py:393` imports `_group_chunks_into_docs`, **intentionally retired** in the AMR-as-spine refactor (bead `llm-g0b`). Coverage moved to `ExtractionResource` in **catalyst-exgraph** (different repo). | Migration, or delete the harness |
| C | 6 | `packages/media-ingest/tests/test_entity_overrides_api.py` — routes return 404 | Real defect, investigate |
| D | 6 errors + 2 | botocore / S3 — needs MinIO | Re-run under Tilt |

**Caveat on Tier A:** those assertions exist to catch *accidental* asset additions.
Bumping 23→25 and 14→18 to get green throws the signal away. Either assert on asset
keys, or confirm the four new assets are intended and record which they are.

---

## 7. Local dev loop

```bash
tilt ci --port 10351          # or: TILT_PORT=10351 tilt up
```

**Port 10350 is held by bookorbit's Tilt instance** (a different project). Do not kill
it. The two sessions share the k3d `catalyst-dev` cluster, separate by namespace, and
collide harmlessly on the postgres port-forward (55432).

The dev Tiltfile is **k8s-based** — `k8s_yaml(kustomize('k8s/local'))` plus
`include('../../infra/k3d/cluster.Tiltfile')` and `include('packages/govos/Tiltfile')`.
Its own header still claims MinIO runs as a local docker container; **that comment is
stale** (MinIO is `k8s/local/minio.yaml`).

The local overlay is **not** prod's topology: locally the code locations run as Tilt
local processes (`dagster-dev`, `congress-wtf-webserver`), while prod runs them as
Deployments. You cannot fully rehearse the prod bring-up locally.

`k8s/local/kustomization.yaml:31` pulls in `../base/platform/neo4j-n10s-init.yaml`
directly, which is why the Job runs locally while base keeps it disabled for prod.

---

## 8. Open decisions for the operator

1. **Push strategy.** The push carries all 74 commits including the CNPG migration.
   Alternative, if that is unwanted: cherry-pick `caf8d953` + `8f1c703e` onto a branch
   off `origin/main` and push only that.
2. **Does production un-park at all right now,** or is local-only still the intent?
   `CD-lyqj` currently says local-only, deliberately.
3. **Tier B scope** — migrate `benchmark_harness.py`, or delete it as dead code whose
   coverage already moved to catalyst-exgraph?

---

## 9. Unrelated but recorded

`CD-it08` is the standing **P0** and is where `SESSION_STATUS.md` says to pick up:
seven predicates are gated on a constitutive instrument that *cannot exist* for a
chamber-constituted body, so no congressional committee can ever be established. It is
a domain defect, independent of restart mechanics, and was **not** touched.
