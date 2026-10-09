# platform

The shell's own surface: the admin token, the one fetch handed to modules, and the status reads
that belong to the deployment rather than to the domain.

| File | Role |
| --- | --- |
| `host.ts` | Builds `ModuleHost` — the token closure, the 10s request timeout, the dataset identity. |
| `status.ts` | Schema-derived response types and one read helper for `/health/live`, `/health/ready`, `/health/graph`, `/v1/projection-status`. The shell polls three of them on a 5s loop; nothing reads `/health/live` today. |
| `api/schema.d.ts` | Generated from the committed OpenAPI document. Do not edit. |

## Why this layer owns exactly four paths

ADR-0015 §7 carves out `/health/*` and `/v1/projection-status` for the shell, because those are
the deployment's own status surface; every other `/v1/` path belongs to a module. Four is the
count today because the spine serves exactly four endpoints — a fifth health path would have to
be named in `PLATFORM_PATHS`.

Two guards hold the carve-out, and their reach differs:

- A grep in `make check` fails on a `/v1/` string literal under `packages/web/src` other than
  `/v1/projection-status` (`schema.d.ts` excluded, as it is generated from the whole spine
  schema). It matches the **double-quoted** form only, and this repo has no eslint or prettier
  configuration forcing that quote style, so a single-quoted or template-literal path passes
  it. That is why the Makefile calls the type below the real enforcement.
- `readPlatform`'s signature, which accepts only a member of `PLATFORM_PATHS`. That array is
  declared `satisfies readonly (keyof paths)[]`, so a typo or a removed endpoint is a **type
  error** — TS2322, confirmed by compiling a deliberately misspelled copy — not a 404 found
  later in a browser. `make check` runs `tsc --noEmit` over this package, so it is a gate, not
  just an editor hint.

What the compiler does *not* check is the pairing: `readPlatform` takes the response type as a
second, unconstrained type parameter from the caller, so reading `/health/ready` as a
`GraphResponse` type-checks. The path is verified against the schema; matching the right
response type to it remains a call-site convention.

## Three states, not two

`Read<T>` is a two-member union: the payload, or `Unreachable`. The third state is the `null`
the shell holds before the first read returns — `Read<T> | null` is what the chrome stores and
what `isUnreachable` accepts — so a read that has not happened, a read that failed, and a read
that succeeded while reporting a dependency down remain three different things, each rendered
differently. Collapsing the first two into "down" told an operator to investigate the database
when the API was the problem. A probe reports; it does not raise: a non-2xx becomes
`Unreachable` carrying the status rather than a thrown error, the same rule the spine's own
Neo4j and PostgreSQL probes follow.

The pending state is *rendered* as pending ("Not yet probed."), not withheld: the status cards
appear immediately with a pending glyph.

## The token

React state in the shell — `packages/web/src/shell/Shell.tsx`, with a ref alongside it so the
current value is readable — passed here as a `getToken` callback rather than a captured string,
so entering or clearing it does not require rebuilding every module's host. It reaches the
network only through the closure in `createModuleFetch`: the only `Authorization` header set
anywhere in the shell's or the module's source, and the only call to the global `fetch`, are
both in `host.ts`. Nothing here writes it anywhere — see `packages/web/ARCHITECTURE.md` for the
four prohibited mechanisms and why the build-time one is the dangerous one.
