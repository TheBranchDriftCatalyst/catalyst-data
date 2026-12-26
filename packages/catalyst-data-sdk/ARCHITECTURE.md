# SDK package boundaries

See [Catalyst Data integration notes](CATALYST_DATA_INTEGRATION.md) for medallion
materialization versus test snapshot boundaries and the migration sequence.

Folders name capabilities. Modules separate contracts from execution and adapters;
`__init__.py` files expose public interfaces without implementation logic.

```text
src/catalyst_data_sdk/
├── assets/
│   └── contracts.py          # Immutable revisions, provenance, AssetRegistry port
├── providers/
│   ├── base.py               # DataProvider and its technical definition
│   └── contracts.py          # Acquisition/discovery requests, responses, limits
├── sources/
│   ├── models.py             # CatalystDataSource and host-selected SourcePolicy
│   └── registry.py           # Registration, collision checks, policy enforcement
├── pipelines/
│   ├── transformations.py    # Pure stages, explicit inputs, optional observation
│   └── concordance.py        # Asset concordance commands and projections
├── catalog/
│   ├── contracts.py          # Publication, entries, receipts, catalog port
│   └── tool_documentation.py # Tool/source documentation contracts
├── formatting/
│   └── json.py               # Decimal-preserving JSON presentation
├── prompts/
│   ├── contracts.py          # PromptTemplate and PromptProvider port
│   ├── registry.py           # Version selection and bundle replay
│   └── files.py              # Local manifest-backed provider
├── testing/
│   ├── assertions.py         # Framework-neutral adapter assertions
│   └── snapshots/
│       ├── config.py         # Project-selected snapshot root
│       ├── store.py          # Immutable captures and integrity verification
│       ├── baselines.py      # Explicit accepted-baseline selections
│       ├── compatibility.py  # Pure structural compatibility comparison
│       ├── suite.py          # Capture comparison and receipt orchestration
│       ├── transforms.py     # Transformation capture/replay evidence
│       ├── receipts.py       # Check results bound to manifest digests
│       ├── prompts.py        # Synthetic prompt-render snapshot adapter
│       └── viewer/           # Browser, previews, offline review generation
└── integrations/             # Optional Dagster adapters
```

A provider declares what it can do. A source binds that provider to host policy.
The registry enforces the policy when resolving requests. `register_source()`
adds a host-authorized binding; `replace_profile()` changes an existing binding.
`profiles` is a read-only projection, so policy cannot drift from source bindings.
Credentials and concrete
research connectors remain in the host application.

```python
from catalyst_data_sdk.providers import DataProvider, ProviderDefinition
from catalyst_data_sdk.sources import CatalystDataSource, DataSourceRegistry, SourcePolicy
from catalyst_data_sdk.pipelines.transformations import TransformationPipeline
from catalyst_data_sdk.capture.config import SnapshotConfig
from catalyst_data_sdk.capture.store import SnapshotStore
```

The package root retains the established asset-contract API (`AssetRef`,
`AssetEnvelope`, `AssetRegistry`, etc.). Other capabilities use their named
packages. Imports in Portfoliarr and its tests use the new locations directly;
there is no parallel set of flat snapshot modules.

### The capture / testing / benchmark seam

```
capture/     store, identity, digest, bounds, scrub, paths, atomic, locking,
             preview, transforms, config
             -- imports nothing from testing/benchmark/viewer
testing/     receipts, baselines, compatibility, suite, prompts, assertions,
             case_identity, observer
benchmark/   scoring, provenance, reports, console, fields -- the extraction
             scorer and its chunk-scoped reporting; imports capture/, never testing/
viewer/      the snapshot review UI, usable by testing/ and benchmark/ alike
```

`testing/` and `benchmark/` are siblings that must never cross-import. Anything
both need moves **down** into `capture/`; anything both render moves **sideways**
into `viewer/`. That is why `viewer/` is top level rather than inside `testing/`:
the first page showing a score next to a receipt would otherwise force exactly
the edge the seam forbids.

