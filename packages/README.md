# packages

The uv workspace is declared in the root `pyproject.toml` (the `tool.uv.workspace` table), and
its two members live here: `packages/catalyst-spine` and `packages/congress-wtf`.
`packages/web` is a separate yarn project, not a uv member, and `packages/oligarchy` holds no
code at all.

All application source lives here; the deployment and tooling surface stays at the root on
purpose (`Makefile`, `Tiltfile`, `compose.yaml`, `k8s`). "Code lives under `packages`" is the
organising principle for application code, not a literal claim about every executable file.

| Package | What it owns | Language |
| --- | --- | --- |
| `packages/catalyst-spine` | Canonical authority: identity, evidence, claims, decisions, derived facts, the command boundary, the HTTP surface, the projector. | Python |
| `packages/congress-wtf` | Source acquisition. At v0 it captures to the stone layer; it never writes canonical tables. | Python |
| `packages/web` | The UI shell. Owns chrome, platform status, and URL space. | TypeScript |
| `packages/catalyst-spine/web` | The spine's UI module, mounted into the shell. | TypeScript |
| `packages/oligarchy` | Far horizon, deliberately unbuilt — two markdown files, no code. | — |

## Who may import whom

```mermaid
flowchart LR
  subgraph PY["Python — no import edge in either direction"]
    cw["congress-wtf"]
    spine["catalyst-spine"]
  end
  subgraph TS["TypeScript — a module never imports the shell"]
    shellapp["packages/web (the shell)"]
    reg["packages/web/src/modules.ts (registry)"]
    mod["packages/catalyst-spine/web/src/index.ts"]
    contract["packages/web/contract"]
  end
  cw -.->|"HTTP, generated client — P1, absent at v0"| spine
  shellapp --> reg
  reg -->|"entry point only"| mod
  reg -.->|"types only, erased at build"| contract
  mod -.->|"types only, erased at build"| contract
```

**`catalyst_spine` and `congress_wtf` never import each other.** ADR-0013 §5 asks for "four
checks, not four intentions", and the repository carries them, plus the one that sees an
indirect path:

- `packages/catalyst-spine/tests/test_no_ingestion_import.py` walks the AST of every spine
  module for a static or dynamic import of `congress_wtf`. It also feeds the detector
  deliberate violations and asserts each is caught — mutation testing showed that on a clean
  tree a blind detector and a working one are indistinguishable.
- An `import-linter` **independence** contract over the whole import graph, so a transitive
  path (spine → helper → `congress_wtf`) fails too. `make check` runs it via `lint-imports`.
- Two cheap tripwires in `make check`: ruff's banned-api rule `TID251` on the module name, and
  a grep over the spine's source. Both catch only the direct form; the AST walk is the one the
  test file itself describes as trustworthy.
- `make test-spine-isolated` builds the spine's wheel into a fresh temp directory, installs
  **only** that into a throwaway environment with congress-wtf absent, and runs the spine's
  tests there — deselecting the `integration` and `repo_tree` markers, since that environment
  has neither a database nor the repository tree.
- The shared-leaf escape route is closed from both ends: `make check` and the test file above
  each assert that a shared contracts directory alongside these packages does not exist.

The seam is an HTTP contract, not a Python one: at P1 congress-wtf generates a client from the
spine's committed OpenAPI schema (`packages/catalyst-spine/openapi.json`) and commits it, so
drift shows up as a diff. **At v0 there is no coupling in either direction** — congress-wtf
captures to stone and submits nothing — so "congress-wtf proposes, the command API decides" is
the designed seam, not running code.

SPEC §9.1's rule that no adapter writes canonical PostgreSQL tables directly — `assertions`,
`published_facts` and `dataset_state` among them — has no gate of its own. It holds by
construction, not by enforcement: the reserved
`packages/catalyst-spine/src/catalyst_spine/adapters` package is empty, so there is no adapter
to misbehave, and congress-wtf's layer vocabulary refuses a `gold` write at construction
(`Layer.GOLD` is absent from its `WRITABLE` set and `require()` raises). When the first adapter
arrives, this becomes an intention again unless a check arrives with it.

**On the TypeScript side** the shell imports a module in exactly one file,
`packages/web/src/modules.ts`, and only through that module's entry point —
`packages/catalyst-spine/web/src/index.ts`, reached by a path alias. A module may not import
the shell, and the spine's module imports nothing but React, react-router, and the types-only
contract directory `packages/web/contract` — `verbatimModuleSyntax` (set in
`packages/web/tsconfig.json`) erases those type imports at build time, so no runtime edge
exists. A `make check` grep asserts that directory declares no runtime export, and a second
grep asserts the shell reaches no `/v1/` path other than its own projection status. "Only the registry imports a
module" is held by the registry's design and by review — there is no grep for it. See
`packages/web/ARCHITECTURE.md`.

## Running things

One task runner, the `Makefile`; no Taskfile. The reason is recorded in `docs/STATUS.md` under
"Task runner", not in an ADR — the Makefile header cites ADR-0002, which argues for one task
runner without recording this choice.

`make help` lists all 22 targets, because every target carries a `##` description and that is
what the help target scans. The `spine` CLI is the real implementation of the **domain**
operations, so for those `make` is a naming layer over it: eight targets (`migrate`,
`seed-validate`, `seed-plan`, `seed`, `project`, `rebuild-graph`, `verify-spine`, `openapi`)
are thin wrappers. The rest — bootstrap, the dev loop, and the test and check gates — drive uv,
yarn, tilt, kubectl and in-line guards directly, so there `make` is the implementation itself.

An unimplemented command exits **non-zero** on purpose, so a target cannot report success for
work that did not happen. Checked by running it: `uv run spine verify` prints a refusal on
stderr naming its milestone and exits 1. Unimplemented commands stay registered rather than
being deleted, so the surface is visible and using it fails loudly.
