# packages/web — architecture

A modular monolith: one repository, one image, one release cadence — and a boundary between the
shell and each package's UI that is **partly** mechanical today. The import-direction rules are
designed but not yet implemented.

## Shape

```
packages/web/                     THE SHELL
├── contract/                     the module contract — TYPES ONLY
└── src/
    ├── modules.ts                the registry: the only file importing a module
    ├── platform/                 host.fetch (closes over the token), /health + /v1/projection-status
    └── shell/                    chrome, and the token itself (React state)

packages/catalyst-spine/web/      A MODULE (one exists)
└── src/index.ts                  exports a factory
```

The import edges that matter, plus the one rule nothing enforces:

```mermaid
flowchart LR
  Contract["contract/index.ts — types only"]
  subgraph Shell["packages/web — shell"]
    Chrome["src/shell/Shell.tsx — chrome, token"]
    Reg["src/modules.ts — registry"]
    Plat["src/platform — host, status"]
  end
  subgraph Mod["packages/catalyst-spine/web — module"]
    Entry["src/index.ts — factory"]
    Client["src/api/client.ts"]
  end
  Chrome --> Reg
  Chrome --> Plat
  Chrome --> Contract
  Reg --> Contract
  Plat --> Contract
  Reg -.->|"dynamic import"| Entry
  Entry --> Client
  Entry --> Contract
  Client --> Contract
  Entry -.->|"R1 forbids this — nothing enforces it yet"| Chrome
```

Two path shapes, and the boundary rules in ADR-0015 §8 are all written in terms of them:

```
shell   ^packages/web/
module  ^packages/[^/]+/web/
```

They do not overlap: the module pattern needs `web` as the third segment where the shell has
`src`, so path depth does the work and no negative lookahead is needed.

Those five path-regex rules (R1–R5 in `docs/adr/0015-modular-frontend-architecture.md` §8) are
a **design, not a running check**. `packages/web/package.json` declares neither `eslint` nor
`dependency-cruiser`, no config for either exists, and its `lint` script is `tsc --noEmit`
alone — so nothing today would reject a module that imported
`packages/web/src/shell/Shell.tsx` directly. `docs/STATUS.md` records this deliberately: TS
boundary enforcement is "vacuous until a second web module exists", so it lands with that
module. The boundary currently holds because one module exists and it imports only the
contract — a fact, not a guarantee.

## What `make check` actually enforces on this package

Four things, each traced to a line in `Makefile`:

- `tsc --noEmit` over `src`, `contract` and the module's `src` (the `include` list in
  `tsconfig.json`), and it **fails rather than skips** when `node_modules` is absent.
- a grep that `contract/index.ts` contains no top-level runtime `export` — so
  `verbatimModuleSyntax` erases every import of it and no runtime edge exists.
- a grep that `packages/web/src` contains no `"/v1/` literal other than
  `/v1/projection-status` (`schema.d.ts` excluded, since it is generated from the whole spine
  schema). The stronger half is a type, not a grep: `readPlatform` in `src/platform/status.ts`
  only accepts a member of `PLATFORM_PATHS`, which is `satisfies readonly (keyof paths)[]`.
- the storage greps, and the generated-client comparison, both described below.

## Why a factory, not a component tree

A module exports `(host) => WebModule`. Everything it needs arrives as an argument, which is
why a module imports nothing from the shell's app code — its only import from `packages/web/`
is the types-only `contract/index.ts`, which `make check` keeps free of runtime exports. That
is also why a module is unit-testable with a fake host, though no web tests exist yet: there is
no test runner in `packages/web/package.json`.

```mermaid
classDiagram
    class ModuleHost {
        +fetch(Request) Promise~Response~
        +datasetId string
        +isDemoDataset boolean
    }
    class WebModule {
        +id string
        +title string
        +routes RouteObject[]
        +navigation NavEntry[]
        +StatusBar ComponentType
    }
    class NavEntry {
        +to string
        +label string
    }
    class WebModuleFactory
    WebModuleFactory ..> ModuleHost : takes
    WebModuleFactory ..> WebModule : returns
    WebModule o-- NavEntry : navigation
```

`StatusBar` is the only optional member.

The shell assigns each module its mount path in `src/modules.ts`, so a module never writes an
absolute route. No check rejects two entries with the same `mountPath`; collision is prevented
by that list being short, explicit and human-reviewed.

The registry is **static and explicit** rather than glob-discovered: glob imports are a build
transform, so neither the type-checker nor a dependency graph tool could see the resulting
edges — the boundary would be unenforceable exactly where it matters, while an explicit
registry stays greppable and type-checked. `src/modules.ts` is the only file that imports a
module (the alias is declared in `tsconfig.json` and `vite.config.ts`, which is not an import).