Pre-restructure paths (`catalyst_data_sdk.testing.snapshots.*`) remain importable
as re-export shims that emit a `DeprecationWarning`; they are removed in 0.3.0.

```mermaid
flowchart TD
    Host[Host connectors and policy] --> Providers[providers: DataProvider]
    Host --> Sources[sources: CatalystDataSource / Registry]
    Sources --> Providers
    Providers --> Assets[assets: immutable contracts]
    Host --> Pipelines[pipelines: pure transformations]
    Host --> Capture[capture: store, identity, digest, bounds, scrub, atomic]
    Suite[Test suite / conftest] --> Testing[testing: receipts, baselines, suite]
    Suite --> Providers
    Suite --> Pipelines
    Testing --> Capture
    Testing --> Receipts[catalog: check receipts]
    Benchmark[benchmark: Phase 3 landing zone] --> Capture
    Viewer[viewer: snapshot UI] --> Capture
    Integrations[Optional integrations] --> Capture
    Integrations --> Receipts
```

Production provider and pipeline modules must not import `testing`. Tests observe
and retain their outputs using the snapshot toolkit. The host can serve the
read-only snapshot viewer, and explicit integration adapters can consume receipts;
that does not make snapshot persistence part of normal acquisition.

SDK tests mirror these boundaries under `tests/sources`, `tests/pipelines`,
`tests/catalog`, `tests/prompts`, `tests/capture`, `tests/testing`, and
`tests/viewer`. `tests/architecture` enforces the seam itself: every production
package against `testing`, `capture` against everything above it, and
`testing` <-> `benchmark` in both directions.

The larger composition rollout is still in progress: internal agent adapters,
explicit baseline adoption throughout the host suite, and the standalone/full-stack
example require completion. This layout describes the implemented package
boundaries, not a claim that those remaining features are finished.

## ETL stage hooks and test snapshots

A **pipeline stage** is production behavior. A **snapshot** is evidence produced
when a test exercises that behavior. The same transformation functions run in
production and in tests; only the observer changes.

| Component | Responsibility |
| --- | --- |
| `TransformationStage` | Named, versioned transformation with explicit input stage IDs. |
| `TransformationPipeline` | Validates dependencies, executes stages in order, calls the optional observer after each completed stage. Branches can consume any earlier stage. |
| `StageResult` | Stage/version, input IDs and hashes, output bytes, media type and coverage. |
| `PipelineSnapshotObserver` | Test-only SDK adapter that collects stage hooks and commits an immutable transformation run when its context exits. |
| Provider test suite | Selects input variants, attaches the observer, asserts behavior, performs replay/comparison and writes test receipts. |
| Snapshot viewer | Reads retained captures, stage artifacts and exact-manifest receipts. It does not execute providers or transforms to manufacture examples. |

```mermaid
sequenceDiagram
    participant T as Provider test
    participant P as Production pipeline
    participant O as SDK snapshot observer
    participant S as Snapshot store
    participant V as Viewer
    T->>S: Retain provider response or read a retained test capture
    T->>P: run(input, observe=observer.observe)
    loop Every completed stage
        P->>P: Transform declared inputs
        P->>O: StageResult (bytes, versions, hashes)
    end
    T->>T: Assert expected outputs and invariants
    T->>O: Exit capture context
    O->>S: Commit stage snapshots and lineage
    T->>S: Replay/comparison test receipts
    V->>S: Read artifacts and receipts
    S-->>V: Outputs, dependencies, status and history
```

**Production never imports `testing`.** It may import `capture`, which is the
shared primitive layer below the seam. A production host may attach
its own persistence/telemetry observer, or run without one. Production asset
storage (including future S3/medallion materializations) and test snapshot storage
are separate responsibilities. Neither artifact becomes independent evidence
merely because it has a hash or passed a test.

### Trivial example: trim, then uppercase

Input `"  hello  "` becomes `"hello"` at stage one and `"HELLO"` at stage two.
The test captures both intermediate outputs, not just the final answer.

