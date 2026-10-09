# congress-wtf — architecture

## Five layers, closed, with no default

```mermaid
flowchart LR
  subgraph CW["congress-wtf writes these"]
    stone["stone — built, content-addressed"]
    bronze["bronze — named, not built"]
    iron["iron — reserved; require() refuses it"]
    silver["silver — named, not built"]
  end
  stone -->|"the record boundary and the field set"| bronze
  bronze -->|"which records across responses are the same record"| iron
  iron -->|"the controlled vocabulary, and its version in force"| silver
  silver -->|"canonical institutional identity, and acceptance policy"| cmd["the typed command API"]
  cmd --> gold["gold — rows in the spine database, no storage key"]
```

The vocabulary is a **closed enum** (`src/congress_wtf/layers.py`). A value outside it fails at
construction, and a missing layer raises rather than defaulting. That removes the failure class
documented upstream, where 116 bare string literals with no validation, plus a default to `"raw"`
in two places — one inside a bare `except Exception` — produced an accidental fifth layer with
three live assets silently writing to it.

**Corrected against the code:** ADR-0012 calls the missing layer a *definition-time* hard error.
It is not. The refusal lives in one runtime resolver, `require()`, which raises on `None`, `""`,
`"raw"`, an unknown name, the reserved layer and gold. Nothing inspects an asset definition for a
declared layer — the one asset in this package carries its layer as hand-written
metadata, and no gate would fail if it stopped. So the no-default rule is real wherever a layer is
*resolved*, and a convention wherever one is merely *declared*.

`raw` is not a layer name here, and not merely because it is redundant: upstream has already burned
it as the forgot-your-label bucket, so adopting it would collide semantically with "this asset lost
its metadata".

**`IRON` is present and refused by the resolver** until it is specified: the name exists so the
work cannot be crammed into bronze or silver, and using it fails loudly.

**Corrected against the code:** ADR-0012 and ADR-0014 both say iron is *"rejected at
construction"*, and the enum does not — `Layer("iron")` succeeds, and a value holding it can
be stringified into any key a caller builds by hand. The guard is `require()` raising `LayerError`
with the reservation and ADR-0008 named in the message: a runtime check on every path through it,
not a type-system exclusion. The key builder inherits that refusal because it resolves through
`require()` first, and both halves are tested in `tests/test_layers.py` — the resolver refusal
directly, and the key builder's inheritance of it for iron, gold, `"raw"` and the empty string.

## One assumption per step

Each transition adds exactly one class of assumption — the edge labels above — which makes the
layers an *addressable boundary* rather than a pipeline stage count. The last step **crosses the
command boundary**, which is why gold is not an object-storage prefix at all but rows in the
authoritative database, reached through the typed command API. Any design that gives gold a storage
address has put canonical state outside that boundary.

## Two addressing schemes, and why not one

| Layer | Addressing | Rewritten on recompute? |
| --- | --- | --- |
| stone | content-addressed by digest | **never** — a new body is a new key |
| bronze, iron, silver | a four-segment key: layer / producer / group / asset, plus an optional partition segment | yes, by intent — nothing writes a derived layer yet |
| gold | database rows | content rows append-only; current-state rows updated in place |

Stone's **logs** are the exception inside the exception, and worth naming so a reader does not go
looking for them under `cas/`. `observations/<YYYY-MM-DD>.jsonl` and
`findings/<YYYY-MM-DD>.jsonl` are partitioned by UTC day and addressed by time, not by content —
an observation is a fact about a *moment*, so it has no content identity to key on, and two
observations of identical bytes are deliberately two records. They are plain append-only JSONL and
never compressed: see `README.md` rule 4 for the 8-process measurement that forced that, and
`store._append_line` for the `O_APPEND` argument and its NFS limit.

One scheme would be simpler, but stone's immutability depends on content addressing and the derived
layers' recomputability depends on asset addressing. Both key builders are unit-tested, because
upstream had zero tests on its path layer and four of its documents disagreed with its code. The
tests cover **key construction**, not a write path: the stone store is implemented and exercised in
`tests/test_store.py`, including a corruption case that tampers with a file on disk and asserts the
read raises; the derived layers have no writer, so "rewritten on recompute" is a design rule, not
observed behaviour. An iron key cannot be built at all today.

