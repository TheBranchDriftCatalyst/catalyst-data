# gov-os — the primary development loop.
#
#   make dev        # == make preflight && tilt up --port 10350
#
# ADR-0006 §3 makes Tilt against k8s/local the primary loop, so this file — not
# compose.yaml — is the thing that has to actually work. compose.yaml stays
# databases-only; the application topology lives in k8s/ and nowhere else.
#
# WHAT COMES UP, in dependency order:
#
#   data       postgres (authoritative)        neo4j (disposable projection)
#   spine      spine-api :8000                 spine-projector (the only Neo4j writer)
#   ingestion  congress-wtf-webserver :3000    congress-wtf-daemon (ticks the schedule)
#   ui         web :5173
#
# THE INGESTION LINE IS NOW TRUE, and it was not before. It previously read "no live
# schedule: stone_hourly is STOPPED and has never run", which was accurate while one
# schedule existed. There are now two:
#
#   stone_hourly                 STOPPED, permanently — its job materialises the offline
#                                smoke asset, whose payload is a byte literal.
#   congress_legislators_daily   RUNNING, 11:17 UTC — three conditional GETs against
#                                raw.githubusercontent.com, archived content-addressed,
#                                then published as a snapshot directory the spine pulls.
#
# The daemon is what ticks it, which is why congress-wtf-daemon is a resource at all,
# and the three manual `3-ingestion` resources near the bottom are that pipeline on
# demand — fetch, read the manifest, hand it to `spine intake --dry-run`.
#
# Port-forwards bind 127.0.0.1 — that is Tilt's default and it is what satisfies
# SPEC §15's loopback requirement for the dev loop. Nothing here is LAN-reachable.

# ══════════════════════════════════════════════════════════════════════════════
# SAFETY GATE — read this before touching anything below.
#
# THE HOST'S DEFAULT KUBE CONTEXT IS THE PRODUCTION TALOS CLUSTER.
# `admin@catalyst-cluster` is a live homelab running fifteen databases. Tilt is a
# deploy tool; pointed there it would apply this stack to production.
#
# Two independent guards, deliberately. allow_k8s_contexts() is an allow-list, so
# Tilt refuses anything not named — but its refusal message is generic and does not
# say what to run. The explicit fail() below runs FIRST and says it.
# ══════════════════════════════════════════════════════════════════════════════

DEV_CONTEXT = 'k3d-catalyst-dev'

_ctx = k8s_context()
if _ctx != DEV_CONTEXT:
    fail('\n'.join([
        '',
        '═══════════════════════════════════════════════════════════════════',
        '  REFUSING TO START — wrong Kubernetes context.',
        '═══════════════════════════════════════════════════════════════════',
        '',
        '  current context : ' + _ctx,
        '  required        : ' + DEV_CONTEXT,
        '',
        '  The default context on this machine is the PRODUCTION Talos',
        '  cluster. Tilt would have deployed gov-os into it.',
        '',
        '  Fix with:',
        '      make kube-context        # switches kubectl to ' + DEV_CONTEXT,
        '',
        '  Then re-run:',
        '      make dev',
        '',
        '  If the context does not exist at all, the k3d cluster is not',
        '  registered in your kubeconfig:',
        '      k3d kubeconfig merge catalyst-dev --kubeconfig-merge-default',
        '',
        '═══════════════════════════════════════════════════════════════════',
        '',
    ]))

# Belt and braces. Even if the fail() above is ever edited away, Tilt itself will
# still refuse every context but this one.
allow_k8s_contexts(DEV_CONTEXT)

print('gov-os · context ' + _ctx + ' · namespace gov-os')

# ══════════════════════════════════════════════════════════════════════════════
# Manifests — the k8s/local overlay, which is the same base the cluster gets.
#
# This is the dev/prod parity argument from ADR-0006 §3 doing its job: `k8s/local`
# is exercised by every `tilt up` instead of being validated occasionally.
# ══════════════════════════════════════════════════════════════════════════════

k8s_yaml(kustomize('k8s/local'))