```python
from pathlib import Path
from catalyst_data_sdk.pipelines.transformations import (
    StageValue, TransformationStage, TransformationPipeline,
)
from catalyst_data_sdk.capture.store import SnapshotStore, SnapshotResponse
from catalyst_data_sdk.testing.observer import PipelineSnapshotObserver
TODO: io think maybe we can use mypy or typing to derive some of this... perhaps
# These functions belong to production code; they know nothing about snapshots.
def trim(inputs):
    return StageValue(inputs[0].content.strip(), "text/plain")

def uppercase(inputs):
    return StageValue(inputs[0].content.upper(), "text/plain")

pipeline = TransformationPipeline("clean-text", "1", (
    TransformationStage("trim", "1", ("capture",), trim),
    TransformationStage("uppercase", "1", ("trim",), uppercase),
))

# This portion belongs inside a test. tmp_path is pytest's isolated directory.
def test_clean_text(tmp_path: Path):
    store = SnapshotStore(tmp_path / "snapshots", capture_origin="synthetic")
    source = store.record(
        "example.text", {},
        [SnapshotResponse(b"  hello  ", {"media_type": "text/plain"})], {},
    )
    with PipelineSnapshotObserver(
        store, source, 0,
        transform=pipeline.pipeline_id, version=pipeline.version,
    ) as snapshots:
        results = pipeline.run(
            StageValue(b"  hello  ", "text/plain"),
            observe=snapshots.observe,
        )
        assert results[0].output.content == b"hello"
        assert results[1].output.content == b"HELLO"
    assert snapshots.path is not None
```

The runnable, typed version and a later-stage failure example are in
[`test_pipeline_observer_example.py`](tests/testing/test_pipeline_observer_example.py).
Run them from this package directory:

```sh
uv run pytest tests/testing/test_pipeline_observer_example.py -q
```

This minimal example records stage outputs and asserts their content. It does
**not** automatically publish a passing test receipt or approve a baseline.
The host's provider suite adds independent replay assertions and receipt writing;
see portfoliarr's `tests/provider_support/pipelines.py`.
It also checks that every returned stage emitted an observation hook.

### What gets persisted, and when

- Original response bytes remain in their immutable provider capture generation.
- A transformation run lives beneath that source generation in
  `transformations/pipeline/<generation>/`. Its manifest references the exact
  source manifest digest and response index.
- Each completed stage retains output bytes, media type, coverage, stage version,
  input IDs, input hashes and output hash. Explicit dependencies preserve branches;
  the UI must not imply that every stage consumes its immediate predecessor.
- The observer buffers completed stages and commits on context exit. If a later
  stage or an assertion inside the context raises, completed stages are retained
  with a failed `pipeline_execution` receipt and the exception propagates.
- A failure before any completed stage produces no transformation snapshot. A
  process crash before context exit is not recoverable by this buffered observer.
  These are current limits, not successful or empty pipeline runs.
- Recording is not validation. Successful capture starts **not checked**. A test
  receipt identifies its check and exact manifest digest; it never transfers to
  a newer capture automatically.

### Configuration and baseline lifecycle

The host configures the artifact root once:

```toml
[tool.catalyst-data.snapshots]
root = "snapshots"
```

The suite's `conftest.py` loads `SnapshotConfig.from_project(...)`, constructs its
store fixtures, and controls live acquisition versus retained-input replay.
Production stages never receive this path. SDK tests can use temporary roots.

Refresh executes the real pipeline and records a new candidate. It does not
approve that candidate. Explicit baseline selection binds acceptance to its
digest. Replay checks reproducibility; compatibility checks compare the candidate
with the accepted baseline. Supported additive schema changes can be yellow
review warnings, while breaking changes fail. A new candidate without an accepted
baseline is incomplete. This is structural compatibility, not a guarantee that
all semantic changes are safe or that source claims are true.

### HTML masks are ordinary production stages

`pipelines.html.HtmlMask` configures ordered CSS content-region selectors,
exclusion selectors, missing-region behavior and minimum text length. The first
matching keep selector wins. The complete policy fingerprint participates in the
stage version, so a selector change changes transformation identity.

