---
adr: 13
title: "`congress-wtf` v0: Dagster runs the ingestion triggers, outside the spine's dependency set"
aliases:
  - "ADR-0013"
status: Proposed
date: 2026-10-05
tags:
  - adr
  - ingestion
related:
  - "[[0002-gov-os-monorepo-strangler-fig]]"
  - "[[0004-domain-full-protocol-thin-p0]]"
  - "[[0008-source-archive-cdc]]"
  - "[[0012-layer-vocabulary]]"
refines:
  - "ADR-0002's step sequencing"
---

# ADR-0013 — `congress-wtf` v0: Dagster runs the ingestion triggers, outside the spine's dependency set

**Related:** [[0002-gov-os-monorepo-strangler-fig|ADR-0002]] (strangler-fig sequencing), [[0004-domain-full-protocol-thin-p0|ADR-0004]] (protocol-thin P0), [[0008-source-archive-cdc|ADR-0008]] (the stone layer), [[0012-layer-vocabulary|ADR-0012]] (layer vocabulary)
**Refines:** [[0002-gov-os-monorepo-strangler-fig|ADR-0002]]'s step sequencing

## Context

Owner direction: Dagster is part of the MVP as v0, because **it is what runs the poll and the data
ingestion triggers**.

This appears to collide with `SPEC.md` §1, which is explicit. The exact wording matters:

> *"P0 requires PostgreSQL, Neo4j, the application, and the UI. It must not require an API key, LLM,
> **running Dagster instance**, `catalyst-data` service, OTEL collector, broker, CDC service, object
> store, or live government site **for ordinary seeded operation**."*

The operative qualifier is **"for ordinary seeded operation."** The spec forbids the *spine
depending on* Dagster. It does not forbid Dagster existing in the repository or in the MVP
deployment. A seeded spine must start, serve the graph, and pass its acceptance gate with no Dagster
anywhere — and it will.

## The key realisation: the poll and the seam are separable

ADR-0002 bundled `congress-wtf` into strangler-fig **step 3**, gated behind the spine's frozen
ingestion seam, on the reasoning that designing an ingestion contract against a non-existent spine is
designing against a moving target. That reasoning is still right — **for bronze through gold.**

But **stone capture needs no spine at all.** It writes content-addressed objects plus an observation
manifest. It has no canonical identity, no predicates, no acceptance policy, and no command API to
submit to. Nothing about it is coupled to a contract that has not been designed yet.

So the sequencing splits:

| | Work | Spine coupling |
|---|---|---|
| **v0 — now** | Dagster + ingestion triggers + **stone capture only** | **None** |
| P0 gate | Spine standalone on committed fixtures | unaffected by v0 |
| P1 | bronze → iron → silver assets | reads stone; still no spine coupling |
| P1 | silver → gold submission through the command API | **the seam** — needs it frozen |

ADR-0002's gate was correct but applied too broadly. This ADR narrows it to where it belongs: the
**seam** is gated, the **capture** is not.

## Why v0 now rather than at P1

The urgency is real and independent of the spine's schedule. ADR-0008 established it: **senate.gov's
nine nomination buckets are state, not history.** The file *is* the current state and the set resets
at sine die. Every day without capture is permanently lost and **cannot be backfilled.** Bills can
wait — bulk data makes their history retrievable in eight ZIP requests. The Senate buckets cannot.

Two secondary reasons: ~6–8 weeks of accrual is what answers whether `updateDate` is ever backdated
or non-monotonic (ADR-0008 open item 1 — a watermark past a backdated record skips it permanently),
and the retroactive-amendment rate is what should set reducer quarantine windows from data rather
than intuition.

## Decision

### 1. `packages/congress-wtf` is a Dagster code location, created now

It is a **sibling** of `packages/catalyst-spine`, not a dependency of it. The spine does not import
it, invoke it, or fail without it. Enforced the same way ADR-0002 enforces the `catalyst-data`
boundary: no import across the seam, verified in CI.

### 2. v0 scope is stone capture only — and that makes it small

Because **stone is content-addressed, v0 needs almost none of the medallion IO stack** (ADR-0012 §2).
The four-segment key applies to bronze/iron/silver, which v0 does not produce. What v0 needs:

- **Acquisition assets** — senate.gov's nine nomination buckets (highest urgency), then Congress.gov
  endpoints.
- **A content-addressed writer** — `cas/sha256/<h0h1>/<h2h3>/<hex>[.zst]`, local filesystem in dev,
  MinIO on the cluster, behind one `ArtifactStore` protocol so P1 is a copy and not a migration.
- **An observation record per fetch**, carrying what ADR-0008 §3 requires: full request URL with
  query parameters, retrieval timestamp, HTTP status, response headers, API version, client version,
  pagination position, and the **`(population_scope, window)` completeness pair** — never a boolean,
  because a boolean licenses "missing ⇒ departed" as the default operating mode, which §12.3 and
  §6.2 both forbid.
- **Schedules and sensors** — the triggers. See §4.
- Conditional requests using **`If-Modified-Since`, not `If-None-Match`** — senate.gov serves an ETag
  but does not honour it.

