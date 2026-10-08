# packages/web — the UI shell

The application shell: chrome, platform status, the admin token, and URL space. Domain UI is
**not** here — it lives in a module per package with a UI, mounted by the shell. One module
exists today, `packages/catalyst-spine/web`; `src/modules.ts` is the only file importing it.

## Running it

```
make bootstrap     # once — uv sync --all-packages, then yarn install in this package
cd packages/web && yarn dev
```

`yarn dev` is the bare Vite server. Its API proxy targets `process.env.SPINE_API_URL`, falling
back to `http://spine-api:8000`, the in-cluster Service name `k8s/base/web/deployment.yaml`
sets. Off-cluster, export `SPINE_API_URL` or every status card correctly reports "api
unreachable"; `make dev` (Tilt into k3d), the repository's primary dev loop, supplies it.

`yarn lint` is `tsc --noEmit` — a type check only, not ESLint, and this package has neither an
ESLint dependency nor a config. It covers the module's source as well as the shell's, because
`tsconfig.json`'s `include` names `../catalyst-spine/web/src` explicitly: `tsc --listFiles`
lists all four of the module's files, and a type error injected into the module's
`provenance.ts` (scratch copy) made `tsc --noEmit` exit 2. `make check` invokes it, so a module
type error fails the repository's gate. A *second* module is not covered automatically — it must
be added to `include`, alongside its `tsconfig.json` path mapping and its Vite alias.

## What is here

| Path | Role |
| --- | --- |
| `src/modules.ts` | The module registry — the only file in the repo that imports a module. |
| `src/shell/` | Chrome: layout, status cards, revisions panel, token field — and the token state itself. |
| `src/platform/` | `host.fetch` (which closes over the token), and the platform status reads. |
| `contract/` | The module contract. Types only; `make check` greps `contract/index.ts` for a top-level runtime export. |
| `vite.config.ts` | Dev server, API proxy, and two source aliases — the spine module and the types-only contract. |

The token is React `useState` in `src/shell/Shell.tsx`, passed to `src/platform/host.ts` as a
`getToken` callback. `host.ts` holds no state of its own; it owns the single `fetch` a module is
given, and no `token` field exists anywhere on the contract.

## The two things most likely to surprise you

**Adding a runtime dependency to a module means editing `vite.config.ts`.** `tsconfig.json`'s
`paths` teaches `tsc` where to look; Rollup ignores `paths`. Module source lives outside this
directory, so Rollup resolves its bare imports by Node resolution from the importing file — and
that walk does *not* dead-end: the nearest `node_modules` above `packages/catalyst-spine/web` is
the enclosing catalyst-devspace workspace's, which has react, react-dom and react-router but not
openapi-fetch. So there are two distinct failure modes, both prevented by `resolve.dedupe`: an
unresolved specifier (the `vite.config.ts` comment records "Rollup failed to resolve import"
from omitting openapi-fetch) or — quieter and worse — a second copy of React in the bundle and a
runtime hook error.

So every bare specifier a module imports must appear in `resolve.dedupe` or have an explicit
alias, and must be installed here: `packages/web/package.json` is the repo's only install root.
The module today imports react, react-router, openapi-fetch and the aliased contract; `dedupe`
lists the first three plus react-dom, and `vite build` succeeds. Get it wrong and `yarn lint`
passes while `yarn build` fails — the worst split, because the type-check gate goes green.

**There is no API base URL in the assets.** The dev proxy forwards `/v1` and `/health` to the
spine, so requests are same-origin. Verified by building and grepping the output: neither
`spine-api` nor `:8000` appears in the emitted JS or HTML. Nothing may be baked in either —
`make check` greps `packages/web/src`, `packages/web/contract` and each module's `src` for
`import.meta.env` in any form, the only way a `VITE_`-prefixed variable is read, and Vite
inlines those into built assets. See `ARCHITECTURE.md` on the token.

## What it deliberately does not do

- **No domain data fetching.** The shell reads `/health/ready`, `/health/graph` and
  `/v1/projection-status`. (`/health/live` is declared in `PLATFORM_PATHS` but not polled.)
  Enforcement is narrower than the rule: `make check` greps `packages/web/src` for a
  double-quoted `/v1/` literal other than `/v1/projection-status`, so a single-quoted or
  template-literal domain path would slip past it (confirmed against the Makefile's own
  pipeline on a scratch fixture), and nothing constrains which `/health` paths the shell reads.
  The stronger half is a type, not a grep: `readPlatform` in `src/platform/status.ts` accepts
  only a member of `PLATFORM_PATHS`. That restriction binds `readPlatform` alone, not
  `host.fetch`, which takes any `Request`.
- **No graph canvas** — and neither has the spine module yet. When one exists it belongs there,
  per `docs/adr/0015-modular-frontend-architecture.md`; the module's single route today states
  which SPEC routes it does and does not serve rather than rendering a placeholder graph.
  `src/shell/Shell.tsx` nonetheless prints "Graph canvas available." when the Neo4j probe is
  healthy, which claims more than currently exists.
- **No persistence.** `localStorage`, `sessionStorage`, `document.cookie` and `import.meta.env`
  are grep-guarded by `make check` across the three source trees above, matched on usage so the
  prose explaining the prohibition does not trip the guard. IndexedDB and the Cache API are not
  matched by that pattern; nothing uses them, but that is a fact about the code rather than
  something the gate checks. See `ARCHITECTURE.md`.
