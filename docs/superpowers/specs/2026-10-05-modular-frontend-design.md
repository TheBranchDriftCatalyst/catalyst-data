# Modular frontend design — the institutional state explorer

**Date:** 2026-10-05
**Status:** Design, awaiting owner approval. **Nothing in here is implemented.**
**Decision record:** [ADR-0015](../../adr/0015-modular-frontend-architecture.md)
**Governed by:** `catalyst-spine-handoff/SPEC.md` §13 (API and UI), §15 (security), §16 (layout and
commands), §17.1 / §17.3 (gates); ADR-0007 (the view layer), ADR-0013 §5 (the single-directional
dependency and the generated client), ADR-0001 (two stores), ADR-0004 (protocol-thin P0)

This is the design the ADR records the decision for. The ADR says *what* and *why*; this says *how*,
concretely enough to be implemented without re-deriving anything.

---

## 1. What is being built, and what is not

The UI is an **institutional state explorer** (ADR-0007): select any institution or seat and get its
current state, not only its static relationships. Eight named views, search, bounded expansion,
entity/seat/fact inspectors, a per-institution state panel, and the manual occupant editor.

In scope for this design: the structure that carries all of that — where code lives, how a package's UI
is mounted, how data is fetched and labelled, how boundaries are enforced, how it builds.

Out of scope: the views' contents, the graph styling, the editor's form layout, any screen's copy. Those
are implementation work under Milestones C and D.

Explicitly not built now:

- `packages/congress-wtf/web/` — see §3.
- A production (static-asset) web image — the dev-server image satisfies §17.1 and the production
  target is a separate, later change. §12 records what it will have to do.
- Playwright E2E — it needs the stack up and a seeded graph. The harness is specified in §11; the
  suites land with Milestone C.

---

## 2. Directory layout

```text
packages/
├── web/                                   # THE SHELL (exists today)
│   ├── package.json                       #   the repo's only Node manifest
│   ├── yarn.lock                           #   the repo's only lockfile
│   ├── Dockerfile                          #   dev-server image (see §12)
│   ├── vite.config.ts                      #   aliases + the /v1,/health dev proxy
│   ├── tsconfig.json                       #   paths matching the aliases
│   ├── eslint.config.js                    #   NEW
│   ├── .dependency-cruiser.cjs             #   NEW
│   ├── contract/
│   │   └── index.ts                        #   NEW — module contract, TYPES ONLY
│   └── src/
│       ├── main.tsx
│       ├── App.tsx                         #   becomes the router + chrome host
│       ├── modules.ts                      #   NEW — the registry
│       ├── platform/                       #   NEW
│       │   ├── auth.tsx                    #     in-memory admin token
│       │   ├── http.ts                     #     the bound fetch handed to modules
│       │   ├── status.ts                   #     /health/*, /v1/projection-status
│       │   └── dataset.tsx                 #     SYNTHETIC DEMO DATA banner source
│       └── shell/                          #   NEW
│           ├── Router.tsx                  #     route tree assembled from the registry
│           ├── Nav.tsx                     #     navigation assembled from the registry
│           ├── Keyboard.tsx                #     global keyboard map (§13.3)
│           └── states/                     #     Loading / Error / Empty / Unavailable
├── catalyst-spine/
│   ├── src/catalyst_spine/…                #   Python (unchanged)
│   ├── openapi.json                        #   NEW — committed schema
│   └── web/                                #   NEW — the spine's UI module
│       ├── src/
│       │   ├── index.ts                    #     the module entry (a factory)
│       │   ├── api/
│       │   │   ├── schema.d.ts             #       GENERATED, committed
│       │   │   ├── client.ts               #       createClient<paths>({ fetch: host.fetch })
│       │   │   ├── graph.ts                #       /v1/graph → Sourced<_, ProjectionProvenance>
│       │   │   └── canonical.ts            #       /v1/entities|seats|facts → canonical
│       │   ├── data/
│       │   │   ├── graph/                  #       query hooks over api/graph.ts
│       │   │   └── canonical/              #       query hooks over api/canonical.ts
│       │   ├── canvas/                     #     Cytoscape; reads data/graph ONLY
│       │   ├── panels/                     #     state panel + inspectors; data/canonical ONLY
│       │   ├── editor/                     #     manual occupant editor; data/canonical ONLY
│       │   ├── provenance/                 #     the ONLY place that may read both
│       │   ├── views/                      #     the eight named views
│       │   └── domain/                     #     status unions, formatting, no I/O
│       └── tests/                          #     vitest, run from the shell's config
└── congress-wtf/
    └── src/congress_wtf/…                  #   Python. No web/ — §3.
```

