# congress-wtf

Source acquisition. Its charter is to fetch, archive and normalise what official sources say, and
to **propose** — it never writes the spine's canonical tables.

**Corrected against the code:** of those three verbs *archive* and *fetch* exist today; nothing
normalises, because bronze and silver are unbuilt. Fetching **is now invoked on a schedule** —
`congress_legislators_daily`, RUNNING, cron `17 11 * * *` UTC. The two previous corrections on this
line, kept because the drift they record is the point: the first said there was no HTTP call
anywhere in the package (true before `fetch.py` existed); the second said nothing invoked it on a
schedule (true until `congress_legislators_daily` landed).

| Module | Role |
| --- | --- |
| `src/congress_wtf/layers.py` | The closed medallion layer vocabulary. |
| `src/congress_wtf/store.py` | The stone layer: content-addressed storage, the observation log, and the finding log. |
| `src/congress_wtf/fetch.py` | The acquirer — the only thing here that touches the network. Conditional requests, content validation, per-host politeness. |
| `src/congress_wtf/congress_legislators.py` | The one wired source: the three `unitedstates/congress-legislators` URLs, the `as_of` lookup, and the snapshot/`intake-manifest.json` publisher. |
| `src/congress_wtf/definitions.py` | Dagster definitions — the trigger layer. |
| `src/congress_wtf/cli.py` | The `wtf` CLI. One command today: `stone-stat`. |

## Current state

**Three assets, two jobs, two schedules; one schedule runs.**

```
stone_capture_smoke                                 offline, byte literal, stone_hourly STOPPED
congress_legislators_stone  ──▶  congress_legislators_snapshot    congress_legislators_daily RUNNING
```

MEASURED on 2026-10-09, `dagster job execute -j congress_legislators_intake` against the live URLs:

- 6 requests, 6 observations, **0 findings** — three GitHub-commits lookups for `as_of` and three
  conditional GETs for the content;
- 5 content-addressed artifacts: the three YAML files (zstd, all above the 4KB threshold) and two
  distinct commits responses — the committees and membership lookups returned byte-identical bodies
  because one commit touched both files, so the store deduped them to one artifact;
- a snapshot directory `a49ded5101f83715/` plus a `current` symlink, holding the three files and an
  `intake-manifest.json`;
- `spine intake congress-legislators --snapshot <dir> --dry-run` reported **761 entities, 4,076
  observations, 4,656 source records and the same 2 `empty_roster` findings** as the committed
  hand-made seed — identical shape, with real `as_of` values where the seed had `null`.
- A **second** execution: 6 more observations, all `304`, each referencing the prior artifact;
  **0 new artifacts, 0 new snapshot directories**, and the manifest's `retrieved_at` untouched.

### The schedule does run — one of them

**Corrected, twice, and both corrections are kept because the drift is the point.**

`stone_hourly.default_status` is `DefaultScheduleStatus.STOPPED` and the schedule has never once
fired. This file, `ARCHITECTURE.md` and the root `Tiltfile` once all described it as live; before
the first correction a repo-wide grep for `default_status` returned **zero hits**, so the stopped
state was an accident of Dagster's default that nothing in the tree recorded.

It stays stopped **permanently**. Its job materialises `stone_capture_smoke`, whose payload is an
inline byte literal, so an hourly tick would accrue 8,760 observations a year about bytes that
cannot change. The earlier note said it "should start when it polls something real" — that condition
was met by adding a second schedule, not by starting this one.

`congress_legislators_daily` is `DefaultScheduleStatus.RUNNING`, cron `17 11 * * *`,
`execution_timezone="UTC"`. **Daily and not hourly, from measurements:** upstream changed in 23 of
8,928 hourly slots over 372 days (0.258%); `raw.githubusercontent.com` answers
`cache-control: max-age=300`, so sub-five-minute polling asks an edge cache the same question twice.
Both schedules pass `default_status` explicitly, so the grep now returns a decision per schedule,
and `tests/test_definitions.py` asserts both — in the object model and in the source text.

### The seam to the spine is a directory, not a call

`congress_legislators_snapshot` writes `<GOVOS_SNAPSHOT_ROOT>/congress-legislators/<id>/` containing
the bytes and an `intake-manifest.json` in exactly the shape
`catalyst_spine.infrastructure.intake.snapshot` consumes, then repoints a `current` symlink with
`os.replace`. **Nothing here calls the spine.** ADR-0013 §5 as amended makes the seam a PUBLISHED
ARTIFACT that the spine pulls and hash-verifies; the import-linter `independence` contract makes
anything closer unbuildable in either direction.

