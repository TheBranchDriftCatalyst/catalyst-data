# packages/catalyst-spine/web — architecture

## The module is a function of its host

```ts
(host: ModuleHost) => WebModule
```

That signature is the whole boundary, and `src/index.ts` implements it literally: the default
export is a `WebModuleFactory` returning an object with `id`, `title`, `routes` and
`navigation`.

`ModuleHost` in `packages/web/contract/index.ts` has exactly three members — `fetch`,
`datasetId`, `isDemoDataset`. **There is no `token` field**, so a module cannot read, log, or
persist the admin token; that one is structural, not a convention.

The rest of the boundary is weaker than it looks. Nothing in the build stops this module from
calling the global `fetch`, from reaching into the shell's `src` by relative path, or from
writing an absolute route instead of a mount-relative one. Those hold today because the code
does not do them, not because a tool refuses. See "Directory read permissions" below for what
is enforced and what is only specified.

The shape does make the module unit-testable with a fake host and no browser — but that
property is unexercised: there is no frontend test suite in this repository yet (no vitest
dependency, no `make test-web`, no test file under any `web/src`).

## Provenance is carried, not remembered

The hardest property in this UI is that one screen reads two stores at two revisions, both
labelled, never merged. `src/provenance.ts` encodes it in the type system: `Sourced<T, P>`
pairs data with its provenance and constrains `P` to one of two types whose `store`
discriminant makes them nominally non-interchangeable.

```mermaid
classDiagram
  class Sourced {
    +T data
    +P provenance
  }
  class ProjectionProvenance {
    +projection store
    +number_or_null projection_revision
    +number_or_null authoritative_revision
    +ProjectionState projection_state
    +number_or_null publication_serial
    +string_or_null dataset_epoch
    +string_or_null effective_on
    +boolean truncated
  }
  class CanonicalProvenance {
    +canonical store
    +number_or_null authoritative_revision
    +string_or_null dataset_epoch
  }
  Sourced ..> ProjectionProvenance : P when store is projection
  Sourced ..> CanonicalProvenance : P when store is canonical
```

Checked, not assumed: passing a `Sourced<string, ProjectionProvenance>` where
`Sourced<string, CanonicalProvenance>` is expected fails to compile — TypeScript reports
`TS2345` on the `store` field: the projection literal is not assignable to the canonical one.

The intent is that renderers accept `Sourced<…>` rather than a bare payload, so a component
**cannot display data without having been handed its provenance**. That mechanism is not yet
live: nothing in either tree imports `src/provenance.ts`, and the module's only component
(`src/panels/SpineHome.tsx`) takes a client and a host, not a `Sourced`. The types are
deliberately in place ahead of the first renderer — but until one exists the guarantee is the
type's to give, not one the code is claiming.

`CanonicalProvenance` deliberately has no projection fields. A canonical read's freshness is not
a function of graph lag, and giving it a `projection_revision` would invite exactly the merge
the rule prohibits.

### Absence withholds

`graphLag` returns `null` when either revision is missing, and `provablyCurrent` is true only
when `projection_state === "current"` **and** the lag is exactly `0`. Every unknown collapses
to "may be behind" rather than "up to date", because the opposite default would let an
unreachable projector render as a healthy one. Both revision fields are typed `number | null`,
which is what gives the missing case somewhere to live.

## Directory read permissions