Explicitly **not** in v0: bronze assets, iron, silver, any spine submission, any entity resolution,
any LLM, embeddings, or extraction.

### 3. Porting from `catalyst-data` is selective — three rejects inside the IO subsystem

"Port the IO managers" needs qualifying, because the upstream study found specific defects, each with
a data-loss path:

| Upstream | Verdict | Why |
|---|---|---|
| Four-segment key layout | **adopt** as convention — bronze onward, with the `group` segment **declared** not derived | Sound; the derivation diverges from the declared `group_name` for two of three domains |
| Append-only-never-overwrite discipline | **adopt** | Correct instinct, and it is iron's storage primitive |
| `AppendIOManager`'s dedupe **key** | **reject** | The branch is `if all_events and "id" in all_events[0]`. `Cosponsor` has no `id` field at all, so cosponsor records concatenate unbounded. Worse, `Action.id` excludes `action_code`, `action_time`, `committees`, and `recorded_votes` — so a correction that *adds a recorded vote* hashes identically and first-seen-wins **silently discards the later observation.** Iron keys on `(source_identity, source_version)` with an explicit supersession chain |
| Content-hash skip-write + asset-root manifest | **reject** | The manifest key omits the partition while the guard has no partition filter. A partition whose content matches the previous write — commonly an empty list from a defensive default — is **skipped and its data file never created**; the optional IO manager then reads the missing key as `None` and `value or []` turns it into "nothing exists." **A silent write-skip becomes a vacancy.** Textbook §6.2 violation. Content addressing makes "skip" automatic and safe instead |
| `io_backend.py` dual-backend selector | **reject** | One `ArtifactStore` protocol with two implementations, selected by construction, not an env-var branch inside the writer |
| `"MinIO versioning preserves history"` | **reject as an assumption** | Asserted in two upstream comments and **never enabled** — the only bucket creation is a bare `mc mb`. Immutability is a property of the key layout (ADR-0012 §2), never of a bucket setting |

### 4. Triggers — schedules, sensors, and the loop prohibition

The owner's point is that Dagster's job here is the **trigger layer**. Specifically:

- **Schedules** drive the time-based poll: the senate.gov bucket sweep, and the Congress.gov
  `updateDate` window pull. Cadence from ADR-0008 — roughly nine conditional GETs per hour for the
  buckets, which is well inside the documented rate limit.
- **Sensors** drive work discovered from prior captures — e.g. a new nomination number seen in a
  bucket sweep triggering its detail fetch.
- **All-nine-or-quarantine.** A bucket sweep that cannot retrieve all nine files records a
  completeness shortfall and quarantines, rather than publishing a partial set that would read as
  "these are the nominations." This is the completeness field doing its job at the trigger level.

**The loop prohibition carries over verbatim.** §9.4: *"Operational projection checkpoints do not
increment the authoritative revision, trigger research, or re-enqueue themselves."* So **no ingestion
trigger may be driven by spine projection state.** In v0 this is trivially satisfied — there is no
spine coupling at all — but the constraint must be written down now, because the obvious P1 feature
("re-poll when the graph shows a stale seat") is exactly the circular dependency
`INGESTION_AND_AGENTS.md` §4 forbids. Later triggers subscribe to *selection deltas and event types*,
never to "rerun everything when any node changes."

### 5. The dependency is single-directional, and it is a contract not a code dependency

```text
   congress-wtf  ──────▶  spine
   (stone→silver)  P1:    (gold)
                   typed command API
                          │
   spine  ──X──▶  congress-wtf        never, in either phase
```

**v0: no dependency in either direction.** Stone capture submits nothing. The two packages share
nothing but the repository.

**P1: `congress-wtf` depends on the spine. The spine never depends back.** And critically, that
dependency is on the **API contract**, not on spine code:

- `congress-wtf` generates a client from the spine's **OpenAPI schema** (FastAPI emits it; SPEC
  §11.3 requires schemas generated from the typed models rather than divergent handwritten ones)
  and commits the generated client.
- There is **no shared Python package** between them. No `packages/contracts` middle layer, no path
  dependency.

That last point is deliberate. The shared-leaf-package pattern is exactly what
`../catalyst-llm/packages/catalyst-contracts-core` is, and ADR-0002 §3 refused to adopt it precisely
because a `../../../` path dependency is the coupling `AGENT_PROMPT.md` forbids. Recreating it
*inside* `gov-os` would be the same mistake with a shorter path. A generated client from a published
schema versions cleanly; a shared type package makes every envelope change a two-package release.

#### Enforcement — four checks, not four intentions

1. The spine's test suite runs with `congress-wtf` **uninstalled** (§6 below).
2. A static check: no `import congress_wtf` anywhere under `catalyst_spine`.
3. No shared package may be added between them. A proposed `packages/contracts` is a design
   discussion, not a refactor.
4. `congress-wtf`'s spine client is **generated and committed**, so a drifted contract shows up as a
   diff rather than as a runtime surprise.

