# Catalyst Data SDK

See [package boundaries and public interfaces](ARCHITECTURE.md) for the code map,
and [ETL hooks with a trivial example](ARCHITECTURE.md#etl-stage-hooks-and-test-snapshots)
for how actual tests generate intermediate snapshots and viewer results.
[How Dagster fits](ARCHITECTURE.md#how-dagster-fits) separates production assets,
offline provider checks and test-artifact catalog projections.

A small, storage-independent Python package for supplied bytes and exact asset
revisions. It contains Pydantic contracts, the `AssetRegistry` protocol, and an
informational source taxonomy. Portfoliarr supplies PostgreSQL, file retention,
portfolio authorization, indexing and evidence integration. No network fetcher,
model SDK, scheduler or investment contract is part of this package.

The optional `testing.snapshots` package and `testing` assertions provide a thin
filesystem-backed capture/replay toolkit alongside the storage-independent asset
contracts. They accept an explicit storage root, preserve exact response bytes and
immutable generations, distinguish live from synthetic captures, and build an
offline explorer. `assert_registered_capture` checks a host's exact asset revision,
retained bytes and expected provenance envelope. It does not register assets or
infer evidence authority. No pytest dependency is required by these modules.

See [ARCHITECTURE.md](ARCHITECTURE.md) and, in portfoliarr,
`docs/snapshot_architecture.md` for the reuse example.
From this package directory, `uv run --locked pytest tests` runs the
standalone snapshot suite without PostgreSQL or provider credentials. Host-specific
adapter/registry/report integration remains in Portfoliarr's suites.

```python
from catalyst_data_sdk import AssetEnvelope, AssetHandling, RegisterAsset

command = RegisterAsset(
    idempotency_key="synthetic-release-1",
    content=b"Synthetic award remains conditional.",
    envelope=AssetEnvelope(
        source_type="synthetic.agency.release",
        representation="original_capture",
        media_type="text/plain",
        title="Synthetic conditional award",
        handling=AssetHandling(retain="allowed", index_text=True),
    ),
)
# registry is an injected AssetRegistry implementation, bound to a trusted scope.
ref = registry.register(command)
assert registry.read(ref) == command.content
```

`AssetRef(scope_id, asset_id, revision)` always selects an immutable revision.
`register`, `get`, `read`, and bounded `list` are the full registry protocol. Updates
supply an existing asset ID and expected revision. Identical idempotency keys
replay the same request; changed commands conflict. Equal hashes allow physical
blob reuse, never source identity merging or independent corroboration.

Source type is an extensible namespaced string. `catalog.source_types()` lists
source objects and their authority limitations; it does not assert that any
connector is installed or any statement verified. Unknown source dates and
rights stay unknown. Day precision is retained as a date, without invented times.

Portfoliarr keeps raw captures and derived representations as separate assets.
Its `derive_text` supports UTF-8 plain text, Markdown, CSV, JSON and XML; it does
not synthesize text for unsupported binary formats. Every text derivative names
its exact raw parent and transform version. Indexing requires the host's explicit
`index_text` setting; model context requires an explicit recorded processing use.

The local host adapter writes verified bytes through a private staging file and
an atomic rename before publishing the database revision. A DB rollback may
leave a recoverable orphan blob; retry verifies and reuses it. There is no claim
of a distributed filesystem/database transaction. Missing or corrupt committed
bytes fail explicitly. Evidence backfill adds versioned bridges to exact old
excerpts, preserving existing evidence IDs, hashes, dates and report references.

## Published data-service contract

`catalog.CatalogProvider` exposes authorized discovery, exact-revision retrieval and
change replay. `PublishedRef` prevents cross-host ID collisions. Snapshot descriptors
and exact-manifest test receipts travel through the same contract. Hosts implement
these `Protocol`s over their own registries; the SDK ships no catalog client and no
catalog projection.

The pull-based federated consumer (`catalog.http.HttpCatalog`,
`integrations/federated_catalog.py`, `integrations/catalog_location.py`) was retired
in favour of a central catalog whose abstractions domain services extend. It had no
production call sites and is recoverable from git history.

## Generated tool documentation

`catalog.tool_documentation.ToolDocumentation` and `ToolCatalog` describe registered tools,
provider contracts, runtime availability, asset types, limitations, and exact
snapshot example references. Hosts supply these facts from their own registries;
the SDK does not discover credentials, call providers, or depend on an HTTP server
or database. `render_tool_markdown(catalog)` emits deterministic contract docs and
deduplicates shared schemas. Runtime configuration and local capture metadata are
intentionally excluded from the public Markdown projection.

Portfoliarr's adapter is `portfoliarr.research_tool_catalog`: it reflects source
provider capabilities, SDK selection function schemas and the structured workspace
command union. Its native Research tools page adds hash-verified local snapshot
links. Capture timestamps are distinct from test timestamps; older test receipts
without a timestamp are explicitly undated. Regenerate application docs with
`uv run python scripts/generate_research_tools.py` from the repository root.

## Provider and transformation abstraction (proposed)

This is the target contract boundary for the next refactor, not a claim that these
interfaces are already implemented. A **provider** is a connector; a **source** is
the document or response it supplies. Rename connector-oriented `research_sources`
to `research_providers`, while preserving source terminology for evidence objects.

```mermaid
classDiagram
    direction LR
    class ResearchProvider {
        <<protocol>>
        provider_id
        capabilities
        discover(request)
        acquire(request) ProviderResponse
    }
    class ProviderResponse {
        content
        media_type
        provenance
    }
    class Transformation {
        <<protocol>>
        name
        version
        apply(input) StageResult
    }
    class StageResult {
        content
        media_type
        parent_refs_and_hashes
        warnings_and_status
    }
    class AssetRegistry {
        <<protocol>>
        register(command) AssetRef
        read(ref)
    }
    class SECProvider
    class DisclosureParser
    class ProviderContractSuite {
        <<pytest>>
        parametrized_invariants
        provider_specific_assertions
    }
    class SnapshotAdapter {
        <<test support>>
        capture_stages()
        assert_replay()
        write_receipt()
    }
    class SnapshotStore {
        configured_root
        immutable_captures
        stage_outputs_and_receipts
    }
    class SnapshotViewer {
        <<read only>>
    }

    ResearchProvider <|.. SECProvider
    Transformation <|.. DisclosureParser
    ResearchProvider ..> ProviderResponse : returns
    Transformation ..> StageResult : returns
    Transformation ..> ProviderResponse : consumes supplied bytes
    AssetRegistry ..> ProviderResponse : host registers original
    AssetRegistry ..> StageResult : host registers derivative
    ProviderContractSuite ..> ResearchProvider : exercises
    ProviderContractSuite ..> Transformation : exercises
    ProviderContractSuite --> SnapshotAdapter : captures and verifies
    SnapshotAdapter --> SnapshotStore : writes test artifacts
    SnapshotViewer --> SnapshotStore : reads examples and results
```

The SDK owns the production protocols and typed response/stage contracts; hosts
implement connectors, parsers, persistence, and orchestration. Use structural
protocols so implementations satisfy the contracts without a mandatory base-class
hierarchy. Stage metadata describes name, version, input lineage, output format,
and extraction status. It contains no snapshot paths, pytest hooks, or test receipts.
The existing `AssetRegistry` remains the authority for immutable asset revisions.

The pytest suite owns a small adapter around the SDK snapshot primitives.
`tests/providers/conftest.py` supplies configuration and fixtures once; production
providers and transformations never discover the snapshot directory. Researchers
and Dagster can execute the same production contracts without loading test support.

Parameterize the suite over **provider × supported operation × applicable invariant**:
provider/source identity, required provenance, format/schema, explicit unknown
dates, bounded failures, and exact retained-response replay. Transformation checks
add parent hashes, version identity, stage replay, and provider-specific expected
fields. Capability declarations determine applicability; unsupported operations
remain visible as coverage gaps. Receipts belong to the exact tested generation.
Deterministic replay proves reproducibility, not the factual accuracy of extraction.

### Transformation-stage snapshots

Any host can retain deterministic intermediate outputs beneath an exact provider
capture. The SDK has no PDF, model-provider, database, or pytest dependency.
Portfoliarr's runtime PDF parser returns extraction data only. Its snapshot adapter
lives in `tests/provider_support/pdf.py`; test suites own capture, replay, and
receipts. Runtime asset provenance is separate from test snapshot provenance.
The catalog and viewer may read test artifacts without producing them.

Portfoliarr's provider sub-suites use immutable pipeline/input descriptions and
composable functions in `tests/provider_support/`. Stage functions return values;
the outer test runner handles storage and receipts. `conftest.py` binds the runner
with `functools.partial`, and each provider module declares its own parametrized
stage-replay test. PDF stage serialization is shared by providers that return PDFs;
it is not a separate provider. Suite layout and commands are described in
portfoliarr's `docs/providers_testing.md`, section "One provider, one selectable
snapshot sub-suite".

```python
from catalyst_data_sdk.testing.snapshots.store import SnapshotResponse
from catalyst_data_sdk.testing.snapshots.transforms import record_transform, read_transform
from catalyst_data_sdk.testing.assertions import assert_transformation_replay

# Run your pipeline with the verified source bytes. Each stage consumes the
# preceding stage; branches should be captured as separate runs.
stages = [
    SnapshotResponse(parsed_bytes, {"stage": "parse", "media_type": "application/json"}),
    SnapshotResponse(normalized_bytes, {"stage": "normalize", "media_type": "application/json"}),
]
run = record_transform(store, source_manifest, response=0, stages=stages,
                       transform="my-parser", version="2")
_, retained = read_transform(store, source_manifest, run.parent.name)
assert_transformation_replay(retained, freshly_recomputed_stages)
```

Original captures stay immutable. Runs retain the exact source manifest digest,
source response index, chained input/output hashes, and pipeline version. The
snapshot browser's **Transformations** tab exposes all retained runs and stages.
Use existing `CheckReceipt` support on the transformation run's manifest to retain
suite results. No passing receipt is inferred merely from recording a run.

Tests should independently check expected fields against reviewed fixtures as
well as replay bytes. A stable extraction can still be wrong. Missing fields,
OCR requirements, and parser warnings belong in stage outputs; never turn them
into empty successful results. Normalize nondeterministic timestamps only with
an explicit, versioned transformation. Keep actual money tokens exact.

Portfoliarr's disclosure transformation suite runs offline against retained inputs:

```sh
uv run --locked pytest tests/providers -k response_pipeline
# Explicitly create new test baselines from existing captures (no provider calls):
uv run --locked pytest tests/providers -k response_pipeline --refresh-transformation-snapshots
```

The compatibility script `scripts/snapshot_disclosure_extraction.py` invokes this
pytest suite. Normal research and ingestion do not invoke the snapshot adapter.

The canonical Portfoliarr aggregate suite is `task provider-test`. It runs provider
contracts, captured-response replay, transformation replay for every provider,
and SDK storage/viewer tests together. `task provider-test --
--refresh-transformation-snapshots` regenerates transformation baselines from
retained inputs, without fetching providers. Live source refresh remains an
explicit provider-specific operation requiring its profile/credentials/budget.
The viewer consumes these retained outputs and receipts; it does not execute
PDF extraction or create test results on page load. Unsupported transformation
formats are explicit coverage results, not claims of normalized domain data.

### Project snapshot configuration

```toml
# pyproject.toml
[tool.catalyst-data.snapshots]
root = "snapshots"
```

```python
from pathlib import Path
from catalyst_data_sdk.testing.snapshots.config import SnapshotConfig
from catalyst_data_sdk.testing.snapshots.store import SnapshotStore

config = SnapshotConfig.from_project(Path("/project/pyproject.toml"))
store = SnapshotStore(config.root, capture_origin="synthetic")
```

Relative paths resolve against the project file, not the current working directory.
Portfoliarr configures the test suite once in `tests/providers/conftest.py` and
injects SDK configuration, stores, and capture/replay mode through session fixtures.
It optionally supplies `PORTFOLIARR_SNAPSHOT_ROOT` as an override. The catalog,
viewer, and standalone prompt-capture command read the same project configuration
through `Settings.snapshot_root`; provider tests do not initialize Settings themselves.
Original responses, manifests, transformation runs, and receipts live together
under this root. Portfoliarr ignores `/snapshots/` in Git because real captures
can contain private account data. Unit tests explicitly inject temporary roots.
