# Sources and provenance for the handoff

The architecture and implementation requirements are proposed design decisions. The sources below support specific API, process, or database behavior; they are not evidence for every institution in the owner's diagrams.

The original references were compiled for v0.1 on **2026-10-05**. This v0.2 revision additionally consulted PostgreSQL, Dagster, MCP, provenance, and SQLAlchemy/Alembic documentation and rechecked Neo4j transaction/concurrency documentation on that date. Inherited government/process references were retained, not used to re-audit current officials or legal developments. Documentation can change; pin and test the implementation versions.

## Owner-provided material

**U1 — Current project requirements.** The owner specified Neo4j, durable office/seat identity, initially manual heads, eventual action-driven changes, source bindings, external daily research/OTEL, a sibling `../catalyst-data` proof of concept, and an initial seeded web visualization.

**U2 — Original chart text.** Included unchanged as `input/original-government-charts.md`. The corresponding source lines are in the CSV inventories. This is a user-supplied modeling input, not an authoritative government publication.

**U3 — Prior conversational audit.** Summarized as a review checklist in `INPUT_REVIEW.md`. Primary-source verification is still required before accepting a chart correction as a current institutional fact. This handoff does not preserve a speculative legal assertion merely because it appeared earlier in the conversation.

**U4 — Updated owner requirements.** The owner requested incorporating agent interpretation/automatic acceptance, prioritizing initial spine construction, expecting Dagster data assets, and adding PostgreSQL with the graph as a pure projection. This revision selects PostgreSQL as authoritative. The dictated phrases “gangster data assets” and “post/PG” are interpreted as Dagster software-defined assets and PostgreSQL.

**U5 — Prior inference discussion.** The owner approved separating model interpretation from reproducible projection, provisional propagation, policy-based acceptance, and a thin future MCP interface. The exact schemas and phase boundaries are proposed implementation decisions.

**U6 — Sibling repository.** `../catalyst-data` was not accessible for inspection while preparing this package. Its actual interfaces and existing Dagster definitions must be established by the coding agent locally.

<a id="s1"></a>

## S1 — U.S. Senate: About Nominations

URL: `https://www.senate.gov/about/powers-procedures/nominations.htm`

Supports distinguishing presidential nomination, Senate advice and consent, and appointment. Use this for the consent-process distinction, not as evidence that any named person currently occupies a seat.

<a id="s2"></a>

## S2 — Library of Congress: Congress.gov nomination endpoint documentation

URL: `https://github.com/LibraryOfCongress/api.congress.gov/blob/main/Documentation/NominationEndpoint.md`

Machine-readable documentation source: `https://raw.githubusercontent.com/LibraryOfCongress/api.congress.gov/main/Documentation/NominationEndpoint.md`

Supports nomination case/part/item modeling, nominee and position locators, and retrieval of action history. The API's shape is not proof of an actual appointment or service start. Preserve source identifiers and evidence for the particular record being interpreted.

<a id="s3"></a>

## S3 — Neo4j Python driver: Run your own transactions

URL: `https://neo4j.com/docs/python-manual/current/transactions/`

Supports managed read/write transactions, retry-safe callbacks, parameterization, explicit database selection, and driver/session lifecycle rules. In v0.2 these facilities govern the graph read/projector implementation. Canonical command/receipt/outbox transactions now belong to PostgreSQL, not Neo4j.

<a id="s4"></a>

## S4 — Neo4j Operations Manual: Concurrent data access

URL: `https://neo4j.com/docs/operations-manual/current/database-internals/concurrent-data-access/`

Supports explicit consideration of read-modify-write locking, transaction-held locks, and concurrency behavior. Supports projector-state locking and the need to detect concurrent graph changes during reads. Authoritative domain serialization now uses PostgreSQL row locks; Neo4j constraints do not enforce the canonical temporal model.

<a id="s5"></a>

## S5 — Neo4j Cypher Manual: Create constraints

URL: `https://neo4j.com/docs/cypher-manual/current/schema/constraints/create-constraints/`

Supports node/property uniqueness syntax and the edition limitations of existence, type, and key constraints. Test migrations against the exact chosen Community Edition image.

<a id="s6"></a>

## S6 — OpenTelemetry: Signals

URL: `https://opentelemetry.io/docs/concepts/signals/`

Supports the distinction between operational telemetry signals and the proposed system's persistent institutional/evidence model. A telemetry backend is an external integration, not the spine's canonical database.

<a id="s7"></a>

## S7 — Cytoscape.js official documentation

URL: `https://js.cytoscape.org/`

Supports graph rendering, interactions, layouts, and compound display grouping. Display groups are an interface construct, not automatically a legal hierarchy.