# ══════════════════════════════════════════════════════════════════════════════
# Images.
#
# BUILD CONTEXT IS THE REPO ROOT for all three. The two Python Dockerfiles COPY
# `pyproject.toml uv.lock` plus both members' pyproject.toml, because uv resolves
# a WORKSPACE and cannot see a member in isolation. The web Dockerfile COPYs
# packages/web/ from the root for symmetry.
#
# `only=` keeps the transferred context tight despite the root being the context —
# without it every build ships .venv/, node_modules/, .beads/, docs/grounding/'s
# authority snapshots (one is a 14MB zip) and the whole handoff tree to the daemon.
# ══════════════════════════════════════════════════════════════════════════════

# Shared ignore list. These are either build outputs or large, re-fetchable, or
# irrelevant to any image.
COMMON_IGNORE = [
    '**/__pycache__',
    '**/*.pyc',
    '**/.pytest_cache',
    '**/.ruff_cache',
    '**/.mypy_cache',
    '**/.venv',
    '**/node_modules',
    '**/.local',
    # Tests ship in no image, and INCLUDING them costs real dev-loop time: they fall
    # inside `only=['packages/catalyst-spine', ...]`, so with no live_update sync rule
    # covering them Tilt reports
    #   UpdateStopped: Found file(s) not matching any sync (files: [.../test_x.py])
    # and does a FULL IMAGE REBUILD on every test edit — for files the image does not
    # even contain. Observed on both Python images before this line existed.
    'packages/catalyst-spine/tests',
    'packages/congress-wtf/tests',
]

# ── spine-api ─────────────────────────────────────────────────────────────────
#
# ONE image serves two workloads: spine-api runs uvicorn, spine-projector runs
# `spine project --watch` out of the same code. That is deliberate (they share a
# domain layer) and it is why live_update here is plain `sync` with no
# restart_process: restart_process() bakes a wrapper ENTRYPOINT into the image, and
# spine-projector's Deployment sets `command:`, which OVERRIDES the entrypoint — so
# the wrapper would silently not apply to exactly one of the two consumers.
#
# RELOAD IS HANDLED IN-PROCESS INSTEAD, per workload, patched in k8s/local:
#   spine-api        uvicorn --reload          (watchfiles, via uvicorn[standard])
#   spine-projector  watchfiles '<cmd>' <dir>  (same library, CLI form)
# Both watch /app/packages/catalyst-spine/src, which is exactly where sync lands.
#
# The sync target works because `uv sync` installs workspace members EDITABLE:
# site-packages holds `_editable_impl_catalyst_spine.pth` containing
# `/app/packages/catalyst-spine/src`, so overwriting a file there is immediately
# what Python imports. Verified in the built image, not assumed.
docker_build(
    'gov-os/spine-api',
    context='.',
    dockerfile='packages/catalyst-spine/Dockerfile',
    only=[
        'pyproject.toml',
        'uv.lock',
        'packages/catalyst-spine',
        # The spine image does NOT install congress-wtf (ADR-0013 §5) but uv still
        # needs the member's manifest present to resolve the workspace.
        'packages/congress-wtf/pyproject.toml',
    ],
    ignore=COMMON_IGNORE,
    live_update=[
        # A dependency or packaging change cannot be synced — fall back to a real
        # rebuild rather than running new code against an old venv.
        fall_back_on([
            'pyproject.toml',
            'uv.lock',
            'packages/catalyst-spine/pyproject.toml',
        ]),
        sync('packages/catalyst-spine/src', '/app/packages/catalyst-spine/src'),
    ],
)