**Corrected against the code:** gold is not uniformly append-only. The spine's evidence,
assertion, decision, interpretation, fact-version, derivation-premise, domain-event and
command-receipt tables are append-only, enforced by a database trigger refusing UPDATE and DELETE
whichever role connects. `dataset_state`, `entities`, `seats`, `published_facts` and
`published_tenures` are mutable by design: a current pointer is a projection of the append-only
history, so a withdrawal appends a terminal fact version and moves the pointer rather than editing
the record it supersedes. Calling gold "append-only" would tell a reader the pointer tables are
immutable, which they are not.

**The group segment is declared, never derived.** Upstream computed it by splitting the asset name,
which diverged from the declared value for two of three domains and propagated into two documents
and the only test that encoded a key. A declared segment is one line; a derived one is a silent
drift generator.

## Why Dagster is here at all

Stated honestly: for the literal v0 scope — nine URLs on a timer — a cron job would do. It is here
because bronze, iron and silver genuinely are a lineage and partition problem, and migrating a cron
job's accrued state into an asset system later is work with no payoff.

Today: **three assets, two jobs, two schedules — and one of the two schedules runs.**

| | |
| --- | --- |
| `stone_capture_smoke` | Offline. Stores a fixed byte literal and records one observation against it, so a clean checkout is green with no network, no object store and no API key. Driven by `stone_hourly`, which is **STOPPED and has never executed**, permanently. |
| `congress_legislators_stone` | The network half of the live pipeline. Three conditional GETs against `raw.githubusercontent.com`, plus one GitHub-commits lookup per file for `as_of`. Archives content-addressed; writes an observation per attempt that returned something and a finding per attempt that did not. |
| `congress_legislators_snapshot` | The filesystem half. Publishes the acquired bytes as a snapshot directory plus an `intake-manifest.json` in exactly the shape `spine intake` consumes. Touches no network. |

The two live assets are driven by `congress_legislators_daily`, cron `17 11 * * *`, UTC,
`default_status=DefaultScheduleStatus.RUNNING`.

**Daily, and the cadence is a measurement rather than a preference.** `legislators-current.yaml`
changed in **23 of 8,928 hourly slots over 372 days — 0.258%**. `raw.githubusercontent.com` answers
`cache-control: max-age=300`, so polling faster than five minutes asks an edge cache the same
question twice. An hourly schedule would issue 8,760 conditional GETs a year to observe ~23 changes,
for a worst-case staleness improvement of under a day against a source whose own publication
latency — a human opening a pull request — is larger than that.

**The pipeline ENDS at a directory.** Nothing in this package imports, calls or knows about the
spine. ADR-0013 §5 as amended makes the seam a PUBLISHED ARTIFACT: congress-wtf writes bytes plus a
versioned `intake-manifest.json`, the spine PULLS that directory and hash-verifies every declared
digest before an evidence row may cite the bytes, and `spine intake congress-legislators --snapshot
<dir>` is a separate act by a separate operator. The import-linter `independence` contract makes
anything closer unbuildable.

**How `stone_hourly` came to be stopped, and why that history is still here.** This section previously said "one hourly schedule", which a reader
takes as a running one, and that reading was wrong. `stone_hourly.default_status` is
`DefaultScheduleStatus.STOPPED` and Dagster's daemon ticks only schedules whose instigator state is
running, so cron `7 * * * *` has never fired once. Before this correction, a repo-wide grep for
`default_status` returned **zero hits**: the stopped state was an accident of Dagster's default,
nothing in the tree recorded it, nothing started it, and three documents — this file, `README.md`
and the root `Tiltfile` — described a live schedule.

This is the same failure class as a Tilt sync reporting green while writing into a path nothing
serves. A document asserting a capability that has never once executed is worse than no document,
because it is a green signal for work that did not happen.

The remedy was a declared decision rather than a started schedule. `default_status` is now passed
explicitly on BOTH schedules, so a grep for it returns a decision per schedule rather than nothing;
`tests/test_definitions.py` asserts both values, in the source text as well as in the object model.

`stone_hourly` stays stopped **permanently**. The old note said it "should start when it polls
something real" — that condition was met by adding `congress_legislators_daily`, not by starting
this one, because `stone_hourly`'s job materialises the byte-literal asset and an hourly tick would
accrue 8,760 observations a year about bytes that cannot change. It keeps earning its place as the
P0 proof in executable form.

## Fetching, and what now triggers it