<a id="s8"></a>

## S8 — FastAPI: Features

URL: `https://fastapi.tiangolo.com/features/`

Supports the selection of a typed OpenAPI/JSON-schema-oriented backend boundary.

<a id="s9"></a>

## S9 — Pydantic: Models

URL: `https://docs.pydantic.dev/latest/concepts/models/`

Current documentation may redirect to Pydantic's consolidated documentation site. Supports validated model contracts. Domain invariants and temporal overlap checks still require explicit application logic.

<a id="s10"></a>

## S10 — Neo4j: Property, structural, and constructed values

URL: `https://neo4j.com/docs/cypher-manual/current/values-and-types/property-structural-constructed/`

Supports Neo4j's node/relationship/property distinctions and the need not to treat nested application JSON as arbitrary graph property values. Addressable assertion/fact nodes are the proposed solution for provenance about relationships.

<a id="s11"></a>

## S11 — CloudEvents

URL: `https://cloudevents.io/`

Supports the choice of a standard event envelope. No message broker or delivery service is required by this specification's P0 scope.

<a id="s12"></a>

## S12 — OpenTelemetry Metrics SDK: Cardinality limits

URL: `https://opentelemetry.io/docs/specs/otel/metrics/sdk/`

Supports bounded metric attribute sets. The specific logging and metric conventions in `SPEC.md` are proposed application policies.


<a id="s13"></a>

## S13 — PostgreSQL: Explicit locking

URL: `https://www.postgresql.org/docs/current/explicit-locking.html`

Supports `SELECT ... FOR UPDATE` row-lock semantics. Dataset-level serialization and commit-ordered revision allocation are application protocol choices built on those primitives.

<a id="s14"></a>

## S14 — PostgreSQL: Transaction isolation

URL: `https://www.postgresql.org/docs/current/transaction-iso.html`

Supports the READ COMMITTED versus REPEATABLE READ visibility distinction and transaction-retry requirements. Snapshot export and the two-database consistency contract are proposed design decisions, not PostgreSQL-provided cross-database atomicity.

<a id="s15"></a>

## S15 — PostgreSQL: JSON types

URL: `https://www.postgresql.org/docs/current/datatype-json.html`

Supports JSONB storage/indexing characteristics and the distinction from retaining original source bytes. Core relational keys and application schema validation remain necessary.

<a id="s16"></a>

## S16 — Dagster: Assets

URL: `https://dagster.io/docs/guides/build/assets`

Supports software-defined assets as persistent data products and materialization as producing/storing them. Proposed institutional asset stages, binding formats, and ownership boundaries are this application's design.

<a id="s17"></a>

## S17 — Dagster: Testing assets with asset checks

URL: `https://dagster.io/docs/guides/test/asset-checks`

Supports data-quality checks and their explicit execution/blocking configuration. A passed pipeline check is not automatically an accepted institutional claim.

<a id="s18"></a>

## S18 — Dagster: External assets

URL: `https://dagster.io/docs/guides/build/assets/external-assets`

Supports representing externally maintained data products and reporting their state without assigning competing production ownership to Dagster.

<a id="s19"></a>

## S19 — Model Context Protocol: Tools

URL: `https://modelcontextprotocol.io/specification/latest/server/tools`

The checked page resolved to the 2026-07-28 specification. Supports typed tool definitions and server-side validation/access control. The proposed `spine.*` tool names are not pre-existing MCP standard tools. Pin the actual protocol/SDK version during implementation.

<a id="s20"></a>

## S20 — W3C: PROV Overview

URL: `https://www.w3.org/TR/prov-overview/`

Conceptual reference for entities, activities, and agents in provenance. This handoff borrows the distinctions without requiring an RDF/OWL/PROV implementation in P0.

<a id="s21"></a>

## S21 — SQLAlchemy: Asynchronous I/O

URL: `https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html`

Supports async session/transaction patterns and session isolation between concurrent tasks. SQLAlchemy/Psycopg are selected stack components, not already-installed project dependencies.

<a id="s22"></a>

## S22 — Alembic documentation

URL: `https://alembic.sqlalchemy.org/en/latest/`

Supports the selected PostgreSQL migration tooling. The handoff contains schema requirements, not tested application migrations.

## Verification limits

This is an implementation handoff, not an audit-complete federal registry. No real current heads were researched or assigned. No current legal ruling, dissolution date, or complete branch membership list is certified here. The extracted inventories are explicitly marked unverified.

The runtime repository, sibling repository, application dependencies, database migrations, and application tests have not been executed or verified by this handoff. Only the handoff artifacts and inventory extraction were produced and checked.