# ── congress-wtf ──────────────────────────────────────────────────────────────
#
# Same shape. The Dagster webserver has no in-process reloader of its own — the
# idiomatic Dagster loop is the UI's "Reload definitions" button, which restarts the
# gRPC code server — so k8s/local wraps BOTH the webserver and the daemon in
# `watchfiles` for parity with the spine. Dagster already pulls watchfiles in
# transitively; nothing was added to the dependency set for this.
docker_build(
    'gov-os/congress-wtf',
    context='.',
    dockerfile='packages/congress-wtf/Dockerfile',
    only=[
        'pyproject.toml',
        'uv.lock',
        'packages/congress-wtf',
        'packages/catalyst-spine/pyproject.toml',
    ],
    ignore=COMMON_IGNORE,
    live_update=[
        fall_back_on([
            'pyproject.toml',
            'uv.lock',
            'packages/congress-wtf/pyproject.toml',
        ]),
        sync('packages/congress-wtf/src', '/app/packages/congress-wtf/src'),
    ],
)

# ── web ───────────────────────────────────────────────────────────────────────
#
# IF A MODULE IMPORT SUDDENLY FAILS TO RESOLVE, SUSPECT A STALE DOCKERFILE FIRST.
# Tilt reads a Dockerfile's CONTENT when it loads the Tiltfile, not at each build. A
# long-running `tilt up` that predates a Dockerfile edit keeps rebuilding from the
# content it read at startup — so it produces NEW IMAGE TAGS from OLD INSTRUCTIONS,
# which is indistinguishable from a correct build until you exec in and look.
#
# Observed: packages/web/Dockerfile's WORKDIR moved from /app to /app/packages/web in
# commit 41fbb53. A `tilt up` started before that kept emitting images with WORKDIR=/app
# and no /app/packages tree, so the alias `../catalyst-spine/web/src/index.ts` resolved
# outside the image. `docker build -f packages/web/Dockerfile .` by hand produced the
# CORRECT layout, which is what isolated Tilt as the cause rather than the Dockerfile.
#
# Two things made this expensive and both are worth knowing:
#   - `touch` DOES NOT WAKE TILT. Tilt compares content, not mtime, so `touch x` is a
#     no-op. A real content edit is required to invalidate anything.
#   - Tilt reported the resource GREEN throughout: updateStatus ok, runtimeStatus ok,
#     a 2.1s "build", while Vite answered every request with HTTP 500. live_update
#     syncs into a path a stale container does not serve; the sync succeeds, so Tilt
#     has nothing to report. Check `curl localhost:5173/src/modules.ts`, not the UI.
#
#
# Vite's own HMR does the reloading, so this is a pure sync with no restart at all —
# the fastest of the three. vite.config.ts sets watch.usePolling, which matters
# because a Tilt sync writes files through the container runtime and inotify
# delivery into the container is not something to rely on.
docker_build(
    'gov-os/web',
    context='.',
    dockerfile='packages/web/Dockerfile',
    # Module UI must be IN THE BUILD CONTEXT: files outside `only=` are not merely
    # un-synced, they are ABSENT, so the image build fails on the module import.
    #
    # LISTED EXPLICITLY, NOT GLOBBED. `only=['packages/web', 'packages/*/web']` is a
    # silent catastrophe: Tilt rejects it with "'only' does not support '*' file globs"
    # — and rejecting it fails the WHOLE Tiltfile load, after which Tilt keeps running
    # the last config that DID load. It then rebuilds happily from a months-old
    # Dockerfile, emitting fresh image tags from stale instructions while every resource
    # reports green. That is how a WORKDIR change in packages/web/Dockerfile stayed
    # invisible through two rounds of debugging: `tilt get uiresource '(Tiltfile)'` was
    # the only place the error was ever shown.
    #
    # Mirrors the Dockerfile, which also lists each module tree explicitly — add a line
    # in BOTH when a second package gains a web/ directory.
    only=['packages/web', 'packages/catalyst-spine/web'],
    ignore=COMMON_IGNORE,
    live_update=[
        # Tilt requires every fall_back_on step to precede every sync, so these are
        # one list rather than grouped with what they relate to:
        #   package.json / yarn.lock  a new dependency tree; `yarn install` must re-run
        #   vite.config.ts            Vite does not hot-reload its own config, it
        #                             restarts the server; a half-applied config is
        #                             worse than a rebuild
        fall_back_on([
            'packages/web/package.json',
            'packages/web/yarn.lock',
            'packages/web/vite.config.ts',
        ]),
        sync('packages/web/src', '/app/packages/web/src'),
        sync('packages/web/index.html', '/app/packages/web/index.html'),
        # ADR-0015 §1's module tree. Without this, editing the spine's UI changes nothing
        # in the running container and the hot-reload loop silently covers only the shell.
        sync('packages/catalyst-spine/web/src', '/app/packages/catalyst-spine/web/src'),
    ],
)