`<id>` is a digest over every `(source_key, content_sha256, as_of)` triple, so a day on which
upstream did not change resolves to the directory that is already there and writes nothing — which
is what keeps a 0.258%-change-rate source from accruing 1.4MB a day.

### What is and is not covered by a gate

The smoke asset's payload is an **inline byte literal in the asset**, not a committed fixture file;
the `fixture://` scheme in the recorded request URL is a label, not a path. No automated test
*materialises* either Dagster asset, but `tests/test_definitions.py` calls
`Definitions.validate_loadable`, so the code location failing to import — the PEP 563 failure mode
documented at the top of `definitions.py` — is a gate rather than something noticed in the UI.

The live pipeline's logic IS covered end to end, offline: `tests/test_congress_legislators.py`
drives acquire → store → publish through `httpx.MockTransport` over committed byte-exact prefixes of
the three real files, and `tests/conftest.py` patches `socket.socket.connect` to raise so the whole
congress-wtf suite is offline by construction rather than by convention.

The one figure that is NOT checkable from the wheel is the record counts against the full files —
49 / 3,895 / 539. `test_the_record_counters_reproduce_the_hand_written_seed_manifest` is marked
`repo_tree` and recomputes all of them, plus every number in the three population-scope sentences,
from the committed seed bytes and compares them to the hand-written seed manifest.

Bronze, iron and silver are **named and not built**: `bronze` and `silver` exist here only as enum
members in `src/congress_wtf/layers.py`, every other mention being prose. Iron cannot be quietly
used before it is specified.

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
  importing the spine. Measured: **9 contracts kept, 0 broken** — the total grows as spine-side
  contracts are added, so the number to check is that the `independence` contract is among the
  kept ones, not that the total is any particular value.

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

## Five rules the store exists to enforce

1. **The key is the content hash.** An unchanged re-fetch is a new *observation* of an existing
   artifact, not a second artifact — so storage grows with change rather than poll frequency, and
   "unchanged for six weeks" becomes a recorded fact rather than an absence. The mechanism is
   `put()` returning the existing digest without touching the file, pinned by an idempotence test
   and an mtime test, because "same bytes afterwards" would pass either way.
2. **Digest the decoded representation, not the wire bytes.** A wire-byte digest varies with the
   content encoding and whatever cache sits in front, so it is not stable across fetches that
   returned identical content. **This is a contract on the caller, not something the store can
   check:** `put()` digests exactly the bytes it is handed. The test pins that the key is the digest
   of the plaintext and *not* of the zstd frame on disk. **Corrected:** this used to end "nothing
   here fetches, so nothing here decodes an HTTP response yet". `fetch.py` now does, and it honours
   the rule by digesting `httpx.Response.content` — which httpx has already un-gzipped — rather than
   the wire bytes.
3. **Immutability is a property of the key layout**, never of a bucket setting: `put()` skips a key
   that already exists, and a new body is a new key. It is not a WORM store — nothing stops a
   process with filesystem access from overwriting an object — which is exactly why `get()`
   re-digests what it read and raises `stone corruption` rather than returning unverified bytes.
   ADR-0008 and `src/congress_wtf/store.py` record the upstream failure this replaces:
   `catalyst-data` asserting in two comments that MinIO versioning preserved history, and never
   enabling it. That repository is not in this tree, so the attribution rests on the ADR's
   authority rather than on independent checking.
4. **The observation log is plain append-only JSONL, never compressed.** It was one gzipped file per
   UTC day. MEASURED, 8 processes × 50 appends to one day's log: gzip lost **0 of 400** records — a
   full read raised `Error -3 while decompressing data: invalid block type` in 4 of 4 trials,
   because each `gzip.open(..., "at")` writes a new gzip *member* and interleaved members destroy
   the stream rather than one line. Plain JSONL with `O_APPEND` and one `write(2)` per record
   recovered **400 of 400**, 4 of 4 trials. This matters more than it looks: content addressing
   dedupes the artifact bytes, so the observation log is the thing that actually *accrues* —
   measured, `legislators-current.yaml` changed in 23 of 8,928 hourly slots over 372 days (0.258%),
   so hourly polling yields ~23 artifacts a year against ~8,760 observations. Measured cost of the
   plain form: 673 bytes a record, so 5.6 MiB/year for one URL polled hourly and 50.6 MiB/year for
   ADR-0008's nine-URL sweep. `O_APPEND` atomicity is a **local-filesystem** guarantee and does not
   hold on NFS; that limit is recorded in the code rather than left to be discovered.
