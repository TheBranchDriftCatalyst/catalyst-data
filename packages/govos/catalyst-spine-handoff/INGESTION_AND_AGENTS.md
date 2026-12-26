# Dagster, agent interpretation, and MCP integration contracts

**Version:** 0.2 · **Status:** contract design; P0 subset explicitly bounded below.

The spine is the configuration and institutional-state authority, backed by PostgreSQL. Dagster orchestrates ingestion assets; external agents perform research/interpretation; Neo4j displays a projection. These responsibilities do not become interchangeable because they share entity IDs.

## 1. P0 versus later

**P0:** store source/asset binding descriptors, export configuration/target snapshots, define typed ingestion/interpretation envelopes, and exercise the contracts with small synthetic fixtures. Implement a narrow policy decision boundary and persist provenance. No live LLM, Dagster installation, remote MCP server, or automatic research execution is necessary.

**P1:** implement actual Dagster asset definitions in the appropriate existing ingestion project, expose an authenticated MCP adapter, evaluate model extraction, turn on selected automatic policies, and build richer exploratory/forecast views.

Do not build generic stubs claiming working integrations. UI actions are explicitly “not connected” until an implementation exists.

## 2. Spine configuration is a control input, not executable pipeline code

The spine owns which institutional targets and bindings exist, which source selectors are enabled, relevant cadence/coverage policy, and the active ontology/assessment/reducer versions. The external pipeline owns Python asset definitions, I/O managers, schedules, sensors, rate limiting, checkpoints, retries, and backfills.

Each external run records a **configuration snapshot** with dataset/epoch, `configuration_revision`, `spine_revision`, binding versions, selectors, target policy, and digest. It does not read partially changing control rows throughout the run and pretend they form one snapshot.

Use allowlisted connector keys and typed selectors. Store secret references, not secrets. Do not store executable scraping code, arbitrary Cypher, or model-supplied Python as configuration.

## 3. Suggested Dagster asset stages

