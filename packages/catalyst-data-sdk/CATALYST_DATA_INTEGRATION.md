# Catalyst Data integration notes

Read-only repository review, 2026-11-28, written while this SDK still lived
inside the portfoliarr application repo. Repository inspected:
`catalyst-data` -- which is now the repository this note itself lives in.
No changes were made to it by that review.

## Decision: shared execution, separate materialization and testing

Snapshots are a **testing concept**: captured examples, expected outputs,
accepted baselines, compatibility comparisons, and test receipts. A production
stone/bronze asset may contain identical bytes, but its retention, identity,
partitioning, and lifecycle are different.

Keep `pipelines.transformations` independent of storage and testing. Its
`StageResult` exposes stage/version, input IDs/hashes, and output bytes/media type.
A production observer can register immutable assets or materialize them through
an IO adapter. A test observer uses `testing.snapshots.transforms.stage_snapshot`.
Neither observer changes transformation semantics. Snapshot folders are configured
by the test suite, not by production stages.

```mermaid
flowchart TD
    Source[DataProvider + CatalystDataSource] --> Pipeline[TransformationPipeline]
    Pipeline --> Result[StageResult: bytes, version, ordered input hashes]
    Result --> Production[Production observer / materializer]
    Result --> Tests[Testing observer]
    Production --> Assets[AssetRegistry / local CAS / S3 adapter]
    Assets --> Catalog[Production asset catalog and provenance]
    Tests --> Snapshots[testing.snapshots: candidate and accepted baseline]
    Snapshots --> Receipts[Compatibility comparison and test receipt]
    Receipts -. bound to exact tested digest .-> Catalog
```

Do not use `SnapshotStore` as the production cache. Do not add a generic
`save(snapshot)` API or a `cache=True` flag that hides distinct retention semantics.
An artifact's existence is not evidence that a test passed; passing a test does
not establish the factual truth of its source.

## Current Catalyst Data implementations

Paths below are relative to the inspected repository.

| Area | Observed implementation | References |
| --- | --- | --- |
| Existing medallion IO | Dagster serializes objects to S3/MinIO, overwriting logical paths | `libs/dagster-io/src/dagster_io/io/io_manager.py:50`, `:169`, `:258` |
| Routing | Layer/code location/group/asset, optionally configuration and partition; missing layer defaults to `raw` | `libs/dagster-io/src/dagster_io/path_builder.py:101`, `:113`, `:174` |
| Materialization history | Last 100 records, including run, partition, format, size, optional hash | `libs/dagster-io/src/dagster_io/manifest.py:9` |
| Local adapter | Local JSON/JSONL manager mirrors production paths; integration tests substitute it for S3 | `libs/dagster-io/src/dagster_io/io/local_io_manager.py:54`; `packages/congress-data/tests/integration/conftest.py:70` |
| Acquisition | Discovery/head, persistent manifest, sensor, partitioned tail; extraction asset factory | `packages/congress-data/src/congress_data/assets/head.py:1`; `libs/dagster-io/src/dagster_io/asset_factory.py:57` |
| UI | S3 explorer and domain views, not yet the SDK publisher-owned catalog protocol | `packages/catalyst-data-ui/src/pages/S3Explorer.tsx:101`; `packages/media-ingest/src/media_ingest/viewer/services/partitioned_assets.py:177` |

The newer GovOS connector has a different model under
`packages/govos/packages/congress-wtf/src/congress_wtf/`:

- `store.py:95`: portable `eco://sha256/<digest>` artifact references.
- `store.py:121`: retrieval observations separate from immutable bytes.
- `store.py:294`: `ArtifactStore.put/get/exists` protocol.
- `store.py:316`: local content-addressed implementation. The reviewer found no
  implemented S3 artifact store in this package.
- `layers.py:18`: stone → bronze → iron → silver → gold. Stone is original
  bytes; gold is accepted canonical identity owned by the spine.
- `definitions.py:106`, `:379`: a production `congress_legislators_snapshot`
  export serves spine intake. Map this as a publication/intake bundle, never as a
  testing baseline merely because its name contains “snapshot.”

Repeated retrieval can create a new observation referring to the same stone
artifact. Retrieval failures are findings rather than successful observations.
Preserve those distinctions during integration.

## Avoid a universal layer enum

Existing Catalyst Data uses gold for model-extracted mentions/assertions; GovOS
uses gold for accepted canonical identity. These are different authority levels.

Use optional host-owned classification on source/stage catalog bindings, such as
`{scheme: "govos-v1", name: "stone"}`. Each adapter validates its own vocabulary.
The SDK must not equate original captures with bronze or infer acceptance from a
layer label. This is a planned integration field, not an implemented SDK contract.

## Production integration risks

These findings require confirmation when implementing an adapter; they have not
been changed in Catalyst Data:

1. `libs/dagster-io/src/dagster_io/s3_client.py:92`, `:119` discards the put
   result's object version ID and reads by key. Bucket versioning alone therefore
   does not make the current interface capable of replaying a specific revision.
2. `io/io_manager.py:190` compares a latest asset-root content hash before
   partition routing. Equal content across different partitions could skip a
   required partition write.
3. `manifest.py:41` catches all load exceptions and substitutes an empty manifest,
   potentially hiding corruption or authorization failures.
4. `io/io_manager.py:120` does not normally retain exact upstream revisions in
   output metadata. Preserve ordered input hashes and asset references explicitly.

## Sequenced integration work

1. Keep the SDK's package and dependency boundaries explicit. Production
   providers, sources, prompts and pipelines cannot import testing modules.
2. Use the same production pipeline in tests. Test observation records actual
   branch/join dependencies instead of inventing a sequential chain.
3. Finish the SDK example with production asset registration and a separate test
   observer. Configure its snapshot root only in the test suite.
4. Prove one existing Catalyst Data connector against `LocalJsonIOManager` before
   changing S3 or logical medallion paths.
5. Implement S3 retention with immutable digest-addressed payloads or explicitly
   retained object version IDs. Mutable “current materialization” pointers remain
   separate from immutable references.
6. Publish source/stage definitions and exact artifacts to the SDK catalog and
   project them into Dagster. Attach receipts only to their exact tested digest.
7. Integrate GovOS stone via its existing CAS contract, preserving observation,
   finding, and spine-acceptance boundaries.

Defer a new universal artifact-writer abstraction until the local and S3 adapters
prove which operations are actually shared. `StageResult` observation and the
existing `AssetRegistry` port provide the current integration seam.

## Verification in this composition round

- Architecture tests cover production packages importing no snapshot/test code.
- Branch/join snapshot test verifies exact ordered parent hashes and rejects
  forged lineage; old linear captures remain readable.
- The snapshot viewer displays each recorded dependency and hash.
- Catalyst Data itself was inspected only. No S3, MinIO, Dagster, or spine
  integration was executed against that repository.