# ══════════════════════════════════════════════════════════════════════════════
# Resources — labels and dependency order.
#
# resource_deps is what makes `tilt up` readable instead of a wall of simultaneous
# CrashLoopBackOff. spine-api genuinely cannot be ready before postgres (its
# readiness probe is /health/ready, which probes PostgreSQL), so declaring the edge
# turns a confusing red into an honest "waiting".
# ══════════════════════════════════════════════════════════════════════════════

# ── data ──────────────────────────────────────────────────────────────────────

k8s_resource(
    'postgres',
    labels=['1-data'],
    # Shifted off 5432 on purpose. `make dev-db` publishes the compose PostgreSQL on
    # 127.0.0.1:5432, and the two loops are allowed to coexist — a forward that
    # fought it would fail with "address already in use" and look like a Tilt bug.
    port_forwards=['55432:5432'],
)

k8s_resource(
    'neo4j',
    labels=['1-data'],
    # Likewise shifted off 7474/7687 for the compose databases.
    # ADR-0006 §6: Neo4j is port-forward only — the cluster's `bolt` Traefik
    # entrypoint is already exclusively claimed by catalyst-data's wildcard
    # IngressRouteTCP, and no external Bolt endpoint is one fewer way to violate
    # ADR-0003's single-writer rule.
    port_forwards=['17474:7474', '17687:7687'],
    links=[link('http://localhost:17474', 'Neo4j Browser (bolt://localhost:17687)')],
)

# ── spine ─────────────────────────────────────────────────────────────────────

k8s_resource(
    'spine-api',
    labels=['2-spine'],
    port_forwards=['8000:8000'],
    resource_deps=['postgres', 'neo4j'],
    links=[
        link('http://localhost:8000/health/live', 'live (no dependency calls)'),
        link('http://localhost:8000/health/ready', 'ready (PostgreSQL)'),
        link('http://localhost:8000/health/graph', 'graph (Neo4j, always 200)'),
        link('http://localhost:8000/v1/projection-status', 'projection-status'),
        link('http://localhost:8000/docs', 'OpenAPI'),
    ],
)

k8s_resource(
    'spine-projector',
    labels=['2-spine'],
    # Depends on the API only for startup ORDER legibility, not for correctness —
    # ADR-0001 point 2 is explicit that a PostgreSQL commit succeeds with Neo4j down,
    # and the projector is independent of the API process by design.
    resource_deps=['postgres', 'neo4j'],
)

# ── ingestion ─────────────────────────────────────────────────────────────────
#
# ADR-0013: congress-wtf is a SIBLING of the spine, never a dependency. Note there
# is deliberately NO resource_deps on postgres/neo4j/spine-* here — v0 stone capture
# touches none of them, and wiring a dependency would quietly contradict the
# acceptance gate's "the spine runs with no Dagster" property by implying the
# reverse coupling exists.

k8s_resource(
    'congress-wtf-webserver',
    labels=['3-ingestion'],
    port_forwards=['3000:3000'],
    links=[
        link('http://localhost:3000', 'Dagster UI'),
        link('http://localhost:3000/server_info', 'server_info'),
        # The live pipeline first, because it is the one with runs to look at. Deep
        # links, not just the root: the Dagster UI opens on an overview that shows
        # neither the lineage nor the schedule, so "watch a run" means three clicks
        # unless the link lands on the page.
        link('http://localhost:3000/asset-groups/congress_legislators',
             'congress-legislators lineage (the live pipeline)'),
        link('http://localhost:3000/automation',
             'schedules — congress_legislators_daily is RUNNING'),
        link('http://localhost:3000/runs', 'runs (a materialisation is watchable here)'),
        link('http://localhost:3000/asset-groups/stone', 'stone asset group (offline smoke)'),
    ],
)