## The two-revision rule is a type boundary — declared, not yet exercised

One screen will read two stores at two revisions, and they must never be silently merged. A
generated client makes that failure *easier*, because one response carries both revisions and
can be passed around until the distinction is lost. So wire types are not render types:
`packages/catalyst-spine/web/src/provenance.ts` defines `Sourced<T, P>` with a `store`
discriminant, and passing a projection-sourced value where a canonical one is expected is a
**compile error** — the two provenance types differ in that literal field and in their other
members.

Nothing imports that file yet: no renderer takes a `Sourced<…>`, and `graphLag` and
`provablyCurrent` have no callers, because the module serves no domain endpoint (`OWNED_PATHS`
in `packages/catalyst-spine/web/src/api/client.ts` is empty, stated as an empty list rather
than left unsaid). The type boundary is available for the first two-store screen, not yet
protecting one.

Unknown lag already renders as unknown where lag is rendered today: reading the server's `lag`
field from `/v1/projection-status`, `src/shell/Shell.tsx` prints `—` for an absent revision and
says the lag "cannot be computed … That is unknown, not zero". `graphLag` encodes the same rule
for the module side — it returns `null` when either revision is absent rather than guessing,
because "we cannot tell" must never display as "in sync".

## The token lives in memory and nowhere else

React state in `src/shell/Shell.tsx` (`useState`, with a ref so the current value is readable
without rebuilding the host). `src/platform/host.ts` holds no state: `createModuleFetch` closes
over a `getToken` callback and sets the `Authorization` header; a module touches the token only
through `ModuleHost.fetch`. There is deliberately no `token` field on the contract: a module
that cannot read the token cannot leak it.

Four mechanisms are prohibited outright — `localStorage`, `sessionStorage`, cookies, and any
build-time `VITE_`-prefixed variable. The last is the subtle one: Vite inlines such variables
into built assets, which is literally the "never embedded in frontend assets" case. One `make
check` grep covers all four, matching **usage** rather than the bare word — `localStorage.` /
`localStorage[`, `document.cookie`, and `import.meta.env` in any form (the only way a `VITE_`
variable is read) — so prose explaining the rule does not fail the rule. Its reach is the three
source trees it is given: `packages/web/src`, `packages/web/contract`, and each module's `src`.
Code outside them — `vite.config.ts`, for instance — is not scanned.

## The API client is generated, never hand-written

```mermaid
flowchart TD
  Spine["spine code — the FastAPI app object"]
  Json["packages/catalyst-spine/openapi.json — committed"]
  ModSchema["module src/api/schema.d.ts — committed"]
  ShellSchema["shell src/platform/api/schema.d.ts — committed"]
  Client["module api/client.ts — openapi-fetch wrapper"]
  Status["shell platform/status.ts — types only"]
  Gate["make check: cmp against a fresh generation"]
  Spine -->|"spine openapi"| Json
  Json -->|"openapi-typescript"| ModSchema
  Json -->|"openapi-typescript"| ShellSchema
  ModSchema -->|"openapi-fetch"| Client
  ShellSchema --> Status
  Gate -.-> Json
  Gate -.-> ModSchema
  Gate -.-> ShellSchema
```

`make openapi` regenerates all three artifacts (`spine openapi` for the JSON, then the
`openapi` script in `packages/web/package.json` for both TypeScript copies). `make check`
compares all three against a fresh generation into a temp directory with `cmp`, not with
`git diff`, so drift is a failing gate rather than a runtime surprise. The Makefile records
that the first version used `git diff` and passed vacuously, because git diff only compares
*tracked* files and the artifacts were still untracked. The `cmp` form also proves the two
committed `schema.d.ts` copies are byte-identical to each other, since both are compared
against the same freshly generated file.

The shell generates its **own** copy of the schema types: the client belongs to the module, and
the shell must not import a module except through its registry entry, so it regenerates from
the same committed source rather than reaching across the boundary. Duplicating a generated
artifact that one command rebuilds is a different thing from maintaining two hand-written
copies.

## Containerisation is part of the boundary

Module source lives outside `packages/web/`, so the image build context must contain it.
`packages/web/Dockerfile` sets its working directory to `/app/packages/web` and copies both
trees explicitly, mirroring the repo layout so one relative alias is correct in both places.
`Tiltfile` builds from the repo root with `only=['packages/web', 'packages/*/web']`: files
outside that list are not merely un-synced — they are **absent from the context**, so getting
this wrong fails the image build rather than producing a subtly broken container.