#### Three ways the arrow could silently reverse

Named so they are recognisable when proposed:

**(a) "The spine should re-poll when a seat looks stale."** This is the §9.4 loop prohibition —
*"operational projection checkpoints do not… trigger research, or re-enqueue themselves"* — and
`INGESTION_AND_AGENTS.md` §4's circular same-run dependency. The spine emits domain events; a
*scheduler* may subscribe to selection deltas. The spine never calls the pipeline.

**(b) `artifact_ref` resolution — the subtle one.** `EvidenceRecord.artifact_ref` points into stone
(`eco://sha256/<hex>`), which `congress-wtf` owns. If the spine resolved those refs to render
evidence, it would depend on the artifact store — and §1 forbids P0 requiring an object store.

Resolution: **the spine stores the ref and the digest; it does not resolve them for ordinary
operation.** An evidence record is complete and useful without the bytes — it carries the locator,
`observed_on`, and what the source establishes. Resolving a ref is an **optional verification
capability**: when the store is unreachable, the inspector reports *"source artifact not available"*
and keeps working. That is the same "not connected" discipline the spec family requires of every
unimplemented integration (SPEC §13.3's action registry; `INGESTION_AND_AGENTS.md` §1 states it
verbatim), applied to an implemented one that happens to be absent.

**(c) The UI wanting to show the raw response.** Same as (b), and the same answer. Attractive, and it
must stay optional — the moment the evidence inspector cannot render without stone, the spine depends
on the object store.

### 6. The acceptance gate is unaffected, and that is testable

The P0 gate stays: a clean checkout starts PostgreSQL, Neo4j, the API, the projector, and the UI, and
shows a seeded graph. **No Dagster, no API key, no network, no object store.**

Make it a CI check rather than an intention: the gate test runs with `congress-wtf` uninstalled. If
the spine cannot start without it, the boundary has been violated and the build fails.

**Status: still an intention.** The check exists as `make test-spine-isolated` (`Makefile:147`) and
the import contract is enforced (`tests/test_import_contracts.py:47`), but there is no CI pipeline in
this repository at all — so "the build fails" means "a human running `make check` sees it fail"
(`gov_os-720`). The acquisition assets this section's triggers would drive are `gov_os-zq2`; the
all-nine-or-quarantine rule is `gov_os-fz5`.

## Consequences

**Capture starts accruing immediately**, which is the entire point — the senate.gov buckets are
losing state every day they are not captured.

**Two deployables in one repo.** `congress-wtf` needs its own image, its own Dagster code location,
and its own k8s resources under ADR-0006's layout. It also needs the Congress.gov API key, which the
spine does **not** — so the ExternalSecret surface stops being near-empty. That asymmetry should stay
visible: the spine having no credentials is a property worth preserving.

**An object store enters the MVP deployment, but not the spine's dependency set.** §1's prohibition
is on what P0 *requires*; the spine still runs against local fixtures. The MinIO bucket is
`congress-wtf`'s, and ADR-0008's `ArtifactStore` protocol is what keeps the P0 and P1 forms
contract-identical.

**ADR-0002's step list needs amending**, not replacing: step 1 (spine standalone) and v0 stone
capture now run in parallel rather than in sequence. Steps 2–5 are unchanged, and the seam is still
frozen before anything is submitted through it.

**Dagster is a real dependency with a real cost** — a daemon, a webserver, a PostgreSQL instance for
its own run storage. ADR-0004's protocol-thin reasoning applies: this is justified by the irreversible
capture urgency, not by the orchestration being needed yet. If the only thing v0 ever does is poll
nine URLs on a schedule, a cron job would have sufficed; Dagster is chosen because the bronze/iron/
silver assets that follow *are* a lineage problem, and because it is the house pattern with IO,
partition, and backfill conventions already worked out.

## Alternatives considered

**A cron job writing to a directory, as ADR-0008 originally proposed.** Genuinely sufficient for v0's
literal scope and materially cheaper — no daemon, no run storage. Rejected because the capture is the
first stage of a pipeline whose later stages are a real lineage and partition problem, and migrating
a cron job's accrued state into an asset-based system later is work with no payoff. The owner's
instinct that Dagster is "running the poll" is correct about where this ends up.

**Wait for P1, per ADR-0002 as written.** Rejected on the irreversibility argument: senate.gov bucket
state cannot be backfilled, so deferring capture destroys data that no later effort recovers.

**Put Dagster in the spine package so there is one deployable.** Rejected — it would make a running
Dagster instance a spine dependency, violating §1 directly and forfeiting the acceptance gate's
clean-checkout property.

**Resurrect `catalyst-data`'s `congress-data` location instead of writing v0 fresh.** Rejected per
ADR-0002: it is ~4.5 months cold, its pagination treats a short page as exhaustion while the watermark
advances past unretrieved data (§12.3 forbids exactly that), it discards raw responses before any
asset exists, and its default response format changed to XML in April 2026 without the client being
updated. The domain models and retry conventions are worth adapting; the acquisition loop is not.