Asset definitions describe persistent outputs and their computation/materialization. The following names are **proposed logical stages**, not claims about `../catalyst-data`. [S16](SOURCES.md#s16)

| Logical asset | Durable output | Ownership |
|---|---|---|
| `spine_control_snapshot` | Retained versioned configuration/target manifest | Spine API exports; ingestion store retains input snapshot |
| `congress_nomination_snapshots` | Versioned source responses/artifacts with completeness metadata | External acquisition asset |
| `normalized_nomination_actions` | Typed normalized action records with evidence locators | External deterministic adapter |
| `interpreted_institutional_claims` | Persisted interpretation output and assertion proposals, where needed | External agent/interpretation asset |
| `spine_update_receipts` | Accepted intake receipt with claim outcomes and PG revision | Asset submits commands; spine owns resulting state |
| `spine_graph_observation` | Observed applied graph revision/digest | Observe the spine projector; do not create a competing graph writer |

Optional interpretation is not a mandatory LLM hop for every record. Structured source fields and known mappings should be handled deterministically where sufficient. Unfamiliar prose, canonical seat matching, cross-document resolution, or ambiguous scope can use an agent, which may return unresolved alternatives.

Dagster can represent externally maintained assets. The canonical PG state and Neo4j projection may be external/observed data products rather than recomputed by a second asset implementation. Observation and materialization are not the same operation. [S18](SOURCES.md#s18)

### Asset granularity and partitions

Prefer stable asset groups by source and record family. Person/seat IDs are record selectors or target contexts, not necessarily one dynamically generated asset definition per person. Group shared source acquisition to avoid repeated full API crawls.

Select partition keys based on actual connector semantics: source record, date window, or a documented combination. Do not claim time partitioning alone guarantees a complete government-state snapshot. Late updates to old nominations require a lookback/reconciliation policy; a once-read partition is not permanently immutable just because a run succeeded.

The external project's partition/checkpoint design must be discovered before implementation. P0 stores a `partition_contract` descriptor without installing a scheduler.

### Asset checks versus acceptance

Use checks for payload schema, snapshot/page completeness, source identity, date parsing, deduplication, and expected coverage. Dagster checks are pipeline data-quality mechanisms; they do not independently establish legal/organizational truth. Configure blocking behavior explicitly where the integration requires it rather than assuming any failing check prevents downstream execution. [S17](SOURCES.md#s17)

A successful materialization can yield zero accepted institutional claims. A successfully recorded batch can contain deferred claims. Track these outcomes separately.

## 4. Feedback loops without circular same-run dependencies

The system has a legitimate feedback loop across time:

```text
configuration snapshot R
  -> acquire/interpret
  -> submit update
  -> authoritative state R'
  -> later explicitly selected work
```

This is not a self-dependent asset definition. Use immutable run inputs and later triggers. R' can be greater than R+1, or the original revision for an idempotent retry.

Keep `configuration_revision` separate from the global institutional revision. A new claim about an occupant does not automatically change every connector's configuration. Changes can affect target selection, but the external scheduler must subscribe to relevant event types and selection deltas, not “rerun everything whenever any node changes.”

Projection acknowledgments and telemetry do not publish institutional-change events. Candidate research requests have stable deduplication identities, budgets, and scope; a hypothesis must not recursively generate unlimited research merely because it was projected.

P0 does not implement this scheduling loop. Its descriptors and event taxonomy must not preclude the separation.

## 5. Intake and idempotency

External assets submit a versioned batch to the spine command boundary. Relevant fields are specified in `SPEC.md §12` and illustrated under `examples/`.

Use stable batch identity derived from source/binding version, source snapshot/content version, partition/selector, extractor or interpretation version, and a canonical payload hash. A Dagster retry's new `run_id` is an attempt identifier, not a new semantic batch identity.

Keep command identity separate from input context: the run's input spine revision says what it saw; an operator's `expected_revision` is a concurrency precondition. For ingesting newly observed events, apply current intake policy to the preserved input context rather than automatically rejecting every batch because an unrelated command advanced the spine.

If relevant binding policy changed or the binding was disabled, retain the incoming evidence/context and defer or quarantine publication as required by the new policy. Do not silently treat the run as though it used today's configuration.

P0 can treat a small valid batch atomically: syntactically invalid envelopes fail without partial intake; valid but uncertain claims can be stored as deferred alongside accepted ones in the same PG transaction. A future large batch needs explicit chunk identities and a completion manifest. Never advance acquisition checkpoints past records not durably retained.

External raw/staging tables may be in a separately owned database/schema, but the asset I/O manager must not write the spine's canonical `assertions`, `published_facts`, or `dataset_state` tables directly. Use the API or shared application service with the same validation/transaction protocol.

## 6. Agent interpretation contract

An agent receives bounded canonical context, relevant predicate definitions, explicit source versions/passages, and an output schema. It returns:

```text
InterpretationRun:
  producer/model/extractor identity and version
  prompt/template/configuration identifiers
  exact input evidence versions and input spine context
  proposed assertions/events
  entity-resolution candidates and unresolved alternatives
  source locators for each claim
  explicit assumptions and structured justification summary
  optional separately labeled confidence assessments
  external artifact/trace references
```

Retain the accepted interpretation output, not just a prompt and a hope that rerunning it reproduces the result. A new interpretation version is an additional record. Domain and graph rebuilds do not invoke a model. Hidden model chain-of-thought is not required.

An agent's result can be supported extraction, interpretation, hypothesis, or forecast. Treat `production_method`, `claim_kind`, `assessment`, and `publication_mode` independently. Human origin is not automatically higher quality and LLM extraction is not automatically speculation.

Model confidence can be omitted. A self-reported score is not an empirically calibrated probability. Any future calibration must reference an evaluation version and target task; do not multiply correlated confidence numbers or count repeated use of one source as independent support.

## 7. Automatic acceptance without unrestricted agent writes

Policies are versioned, scoped application rules. A policy may automatically accept a recognized source event or explicit extraction after checks for:

```text
allowed actor / source class / predicate
resolved canonical identities and event scope
valid source/effective/observation dates
exact supporting source locators
no disqualifying conflict
required quality/evaluation gates
permitted publication mode and state-machine effect
```

Examples:

| Candidate | Default treatment |
|---|---|
| Tested structured nomination action, exact target identifiers | Eligible for automatic event acceptance |
| Explicit service/roster statement with unambiguous person/seat/date semantics | Eligible under the seat/source policy, not a universal shortcut |
| Unknown action, uncertain seat identity, contradictory dates | Retain proposal; defer or research |
| Inferred service start from confirmation alone | Do not establish institutional occupancy |
| Plausible leadership-change explanation without sufficient direct support | Exploratory hypothesis; preserve assumptions |
| Ontology/predicate change, entity merge, policy activation | Separate privileged governance operation |

Sources establish claims within their evidentiary scope. “Agency reports X” can be accepted as an attributed observation without accepting every underlying assertion about X. The specification does not impose a blanket official-source-only rule or universal human approval gate.

A policy service's authenticated identity creates the `ReviewDecision`. A submitted `accept` field does not grant authority. Manual commands may request acceptance only under the caller's actual permissions.

## 8. Propagation and uncertainty

Deductive rules can consume eligible facts. Hypotheses may feed additional provisional hypotheses. Forecasts have their own target/horizon/resolution semantics. No inference hop alone promotes provisional support into established institutional state.

Represent each derivation with a versioned rule/run, premise references, and explicit assumption references. A proposition can have more than one derivation. Retraction invalidates individual paths, then withdraws unsupported dependent publications; retain an independently supported eligible path.

Reject dependency cycles in the derivation DAG, bound fanout/depth, and prevent generated conclusions from re-entering as independent external evidence. The institutional graph's legitimate cycles and the ingestion system's repeated runs over time are different structures.

P0 exercises these boundaries with small synthetic pure-function fixtures. A full incremental truth-maintenance engine, general abductive reasoner, probabilistic graph model, or forecast UI is deferred.

## 9. MCP: thin future adapter, not a second state authority

Use MCP to expose typed tools and contextual resources over existing application services. It does not supply the ontology, acceptance model, or workflow semantics by itself. MCP supports schemas and server-side input/access validation. [S19](SOURCES.md#s19)

Proposed tool surface:

| Tool | Service behavior |
|---|---|
| `spine.search_entities` | Canonical PG-backed identity resolution candidates |
| `spine.get_context` | Bounded graph/context, explicit revision/effective date/publication mode |
| `spine.get_evidence` | Evidence records and precise retained locators |
| `spine.propose_assertions` | Typed command submission; no raw SQL/Cypher |
| `spine.preview_projection` | Dry-run proposed domain effects; no lasting policy decision |
| `spine.explain_fact` | Immutable publication/premise/decision explanation |

Expose ontology/predicate definitions, source-binding descriptions, active policy descriptions, and configuration snapshots as versioned resources. Require explicit `institutional`, `exploratory`, or `forecast` mode; return unsupported for unimplemented modes.

The adapter authenticates the caller and invokes the same service/receipt boundary. Policies—not an agent's prompt—control publication. There is no arbitrary write-Cypher tool and no direct canonical database credential handed to research agents.

## 10. External research and OTEL stay external

Research targets carry canonical person/seat/organization IDs, source/asset bindings, evidence references, role context, and requested cadence. External findings refer back to those IDs and preserve their original role/time context.

Only relevant compact institutional updates/claim references return through spine commands. Research run history, raw articles, model conversations, full findings, and execution telemetry remain externally owned. OTEL trace IDs help correlation but do not establish claim validity or grant mutation authority.
