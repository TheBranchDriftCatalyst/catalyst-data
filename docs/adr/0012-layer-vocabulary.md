---
adr: 12
title: "Layer vocabulary, addressing, and the upstream mapping"
aliases:
  - "ADR-0012"
status: Proposed
date: 2026-10-05
tags:
  - adr
  - ingestion
  - semantics
related:
  - "[[0008-source-archive-cdc]]"
  - "[[0002-gov-os-monorepo-strangler-fig]]"
  - "[[0013-congress-wtf-v0-dagster-ingestion]]"
supersedes:
  - "the layer fragments in ADR-0008 §2 and in docs/integration-discovery.md §3.2"
---

# ADR-0012 — Layer vocabulary, addressing, and the upstream mapping

**Related:** [[0008-source-archive-cdc|ADR-0008]] (the layers), [[0002-gov-os-monorepo-strangler-fig|ADR-0002]] (upstream dispositions), [[0013-congress-wtf-v0-dagster-ingestion|ADR-0013]] (`congress-wtf` v0)
**Supersedes as the citable authority:** the layer fragments in [[0008-source-archive-cdc|ADR-0008]] §2 and in
`docs/integration-discovery.md` §3.2

## Context

The layer model is now load-bearing for two packages' addressing, and three documents already carry
fragments of it. That is exactly how `catalyst-data` ended up with `PROJECTION_LAYERS.md` and
`pipeline-lineage.md` disagreeing with each other *and* with the code — and how ADR-0008 briefly
stated its own ladder two different ways.

This ADR is the single citable authority for layer names, addressing, and ownership.

What the upstream study verified, and what it implies:

- `catalyst-data`'s layer vocabulary is **116 bare string literals** with no enum, no constant, and
  no validation. A typo silently produces a new top-level prefix in the bucket.
- `"raw"` is an **accidental fifth layer**, created by a silent default in two places — one inside a
  bare `except Exception`. Three live assets have no layer metadata and therefore write under `raw/`.
- The vocabulary is not internally consistent: `bill_chunks` declares `silver` while `media_chunks`
  declares `gold` for the same conceptual step.

So there is no consistent upstream vocabulary to be consistent *with*. gov-os defines its own,
closed, and maps to theirs once.

## Decision

### 1. A closed enum, with a missing layer as a hard error

```python
class Layer(StrEnum):
    STONE = "stone"
    BRONZE = "bronze"
    IRON = "iron"
    SILVER = "silver"
    GOLD = "gold"
```

- **Closed.** Not a free `str`. A value outside the enum fails at construction.
- **A missing layer is a definition-time hard error**, never a default. This is the single most
  important line in this ADR: upstream's defaulting-to-`raw` is the mechanism that produced an
  accidental layer and three assets silently writing to it.
- **`IRON` is present but rejected at construction** until ADR-0008's reservation is resolved. The
  name exists so the work cannot be crammed into bronze or silver; attempting to *use* it before it
  is specified fails loudly.
- **`raw` is explicitly not a layer name**, and not merely because it is redundant: upstream has
  already burned it as the *forgot-your-label* bucket, so adopting it would collide semantically
  with "this asset lost its metadata."

### 2. Two addressing schemes, and which layer uses which

| Layer | Addressing | Rewritten on recompute? |
|---|---|---|
| **stone** | content-addressed: `cas/sha256/<h0h1>/<h2h3>/<hex>[.zst]`, referenced as `eco://sha256/<hex>` | **Never.** A new body is a new key |
| bronze, iron, silver | four-segment medallion key: `{layer}/{producer}/{group}/{asset}[/{partition}]` | Yes |
| **gold** | **PostgreSQL rows.** Not an artifact prefix at all | n/a — append-only records |

This split is the point, and it is not arbitrary. Stone is keyed by *what the bytes are*, so
immutability is a property of the **key layout** rather than of a bucket setting — which matters
because upstream asserts "MinIO versioning preserves history" in two comments and **never enables
it**. Derived layers are keyed by *which asset produced them*, so recomputation overwrites in place,
which is correct for something regenerable from stone.

**Gold is not a prefix.** It is rows in the authoritative database, reached through the typed command
API. Any design that gives gold an object-storage address has put canonical state outside the command
boundary, which §12.3 forbids.

### 3. The four-segment key, with one upstream defect fixed

```text
{layer}/{producer}/{group}/{asset}[/{partition}]
bronze/congress_wtf/bills/bill_records/119-hr-1234/data.jsonl
```

