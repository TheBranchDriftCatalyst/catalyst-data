---
adr: 15
title: "A modular-monolith web UI: `packages/web` is the shell, each package owns `packages/<pkg>/web`"
aliases:
  - "ADR-0015"
status: Proposed
date: 2026-10-05
tags:
  - adr
  - interface
related:
  - "[[0002-gov-os-monorepo-strangler-fig]]"
  - "[[0013-congress-wtf-v0-dagster-ingestion]]"
  - "[[0004-domain-full-protocol-thin-p0]]"
  - "[[0006-deployment-k8s-argocd]]"
extends:
  - "[[0007-spine-as-view-layer]]"
  - "catalyst-spine-handoff/SPEC.md §13"
---

# ADR-0015 — A modular-monolith web UI: `packages/web` is the shell, each package owns `packages/<pkg>/web`

**Extends:** [[0007-spine-as-view-layer|ADR-0007]] (the spine is the view layer), `catalyst-spine-handoff/SPEC.md` §13
**Related:** [[0002-gov-os-monorepo-strangler-fig|ADR-0002]] §3 (no required sibling checkout), [[0013-congress-wtf-v0-dagster-ingestion|ADR-0013]] §5 (single-directional dependency;
generated client from a published schema), [[0004-domain-full-protocol-thin-p0|ADR-0004]] (protocol-thin P0), [[0006-deployment-k8s-argocd|ADR-0006]] (deployment)

## Context

ADR-0007 made the UI the largest single surface in P0: eight named views, search, bounded expansion,
entity/seat/fact inspectors, a per-institution state panel, and the manual occupant editor. All of it
is *the spine's* domain. `SPEC.md` §13.3 adds an accessible table/list view, keyboard control,
loading/error/empty states, non-colour-only status, and a permanent **SYNTHETIC DEMO DATA** banner.

What exists today is a scaffold, and it is worth being precise about it, because this ADR deliberately
builds on it rather than replacing it:

| Fact | Where |
|---|---|
| Vite 7.1.9 + React 19.2.0 + `cytoscape` 3.33.1, TS strict, `noEmit` | `packages/web/package.json`, `packages/web/tsconfig.json` |
| One page: health probes + `authoritative_revision` / `projection_revision`, deliberately not a mocked graph | `packages/web/src/App.tsx` |
| A dev-server image; the Vite proxy forwards `/v1` and `/health` so no API base URL is baked into assets | `packages/web/Dockerfile`, `packages/web/vite.config.ts` |
| Already a Tilt resource with live-reload sync, and a k8s `Deployment` + `Service` | `Tiltfile` (`web`), `k8s/base/web/deployment.yaml` |

Four gaps are worth naming because this ADR closes them:

1. **Nothing type-checks the UI.** `make check` runs ruff, mypy, `lint-imports`, and `kustomize
   build`. It runs no TypeScript at all. `packages/web` has a `lint` script (`tsc --noEmit`) that no
   gate invokes.
2. **There is no TypeScript analogue of the import boundary.** ADR-0013 §5 makes `catalyst_spine` and
   `congress_wtf` strictly independent, enforced for Python by `import-linter` contracts plus a grep
   guard plus `make test-spine-isolated`. Nothing equivalent exists for TS, and the moment a second
   package owns UI the same rule has to hold or it will not hold at all.
3. **The Node toolchain version is an accident.** gov-os has no root `package.json`, and `yarn` on this
   machine is a corepack shim. Measured: at the gov-os root `yarn --version` reports **4.18.0**, which
   is the value in `~/.cache/node/corepack/lastKnownGood.json`; inside `packages/web`, where a
   `package.json` exists without a `packageManager` field, it reports **1.22.22**, corepack's own
   default; and from `workspace/` or `catalyst-devspace/` it reports 1.22.22, from that repo's
   `packageManager` field. The pattern is consistent with corepack not walking past the `.git`
   boundary — that mechanism is inference, the four measurements are not. The repo therefore gets yarn
   classic by luck, not by declaration, and a clean checkout on another machine can get a different
   major.
