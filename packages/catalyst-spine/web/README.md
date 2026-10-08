# packages/catalyst-spine/web — the spine's UI module

The spine's domain UI, mounted into the shell at `packages/web` (at `/`, assigned by the
shell's registry — a module never writes an absolute path). It is the one module that exists;
the architecture accommodates more and does not pre-build them.

## Shape

| Path | Role |
| --- | --- |
| `src/index.ts` | The module entry. Exports a factory; `packages/web/src/modules.ts` is the only file that imports this module, and it imports this file. |
| `src/api/client.ts` | The typed client over `host.fetch`. The only file that reads the generated schema. |
| `src/api/schema.d.ts` | Generated. Do not edit; run `make openapi`. |
| `src/provenance.ts` | `Sourced<T, P>` and the two provenance kinds. |
| `src/panels/` | Route components — one today, `src/panels/SpineHome.tsx`. |

Both "only" rows are true in the tree today, not enforced by a tool — see *What is not
checked* below.

## What it honestly contains today

The structure, the typed client, the provenance types, and one route that reports which API
routes exist and which do not. That route lists SPEC §13.1's seventeen routes and marks the
four that are served — all four the shell's platform surface, and the committed schema
contains exactly those four paths. **This module owns no endpoint yet**: `OWNED_PATHS` is
empty, stated explicitly so a reader can tell "nothing yet" from "nobody wrote it down".

The domain surface — ADR-0015 §2's eight named views, the entity/seat/fact inspectors, the
per-institution state panel and the manual occupant editor — needs backend endpoints that do
not exist, and is deliberately **not mocked**. An empty canvas would read as "nothing to
see", a different and false claim, and an unresearched seat must read *unknown*, never vacant
(SPEC §6.2).

## Adding an endpoint

1. Ship the backend route with a response model, and run `make openapi`.
2. Add the path to `OWNED_PATHS` in `src/api/client.ts`. The `satisfies` clause over
   `keyof paths` makes a path the schema does not contain a type error, and `make check` runs
   `tsc --noEmit` over this module (`packages/web/tsconfig.json` includes this `src` tree), so
   skipping step 1 fails the build. Verified by compiling `["/v1/entities"]` against the
   committed schema: `TS2322: Type '"/v1/entities"' is not assignable to type 'keyof paths'`.
3. Read it from a data module and return a `Sourced<…>` carrying the right provenance.
   ADR-0015 §7 splits that layer into a graph-reading directory and a canonical-reading one,
   and permits `src/panels/` to use only the canonical one. Neither directory exists yet; the
   first endpoint creates the one it needs.

## What it deliberately does not do

- No direct `fetch`. Everything goes through `host.fetch`, which sets the `Authorization`
  header from the token the shell holds in memory and aborts the request after 10 seconds.
  The structural part: `ModuleHost` has no `token` field, so a module cannot read, log, or
  persist it — a bare global `fetch` here would be unauthenticated rather than a leak.
  Nothing greps for one, though.
- No import of the shell's app code. The one import that crosses the boundary is
  `packages/web/contract/index.ts` (`@gov-os/web-contract`), ADR-0015 §5's single exception:
  it is types-only, so `verbatimModuleSyntax` erases it and no runtime edge exists, and
  `make check` fails if a runtime export appears there. Everything else arrives as a factory
  argument.
- No persistence, no storage, no build-time configuration. This one *is* gated: a `make check`
  grep fails on `localStorage`/`sessionStorage` usage, `document.cookie`, or `import.meta.env`
  anywhere under this `src` tree (ADR-0015 §10, SPEC §15 — Vite inlines `VITE_*` into built
  assets).

## What is not checked

ADR-0015 §8 specifies three enforcement layers for the TypeScript side; only the third exists
today, the `make check` grep guards. The eslint flat config and the six dependency-cruiser
rules §8 names — which are what would forbid importing the shell, importing a sibling module,
reaching past `src/index.ts`, or reading `schema.d.ts` from outside the api directory — are
not installed and not configured, and `yarn lint` in `packages/web` is `tsc --noEmit` alone.
`docs/STATUS.md` records why they were deferred (vacuous with one module) and that they must
land with the second one. Until then those boundaries hold by construction and review, not by
a gate.
