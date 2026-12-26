# V3 Restart — bringing catalyst-data back up

**Opened:** 2026-11-27 · **Lane:** local Tilt dev first; talos00 deliberately untouched
**Last repo commit:** `2553534b` (2026-10-11) — 47 days cold

See [`HANDOFF-v3-restart.md`](HANDOFF-v3-restart.md) for a self-contained pickup brief.

Tracking document for restarting catalyst-data after the 2026-08 hiatus. Scope of this
document is *restart mechanics*: what is parked, what is stale, what is broken, and in what
order it comes back. It is not a design document — `PRODUCT.md`, `ROADMAP.md` and the 20 ADRs
under `packages/govos/docs/adr/` own that and should not be re-derived here.

---

## 1. Where things actually stand

| Layer | State | Evidence |
|---|---|---|
| talos00 production | **Parked on purpose.** All 11 workloads at 0 replicas | `k8s/talos00/kustomization.yaml:16` |
| CNPG databases (prod) | **Alive and healthy**, 96d, 1 instance each, data intact | live cluster |
| Prod secrets | All 5 ExternalSecrets `SecretSynced` | live cluster |
| Prod PV safety | **Every PV `Retain`**, incl. 2 from an earlier CNPG generation | live cluster |
| ArgoCD | Reports `Synced`/`Healthy` — **meaningless here**, see §2 | live cluster |
| Local Tilt | **Up. 17 resources green, 0 failing** after two fixes below | verified |
| `origin/main` | **68 commits behind local `main`** | `git rev-list` |
| Unit tests | 30 failed · 224 passed · 7 skipped · 6 errors (114s) | `task test` |

**The hiatus is a recorded decision, not an accident.** SESSION_STATUS.md: *"Nothing is
deployed to talos00 and that is intentional (`CD-lyqj`)."* Any move to un-park production
should close or supersede that bead rather than quietly contradict it.

---

## 2. How it was parked, and why ArgoCD lies about it

Two HIATUS markers, both declarative and both in git:

```yaml
# k8s/talos00/kustomization.yaml:16
# HIATUS (2026-08-12): stack scaled to 0 while the project is parked.
# Remove this block to bring everything back up.
replicas:  # 11 workloads, every count: 0
```
```yaml
# k8s/base/kustomization.yaml:29
# HIATUS (2026-08-13): n10s init Job disabled while the stack is scaled to 0
# — with neo4j down the Job crashloops forever, and Argo CD re-creates it
# every time its TTL reaps the old one.
# - platform/neo4j-n10s-init.yaml
```

ArgoCD shows **Synced + Healthy** because a 0-replica Deployment has no unavailable pods,
*and* because the Application carries `ignoreDifferences` on `/spec/replicas` — replica
counts are never compared. The green badge says nothing about whether this stack runs.

### Three traps in "remove this block"

The comment under-describes the work. Doing literally what it says would break things:

1. **`dagster-postgres` and `postgres-knowledge` must STAY at 0.** The overlay keeps the
   hand-rolled postgres Deployments "as the rollback" — the live databases are CNPG clusters
   (TALOS-zjh0). Scaling them up starts a second postgres against the old local-path PVCs.
2. **`neo4j-n10s-init` must be re-enabled in the same change**, or neo4j's semantics never
   initialize — and it must come up *after* neo4j is ready, which is why it was disabled.
3. **`argocd-prune-canary.yaml` is still in the overlay**, marked "TEMPORARY — removed in the
   next commit." It was not. It should go with the un-park.

---

## 3. The 68 unpushed commits

ArgoCD deploys `origin/main` = `ee0695e5`. Local `main` is **68 ahead, 0 behind**, so nothing
can reach the cluster without a push. Composition, by theme:

| Theme | Rough share | Notes |
|---|---|---|
| gov-os merge + spine build-out (Oct 5–11) | ~60 commits | `packages/govos/` subtree, domain schema, URN identifiers, publication path, review-decision writer |
| Monorepo consolidation | 4 commits | one uv workspace, one Dagster instance, four code locations loading |
| Python 3.13 bump + relock | 2 commits | |
| **CNPG storage migration** | **1 commit** | `feat(talos00): CNPG clusters to local-path with three instances, and prune protection` |