Two path shapes, which every rule in §9 keys on:

```text
shell   ^packages/web/
module  ^packages/[^/]+/web/
```

They cannot collide: the module pattern needs `web` as the **third** segment, and the shell's third
segment is always `src`, `contract`, or a file.

---

## 3. Why `congress-wtf` has no UI module yet

ADR-0013 scopes `congress-wtf` v0 to stone capture. Its operator surface is schedules, sensors, runs
and asset lineage — and Dagster already serves exactly that on `:3000`, which the Tiltfile already
links. Building a second, thinner view of the same thing would be duplicated work, and `SPEC.md` §13.3
is explicit that an unimplemented integration must read as *not connected* rather than acquire a
placeholder surface.

**The trigger for creating it:** the first `congress-wtf` screen a human must operate that Dagster
cannot serve. ADR-0014 names the likely one — a roster review queue, where a person accepts or defers
proposed occupancy claims. At that point `packages/congress-wtf/web/` is created, the registry gains a
second entry with a `mountPath`, and nothing else changes: the rules in §9 are already written
package-generically.

---

## 4. The module contract

`packages/web/contract/index.ts` — **types only**, no runtime export. The guard in §9 asserts that.

```ts
import type { RouteObject } from "react-router";
import type { ComponentType } from "react";

/** Everything a module may touch from outside itself. Handed in, never imported. */
export interface ModuleHost {
  /**
   * Same-origin fetch with the Authorization header, timeout and response-size
   * limit already applied. The admin token is closed over and never exposed.
   * Signature matches openapi-fetch's `fetch` option exactly.
   */
  fetch: (input: Request) => Promise<Response>;
  /** Server-reported dataset identity (never a build-time constant). */
  datasetId: string;
  /** True when the active dataset is synthetic: drives the permanent banner. */
  isDemoDataset: boolean;
}

export interface NavEntry {
  label: string;
  /** Relative to the module's mountPath. */
  to: string;
  /** Rendered with a glyph and a word; never colour alone (SPEC §13.3). */
  badge?: { text: string; glyph: string };
}

export interface WebModule {
  id: string;
  title: string;
  routes: RouteObject[];
  navigation: NavEntry[];
  /** Optional strip the shell renders in its status bar — e.g. revision labels. */
  StatusBar?: ComponentType;
}

export type WebModuleFactory = (host: ModuleHost) => WebModule;

/** One row of the shell's registry. */
export interface ModuleEntry {
  mountPath: string;
  load: () => Promise<{ default: WebModuleFactory }>;
}
```

Why a factory rather than an exported object: the module needs an authenticated fetch and the dataset
identity, both of which the shell owns. Passing them in is what makes "a module never imports the
shell" true by construction instead of by discipline. It also makes a module testable against a fake
host with no shell present.

The module's entry:

```ts
// packages/catalyst-spine/web/src/index.ts
import type { WebModuleFactory } from "@gov-os/web-contract";

const create: WebModuleFactory = (host) => ({
  id: "catalyst-spine",
  title: "Institutional spine",
  routes: buildRoutes(host),
  navigation: [
    { label: "Federal overview", to: "views/federal-overview" },
    /* … the eight views … */
  ],
  StatusBar: makeStatusBar(host),
});

export default create;
```

`@gov-os/web-contract` is the one specifier a module may take from the shell, and only as
`import type`. With `verbatimModuleSyntax: true` (already set in `packages/web/tsconfig.json`) the
import is erased at build time, so there is no runtime edge from module to shell.

---

## 5. Discovery, mounting and routing

### The registry

```ts
// packages/web/src/modules.ts — the ONLY file in the repo that imports a module
import type { ModuleEntry } from "../contract";

export const modules: ModuleEntry[] = [
  { mountPath: "/", load: () => import("@gov-os/spine-web") },
];
```

The shell assigns `mountPath`, so the shell owns URL space. Today the spine mounts at `/`, so URLs stay
clean — `/views/legislative`, `/entities/:id`. A second module gets its own prefix (`/ingestion/`)
without touching the first.

