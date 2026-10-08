# congress-wtf

Source acquisition. Its charter is to fetch, archive and normalise what official sources say, and
to **propose** — it never writes the spine's canonical tables.

**Corrected against the code:** of those three verbs only *archive* exists today. There is no HTTP
call anywhere under `src/congress_wtf` — `httpx` is a declared dependency and unused — and nothing
normalises, because bronze and silver are unbuilt.

| Module | Role |
| --- | --- |
| `src/congress_wtf/layers.py` | The closed medallion layer vocabulary. |
| `src/congress_wtf/store.py` | The stone layer: content-addressed storage for raw responses. |
| `src/congress_wtf/definitions.py` | Dagster definitions — the trigger layer. |
| `src/congress_wtf/cli.py` | The `wtf` CLI. One command today: `stone-stat`. |

## Current state

A scaffold: one asset, one job, one hourly schedule (cron `7 * * * *`, minute 7 to miss the
top-of-hour herd). Measured here, a `dagster job execute` of the `stone_capture` job ran the stone
path end-to-end with no network, writing one content-addressed object plus one line in a gzipped
per-UTC-day observation log.

The payload is an **inline byte literal in the asset**, not a committed fixture file; the
`fixture://` scheme in the recorded request URL is a label, not a path. And **no automated test
materialises the asset**: the 52 offline tests (`tests/test_store.py`, `tests/test_layers.py`)
exercise the store and the layer vocabulary directly, so the asset's wiring is checked by running
it — the manual `materialize-stone` Tilt resource, or that same `dagster job execute` — not by a
gate.

The live sweep is next. Bronze, iron and silver are **named and not built**: `bronze` and `silver`
exist here only as enum members in `src/congress_wtf/layers.py`, every other mention being prose.
Iron cannot be quietly used before it is specified.

**Corrected:** iron is not rejected "at construction" — `Layer("iron")` succeeds. The refusal lives
in the runtime resolver `require()`, which raises `LayerError` naming ADR-0008, and therefore in
`medallion_key()`, which resolves through it. So the guard holds wherever a layer is *resolved* and
is a convention wherever one is merely *declared*: the one asset here carries its layer as
hand-written metadata, and no gate would fail if it stopped.

## The boundary to the spine

**This package and the spine never import each other.**

**Corrected: six mechanisms guard that today, not three — and only one of the six is symmetric.**

Both directions:

- The import-linter `independence` contract over `catalyst_spine` and `congress_wtf`, declared in
  `pyproject.toml` and run by `make check`. It operates on the whole import graph, so it catches the
  indirect path a grep cannot see, and it is the **only** guard that also forbids *this* package
  importing the spine. Measured: 6 contracts kept, 0 broken.

Spine → here only:

- Ruff's `banned-api` ban on `congress_wtf`, declared repo-wide with this package's own tree exempt
  from TID251 (a package importing itself says nothing about the direction of the arrow). Checked by
  feeding `import congress_wtf` to ruff on a spine path: TID251 fires with the ADR-0013 §5 message.
- The AST walk in `packages/catalyst-spine/tests/test_no_ingestion_import.py`, over every spine
  module. It also proves its own detector fires — seven static spellings (aliased,
  nested-in-function, `TYPE_CHECKING`-guarded among them) and four dynamic ones (`import_module`,
  `__import__`) — and stays silent on eight near-misses, including `congress_wtf_client`, the
  sanctioned seam. A detector only ever run against a clean tree is indistinguishable from one that
  detects nothing.
- A manifest check in the same module: the spine's `pyproject.toml` declares no congress-wtf
  dependency, in `dependencies` or in an extra. An AST check proves nothing imports it today; a
  dependency declaration is how it would become importable tomorrow.
- A grep tripwire in `make check` over the spine's source tree. Its counterpart test calls this the
  cheap pre-commit check: grep cannot distinguish an import from a comment naming the prohibition,
  and this repository's source is full of the latter.
- `make test-spine-isolated`: a wheel built to a fresh temp directory, installed into an
  `--isolated --no-project` environment, and the spine's suite run there. Measured: 597 passed,
  128 deselected — the deselection is the `integration` and `repo_tree` markers, so this proves the
  **import boundary**, not that every spine test runs without databases.

Both `make check` and that same test module also fail if a shared contracts package appears between
the two — ADR-0013 §5's third check, guarding the route *around* a direct import rather than the
import itself.

The seam is the typed command API: this package proposes candidate evidence, the spine accepts.
Nothing here writes assertions, published facts, or dataset state, and nothing here could today —
the package declares no database driver and no spine client, and `require()` refuses `gold`
outright with SPEC §12.3 in the message.

## Three rules the store exists to enforce

1. **The key is the content hash.** An unchanged re-fetch is a new *observation* of an existing
   artifact, not a second artifact — so storage grows with change rather than poll frequency, and
   "unchanged for six weeks" becomes a recorded fact rather than an absence. The mechanism is
   `put()` returning the existing digest without touching the file, pinned by an idempotence test
   and an mtime test, because "same bytes afterwards" would pass either way.
2. **Digest the decoded representation, not the wire bytes.** A wire-byte digest varies with the
   content encoding and whatever cache sits in front, so it is not stable across fetches that
   returned identical content. **This is a contract on the caller, not something the store can
   check:** `put()` digests exactly the bytes it is handed. The test pins that the key is the digest
   of the plaintext and *not* of the zstd frame on disk. Nothing here fetches, so nothing here
   decodes an HTTP response yet.
3. **Immutability is a property of the key layout**, never of a bucket setting: `put()` skips a key
   that already exists, and a new body is a new key. It is not a WORM store — nothing stops a
   process with filesystem access from overwriting an object — which is exactly why `get()`
   re-digests what it read and raises `stone corruption` rather than returning unverified bytes.
   ADR-0008 and `src/congress_wtf/store.py` record the upstream failure this replaces:
   `catalyst-data` asserting in two comments that MinIO versioning preserved history, and never
   enabling it. That repository is not in this tree, so the attribution rests on the ADR's
   authority rather than on independent checking.

## The loop prohibition

No trigger here may ever be driven by spine projection state. Today's only trigger is a cron
`ScheduleDefinition` — there are no sensors, and no spine coupling at all.

**Nothing mechanically enforces this rule.** The import-linter contract would stop a Python import
of the spine; it would not stop a future sensor reading projection state over HTTP, and `httpx` is
already a declared dependency. So the obvious next feature ("re-poll when the graph shows a stale
seat") is prevented by review, not by a gate — and it is exactly the circular dependency
ADR-0013 §5(a) names, which SPEC §9.4 forbids when it says operational projection checkpoints must
not trigger research or re-enqueue themselves. Later triggers subscribe to selection deltas and
event types, never to "rerun when any node changes".

See `ARCHITECTURE.md` for the layer model and its addressing.