### The one commit that must not ride along

```diff
-  instances: 1
+  instances: 3          # "*** NEVER set this to 1 while on local-path. ***"
-    storageClass: fatboy-nfs-appdata
+    storageClass: local-path
```

Live state is `instances: 1` on `fatboy-nfs-appdata` (verified against the bound PVs).
Changing `storageClass` does **not** migrate existing data — it governs new instances. So
pushing this as part of an un-park silently converts "restart the stack" into "expand both
production databases to three replicas and move their storage off NFS onto node-local NVMe."

It is a legitimate, documented migration (TALOS-npt4 / TALOS-bna2) and it deserves its own
window, its own verification, and its own rollback plan. That it is **a single commit** is
what makes a minimal un-park viable: the restart does not have to carry it.

---

## 4. Test surface — actual numbers

`task test` collects **261 tests**, not the 1,044 SESSION_STATUS advertises. The gap is not
reconciled: `packages/govos/` has 36 test files and its own runner, and is not part of
`task test`. **Do not quote 1,044 until something runs it.**

Triaged by root cause, not by count:

| Tier | Count | Root cause | Fix shape |
|---|---|---|---|
| **A — stale assertions** | 2 | Hardcoded asset counts: congress-data `assert 25 == 23`, media-ingest `assert 18 == 14`. Definitions **load fine**. | Deliberate update, see caveat |
| **B — unmigrated legacy harness** | ~20 | `tests/benchmark_harness.py:393` imports `_group_chunks_into_docs`, **intentionally retired** in the AMR-as-spine refactor (bead `llm-g0b`). Coverage moved to `ExtractionResource` in catalyst-exgraph. | Migration, not a patch |
| **C — real defect** | 6 | `entity_overrides_api` routes return 404 — prefix moved or app not mounted as the test expects | Investigate |
| **D — environmental** | 6 errors + 2 | botocore / S3 — needs MinIO, which Tilt provides | Re-run under Tilt |

**Caveat on Tier A:** those count assertions exist to catch *accidental* asset additions.
Bumping 23→25 and 14→18 to get green discards the signal. Either assert on asset keys, or
confirm the four new assets are intended and record which they are.

---

## 5. Local bring-up

The dev Tiltfile is **k8s-based**, not docker-based — `k8s_yaml(kustomize('k8s/local'))` plus
`include('../../infra/k3d/cluster.Tiltfile')` and `include('packages/govos/Tiltfile')`. The
file's own header still describes a "local docker container" for MinIO; that comment is stale
(MinIO is `k8s/local/minio.yaml`).

Verified before starting anything: both includes resolve, and
`kustomize build k8s/local --load-restrictor=LoadRestrictionsNone` renders 11 resources clean.

**Gotcha:** port 10350 is held by **bookorbit's** Tilt instance (PID 45344). Use
`tilt ci --port 10351` / `TILT_PORT` here, and do not kill that process — it is another
project's session. Both sessions share the k3d `catalyst-dev` cluster and separate by
namespace. They also collide on the postgres port-forward (55432) — harmless, logged as
"address already in use" by whichever starts second.

### Bring-up result

First `tilt ci --port 10351` run: **17 resources green, one failure** —
`Error: Pod "neo4j-n10s-init-8nbwn" failed`. Green included `dagster-dev`,
`congress-wtf-webserver`, `congress-wtf-daemon`, `viewer-api`, `viewer-ui`, `minio`,
`minio-init`, `neo4j`, `govos-neo4j`, `postgres`, `spine-api`, `spine-projector`, `web`.

### Fix 1 — n10s was never loaded (silent)

```
Fetching versions.json for Plugin 'n10s' from https://neo4j-labs.github.io/...
ERROR: could not query ... for plugin compatibility information.
    Neo4j will continue to start, but "n10s" will not be loaded.
```