```python
from catalyst_data_sdk.pipelines.html import HtmlMask, mask_stages

mask = HtmlMask(
    name="publisher-release", version="1",
    keep=("article.release", "article", "main"),
    exclude=("script", "style", "nav", ".related-releases"),
    on_missing="error", min_text_characters=100,
)
stages = mask_stages(mask)
# capture -> extraction-mask (JSON audit) -> masked-document (HTML)
# The host can append readable-text with input ("masked-document",).
```

The mask report records policy, source hash, chosen region, removal counts, byte
sizes and warnings. The raw capture remains unchanged. Default masks preserve
article tables, links and footnotes; publisher-specific selectors need content
preservation tests. Fallback/short output is marked degraded, not silently complete.

The viewer presents the latest retained chain per response, its actual input
edges, stage outputs, mask statistics and test receipts. Earlier runs remain
available through generation history. It renders source markup as escaped content.
Rebuilding the viewer only rebuilds presentation; it does not create new test
captures, execute extraction, or turn unchecked output into a passing result.

## How Dagster fits

Dagster provides orchestration and a catalog view. The SDK provides source,
asset and transformation contracts. The host registry remains authoritative for
production bytes, exact revisions and access policy; the test suite remains
authoritative for snapshot artifacts and test outcomes.

There are **two separate Dagster asset families**:

| Integration | What appears in Dagster | What execution does |
| --- | --- | --- |
| [`integrations/dagster.py`](src/catalyst_data_sdk/integrations/dagster.py) | Retained source `AssetSpec`s and executable `pinned_sources → entity_observations → concordance_candidates` assets | Calls the injected `PipelineHost` over retained inputs. No live provider or model calls in this proof of concept. |
| [`integrations/dagster_snapshots.py`](src/catalyst_data_sdk/integrations/dagster_snapshots.py) | `catalyst / provider_snapshots / <provider>` assets, inventory metadata, explorer links and checks | Verifies retained bytes or invokes the host's offline provider test suite. It does not acquire live data or refresh snapshots automatically. |

```mermaid
flowchart LR
    subgraph Production
        Host[Host registry: exact asset revisions] --> Catalog[Dagster source catalog]
        Catalog --> Pin[Pin selected revisions]
        Pin --> Mentions[Entity observations]
        Mentions --> Candidates[Concordance candidates]
        Candidates --> Host
        ETL[SDK transformation pipeline] --> Hook[StageResult hook]
        Hook --> Materializer[Host production observer / materializer]
        Materializer --> Host
    end
    subgraph Testing
        Suite[Provider test suite] --> ETL
        Hook --> Observer[SDK PipelineSnapshotObserver]
        Observer --> Store[Test snapshot store]
        Suite --> Receipts[Exact-manifest test receipts]
        Receipts --> Store
        Store --> Viewer[Snapshot viewer]
        Store --> TestCatalog[Dagster provider snapshot catalog]
        Check[Dagster offline_provider_suite check] --> Suite
    end
```

The observer is chosen by the caller. Running a production Dagster asset does
not attach a test observer or create test snapshots. A test can exercise the same
pipeline with `PipelineSnapshotObserver`, including when Dagster launches that
test suite as an asset check.

### Trivial lifecycle in Dagster

Consider the `trim → uppercase` example above:

1. **Production execution:** a host-owned Dagster asset can call that pipeline
   and persist `HELLO` through its production registry/IO adapter. If it needs
   intermediate production assets, its observer registers `hello` and `HELLO`
   with their exact parents and stage versions. This is the extension pattern;
   there is not yet an automatic SDK converter from arbitrary pipeline stages
   into individual Dagster assets.
2. **Test execution:** pytest runs the same functions with the SDK snapshot
   observer and asserts `hello` and `HELLO`. Refresh mode records new candidates;
   ordinary replay checks already retained test artifacts.
3. **Catalog discovery:** the snapshot sensor detects a changed retained capture
   inventory and emits a Dagster materialization event with counts/digest metadata.
   This reports catalog activity, **not successful validation**.