These are ADR-0015 §8's import-graph rules restated for this module — the ADR lists six
(R1–R4, R4's canonical mirror, and R5). **They are not enforced today.** The ADR specifies
`dependency-cruiser` 18.5.0 plus an eslint flat config as the two import-graph layers, and
neither is installed: `packages/web/package.json` lists neither package, no configuration file
for either exists in the repository, and the frontend half of `make check` is `tsc --noEmit`
over the TS graph, three textual grep guards, and a byte-comparison of the generated clients —
no import-graph check at all. `docs/STATUS.md` says the same thing under "Not started": the TS
boundary enforcement is "vacuous until a second web module exists, so it must land in the same
change that creates one". Until then these rules are review-enforced.

```mermaid
flowchart LR
  subgraph Built["Exists in this module"]
    api["src/api/client.ts"]
    schema["src/api/schema.d.ts (generated, types only)"]
    panels["src/panels/"]
    prov["src/provenance.ts"]
    dc["src/data/canonical/reads.ts"]
  end
  subgraph Spec["Named by ADR-0015, not written here"]
    dg["src/data/graph/ (not implemented)"]
    canvas["src/canvas/ (not implemented)"]
  end
  api -->|"the only importer of the schema"| schema
  panels -.->|"may read: canonical only"| dc
  canvas -.->|"may read: projection only"| dg
  prov -.->|"may read either store"| dc
  prov -.->|"may read either store"| dg
```

The solid edge is a fact about the current tree, not a guard: `src/api/client.ts` is the only
file in this module that imports `./schema`. The dashed edges are permissions no tool checks.
Separately, the generated `src/api/schema.d.ts` carries no runtime export — it is a `.d.ts`,
types only, which is a property of the generator.

A correction to how this section used to read. The provenance entry previously said it "is
where a divergence notice is rendered"; that is ADR-0015 §7's intention, but
`src/provenance.ts` contains three type aliases, one state union and two pure predicates, and
renders nothing. Of the directories the ADR names, only `src/data/canonical/` exists — the
graph-reading layer and the canvas are unwritten because no graph endpoint exists to read.

## The client is generated, and the generation is offline

```mermaid
flowchart LR
  code["spine FastAPI app object"]
  doc["packages/catalyst-spine/openapi.json (committed)"]
  mod["packages/catalyst-spine/web/src/api/schema.d.ts (committed)"]
  shell["packages/web/src/platform/api/schema.d.ts (committed)"]
  client["packages/catalyst-spine/web/src/api/client.ts"]
  code -->|"spine openapi: no server, no database"| doc
  doc -->|"openapi-typescript 7.13.0"| mod
  doc -->|"openapi-typescript 7.13.0"| shell
  mod -->|"openapi-fetch 0.17.0 over host.fetch"| client
```

`openapi-typescript` emits types only; `openapi-fetch` is a thin typed wrapper that accepts a
custom fetch of exactly the shape `ModuleHost.fetch` provides, a function from a `Request` to a
promised `Response`, so the two compose with no adapter. Fuller generators were rejected in
ADR-0015's alternatives-considered section: `orval`, `@hey-api/openapi-ts` and
`openapi-generator-cli` all emit their own fetching, caching or service classes, duplicating a
layer the shell owns, and `openapi-generator-cli` additionally needs a JVM in the devshell.

`spine openapi` builds the document from the FastAPI app object without serving it, so
generation never touches a server or a database; running it here reproduced the committed
`packages/catalyst-spine/openapi.json` byte-for-byte, with no backend up. `make check`
enforces that: it regenerates the schema and both TS clients into a temp directory and `cmp`s
them against the committed files, so a drifted contract surfaces as a failing gate rather than
a runtime surprise.

What this module owns: `OWNED_PATHS` in `src/api/client.ts` lists `/v1/seats`,
`/v1/seats/{seat_id}`, `/v1/officials` and `/v1/findings`. The shell keeps `/health/*` and
`/v1/projection-status` under ADR-0015 §7's carve-out. The graph slice, the fact inspector and
the command routes are not implemented in the backend, so they are absent from this list —
naming one would not compile, which is what the `satisfies` clause is for.

## Honesty constraints this module must keep

Inherited verbatim from ADR-0007's "Honesty constraints on the display"
(`docs/adr/0007-spine-as-view-layer.md`). The first three are now exercised by
`src/panels/SpineHome.tsx` and the shapes it renders; none is checked by a gate in the
`Makefile`, and the backend tests in `packages/catalyst-spine/tests/test_canonical_reads.py`
are what actually hold the line on the first one.

- An unresearched seat renders **unknown**, never vacant, and never an invented name.
- A roster observation is labelled a dated observation, not a tenure interval.
- Evidence-backed inference shows its method and support, not a generic "verified" badge.
- Counts and statuses are actual. No invented activity, no synthetic metrics.
- Status is never conveyed by colour alone.

The one honesty rule that *is* gated: `make check` greps both trees for `localStorage`,
`sessionStorage`, `document.cookie` and `import.meta.env` usage and fails on a hit, so the
admin token cannot reach storage or be inlined into a built asset.