5. **A retrieval failure is a `Finding` in `findings/`, never an `Observation` in `observations/`.**
   Two directories, not one log with a type field, because the type filter is the thing that gets
   forgotten: a consumer that reads `observations/` and has never heard of findings still cannot
   read a failure as a successful poll. A `Finding` carries no `artifact_digest` and no
   `artifact_ref` at all — there is no content to address — and `put()`, `cas_key()` and
   `artifact_ref()` all refuse the sha256 of zero bytes, so `eco://sha256/e3b0c442...` cannot be
   minted over a 304 or an empty body.

## Fetching, and what "absence" is allowed to mean

`src/congress_wtf/fetch.py` exists to make four measured failures impossible rather than unlikely.
All four fail in the same direction — **fewer records, which downstream reads as absence.**

The governing invariant is **ABSENCE MAY ONLY EVER WITHHOLD, NEVER GRANT.**

- **A 200 is not evidence.** Measured 2026-10-08, `https://clerk.house.gov/evs/2025/roll700.xml`
  returns **HTTP 200**, `content-type: application/xml`, and 65 bytes of
  `<xml>Error sanitizing file "roll700.xml". Please try again.</xml>`. `roll999.xml` returns the
  identical body, so it is the generic answer for any roll that does not exist. The status, the
  content type and XML well-formedness all say "success"; only checking the body for the document's
  root element (`<rollcall-vote`) says otherwise. Both bodies are committed as fixtures.
- **A failure writes a finding, never a quiet observation.** Every exit from `fetch()` writes
  exactly one record. `FetchResult` has three outcomes and the `WITHHELD` one is structurally
  incapable of carrying an observation or a content ref — enforced in `__post_init__`, so it is a
  rule a future author cannot forget rather than a comment they can.
- **Concurrency manufactures absence.** senate.gov 403s under load; a 6-worker scan reported 71 of
  659 votes missing when all 71 existed. Politeness is therefore a per-host *policy* with a declared
  worker ceiling (`permitted_workers()`), and a 403 is classified as a retryable throttle rather
  than as a missing record. For a sweep, `scan_is_complete()` returns False if any single fetch was
  withheld — 588 successes do not entitle a scan to report the rest as absent.
- **A non-response mints nothing.** A 304 records an observation against the *prior* artifact's
  digest, which is what turns "unchanged for six weeks" into a fact; it creates no artifact and
  reports no minted ref. A 304 with no cached validator state is withheld instead, because there is
  no prior artifact for "unchanged" to reference.

**How a retrieval failure is distinguished from "no record exists", concretely:** a failure appears
as a line in `findings/<day>.jsonl` with `"effect":"withheld"`, a closed `kind`, a `retryable` flag
and a bounded `body_excerpt` of what actually arrived — and **no line at all** in
`observations/<day>.jsonl`. "No record exists" is not something this package ever asserts; even a
404 is withheld, because a web server's reply does not entitle an acquirer to conclude a vote never
happened. `wtf stone-stat` reports both logs side by side for the same reason.

Conditional requests are per host, because hosts differ: `raw.githubusercontent.com` serves a strong
ETag and honours it (a real 304 is committed as a fixture); senate.gov serves an ETag it does not
honour, so only `If-Modified-Since` goes out; and `clerk.house.gov` — measured — serves neither
validator and sets `cache-control: no-store`, so no conditional request to it can ever produce a
304. **No test here touches the network**; every path above runs against committed fixtures through
`httpx.MockTransport`. See `tests/fixtures/PROVENANCE.md`, which labels the two necessarily
synthetic responses (a 403 and a connection error) and says why they could not be captured.

## The loop prohibition

No trigger here may ever be driven by spine projection state. Today's only trigger is a cron
`ScheduleDefinition` — there are no sensors, and no spine coupling at all.

**Nothing mechanically enforces this rule.** The import-linter contract would stop a Python import
of the spine; it would not stop a future sensor reading projection state over HTTP, and `httpx` is
now genuinely imported and wrapped in a working acquirer — so the distance from here to a violation
is shorter than it was. `tests/test_definitions.py` asserts there are no sensors at all, which is
the cheapest true statement about the rule rather than enforcement of it: it fails the moment a
sensor appears, which is when a human has to decide whether the subscription is to selection deltas
and event types (allowed) or to "rerun when any node changes" (forbidden). So the obvious next feature ("re-poll when the graph shows a stale
seat") is prevented by review, not by a gate — and it is exactly the circular dependency
ADR-0013 §5(a) names, which SPEC §9.4 forbids when it says operational projection checkpoints must
not trigger research or re-enqueue themselves. Later triggers subscribe to selection deltas and
event types, never to "rerun when any node changes".

See `ARCHITECTURE.md` for the layer model and its addressing.
