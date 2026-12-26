# Follow-up: consolidate the medallion layer hierarchies

Status: proposed follow-up; planning only.
Requested: 2026-11-28, during Catalyst Data SDK / Portfoliarr integration planning.

## Problem

Catalyst Data currently has two medallion conventions with incompatible meanings
for the same layer name:

- The existing extraction factory labels model-extracted mentions, assertions and
  optional embeddings as **gold**. See
  `libs/dagster-io/src/dagster_io/asset_factory.py`.
- GovOS / congress-wtf defines **stone → bronze → iron → silver → gold**.
  Gold adds canonical institutional identity and acceptance policy, belongs to
  the spine, and cannot be written directly by connectors. Iron is currently
  reserved. See
  `packages/govos/packages/congress-wtf/src/congress_wtf/layers.py`.

These are different authority boundaries, not merely different directory names.
Model extraction or schema validation must not silently become canonical acceptance.

## Required follow-up

Consolidate these conventions into a documented, validated medallion model before
broad SDK backintegration. Inventory actual producers and consumers first; do not
assume every asset follows its nominal layer's semantics.

1. Agree on the meaning, allowed inputs/outputs, ownership and acceptance boundary
   of each layer. Explicitly place extracted mentions/assertions versus accepted
   canonical entities. Resolve the reserved iron layer before using it.
2. Define a migration mapping for existing layer labels, storage paths, Dagster
   assets, catalog entries and downstream readers. Preserve exact historical
   references and source provenance.
3. Replace implicit/default layer routing with explicit validated classification.
   During migration, distinguish schemes so existing extraction gold cannot be
   confused with spine-accepted gold.
4. Specify production retention independently: immutable original bytes,
   retrieval observations, derived materializations and mutable current pointers.
   Local and S3 adapters must preserve those semantics and historical replay.
5. Add conformance tests for mapping, partition routing, replay and acceptance
   boundaries. Equal bytes must not merge observations, identities or permissions.

## Snapshot boundary

**Snapshots are a testing concept.** Test captures, accepted baselines, expected
stage outputs and test receipts remain separate from production stone/bronze
retention and cache/materialization policy. Both systems may observe the same
pipeline results and hashes; they do not share acceptance or lifecycle semantics.
The existing production `congress_legislators_snapshot` export is an intake bundle,
not a test baseline.

## Related planning

The SDK investigation is recorded in
[`packages/catalyst-data-sdk/CATALYST_DATA_INTEGRATION.md`](../../packages/catalyst-data-sdk/CATALYST_DATA_INTEGRATION.md),
which moved into this repository with the SDK. The proposed integration proof
remains in portfoliarr, at `docs/planning/catalyst_data_backintegration.md`.

No layer renaming, storage migration, producer behavior change, SDK integration or
canonical acceptance is authorized or implemented by this note.