4. **Checks:** `retained_bytes` verifies capture integrity. Separately,
   `offline_provider_suite` calls the registered test runner and displays its
   passed, failed, skipped, warning and incomplete counts.
5. **Inspection:** the snapshot explorer shows the actual stage outputs and
   their retained receipts. Dagster is the orchestration/status overview; the
   explorer is the detailed test-artifact inspector.

The current snapshot inventory sensor tracks top-level provider capture
manifests. A transformation-only refresh is visible in the explorer but does not
necessarily change that sensor's inventory digest. Individual transformation
stages are not currently separate Dagster snapshot assets.

### Current host wiring

Portfoliarr's code location composes the two local integrations in its
`src/portfoliarr/dagster_definitions.py`:

```python
# Simplified composition; the host supplies these configured objects.
import dagster as dg
from catalyst_data_sdk.integrations.dagster import definitions
from catalyst_data_sdk.integrations.dagster_snapshots import snapshot_definitions

def compose(host, reference_root, snapshot_store, suites, explorer_path):
    return dg.Definitions.merge(
        definitions(host, reference_root),
        snapshot_definitions(snapshot_store, suites, explorer_path),
    )
```

`reference_root` and `snapshot_store.root` serve different
purposes. `ReferenceIOManager` persists **exact AssetRefs**, keyed by Dagster
run/step/output identity; it does not copy source bytes into a testing directory.
Downstream concordance assets consume the pinned references, not whatever happens
to be the newest source revision later. Concordance outputs remain candidates;
materializing them does not approve a canonical identity or investment claim.

The host registers the test callbacks in portfoliarr's
`src/portfoliarr/dagster_provider_checks.py`.
They invoke real pytest suites in a subprocess without live/refresh flags, remove
inherited pytest options that could enable live acquisition, and translate JUnit
results into `SuiteResult` and manifest-bound receipts. The Dagster job is named
`provider_snapshot_checks`.

A suite is green only when it has passing tests with no failures, skipped coverage,
incomplete coverage or warnings. Failures use Dagster ERROR severity; warning or
incomplete outcomes are nonpassing WARN checks. A missing capture is not a passing
empty dataset. These checks establish the tested contracts, not source truth.

### Medallion storage and future Catalyst Data integration

A production stone/bronze materialization may contain the same bytes as a test
capture. They still have different ownership and lifecycles:

- **Production:** immutable source observations and derived revisions, production
  retention/access rules, partitioning, registry references and host IO storage.
- **Testing:** input examples, intermediate outputs, candidate generations,
  accepted baselines, replay assertions and compatibility receipts.

The same stage hook supports either use without putting snapshot paths into ETL
code. S3 materialization, medallion routing and automatic per-stage Dagster asset
creation are integration work, not capabilities implied by the current observer.
Do not use `SnapshotStore` as the production cache.

Catalyst Data currently has two different meanings of “gold”: model-extracted
assertions versus accepted canonical identity. Until those hierarchies are
consolidated, a layer label must not imply identity acceptance or verification.
See [Catalyst Data integration notes](CATALYST_DATA_INTEGRATION.md) for the inspected
implementations, immutable-S3 risks and planned migration sequence.

The optional integrations require `catalyst-data-sdk[dagster]`. Existing host
checks live in portfoliarr, at `tests/test_dagster_integration.py` and
`tests/test_dagster_snapshots.py`.


## Accepted direction: one asset graph, two execution modes

Agreed 2026-11-30. This is the target architecture; the existing provider-level
Dagster snapshot projection has not yet been migrated.

**Declare each logical asset once.** Its stable namespaced key, output contract,
transform version, configuration fingerprint and dependency edges are shared by
production execution, Dagster projection and snapshot testing. A test snapshot
is a retained test materialization of that same logical asset, not another asset
model with a separately maintained graph.

| Shared logical asset | Production materialization | Test materialization |
| --- | --- | --- |
| `doe.release.raw` | Retained original response | Original provider test capture |
| `doe.release.mask-audit` | Policy, removal counts and warnings | Captured mask audit output |
| `doe.release.masked` | Masked HTML | Captured masked HTML |
| `doe.release.text` | Readable text | Captured readable text |