### Mounting

```ts
// packages/web/src/shell/Router.tsx  (sketch)
const routes = modules.map(({ mountPath, load }) => ({
  path: mountPath === "/" ? "/*" : `${mountPath}*`,
  lazy: async () => {
    const factory = (await load()).default;
    const mod = factory(host);           // host built once in platform/
    return { Component: () => <ModuleRoutes routes={mod.routes} /> };
  },
}));
```

`React.lazy` / react-router's `lazy` means Cytoscape and the graph code are not in the initial bundle:
the health and revision surface loads and works even when Neo4j is down, which is the degradation
`SPEC.md` §15 and ADR-0007 §4 require.

### Aliases

`vite.config.ts` and `tsconfig.json` carry the same two mappings:

| Specifier | Path |
|---|---|
| `@gov-os/web-contract` | `packages/web/contract/index.ts` |
| `@gov-os/spine-web` | `packages/catalyst-spine/web/src/index.ts` |

Two Vite settings are required and are easy to miss:

- **`server.fs.allow`** must include the repo root. Vite's dev server refuses to serve files outside
  the project root (`server.fs.strict` defaults to true), and module source is outside
  `packages/web/`. Without this, dev imports from `@gov-os/spine-web` 403.
- **`resolve.dedupe: ["react", "react-dom"]`** — module source resolves `react` through the shell's
  `node_modules`; deduping prevents two React copies if the resolution order ever changes.

Shell-internal imports stay relative. Only cross-boundary specifiers get aliases, which keeps the lint
rules in §9 short.

---

## 6. The generated API client

### Pipeline

```text
FastAPI app  ──spine openapi──▶  packages/catalyst-spine/openapi.json        committed
                                          │
                                          ├─openapi-typescript──▶ …/web/src/api/schema.d.ts   committed
                                          │
                                          └─(hand-written, thin)─▶ …/web/src/api/{client,graph,canonical}.ts
```

**`spine openapi`** is a new Typer command on the existing CLI:

```python
@app.command()
def openapi(out: Path | None = None) -> None:
    """Emit the OpenAPI schema. No server, no database, no network."""
```

Verified: `app.openapi()` already returns OpenAPI **3.1.0** offline from the current scaffold —
`.venv/bin/python -c "from catalyst_spine.api.main import app; app.openapi()"` succeeds with no
PostgreSQL and no Neo4j. So generation never needs a live backend, and `make check` stays
clean-checkout-safe.

**Generator:** `openapi-typescript` 7.13.0 (types only, no runtime) plus `openapi-fetch` 0.17.0 (a thin
typed wrapper whose only dependency is `openapi-typescript-helpers`). `openapi-fetch` accepts
`fetch?: (input: Request) => Promise<Response>` — verified in its shipped `dist/index.d.ts` — which is
precisely `ModuleHost.fetch`. So:

```ts
// packages/catalyst-spine/web/src/api/client.ts
import createClient from "openapi-fetch";
import type { paths } from "./schema";

export const makeClient = (host: ModuleHost) =>
  createClient<paths>({ baseUrl: "/", fetch: host.fetch });
```

`baseUrl: "/"` keeps everything same-origin: the dev proxy already forwards `/v1` and `/health`, and no
API origin is baked into assets.

### Where it lives, and why not elsewhere

In the module. `packages/catalyst-spine/web` *is* the spine's UI, so the spine's client belongs to it —
the same placement ADR-0013 §5 chose when it put `congress-wtf`'s generated spine client inside
`congress-wtf`. Consequences of the alternatives: in the shell, modules would import the shell to reach
it, inverting the dependency; in a shared package, it would be the `packages/contracts` leaf ADR-0013
§5 check 3 refuses and `make check` already guards against.

If a second package ever consumes the spine API it generates its own copy from the same committed
schema. That is not drift: both copies are regenerated from one file and CI fails on a dirty tree. The
thing ADR-0002 §3 objected to was a *hand-maintained* shared leaf package creating two-package release
coupling — regeneration has no release step and no hand.

### The backend obligation

Today every handler returns `dict[str, Any]`, so `app.openapi()` emits **zero** component schemas and
`{"type": "object", "additionalProperties": true}` for all four 200 responses. A client generated from
that is `Record<string, unknown>`.