The init Job then died on `There is no procedure with the name n10s.graphconfig.init`.
Ruled out: auth (`neo4j/neo4j-homelab` matches), DNS (resolves), TCP 443 (open), and version
compatibility (`5.26.31` **is** in the manifest; every 5.26.x maps to the same n10s 5.26.0
jar). The same `wget` the entrypoint uses succeeds from inside the running pod, so the
boot-time fetch is an ordering/readiness failure — and Neo4j **starts anyway**, which is why
this presented as a crashlooping Job rather than a broken database.

Fixed in `k8s/base/platform/neo4j.yaml`: an initContainer fetches the **pinned** 5.26.0 jar
into an emptyDir mounted at `/var/lib/neo4j/plugins`, with retries, and `NEO4J_PLUGINS` is
reduced to `["apoc"]` (apoc ships inside the image and needs no network). If the download
fails the pod does not start — loud instead of silent.

Verified: `SHOW PROCEDURES ... WHERE name STARTS WITH 'n10s'` → **55**, and the Job now
reports `n10s init complete.`

### Fix 2 — RWO rolling-update deadlock (latent, pre-existing)

Changing the pod template exposed it:

```
Lock file has been locked by another process: /data/databases/store_lock
```

`neo4j-data` is ReadWriteOnce and Neo4j takes an exclusive store lock, but the Deployment
used the default `RollingUpdate` — so the new pod starts before the old is terminated,
crashloops on the lock, and the old pod is never reaped because the Deployment waits for a
Ready replica that can never exist. A permanent deadlock needing a manual pod delete,
invisible for 201 days because nothing had touched the template.

Fixed with `strategy: {type: Recreate}` in the same file. **This one also applies to
talos00** — it would have bitten the first time anything changed that Deployment.

---

## 6. Restart work items

| ID | Item | Depends on | Status |
|---|---|---|---|
| R-1 | Local `tilt up` green, both stacks | — | **done** (2 fixes, §5) |
| R-2 | Tier D re-run under Tilt — confirm the 8 S3 failures are environmental | R-1 | **ready** |
| R-3 | Tier C — diagnose `entity_overrides_api` 404s | R-1 | **ready** |
| R-4 | Tier A — resolve asset-count drift *deliberately*, naming the 4 new assets | — | open |
| R-5 | Tier B — migrate `benchmark_harness.py` to `ExtractionResource` | catalyst-exgraph API | open |
| R-6 | Commit the `dagster_io.io/` subpackage move (clean, uncommitted, no stale importers) | — | open |
| R-7 | Reconcile the 1,044 vs 261 test-count claim; wire govos into a single command | — | open |
| R-8 | Decide push strategy for the 68 commits | operator | **needs decision** |
| R-9 | Minimal un-park commit (3 files: replicas block, n10s Job, prune canary) | R-8 | blocked |
| R-10 | CNPG 1→3 + local-path migration, own window | R-9 | blocked |
| R-11 | Close or supersede `CD-lyqj` if production un-parks | R-9 | blocked |
| R-12 | Commit the two neo4j manifest fixes (n10s initContainer + Recreate strategy) | — | **uncommitted** |

Also noted, not yet triaged: `CD-it08` is the recorded P0 — seven predicates gated on a
constitutive instrument that cannot exist for a chamber-constituted body, so no congressional
committee can ever be established. That is a domain defect, independent of restart mechanics,
and it is where SESSION_STATUS says to pick up.

---

## 7. Decisions needed

1. **Push strategy for the 68 commits** (R-8). Minimal un-park cherry-picked onto
   `origin/main`, or push everything and debug restart + DB migration as one event?
2. **Does production un-park at all right now**, or is local-only the intent for this phase?
   `CD-lyqj` currently says local-only, deliberately.
3. **Tier B scope** — is `benchmark_harness.py` worth migrating, or is it dead code that
   should be deleted alongside the coverage that moved to catalyst-exgraph?