k8s_resource(
    'congress-wtf-daemon',
    labels=['3-ingestion'],
    # The daemon shares DAGSTER_HOME with the webserver through a PVC, so the
    # webserver is what provisions it first. Ordering keeps the UI from flashing
    # "daemon not running" while the volume is still being attached.
    resource_deps=['congress-wtf-webserver'],
)

# ── ui ────────────────────────────────────────────────────────────────────────

k8s_resource(
    'web',
    labels=['4-ui'],
    port_forwards=['5173:5173'],
    resource_deps=['spine-api'],
    links=[link('http://localhost:5173', 'gov-os explorer')],
)

# ── cluster-scoped and shared objects ─────────────────────────────────────────
#
# Collected into one resource so they do not land in Tilt's `uncategorized` bucket
# at the bottom of the UI. The namespace carries the `restricted` pod-security
# labels, which ArgoCD's CreateNamespace=true would NOT add (ADR-0006).
k8s_resource(
    new_name='0-namespace-and-volumes',
    labels=['1-data'],
    objects=[
        'gov-os:namespace',
        'stone:persistentvolumeclaim',
        'snapshots:persistentvolumeclaim',
        'dagster-home:persistentvolumeclaim',
        'spine-config:configmap',
        'wtf-config:configmap',
    ],
)

# ══════════════════════════════════════════════════════════════════════════════
# Quality gate — one click, never automatic.
#
# auto_init=False + TRIGGER_MODE_MANUAL because `make check` runs ruff, mypy --strict
# over both packages, and three `kustomize build`s. Running that on every keystroke
# would make the Tilt UI permanently yellow and teach everyone to ignore it.
# ══════════════════════════════════════════════════════════════════════════════

local_resource(
    name='check',
    labels=['5-quality'],
    cmd='make check',
    deps=[
        'packages/catalyst-spine/src',
        'packages/congress-wtf/src',
        'k8s',
        'pyproject.toml',
    ],
    auto_init=False,
    trigger_mode=TRIGGER_MODE_MANUAL,
)

local_resource(
    name='test',
    labels=['5-quality'],
    # The default run is OFFLINE: everything needing a real database is marked
    # `integration` and deselected here, so this stays clickable with the stack down.
    cmd='uv run pytest -m "not integration" -q',
    deps=[
        'packages/catalyst-spine/src',
        'packages/catalyst-spine/tests',
        'packages/congress-wtf/src',
        'packages/congress-wtf/tests',
    ],
    auto_init=False,
    trigger_mode=TRIGGER_MODE_MANUAL,
)

local_resource(
    name='stone-stat',
    labels=['5-quality'],
    # Reads the stone store INSIDE the ingestion pod, which is the only place the
    # PVC is mounted. Proving a materialisation wrote bytes means looking where the
    # bytes are, not at the host filesystem.
    cmd=(
        'kubectl --context ' + DEV_CONTEXT + ' -n gov-os exec ' +
        'deploy/congress-wtf-webserver -- wtf stone-stat --root /app/.local/stone'
    ),
    auto_init=False,
    trigger_mode=TRIGGER_MODE_MANUAL,
)

local_resource(
    name='materialize-stone',
    labels=['5-quality'],
    # The CLI equivalent of clicking Materialize on stone_capture_smoke in the UI.
    cmd=(
        'kubectl --context ' + DEV_CONTEXT + ' -n gov-os exec ' +
        'deploy/congress-wtf-webserver -- ' +
        'dagster job execute -m congress_wtf.definitions -j stone_capture'
    ),
    auto_init=False,
    trigger_mode=TRIGGER_MODE_MANUAL,
)