So the rule is: **every endpoint declares a Pydantic response model; `dict[str, Any]` is banned at the
API boundary**, and `make check` asserts no 2xx JSON response in `openapi.json` is an untyped open
object. This lands with Milestone B's endpoints. Until then the gate fails, which is the honest state.

### What the client must not paper over

A generated response type is one object carrying both revisions. Passed around as-is it is exactly the
"apparently-single-revision result" `SPEC.md` §13.1 forbids. §7 is the countermeasure, and the division
of labour is: the generated types describe the wire; the wrappers in `api/{graph,canonical}.ts`
immediately split every response into payload and provenance and never let the raw type escape. A
dependency-cruiser rule makes `api/` the only directory permitted to import `schema.d.ts`.

---

## 7. Two stores, two revisions

### The types

```ts
export type ProjectionState = "current" | "lagging" | "rebuilding" | "unavailable" | "not_initialised";

export type ProjectionProvenance = {
  readonly store: "projection";
  projection_revision: number;
  authoritative_revision: number;
  publication_serial: number;
  projection_state: ProjectionState;
  dataset_epoch: string;
  effective_on: string;
  truncated: boolean;
};

export type CanonicalProvenance = {
  readonly store: "canonical";
  authoritative_revision: number;
  dataset_epoch: string;
};

export type Sourced<T, P extends ProjectionProvenance | CanonicalProvenance> = {
  readonly data: T;
  readonly provenance: P;
};
```

The literal `store` discriminant makes the two provenances nominally non-interchangeable: a
`Sourced<Entity, CanonicalProvenance>` cannot be passed where a projection-sourced value is expected,
and vice versa. Renderers take `Sourced<…>`, never a bare `T`, so nothing can be displayed without its
provenance in hand.

### The directory rule

| Directory | May read | Rationale |
|---|---|---|
| `api/` | `schema.d.ts` | the only importer of the generated wire types |
| `data/graph/` | `api/graph.ts` | `/v1/graph`, at `projection_revision` |
| `data/canonical/` | `api/canonical.ts` | `/v1/entities`, `/v1/seats/*/occupancy`, `/v1/facts/*`, at `authoritative_revision` |
| `canvas/` | `data/graph` | the Cytoscape canvas draws the projection |
| `panels/`, `editor/` | `data/canonical` | state, conflicts, coverage, freshness are canonical |
| `provenance/` | **both** | the only place a divergence may be computed, and where it is rendered |
| `views/`, `domain/` | neither directly | views compose canvas + panels; `domain/` is pure |

Enforced as rules R4/R4′ in §9. The effect: showing a seat as filled on the panel while the canvas has
not drawn the edge is *easy and correct*, and producing a merged single-revision blob requires moving
code into `provenance/` where a reviewer will see it.

### What the user sees

