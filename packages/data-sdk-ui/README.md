# @thebranchdriftcatalyst/data-sdk-ui

Mountable React views for the catalyst-data API. **The API origin is injected.**

`catalyst-data-ui` works, but it cannot be mounted by another app: its
`src/api/client.ts` hardcodes `/viewer/api`, and 13 further files under
`src/` call `fetch("/viewer/api/...")` directly, bypassing the client
entirely. This package carries the two things that blocker needs — an
injectable origin and a test framework — so portfoliarr, research-desk
and catalyst-data can each mount the same components against their own
API prefix.

Views **move** here over time; they are not rewritten.

## Usage

```tsx
import { DataSdkProvider, ActiveGtBadge } from "@thebranchdriftcatalyst/data-sdk-ui";
import "@thebranchdriftcatalyst/data-sdk-ui/styles.css";

<QueryClientProvider client={queryClient}>
  <DataSdkProvider baseUrl="/data-sdk">
    <ActiveGtBadge />
  </DataSdkProvider>
</QueryClientProvider>;
```

`baseUrl` may be root-relative (`/data-sdk`, `/viewer/api`) or absolute
(`https://portfoliarr.talos00/data-sdk`). A host that already builds a
client for non-React code can pass it instead: `<DataSdkProvider
client={client}>`.

There is **no default `baseUrl`.** Omitting it throws at construction
rather than falling back to `/viewer/api` — a silent fallback is how the
original client became unmountable.

## How the seam is enforced

Three layers, all under `yarn test`:

1. **Per-endpoint assertions.** A table in `src/api/client.test.ts` drives
   every endpoint on the surface against three different bases and asserts
   the exact URL. Adding an endpoint without a row leaves it unproven.
2. **A source guard.** A unit test cannot catch a file that never goes
   near the client — which was the original failure mode. One test reads
   every `.ts`/`.tsx` under `src/` and fails on a bare `fetch("/...")`, a
   hardcoded `/viewer/api` literal, or an `import.meta.env` read.
3. **Injectable `fetch`.** The client takes its `fetch` by constructor, so
   tests assert on the URL with no network and no global patching.

## Boundary: what belongs here and what belongs to the host

`client.bench.*` and `client.s3.*` are genuine data-platform capabilities
— any host that mounts this package serves them under its prefix.

`client.host.*` is **provisional.** It carries the paths
`catalyst-data-ui`'s client reached that look host-specific: `/domains`,
`/<domain>/documents`, `/<domain>/bills`, `/media/documents/...`,
`/docs/<id>/text`. These describe what the catalyst-data host app happens
to serve, not a capability every mount point has — portfoliarr has no
congress bills, research-desk has no media-ingest diarization. They are
typed generically (the caller names the row shape) because the SDK does
not own those schemas, and nothing in `src/components` depends on them.
Whether they become per-domain plugin entrypoints or stay with the host
app is an open decision. See `src/api/host.ts`.

## Packaging decision: standalone, not a new workspace root

This package has its own `package.json` and `yarn.lock` and does **not**
introduce a workspace root in `catalyst-data`.

`catalyst-data` has no JS workspace of its own, but it is not
dependency-isolated either: the devspace root
(`/Users/panda/catalyst-devspace/package.json`, `yarn@1.22.22`) already
lists `workspace/catalyst-data/packages/catalyst-data-ui` in its
`workspaces` array, and that is where `catalyst-data-ui`'s dependencies
actually resolve from. Adding a second workspace root at
`packages/` or at the `catalyst-data` repo root would nest one yarn-1
workspace inside another, which yarn 1 does not support — and the package
it would break first is the working one.

If dependency sharing between the two packages becomes worth it, the
one-line change is to add this path to the **devspace root** workspaces
array alongside its sibling:

```jsonc
"workspace/catalyst-data/packages/data-sdk-ui",
```

That is deliberately left to a human: it re-resolves the whole devspace
lockfile, which would change `catalyst-data-ui`'s installed versions.

### Known hazard in the sibling package (not fixed here)

`packages/catalyst-data-ui` contains **both** `package-lock.json` and
`yarn.lock`. npm and yarn resolve differently, so whichever tool a given
machine or CI job reaches for decides the dependency tree. This predates
this package and resolving it could break a working app; it is reported,
not touched. Relatedly, `catalyst-data-ui` declares `vite: ^6.0.0` but
resolves the devspace root's hoisted **7.1.9** — so it already builds on
Vite 7, and this package pinning `^7.1.9` matches reality rather than
diverging from it.

## Stack

Vite 7 · Vitest 4 (jsdom + Testing Library) · Tailwind 4 via
`@tailwindcss/vite` · React 19 · TypeScript 5.7.

Tailwind fails _silently_ when its sources are misconfigured — the build
goes green and ships an empty stylesheet. `src/styles.css` therefore uses
`@import "tailwindcss" source(none)` plus an explicit `@source`, and
`yarn build` should produce a `dist/styles.css` containing real utility
rules (arbitrary values like `min-w-[200px]` and `data-[state=open]`
variants are the useful things to grep for).

## Scripts

| Command           | What it does                                  |
| ----------------- | --------------------------------------------- |
| `yarn test`       | Vitest, single run                            |
| `yarn test:watch` | Vitest, watch mode                            |
| `yarn typecheck`  | `tsc` over `src`                              |
| `yarn build`      | Vite library build + `.d.ts` emit into `dist` |