**The `group` segment must be declared, never derived.** Upstream computes it as
`asset_name.split("_")[0]`, which diverges from the declared `group_name` for two of three domains
and has already propagated into two documents and the only test that encodes a medallion key. A
declared segment is one line; a derived one is a silent drift generator.

Adopt upstream's **fail-loud-on-unresolvable-component** discipline with it, including naming the
incident in the error message — their `path_builder.py` carries a comment recording a P0 where
`gold/default/media/…` versus `gold/media_ingest/media/…` produced "zero entities for days." Also
adopt the mechanism that prevents it: a producer declares its own identity **in code** at package
import, not in a deployment manifest.

### 4. Ownership and the command boundary

```text
stone ──▶ bronze ──▶ (iron) ──▶ silver  │  gold
└──────── congress-wtf ───────────────┘  └── the spine
                                      ▲
                          the typed command API
```

`congress-wtf` owns stone through silver. The spine owns gold. **The silver→gold transition crosses
the command boundary** — `INGESTION_AND_AGENTS.md` §5: the asset I/O manager *"must not write the
spine's canonical `assertions`, `published_facts`, or `dataset_state` tables directly"*; SPEC §12.3
states the same rule (canonical row writes remain inside spine services).

Stated as an invariant rather than a habit, because upstream broke its own version of this rule:
their `PROJECTION_LAYERS.md` says "a layer is an addressable boundary, not a processing step" and
"the consuming layer consumes, it does not compute" — then platinum computes intra-source alignment.
The gov-os form is: **`congress-wtf` proposes, the command API decides.**

### 5. The platinum mapping — stated once, here

`catalyst-data` uses **platinum** for cross-source entity resolution. The equivalent responsibility
in gov-os is **gold**, behind the command API.

This is a mapping to a *vocabulary*, not to a contract, for three reasons: platinum is carried by
exactly three assets, all in a package ADR-0002 dispositions `supersede` wholesale; upstream's own
labels are inconsistent for the same conceptual step; and a layer *above* gold would require an owner
above the spine's authority, which §12.3 does not grant.

Do not repeat this mapping elsewhere. If another document needs it, it cites this section.

## Consequences

**Typos become errors instead of new prefixes.** The closed enum plus no-default is a two-line change
that removes the entire class of failure that produced upstream's `raw/` tree.

**Iron cannot be quietly used.** Rejecting it at construction means the reservation is enforced by the
type system rather than by a reader noticing a comment.

**Two addressing schemes must each be tested.** A single scheme would be simpler, but stone's
immutability depends on content addressing and derived layers' recomputability depends on asset
addressing. Unit-test key construction for both — upstream has **zero** tests on its path layer, which
is why four of its documents disagree with the code.

**Docs must be generated, not hand-maintained.** An asset/layer table is deliberately **not** written
yet: there are no assets, and a hand-maintained markdown table of machine facts is precisely what
drifted upstream (`PROJECTION_LAYERS.md` names five assets no registered code location produces, and
gives three-segment prefixes where the code emits four). Build it when there is a typed registry to
generate it from and a test that resolves every row.

## Risks

| Risk | Mitigation |
|---|---|
| Five layer names is one more than most medallion setups, inviting "which one again?" | Ownership and addressing tables above; iron is rejected at construction so it cannot be misused while undefined |
| The enum lives in `congress-wtf` but the spine references `artifact_ref` | The spine depends on the **ref format** (`eco://sha256/…`), not on the enum. No import across the seam |
| A future source wants a layer that is none of these | Add it here, with its addressing and owner, in one place. The enum being closed is what forces that conversation |

## Alternatives considered

**Rename gov-os's `gold` to `platinum` to match upstream.** Rejected: it would chase a vocabulary
that is internally inconsistent, and it would mean the spine's canonical layer takes its name from a
package being superseded.

**Add `platinum` as a distinct fifth layer above gold.** Rejected on an invariant, not on taste. In
`catalyst-data`, platinum is cross-source resolution *plus* a direct PG+Neo4j dual-write from inside
a Dagster asset. A layer above gold needs an owner above the spine's authority; §12.3 gives the spine
the top. Importing the name would import the authority model.

**Adopt `raw` for the stone layer.** Rejected for a reason beyond the metallurgical ordering: `raw` is
already the forgot-your-label bucket upstream, so the name is semantically taken.

**Keep layers as free strings, like upstream.** Rejected — this is the one upstream pattern whose
failure mode is documented in its own repository, in the form of three assets writing to a layer
nobody declared.