# ══════════════════════════════════════════════════════════════════════════════
# The live pipeline, as three clickable steps.
#
# These exist because "the schedule is RUNNING" is not something a person can see
# until the next 11:17 UTC. Each of these is the thing the schedule does, on demand,
# in the pod where the volumes are actually mounted — and the three together are the
# whole seam: fetch, look at what landed, hand it to the spine.
# ══════════════════════════════════════════════════════════════════════════════

local_resource(
    name='materialize-congress-legislators',
    labels=['3-ingestion'],
    # The CLI equivalent of clicking Materialize on the congress_legislators group, or
    # of waiting for the daily tick. Watch it in the UI at /runs while it goes.
    cmd=(
        'kubectl --context ' + DEV_CONTEXT + ' -n gov-os exec ' +
        'deploy/congress-wtf-webserver -- ' +
        'dagster job execute -m congress_wtf.definitions -j congress_legislators_intake'
    ),
    auto_init=False,
    trigger_mode=TRIGGER_MODE_MANUAL,
    resource_deps=['congress-wtf-webserver'],
)

local_resource(
    name='snapshot-manifest',
    labels=['3-ingestion'],
    # What the last materialisation published. `current` is a symlink repointed with
    # os.replace, so this always reads a COMPLETE snapshot or fails outright — it can
    # never show a half-written one.
    cmd=(
        'kubectl --context ' + DEV_CONTEXT + ' -n gov-os exec ' +
        'deploy/congress-wtf-webserver -- ' +
        'cat /app/.local/snapshots/congress-legislators/current/intake-manifest.json'
    ),
    auto_init=False,
    trigger_mode=TRIGGER_MODE_MANUAL,
    resource_deps=['congress-wtf-webserver'],
)

local_resource(
    name='spine-intake-dry-run',
    labels=['3-ingestion'],
    # THE SEAM, EXERCISED. Copies the published directory out of the ingestion pod and
    # runs `spine intake --dry-run` against it on the HOST.
    #
    # Out of the pod and not between pods, and that is the honest shape today: the
    # `snapshots` PVC is ReadWriteOnce, so the spine pod cannot mount the volume
    # congress-wtf writes. Making it ReadWriteMany (or putting the seam in an object
    # store) is the production follow-up; this resource is the dev-loop stand-in for it
    # and says so rather than implying the cross-pod path exists.
    #
    # `--dry-run` opens no database connection at all, so this is clickable with the
    # whole data tier down.
    #
    # `tar -ch`, not `kubectl cp`, for two separate reasons:
    #   - `kubectl cp` takes a POD name, not a Deployment, so it needs the pod resolved
    #     anyway — and a hard-coded pod name is wrong after the first restart;
    #   - `current` is a SYMLINK. `-h` dereferences it, so what lands on the host is the
    #     snapshot's files and not a dangling link into a path that does not exist here.
    cmd=(
        'set -eu; ' +
        'pod=$(kubectl --context ' + DEV_CONTEXT + ' -n gov-os get pod ' +
        '-l app.kubernetes.io/name=congress-wtf-webserver ' +
        '-o jsonpath="{.items[0].metadata.name}"); ' +
        'd=$(mktemp -d); ' +
        'kubectl --context ' + DEV_CONTEXT + ' -n gov-os exec "$pod" -c webserver -- ' +
        'tar -C /app/.local/snapshots/congress-legislators -chf - current | tar -C "$d" -xf -; ' +
        'cd packages/catalyst-spine && ' +
        'uv run spine intake congress-legislators --snapshot "$d/current" --dry-run'
    ),
    auto_init=False,
    trigger_mode=TRIGGER_MODE_MANUAL,
    resource_deps=['congress-wtf-webserver'],
)

print('')
print('  spine API    http://localhost:8000/health/live')
print('  Dagster UI   http://localhost:3000')
print('   ingestion   http://localhost:3000/asset-groups/congress_legislators')
print('   schedule    http://localhost:3000/automation   (congress_legislators_daily, RUNNING)')
print('  explorer     http://localhost:5173')
print('  Neo4j        http://localhost:17474   (bolt://localhost:17687)')
print('  PostgreSQL   127.0.0.1:55432          (compose keeps 5432)')
print('')