```mermaid
flowchart TD
    Definition[Shared logical asset graph] --> Dagster[1:1 Dagster asset definitions]
    Definition --> Execution[SDK pipeline execution]
    Execution --> Production[Production materializations: registry / IO adapter]
    Execution --> Tests[Test materializations: snapshot observer]
    Tests --> Checks[Assertions, replay, compatibility receipts]
    Checks --> View[Viewer of the same asset graph]
    Production --> View
```

The 1:1 mapping is between **logical asset definitions**, not between every
historical snapshot generation and a new Dagster asset key. Scope, partition,
execution, revision and generation identify materialization instances. Test runs
must not update production heads, approvals or freshness. A receipt remains bound
to the exact tested artifact and definition/configuration version, never every
materialization sharing a logical key.

Declare auxiliary outputs explicitly when they need their own graph node, such
as a mask audit. Implementation helper functions are not automatically assets.
Provider summaries can remain navigation groups, but cannot replace per-asset
identity or dependency edges. Storage roots, retention and credentials remain
execution-mode concerns outside the shared asset definition.

Migration and acceptance criteria are tracked in portfoliarr's backintegration
plan, `docs/planning/catalyst_data_backintegration.md`, section "Shared asset
graph alignment".

## Projected graph state

`catalyst_data_sdk.graph` observes a single run after each committed graph step.
It has no LangGraph, database or testing dependency. Keep one observer per run.
The coordinator should call it after merging parallel branches, in commit order.
The observer is single-writer. The host supplies stable node names and the
projection policy from code, never from provider responses.

```python
from catalyst_data_sdk.graph import GraphTimeline, append_event

trace = GraphTimeline(fields={
    "examined": int,
    "complete": bool,
    "coverage": ("partial", "completed"),
})
event = trace.record("collect", {
    "examined": 2,
    "complete": False,
    "coverage": "partial",
})
payload = event.model_dump(mode="json")
append_event(store, run_id, event, seq=transport_sequence)
```

Supply the **full current projection** on each call. Omission removes a previously
tracked key. Unknown fields are ignored. Arbitrary strings, nested objects, floats
and integers outside the signed JavaScript safe range cannot become projected
values. Use only public operational counters, flags and enumerated status labels.
Do not encode prompts, model text, subject identifiers or secret material in
labels, allowed values or counters. The observer has no knowledge of the business
meaning of a counter. Keep private graph state in its original access boundary.

Version 1 events use a one-based sequence within the timeline. Added values,
changes with before and after values, and removed prior values are disjoint.
A step without changes still records a sequence. Persist the entire event,
including version, under the host's opaque run key. To reconstruct the projection
at step N, call `trace.replay(events[:N])` with the same allowlist. Replay starts
empty and atomically replaces the observer only if every event validates. The
host must enforce run isolation, integrity and authorized access. Replay validates
state transitions and order within a prefix. It cannot detect a missing tail or
authenticate content. This operational trace is independent of Bronze originals,
LangGraph execution checkpoints and compatibility baselines.

### Sibling integrations

- Catalyst LLM's `catalyst_langgraph.persistence.event_store.EventStore` accepts
  `insert(run_id, seq, kind, payload)`. The optional `append_event` adapter uses
  kind and payload type `graph_state`. Omit `seq` for a dedicated trace starting at
  zero or allocate it from the parent stream for interleaved events. Keep the
  timeline sequence in the payload. Existing store versions group custom events
  under the generic agent node. Use payload `node_name` to identify the step.
  This adapter targets the persistence API only. It does not extend chat SSE
  types. The store may be disabled or asynchronous. Use a durable journal as
  the replay authority.
- Catalyst Data's StateInspector groups events by `node_name`. The adapter
  exposes that label and preserves the SDK's `node`. A consuming inspector must
  select the run, filter `graph_state`, order by transport sequence and unwrap
  payload fields `type` and `node_name` before SDK replay. Document chunks,
  model reasoning, prompts and raw inputs do not belong in this mapping.