4. **The API is typed on the Python side and untyped at the wire.** Every handler in
   `packages/catalyst-spine/src/catalyst_spine/api/main.py` returns `dict[str, Any]`, so
   `app.openapi()` emits four paths, **zero** component schemas, and `{"type": "object",
   "additionalProperties": true}` for every 200 response. Verified by running `app.openapi()` offline.
   Any TS client generated from that schema today would be `Record<string, unknown>`.

The owner's direction: the packages own their UI, it mounts into one central UI via Vite,
`../catalyst-ui` supplies shared components, and the directory is called `web` at both levels so
there is one word for one concept.

## Decision

### 1. Layout — `packages/web` is the shell; a package's UI lives at `packages/<pkg>/web`

```text
packages/
├── web/                         # THE SHELL — already exists, already deployed
│   ├── package.json             #   the repo's only Node manifest
│   ├── contract/                #   the module contract: TYPES ONLY
│   └── src/
│       ├── modules.ts           #   the registry — the only file that imports a module
│       ├── platform/            #   health + /v1/projection-status, auth token, theme, banners
│       └── shell/               #   chrome: router, nav, error/loading/empty, keyboard
├── catalyst-spine/
│   ├── src/catalyst_spine/      #   Python, unchanged
│   ├── openapi.json             #   NEW — committed schema, emitted offline
│   └── web/                     #   NEW — the spine's domain UI module
└── congress-wtf/
    └── src/congress_wtf/        #   Python. NO web/ — see §3.
```

Everything stays under `packages/`, which is the uv workspace's organising principle. The two path
shapes are what every enforcement rule keys on, because the *name* `web` no longer discriminates:

```text
shell   ^packages/web/
module  ^packages/[^/]+/web/
```

These do not overlap. `packages/web/src/modules.ts` cannot match the module pattern, because that
pattern requires `web` as the **third** segment and the shell's third segment is `src`. No negative
lookahead is needed; the path depth does the work.

### 2. One module exists now: `packages/catalyst-spine/web`

The split pays for itself on the spine alone. The spine's UI is eight views, three inspectors, a state
panel and an editor; co-located in `packages/web/src` it would be ~95% of the shell and the shell
would stop being a shell. The second module is not what justifies the structure.

### 3. `packages/congress-wtf/web` is **not** created now