`src/congress_wtf/fetch.py` is the acquirer, and it is the only module here that touches the
network. **Corrected:** it is no longer reached only from the CLI and from tests. It is now called
by `congress_wtf.congress_legislators`, which `congress_legislators_stone` runs, which
`congress_legislators_daily` ticks. There are still **no sensors at all**, which is the loop
prohibition (SPEC §9.4) holding: no trigger here is driven by spine projection state.

**Measured conditional-request support, per host, because hosts differ in what they honour:**

| host | serves | honours | recorded as |
| --- | --- | --- | --- |
| `raw.githubusercontent.com` | strong `ETag`; **no `Last-Modified`**; `max-age=300` | `If-None-Match` → 304, zero-byte body. `If-Modified-Since` ignored (200, full body). | `IF_NONE_MATCH` |
| `api.github.com` | weak `ETag`; no `Last-Modified` | `If-None-Match` → 304, zero-byte body — **but the 304 still costs one of the 60 unauthenticated requests/hour/IP** (measured: remaining 58 → 57) | `IF_NONE_MATCH` |
| `clerk.house.gov` | neither validator; `cache-control: no-store` | nothing — a 304 is unobtainable | `NONE` |
| `senate.gov` | `ETag`, not honoured; `Last-Modified` | `If-Modified-Since` only | `IF_MODIFIED_SINCE` |

Its design is driven by one invariant: **ABSENCE MAY ONLY EVER WITHHOLD, NEVER GRANT.** Every
measured failure mode of a government source manifests downstream as *fewer records*, and fewer
records read as absence — as a vote that did not happen or a member who departed. So the acquirer
validates **content** and never status codes (measured: `clerk.house.gov` serves a 65-byte error
page as HTTP 200 `application/xml`, well-formed, for any roll call that does not exist), and every
exit from `fetch()` writes exactly one record:

```mermaid
flowchart TD
  req["conditional GET — ETag / If-Modified-Since, per host"]
  s304{"304?"}
  thr{"403 / 429 / 503?"}
  ok{"200 with a valid body?"}
  obs["observations/&lt;day&gt;.jsonl — an Observation"]
  prior["Observation against the PRIOR digest; no new artifact, no new ref"]
  find["findings/&lt;day&gt;.jsonl — a Finding, effect: withheld"]
  store["store the bytes, mint one eco://sha256/ ref"]
  req --> s304
  s304 -->|yes, and validators cached| prior --> obs
  s304 -->|yes, no cached state| find
  s304 -->|no| thr
  thr -->|yes — retryable throttle, NOT absence| find
  thr -->|no| ok
  ok -->|"empty body, error page, or any other status"| find
  ok -->|yes| store --> obs
```

The two logs are **two directories**, not one file with a record-type field, because the filter is
what gets forgotten: a consumer reading `observations/` that has never heard of findings still
cannot read a failure as a successful poll. A `Finding` carries no `artifact_digest` and no
`artifact_ref` at all, and `put()`, `cas_key()` and `artifact_ref()` each refuse the sha256 of zero
bytes — so a 304 or an empty body cannot be content-addressed into an artifact that would be
indistinguishable from a real, empty document.

## The difference that is not an event

```mermaid
flowchart TD
  diff["a difference between two representations"]
  prod["representation-difference producer, iron layer, published-fact comparison — not implemented"]
  mut["the spine command boundary"]
  noop["no revision, no event"]
  ev["committed domain event in the ordered feed"]
  diff --> prod
  prod -.->|"acceptance and derivation"| mut
  mut -->|"no state change"| noop
  mut -->|"state changed"| ev
```

A difference between two *representations* of a record is a **difference**, not an event. It has no
actor, no policy, and no review. Calling it an event is what would let "the roster changed" render
as "the member left". A representation change becomes a committed domain event only by passing
through acceptance and derivation in the spine.

The companion rule — *a change that moved no published fact emits nothing* — is ADR-0014's G10, and
it is only partly built. In force, one level up from the diff: the spine's command boundary refuses
to emit a domain event on a mutation that reports no state change, and that refusal is a hard error
in the mutation type itself, not a reviewer's habit — though no command body in the spine drafts an
event yet, so the guard is unexercised outside its tests. Absent is the diff the gate names: no
iron layer, no representation-difference producer, nothing that compares two published fact sets to
decide which differences are worth an event. So the measured result ADR-0014 quotes — 20 of 41
roster differences over a 49-day window emitting nothing, because `rank` is not a published fact —
describes the intended behaviour of a component that is not written. Read G10 as design, with one
of its two halves already enforced.