- A persistent status strip (the module's `StatusBar`) showing `authoritative_revision`,
  `projection_revision`, `projection_state` and the dataset. Both numbers always, not only when they
  differ.
- When they differ: a plain statement — *"the panel shows revision N; the canvas shows N−1"* — with a
  glyph and words, never colour alone.
- When Neo4j is unavailable: the canvas area reports unavailable and the view falls back to the
  accessible table/list of the same selection, which is the same component §13.3 requires anyway. Search,
  inspection, state panels and commands keep working.
- After a commit: *saved* and *pending graph visibility* are shown as two separate facts (§13.1,
  ADR-0001). Graph lag never prompts a retry, and the UI never re-submits under a new idempotency key.

### The honesty constraints, as code

| Constraint (ADR-0007) | Mechanism |
|---|---|
| An unresearched seat reads `unknown`, never vacant | `OccupancyStatus` is a discriminated union (`occupied`, `reported_occupied`, `explicitly_vacant`, `unknown`, `disputed`, `inactive`) rendered by an exhaustive `switch` with a `never` default. Adding a status without handling it is a compile error; there is no fall-through that could render `unknown` as vacant. |
| A roster observation is a dated observation, not a tenure | two distinct types with distinct renderers; no shared "occupant" component takes either |
| `leadership_mapping_status=unreviewed` says so | the panel renders the status field, and has no code path that substitutes a name |
| Inference shows method and support | the evidence inspector renders `production_method` + support count; there is no generic "verified" badge component to reach for |
| Counts are actual | every count comes from a response field; no derived or estimated metric is computed client-side |
| SYNTHETIC DEMO DATA banner | shell-level, driven by `isDemoDataset` derived from the server-reported dataset, not from a build-time flag that could be wrong |
| Status never by colour alone | the status renderer's props require `glyph` and `label`; colour is additional |
| `artifact_ref` may be unresolvable | the evidence inspector renders *"source artifact not available"* and keeps working (ADR-0013 §5(b)/(c)) — the UI never requires the object store |

### Caching and paging

`@tanstack/react-query` (5.104.1) supplies loading/error/empty states, request dedupe and cursor paging.
The decisive reason over hand-rolling: graph query keys include `dataset_epoch` and
`publication_serial`, so a snapshot change produces a *new key* and previously fetched pages are
discarded rather than merged — which is `SPEC.md` §13.1's "reject/restart paging when the snapshot
changes" obtained from the library instead of from discipline.

Bounded expansion per §13.3/§17.3: two hops by default, 500 nodes / 1,500 edges per response, and
`truncated: true` is rendered as a visible truncation notice rather than silently dropped.

---

## 8. Consuming `catalyst-ui`

```json
"@thebranchdriftcatalyst/catalyst-ui": "2.9.0"
```

Exact version, from the public npm registry, integrity-pinned by `packages/web/yarn.lock`. Verified
published (`latest: 2.9.0`, 2026-08-02) and the tarball verified to contain the full `dist/lib` tree
that the subpath exports point at.

**Rules:**

1. **Subpath imports only.** The bare specifier `@thebranchdriftcatalyst/catalyst-ui` is banned by
   eslint — the root barrel pulls components that need peers gov-os does not install.
2. **Banned components** (verified by scanning each component's bare imports in `dist/`):
   `ForceGraph`, `MermaidForceGraph` (`d3`, `dagre`, `elkjs`); `RBMKReactor` (`d3`); `ThreeJS`,
   `DossierHeroBackdrop`, `DossierTrophyShelf` (`three`, `@react-three/fiber`).
3. **Allowed, verified react-only:** everything under `./ui/*` (table, button, badge, dialog, tabs,
   accordion, …) plus `SimpleTable`, `StatCard`, `StatBar`, `Timeline`, `CodeBlock`,
   `MarkdownRenderer`, `CatalystHeader`, `NavigationHeader`, `PageToolbar`, `SimpleGrid`, `LogViewer`,
   `Breadcrumbs`, `CatalystCard`.
4. **None of the eleven `peerDependencies` are declared.** Yarn classic warns on unmet peers and does
   not fail; the unmet ones are never imported, so nothing breaks at runtime.
5. **The graph canvas is not catalyst-ui's.** `SPEC.md` §2.2 pins Cytoscape.js; the canvas is written
   against `cytoscape` 3.33.1 — instance destroyed on unmount, positions preserved during inspection,
   layouts not re-run per render (§13.3).

**Tailwind v4 comes with it.** catalyst-ui's own `dist/setup.css` requires the consumer to
`@import "tailwindcss"` then `@import "@thebranchdriftcatalyst/catalyst-ui/setup"`, and states that
without the bundled `@source` hint "floating overlays and card chrome render transparent because the
classes are never emitted." So `tailwindcss` + `@tailwindcss/vite` (4.3.3) join the shell's manifest,
and catalyst-ui's `ThemeProvider` supplies the light/dark theming §13.3 asks for.

**Install weight, stated plainly:** catalyst-ui declares 48 runtime `dependencies` which yarn installs
regardless of what is imported (mermaid, katex, `@xyflow/react`, `html2canvas`, `i18next`,
`@tanstack/react-table`, `zustand`, `zod`, `react-hook-form`, …); the tarball is 7.3 MB. The *shipped*
bundle should stay small because subpath entries are individually tree-shakeable — **this is unverified
and needs a real build.** Adopting any further catalyst-ui surface should be gated on a bundle budget.

---

## 9. Enforcement

Three layers, deliberately the same three shapes the Python side already uses (ruff banned-api →
`import-linter` → grep guard), so the repo has one idea rather than two.

### Layer 1 — eslint, editor-speed, direct imports

New: `eslint.config.js` (flat config) in `packages/web`, covering both trees. Rules that matter:

| Scope | Rule |
|---|---|
| `packages/*/web/**` | `no-restricted-imports` patterns: `@gov-os/*-web` (no sibling module), `@/*`/relative escapes above the module root, and `@gov-os/web-contract` restricted to `import type` |
| both trees | `no-restricted-imports` on `@thebranchdriftcatalyst/catalyst-ui` (bare) and the six banned component paths |
| both trees | `eslint-plugin-react-hooks` — `exhaustive-deps` is what keeps the Cytoscape effect from re-running layouts per render, which §13.3 explicitly forbids |

### Layer 2 — dependency-cruiser, whole-graph, indirect paths

`dependency-cruiser` 18.5.0 is the TS analogue of `import-linter`: one config, path-regex rules over
the resolved module graph, so it catches `module → helper → other module`, which eslint cannot see.

It supports **group matching** — a capture group in `from.path` substituted as `$1` into
`to.path` / `to.pathNot`. Verified in the shipped source (`src/validate/matchers.mjs` calls
`replaceGroupPlaceholders`; `src/utl/regex-util.mjs` documents `$1`). That feature is what expresses
the sibling asymmetry without naming packages.

| # | from | to | Means |
|---|---|---|---|
| R1 | `^packages/[^/]+/web/` | `^packages/web/src/` | no module imports the shell's app code |
| R2 | `^packages/([^/]+)/web/` | path `^packages/[^/]+/web/`, pathNot `^packages/$1/web/` | no module imports another module |
| R3 | `^packages/web/` | path `^packages/[^/]+/web/src/`, pathNot `^packages/[^/]+/web/src/index\.ts$` | the shell imports a module only through its entry |
| R4 | `^packages/([^/]+)/web/src/`, pathNot `^packages/[^/]+/web/src/(canvas\|provenance)/` | `^packages/$1/web/src/data/graph/` | only the canvas and the provenance layer read the projection |
| R4′ | `^packages/([^/]+)/web/src/`, pathNot `^packages/[^/]+/web/src/(panels\|editor\|provenance)/` | `^packages/$1/web/src/data/canonical/` | only panels, editor and provenance read canonical state |
| R5 | `^packages/([^/]+)/web/src/`, pathNot `^packages/[^/]+/web/src/api/` | `^packages/$1/web/src/api/schema\.d\.ts$` | only `api/` touches the generated wire types |

R1 permits `^packages/web/contract/` implicitly, because the rule targets `^packages/web/src/` only —
the contract is deliberately outside `src/` so that this rule needs no exception clause.

R2 is vacuously true today. It is written now because "anything may import anything" is what the rule
degrades into if it is added after the second module exists.

### Layer 3 — grep guards in `make check`

For invariants that are not imports, in the style the Makefile already uses:

```make
@# the shell owns only the deployment's own status surface (§7 carve-out)
@! grep -rn '"/v1/' packages/web/src --include='*.ts*' | grep -v '/v1/projection-status' \
    || { echo "✖ ADR-0015 §7: the shell may not read domain endpoints"; exit 1; }

@# the module contract must be types-only, so `import type` erases every module→shell edge
@! grep -rnE '^export (const|function|class|let|var|default)' packages/web/contract \
    || { echo "✖ ADR-0015 §5: packages/web/contract must have no runtime export"; exit 1; }

@# SPEC §15: the admin token lives in memory, never in assets or storage
@! grep -rnE 'localStorage|sessionStorage|document\.cookie|VITE_[A-Z_]*(TOKEN|SECRET|KEY)' \
      packages/web/src packages/*/web/src \
    || { echo "✖ SPEC §15: the admin token must be held in UI memory only"; exit 1; }

@# the generated client must not be hand-edited, and the schema must be typed
@$(MAKE) --no-print-directory openapi
@git diff --exit-code -- packages/catalyst-spine/openapi.json \
                         packages/catalyst-spine/web/src/api/schema.d.ts \
    || { echo "✖ ADR-0015 §6: OpenAPI schema or generated client is stale — commit the regeneration"; exit 1; }
```

Plus the schema-quality assertion: no 2xx JSON response in `openapi.json` may be
`{"type":"object","additionalProperties":true}`.

### The isolation test, as the TS analogue of `make test-spine-isolated`

ADR-0013 §5 check 1 proves the spine runs with `congress-wtf` uninstalled. The TS analogue is not
"delete a directory and build" — with an explicit registry, deleting a module's directory breaks the
registry's import, which is correct and not interesting. The analogue that carries the same meaning:

**`make test-web-isolated`** type-checks and unit-tests `packages/catalyst-spine/web` with a **fake
host** and no shell module in the import graph. If the module has acquired a dependency on the shell's
runtime, the fake-host build fails. R1 catches the import; this catches the assumption.

---

## 10. Security

`SPEC.md` §15: a local admin token may be held in UI memory, never embedded in frontend assets, never
committed.

- The token is React state in `platform/auth.tsx`. It is entered in the UI, held for the tab's
  lifetime, and gone on reload.
- **No** `localStorage`, `sessionStorage`, cookie, or `VITE_`-prefixed variable. Vite inlines `VITE_*`
  into built assets, which is literally the prohibited case. Guarded by grep (§9).
- A module never sees the token: it receives `host.fetch`, which closes over it. There is no accessor.
- `platform/http.ts` is the single egress point and applies: the `Authorization` header, a request
  timeout, a response-size cap, and `credentials: "same-origin"`. Source text from the API is rendered
  as text, never as HTML; evidence links are rendered only for `http`/`https` schemes (§15's safe
  source-link protocols).
- Same-origin only: `baseUrl: "/"` plus the existing dev proxy, so no API origin and no CORS
  configuration exists to get wrong.

---

## 11. Testing

| Level | Tool | Lives in | Runs |
|---|---|---|---|
| Unit — pure domain, status unions, provenance helpers | Vitest 5.x | beside the code in each tree | `make test-web`, offline |
| Component — panels, inspectors, states, a11y | Vitest + Testing Library + `jest-axe` | module `tests/` | `make test-web` |
| Module isolation | Vitest with a fake `ModuleHost` | `packages/catalyst-spine/web/tests/` | `make test-web-isolated` |
| E2E — §17.1's gate behaviours | Playwright 1.63.x | `packages/web/e2e/` | later, needs the stack up |

The E2E suites that matter are the gate's own claims, written as tests rather than as prose: an
unresearched seat reads `unknown`; graph lag is visible and labelled; Neo4j down degrades the canvas
while search and inspection keep working; the demo banner is present and cannot be dismissed; the
accessible table view reaches every selection the canvas can.

One configuration gotcha: Vitest runs from `packages/web`, so its `test.include` must reach outside
the root (`../*/web/**/*.test.ts?(x)`) and `server.fs.allow` must cover the repo root for the same
reason the dev server does (§5).

`make test` keeps its offline property: Vitest needs no database and no network.

---

## 12. Build and dev pipeline

### Commands (`SPEC.md` §16 names the targets; these are additions, not renames)

| Target | Does |
|---|---|
| `make bootstrap` | unchanged — `uv sync --all-packages` then `cd packages/web && yarn install --frozen-lockfile` |
| `make openapi` | **new** — `spine openapi --out packages/catalyst-spine/openapi.json`, then `openapi-typescript` into the module's `api/schema.d.ts` |
| `make check` | gains `yarn lint` (tsc + eslint), `yarn depcruise`, the four grep guards, and the `make openapi` + `git diff --exit-code` drift check |
| `make test` | gains `make test-web` |
| `make test-web` | **new** — `cd packages/web && yarn vitest run`, offline |
| `make test-web-isolated` | **new** — the module against a fake host (§9) |
| `make dev` | unchanged — `tilt up` |

`packages/web/package.json` gains `"packageManager": "yarn@1.22.22"`, so the toolchain is declared
rather than inherited from `catalyst-devspace/package.json` or a machine-local corepack cache. (Measured
today: `yarn --version` is **4.18.0** at the gov-os root and **1.22.22** inside `packages/web` — the
second is corepack's built-in default, not a repo decision.)

### Infrastructure delta — small, and the two halves are different

**`k8s/` changes: none.** `k8s/base/web/deployment.yaml` keeps the same image, port 5173, probe,
`SPINE_API_URL`, security context and Service. No new resource, no new port-forward.

**`Tiltfile` and `packages/web/Dockerfile` must change, and cannot not.** Module source lives outside
`packages/web/`, so it must be inside the web image's build context — and files outside Tilt's `only=`
are absent from the context entirely, not merely un-synced. The minimal delta:

| File | Change |
|---|---|
| `Tiltfile` | `only=['packages/web']` → `only=['packages/web', 'packages/*/web']`; add `sync('packages/catalyst-spine/web/src', '/app/packages/catalyst-spine/web/src')`; re-root the existing syncs to `/app/packages/web/...` |
| `packages/web/Dockerfile` | `COPY packages/web/package.json packages/web/yarn.lock ./` → into `packages/web/`; copy `packages/*/web`; `WORKDIR /app/packages/web` |

Two lines in each, mechanical, no behavioural change. Flagged rather than quietly added: if this delta
grew, that would be evidence the design is heavier than the requirement.

### Production build — specified, not built

The current image runs the Vite **dev server**, which is what `make dev` and §17.1 need. A production
target is a separate change and must preserve one property: **no API origin baked into assets.** So the
production image serves `vite build` output from a static server that proxies `/v1` and `/health` to
`spine-api` — same-origin in production exactly as the dev proxy gives same-origin in dev.
`SPINE_API_URL` stays the only knob. Serving the SPA from FastAPI was considered and rejected: it would
put a Node build stage in the spine's image and make the UI's availability depend on the API process.

---

## 13. What this design does not decide

- The contents of the eight views, the canvas stylesheet, and the editor's form layout.
- Whether `congress-wtf` eventually gets a UI module (§3 names the trigger, not the outcome).
- The production web image's static server (§12 names the constraint, not the tool).
- Whether to move to yarn workspaces later; ADR-0015 §4 names the three triggers.

## 14. Verified, and not verified

**Verified by running or reading the artefact:**

- `@thebranchdriftcatalyst/catalyst-ui` is published; `latest: 2.9.0` (2026-08-02); the 2.9.0 tarball
  contains the `dist/lib` targets its `exports` map points at.
- catalyst-ui's `dist/` is gitignored and `git ls-files dist` returns zero tracked files; its only
  install-time lifecycle script is `"prepare": "husky || true"`. A git-URL dependency therefore yields
  no `dist/`.
- The newest git tag in the local catalyst-ui clone is `v2.6.0`, while npm has 2.9.0 and the working
  tree says 2.10.0.
- Per-component bare imports in catalyst-ui's `dist/` — the banned/allowed lists in §8 are measured.
- `app.openapi()` runs offline against the current scaffold and returns OpenAPI 3.1.0 with four paths,
  zero component schemas, and open-object 200 responses.
- `yarn --version` is 4.18.0 at the gov-os root and 1.22.22 in `packages/web`; corepack's
  `lastKnownGood.json` holds `yarn: 4.18.0`.
- `dependency-cruiser` 18.5.0 implements `$1` group placeholders for `to.path`/`to.pathNot`.
- `openapi-fetch` 0.17.0 accepts `fetch: (input: Request) => Promise<Response>`.
- Current versions: `openapi-typescript` 7.13.0, `@tanstack/react-query` 5.104.1, `react-router` 8.4.0,
  `vitest` 5.0.3, `@playwright/test` 1.63.0, `tailwindcss` / `@tailwindcss/vite` 4.3.3,
  `eslint-plugin-react-hooks` 7.1.1.

**Not verified — flagged rather than asserted:**

- **The shipped bundle size** with catalyst-ui subpath imports. Tree-shaking is expected to keep it
  small; this needs a real `vite build` to confirm, and no build was run.
- **Yarn's behaviour under a new root `package.json` at the gov-os root.** This design avoids creating
  one, so the question does not arise — but if workspaces are adopted later, the corepack resolution
  (and whether yarn 1 objects to an ancestor workspace root) must be tested with a real install first.
- **`node:24-bookworm-slim`'s bundled yarn version.** The Dockerfile relies on it; the image was not
  pulled. Pinning `packageManager` plus `corepack enable` in the image would remove the dependence on
  whatever it ships.
- **react-router 8.x's exact `lazy` route API.** The sketch in §5 is the v7+ shape; the current minor's
  signature should be read before implementing.
- **Whether every one of the eight views can be driven by one bounded `/v1/graph` call** within the
  500/1,500 cap. That is a projection-shape question, answerable only once the projector maps real
  seed data.