ADR-0013 scopes v0 to stone capture, which has no screen: its triggers, runs and asset lineage are
served by Dagster's own UI on `:3000`, and the spec is explicit that an unimplemented integration
must read as *not connected* rather than acquire a placeholder surface (`INGESTION_AND_AGENTS.md`
§1; `SPEC.md` §13.3's action registry). ADR-0014
anticipates a roster review queue in `congress-wtf` eventually; that is the trigger. **The
architecture accommodates it and does not pre-build it:** the registry takes a second entry, and every
boundary rule in §8 is written package-generically from the start, so nothing is retrofitted when the
module appears. An empty module directory would be a module with nothing in it.

### 4. One Node manifest; module UI is source, not a package

`packages/web/package.json` stays the only `package.json` and `packages/web/yarn.lock` the only
lockfile. Module code is plain TypeScript source resolved by Vite `resolve.alias` plus matching
tsconfig `paths`:

| Specifier | Resolves to | Who may import it |
|---|---|---|
| `@gov-os/web-contract` | `packages/web/contract/index.ts` | anyone, **`import type` only** |
| `@gov-os/spine-web` | `packages/catalyst-spine/web/src/index.ts` | the shell registry only |

No yarn workspace is introduced. Yarn classic cannot declare workspace members outside the workspace
root directory, so a per-module `package.json` would force a new root `package.json` at the repo root
— which, per the corepack finding above, is exactly the file that currently decides whether the repo
installs under yarn 1 or yarn 4. One manifest avoids the whole question and keeps `make bootstrap`'s
`cd packages/web && yarn install --frozen-lockfile` working unchanged.

`packages/web/package.json` gains `"packageManager": "yarn@1.22.22"` so the toolchain is declared
rather than inherited from a sibling repo's manifest or a machine-local corepack cache.

Accepted cost: a module cannot declare its own dependencies, and the shell's manifest carries tooling
whose output lands in a module (the OpenAPI generator, §6). The shell owns the bundle, so the shell
owning the dependency list is at least coherent. *(§9 is unadopted — `gov_os-9dy`.)* **Triggers to revisit:** a third UI module; a module
needing a dependency the shell must not ship; or a module that must be versioned or published
independently.

### 5. Mounting — a static typed registry with `React.lazy`, not glob discovery and not Module Federation

`packages/web/src/modules.ts` is the only file in the repo that imports a module:

```ts
import type { ModuleEntry } from "../contract";

export const modules: ModuleEntry[] = [
  { mountPath: "/", load: () => import("@gov-os/spine-web") },
];
```

A module's entry exports a **factory**, not a component tree:

```ts
// packages/web/contract/index.ts — types only, no runtime export
export interface ModuleHost {
  /** Auth header, base URL, timeout and size limits already applied. */
  fetch: (input: Request) => Promise<Response>;
  /** Server-reported, never build-time: drives the SYNTHETIC DEMO DATA banner. */
  datasetId: string;
  isDemoDataset: boolean;
}
export interface WebModule {
  id: string;
  title: string;
  routes: RouteObject[];          // react-router
  navigation: NavEntry[];
  StatusBar?: React.ComponentType;
}
export type WebModuleFactory = (host: ModuleHost) => WebModule;
```

The shell assigns each module its `mountPath`, so the shell owns URL space and a second module cannot
collide with the first. The factory is why a module never imports the shell: everything it needs
arrives as an argument. It is also why a module is unit-testable with a fake host.

The contract is the single narrow exception to "a module may not import the shell": it is importable
by anyone, `import type` only, and a `make check` guard asserts `packages/web/contract/` contains no
runtime export, so `verbatimModuleSyntax` erases every such import and no runtime edge exists.

### 6. The typed API client is generated from a committed schema, and it lives in the module

One pattern for "how a consumer talks to the spine", extending ADR-0013 §5 rather than inventing a
second mechanism.

```text
spine code  ──▶  spine openapi  ──▶  packages/catalyst-spine/openapi.json      (committed)
                                             │
                                             ▼  openapi-typescript 7.13.0
                            packages/catalyst-spine/web/src/api/schema.d.ts    (committed)
                                             │
                                             ▼  openapi-fetch 0.17.0 (+ typed wrappers)
                            packages/catalyst-spine/web/src/api/{graph,canonical}.ts
```

- **`spine openapi [--out PATH]`** is a new CLI command that calls `app.openapi()` and writes JSON.
  Generation never touches a server, a database or the network. Verified: `app.openapi()` already
  returns OpenAPI 3.1.0 offline from the current scaffold.
- **The schema and the generated types are committed**, and `make openapi` regenerates both.
  `make check` runs `make openapi` and then `git diff --exit-code` on the two artifacts, so drift
  surfaces as a failing diff. This is ADR-0013 §5's "a drifted contract shows up as a diff rather than
  as a runtime surprise", applied to TypeScript.
- **The client lives in the module, not the shell and not a shared package.** `packages/catalyst-spine/web`
  is the spine's UI, so the spine's client belongs to it — exactly as ADR-0013 §5 puts `congress-wtf`'s
  generated spine client inside `congress-wtf`. The shell is not a consumer of the spine's *domain* API
  (see §7's carve-out), so it needs no domain client. No shared package is created, so ADR-0013 §5
  check 3 — and the `test ! -d packages/contracts` guard in the Makefile — is untouched.
- **If a second package ever needs spine data it generates its own copy from the same committed
  schema.** That is duplication of a *generated* artifact regenerated from one source and verified by a
  dirty-tree check, which is a different thing from the hand-maintained shared leaf package ADR-0002 §3
  refused. The objection there was two-package release coupling on hand-written types; regeneration has
  no release and no hand.
- **Backend obligation, stated as a gate.** Every endpoint declares a Pydantic response model;
  `dict[str, Any]` is banned at the API boundary. `make check` asserts that no 2xx JSON response in
  `openapi.json` is an untyped `{"type":"object","additionalProperties":true}`. Without this the
  generated client is `Record<string, unknown>` and the whole exercise is theatre. Today all four
  endpoints would fail that check, which is the correct starting state for a gate.

### 7. The two-revision rule is both a directory boundary and a type boundary

ADR-0007's hardest property is that one screen reads two stores at two revisions, both labelled, never
merged. A generated client makes it *easier* to violate, because one response object carries both
revisions and can be passed around until the distinction is lost. So the wire types are never the
render types:

```ts
type ProjectionProvenance = { readonly store: "projection"; projection_revision: number;
  authoritative_revision: number; projection_state: ProjectionState; publication_serial: number;
  dataset_epoch: string; effective_on: string; truncated: boolean };
type CanonicalProvenance  = { readonly store: "canonical"; authoritative_revision: number;
  dataset_epoch: string };
type Sourced<T, P> = { readonly data: T; readonly provenance: P };
```

The `store` discriminant makes the two nominally non-interchangeable: TypeScript refuses to pass a
`Sourced<_, ProjectionProvenance>` where the canonical one is expected. Renderers accept `Sourced<…>`,
not a bare payload, so a component cannot display data without having been handed its provenance.

The directory rule that goes with it, inside the spine module:

| Directory | May read |
|---|---|
| `src/api/` | the generated `schema.d.ts` — **the only place that may** |
| `src/data/graph/` | `/v1/graph` — returns `Sourced<_, ProjectionProvenance>` |
| `src/data/canonical/` | `/v1/entities`, `/v1/seats`, `/v1/facts` — returns `Sourced<_, CanonicalProvenance>` |
| `src/canvas/` | `data/graph` only |
| `src/panels/`, `src/editor/` | `data/canonical` only |
| `src/provenance/` | **both** — and it is where the divergence notice is rendered |

**Shell carve-out, named once so it is not re-litigated:** the shell owns `/health/*` and
`/v1/projection-status` because those are the deployment's own status surface, which is what the
scaffold already does. Every other `/v1/` path belongs to a module. A grep guard asserts
`packages/web/src/` contains no `"/v1/"` literal other than `/v1/projection-status`.

Two further properties fall out of the stack choice. Graph queries key on
`(dataset_epoch, publication_serial, …filters)`, so a snapshot change produces a new query key and the
previously fetched pages are discarded rather than merged — which is `SPEC.md` §13.1's "reject/restart
paging when the snapshot changes" obtained from the cache library rather than hand-rolled. And seat
status is a discriminated union rendered by an exhaustive `switch`, so `unknown` cannot fall through a
default branch into "vacant": adding a status without handling it is a compile error.

### 8. Enforcement — three layers, mirroring the Python side exactly

The repo already enforces its Python boundary with a fast direct check (ruff banned-api), a graph check
(`import-linter`), and a grep guard. The TS side gets the same three shapes, so there is one idea in
the repo rather than two.

| Layer | Tool | Catches |
|---|---|---|
| Editor-speed, direct | eslint flat config + `no-restricted-imports` | a module importing a sibling's alias or the shell's `src`; a banned `catalyst-ui` specifier |
| Graph, indirect | `dependency-cruiser` 18.5.0 | the same violations reached through an intermediate file — the case eslint cannot see |

**Neither layer exists yet — `gov_os-wpl`.** There is no eslint config or dependency, and
`dependency-cruiser` appears nowhere outside `docs/`. The absence is invisible today for the reason
R2 is vacuous today: with one module there is no boundary to cross, so nothing fails.
| Textual invariants | `grep` guards in `make check` | things that are not imports: the `/v1/` carve-out, a runtime export in `contract/`, `localStorage` in either tree |

`dependency-cruiser` is the direct analogue of `import-linter`: whole-graph, path-regex rules, one
config file, one `make check` line. Its **group matching** — a capture group in `from.path` referenced
as `$1` in `to.path` / `to.pathNot` — is what expresses the sibling asymmetry without naming packages.
Verified present in v18.5.0 (`src/validate/matchers.mjs` → `replaceGroupPlaceholders`).

The rules, spelled out so nobody re-derives them:

| # | `from.path` | `to` | Meaning |
|---|---|---|---|
| R1 | `^packages/[^/]+/web/` | `^packages/web/src/` | no module may import the shell's app code |
| R2 | `^packages/([^/]+)/web/` | path `^packages/[^/]+/web/`, pathNot `^packages/$1/web/` | no module may import another module |
| R3 | `^packages/web/` | path `^packages/[^/]+/web/src/`, pathNot `^packages/[^/]+/web/src/index\.ts$` | the shell may import a module only through its entry |
| R4 | `^packages/([^/]+)/web/src/`, pathNot `…/(canvas\|provenance)/` | `^packages/$1/web/src/data/graph/` | only the canvas and the provenance layer read the projection |

R4 has a mirror (R4′) for `data/canonical/`, allowing `panels`, `editor` and `provenance`, and a
sixth rule (R5) restricts `api/schema.d.ts` to importers under the same module's `api/`. All six are
listed in the design doc §9. R2 is vacuously true today,
with one module; it is written now precisely because "anything may import anything" is what a rule
degrades into when it is added after the second module exists.

`make check` gains, after the Python steps:

```make
cd packages/web && yarn lint          # tsc --noEmit over the whole TS graph, then eslint
cd packages/web && yarn depcruise     # the rules above
$(MAKE) openapi && git diff --exit-code -- packages/catalyst-spine/openapi.json \
                                           packages/catalyst-spine/web/src/api/schema.d.ts
```

and `make test` gains `make test-web` (`vitest run`, offline, no databases). *(Not present —
`gov_os-z0r`; there is no frontend test execution of any kind, only `tsc --noEmit`.)*

### 9. `catalyst-ui` comes from the npm registry, at an exact version, via subpaths only

`@thebranchdriftcatalyst/catalyst-ui` **is published**: `npm view` reports `latest: 2.9.0`, published
2026-08-02, eleven versions back to 2.1.1. The 2.9.0 tarball (7.3 MB) was downloaded and inspected: it
contains the full `dist/lib` tree including `dist/lib/ui/table.js`, `dist/lib/components/SimpleTable/`
and the theme CSS, so every subpath in the `exports` map resolves. So:

```json
"@thebranchdriftcatalyst/catalyst-ui": "2.9.0"
```

— an exact version, no caret, with the integrity hash in `packages/web/yarn.lock`. No sibling
checkout, no credential, reproducible, and ADR-0002 §3's objection does not arise.

**Subpath imports only; the bare specifier is banned.** The root barrel pulls the whole library,
including the components that need unsatisfied peers. The per-component import graph in `dist/` was
scanned, so the ban list is evidence rather than caution:

| Component | Bare imports | Verdict |
|---|---|---|
| `ForceGraph`, `MermaidForceGraph` | `d3`, `dagre`, `elkjs` | **banned** |
| `RBMKReactor` | `d3` | **banned** |
| `ThreeJS`, `DossierHeroBackdrop`, `DossierTrophyShelf` | `three`, `@react-three/fiber` (+ `drei`, `framer-motion`) | **banned** |
| `SimpleTable`, `StatCard`, `StatBar`, `Timeline`, `CodeBlock`, `MarkdownRenderer`, `CatalystHeader`, `NavigationHeader`, `PageToolbar`, `SimpleGrid`, `LogViewer`, `Breadcrumbs`, `CatalystCard` | `react` only | allowed |
| `./ui/*` (`table`, `button`, `badge`, …) | `react`, Radix, `cva`, `clsx`/`tailwind-merge` | allowed |

So gov-os declares **none** of catalyst-ui's eleven `peerDependencies`. Yarn classic warns about
unmet peers and does not fail; no runtime error follows, because the code paths that would need them
are never imported. Enforced by eslint `no-restricted-imports` on the bare specifier and the six
banned component paths.

**The graph canvas is not catalyst-ui's.** `SPEC.md` §2.2 pins Cytoscape.js; catalyst-ui's `ForceGraph`
is a d3/elk renderer with its own interaction model. The canvas stays hand-written against
`cytoscape` 3.33.1, bounded to 500 nodes / 1,500 edges per response (§17.3), with the instance
destroyed on unmount and layouts not re-run per render (§13.3).

**Adopting catalyst-ui means adopting Tailwind v4.** Its own `dist/setup.css` says so: the consumer
must `@import "tailwindcss"` then `@import "@thebranchdriftcatalyst/catalyst-ui/setup"`, and without
the bundled `@source` hint "floating overlays and card chrome render transparent because the classes
are never emitted." So `tailwindcss` + `@tailwindcss/vite` (4.3.3) join the shell's manifest, and
catalyst-ui's `ThemeProvider` supplies the light/dark story §13.3 requires.

### 10. Security — the admin token lives in memory and nowhere else

`SPEC.md` §15: a local admin token may be held in UI memory, never embedded in frontend assets, never
committed. Therefore: the token is React state in the shell's `platform/` layer, reachable by a module
only through `ModuleHost.fetch`, which closes over it. **No `localStorage`, no `sessionStorage`, no
cookie, and no `VITE_`-prefixed variable** — Vite inlines `VITE_*` into built assets, which is
literally the prohibited case. A grep guard in `make check` fails on any of those tokens appearing
under `packages/web/` or `packages/*/web/`. The existing dev proxy stays, so no API origin is baked in
either.

## Consequences

**The k8s change set is empty, and that is a real result.** `k8s/base/web/deployment.yaml` keeps
pointing at the `gov-os/web` image on port 5173 with the same probe and the same `SPINE_API_URL`.
Nothing in `k8s/` changes.

**The Tiltfile and the web Dockerfile must change, and cannot not.** Module source lives outside
`packages/web/`, so the image build context must contain it — today `only=['packages/web']` and the
Dockerfile `COPY packages/web/ ./` make that impossible, and files outside `only=` are not merely
un-synced, they are absent from the build context. The minimal delta: widen `only=` to
`['packages/web', 'packages/*/web']`, change the Dockerfile to copy `packages/` and set the working
directory to `/app/packages/web`, and re-root the `live_update` sync targets to match. Two lines in
each file, mechanical, no new resource and no new port. Flagged rather than hidden, because if this
delta grew it would be evidence the design is heavier than the requirement.

**`make check` acquires a Node dependency.** The TS steps need `packages/web/node_modules`, so `make
check` now presumes `make bootstrap` has run. There is no `.github/workflows/` in this repo yet, so
whoever writes CI must install Node dependencies alongside `uv sync`, or `make check` will be a gate
that passes by skipping.

**The generated client imposes backend work before it is worth anything.** Four endpoints today return
`dict[str, Any]`. Until each has a Pydantic response model the schema-quality check fails. That is a
feature — it converts "we should type the API" into a gate — but it means §6 lands with Milestone B's
endpoints, not before.

**Install weight is real and bundle weight is not yet measured.** catalyst-ui declares 48 runtime
`dependencies`, which yarn installs regardless of what is imported: mermaid, katex, `@xyflow/react`,
`html2canvas`, `i18next`, `@tanstack/react-table`, `zustand`, `zod`, `react-hook-form` and more. The
*shipped* bundle should stay small because the subpath entries are individually tree-shakeable, but
that is **unverified** — it needs a real build. Adopting any new catalyst-ui surface should be gated on
a bundle-size budget rather than on an assumption.

**gov-os pins a version behind the library's working tree.** The local `catalyst-ui` checkout is
2.10.0, unpublished; the newest git tag visible locally is `v2.6.0` even though npm has 2.9.0. gov-os
therefore gets 2.9.0 until the owner publishes, which makes "release the library" a deliberate step. It
also means anything added to catalyst-ui after 2026-08-02 is not available to gov-os yet.

**One module means the registry has one entry, honestly.** No placeholder for `congress-wtf`, and R2 is
currently a rule with nothing to catch.

**ADR-0015 was tentatively earmarked for stage vocabularies.** `docs/STATUS.md` lists "fold into
ADR-0010 or file as ADR-0015" as an open filing question. This ADR takes 0015, and 0016 is taken by seat
identity, so that filing must be re-numbered when it is written.

## Alternatives considered

**A top-level `frontend/` shell.** It would be the only top-level code directory in a repo whose every
other unit lives under `packages/`, so the layout would carry two organising principles instead of one.
And the migration cost is not zero but negative: `packages/web` already exists, is already a Tilt
resource, a k8s Deployment, an image and a working page. Rejected on layout consistency and on there
being nothing to migrate.

**`packages/*/frontend` for the modules, keeping `web` for the shell.** Two names for one concept —
the shell's UI directory and a package's UI directory are the same kind of thing. Rejected; one word,
`web`, at both levels, discriminated by path depth.

**`"@thebranchdriftcatalyst/catalyst-ui": "file:../../catalyst-ui"`.** Rejected on ADR-0002 §3's exact
ground: a relative path dependency on a sibling checkout is the coupling `AGENT_PROMPT.md` forbids, and
it is worse here than for `catalyst-contracts-core` — a missing sibling fails `yarn install` outright
rather than failing an import. It would also require someone to have run `yarn build` in the sibling,
since `dist/` is not committed.

**A git-URL dependency pinned to a tag.** This looked like the strong option and it does not work.
Verified: `dist/` is in catalyst-ui's `.gitignore` and `git ls-files dist` returns **zero** tracked
files, while the only lifecycle script yarn would run for a git dependency is
`"prepare": "husky || true"` — not a build. A git dependency therefore installs a source tree with no
`dist/lib`, and every `./components/*` and `./ui/*` subpath resolves to nothing. Separately, the newest
tag visible in the local clone is `v2.6.0` while npm has 2.9.0, so a tag pin cannot even reach the
current library. Making it work would mean editing catalyst-ui's `prepare` to run its build, which is
out of scope here and would force every consumer's install to compile the library with its full
devDependency set.

**GitHub Packages.** The same artifact as npm, plus an authenticated `.npmrc` for a package that is
already public on npmjs. Rejected: strictly more setup for no benefit, and it would put a credential
into gov-os's install path — the spine having no credentials at all is a property ADR-0013 explicitly
prizes.

**Vendoring the components into gov-os.** Rejected as the default: it duplicates maintenance and
forfeits the reason a shared library exists. Retained as the escape hatch if a single component is ever
wanted without the install weight.

**A yarn workspace spanning both repos.** `catalyst-devspace/package.json` already is such a workspace
and already lists `workspace/catalyst-ui`; adding `workspace/gov-os/packages/web` to it would link the
library by symlink. Rejected decisively: it makes gov-os installable only when checked out inside
`catalyst-devspace`, which is the required-sibling-checkout prohibition and breaks `SPEC.md` §17.1's
clean-checkout gate. It would also put gov-os's resolutions in a different repository's lockfile, so a
gov-os change would dirty another repo's git tree.

**Yarn workspaces inside gov-os, one package per module.** Proper dependency ownership — each module
declares what it needs. Rejected for now: yarn classic cannot declare members outside the workspace
root, so it forces a root `package.json`, which is the file that currently decides whether the repo
installs under yarn 1 or yarn 4; and it buys dependency isolation for two modules that ship in one
bundle from one image. §4 names the triggers to revisit.

**Module Federation.** It solves independent deployment by independent teams across independent build
pipelines. Here there is one repository, one image, one release cadence and one author, so it would buy
nothing and cost a runtime failure mode — a remote that fails to load — in a product whose central
honesty rule is that the UI must not imply knowledge it does not have. The condition that would justify
it: module UIs living in separate repositories with separate release cadences that cannot be
coordinated at build time. Explicitly not this.

**`import.meta.glob` discovery of `packages/*/web/index.ts`.** Convention over configuration, and a
module's absence becomes a non-event. Rejected on a concrete technical ground: glob imports are a Vite
transform, so neither `tsc` nor `dependency-cruiser` can see the resulting edges — the mechanism would
make the §8 boundary unenforceable at exactly the point it matters, and the module contract would go
untyped at the only place it is checked. An explicit registry is greppable, type-checked, and visible
to the graph tools.

**TypeScript project references as the boundary mechanism.** Genuinely attractive: a project cannot
import what it does not `reference`, so the rule would be enforced by the type-checker that has to run
anyway. Rejected for P0: `composite: true` requires declaration emit, so the current clean
`noEmit: true` setup acquires build artifacts and an `emitDeclarationOnly` output tree, and Vite's
resolution would still need matching aliases — ceremony for a two-module graph that one
`dependency-cruiser` config expresses today. Revisit if the module count or the type-check time grows.

**A shared `packages/web-contract` package for the module contract.** Rejected: it is the shared leaf
package ADR-0013 §5 check 3 refuses, and the Makefile's `test ! -d packages/contracts` guard exists to
make that refusal mechanical. The narrow alternative chosen — one types-only directory inside the
shell, `import type` only, with a guard asserting it has no runtime export — crosses nothing at
runtime.

**Structural typing with no contract file at all**, letting the shell's registry type-check module
shapes by assignability. Zero coupling, and it works. Rejected narrowly: the type error then surfaces
in the shell rather than in the module being authored, and module authors get no autocomplete. The
single `import type` exception is cheaper than that loss.

**Generating the TS client from a running spine.** Rejected: it makes CI, `make check` and a clean
checkout depend on a live backend and a reachable database, which contradicts `SPEC.md` §17.1 and the
`make test-spine-isolated` discipline. `app.openapi()` is offline and was verified to be so.

**Putting the generated client in the shell.** Rejected: modules would then import the shell to reach
it, inverting the dependency this ADR exists to protect.

**`orval` or `@hey-api/openapi-ts` or `openapi-generator-cli`.** All generate more: hooks, service
classes, or a Java-toolchain runtime. Rejected because the caching layer is already chosen and a
generated client with its own fetching and caching duplicates it; `openapi-typescript` emits *types
only* and `openapi-fetch` is a thin typed wrapper over `fetch` that accepts a custom
`fetch: (input: Request) => Promise<Response>` — verified in its shipped `.d.ts` — which is exactly the
seam `ModuleHost.fetch` needs. `openapi-generator-cli` additionally requires a JVM in the devshell.

**Keeping the UI structural and skipping catalyst-ui entirely.** Smaller dependency surface and no
Tailwind adoption. Rejected: §13.3's accessible table, keyboard control, dialogs, light/dark theming
and non-colour-only status are weeks of work that the library has already done, and the owner asked for
it. The mitigations are the exact-version pin, the subpath-only rule and the banned-component list.
