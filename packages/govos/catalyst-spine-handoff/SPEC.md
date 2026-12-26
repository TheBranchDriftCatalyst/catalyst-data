# Catalyst Spine — Greenfield Implementation Specification

**Version:** 0.2 — PostgreSQL authority / Neo4j pure projection  
**Prepared:** 2026-10-05  
**Working repository name:** `catalyst-spine`  
**First release:** construct the institutional spine in PostgreSQL, project it into Neo4j, and explore it in a web UI  
**Audience:** an implementation agent operating inside a greenfield Git repository

**Supersedes:** version 0.1. PostgreSQL—not Neo4j—is now authoritative. This is a replacement architecture, not a second competing write path. See `CHANGELOG.md`.

## 0. Product intent and non-negotiable boundaries

Build the persistent institutional map that answers: **what organizations and offices exist, how they relate, who occupies each office, what supports those statements, and which external systems should research them?**

The spine is the system's **configuration and institutional-state authority**. It owns stable identity, source/asset bindings, policy configuration, interpreted claims, decisions, and typed institutional state transitions. PostgreSQL persists that authority. Neo4j is a disposable, rebuildable graph read model of selected PostgreSQL state. The spine is a logical application, not a synonym for either database.

The purpose is public accountability: make institutions, officeholders, institutional actions, and changes inspectable and traceable. This repository is the identity, structure, and configuration foundation for a larger system, not the research platform or ingestion orchestrator.

### Owner requirements

1. Use **PostgreSQL as the authoritative store** and **Neo4j as a pure graph projection**. Do not implement bidirectional synchronization or authoritative direct Neo4j edits.
2. Construct and seed the spine first; provide a basic interactive graph UI. Do not make autonomous ingestion a prerequisite for the first useful result.
3. Keep offices/seats stable while occupants change. Initially support manual heads with evidence or explicit observation status.
4. Eventually interpret institutional records using structured parsers and AI agents. Both produce typed, evidence-linked assertions; policies determine their permitted effects.
5. Permit automatic acceptance and provisional inference. Do not require a human to verify every claim, and do not erase uncertainty when claims are propagated.
6. Future ingestion is expected to use **Dagster software-defined assets**. The owner's dictated references to “gangster data assets” and a “post/PG database” are interpreted as Dagster assets and PostgreSQL.
7. External pipelines read versioned spine configuration and submit observed/interpreted updates through the same application command boundary. They do not own institutional state machines.
8. Daily research agents and their OTEL platform remain **external**. Store compact references and relevant institutional updates, not the whole research corpus or execution history.
9. Inspect `../catalyst-data` read-only if accessible. Reuse actual discovered interfaces; do not assume them, modify that repository, or introduce required relative-path imports.
10. Preserve future MCP access through a thin adapter over the application services. Live MCP, LLMs, Dagster deployments, notifications, and comprehensive appointment automation are later milestones.

### Critical interpretation of “each node is a seat”

The durable **public-office nodes** are seats. Organizations, people, evidence, processes, assets, and display categories are not all offices.

```text
(Person) -- OCCUPIES --> (Seat) -- SEAT_OF --> (Organization)
                           |
                           +------ LEADS ----> (Organization)
```

`SEAT_OF` associates a seat with an institution. `LEADS` identifies a particular leadership role. An institution's `heads[]` is derived through its leadership seats, not stored as a mutable person's name. Collective institutions may have several leadership roles; do not invent a single chief-executive seat.

### Normative document order

`SPEC.md` governs scope and architecture. `POSTGRES_PROJECTION.md` specifies the storage/projection protocol. `INGESTION_AND_AGENTS.md` specifies future-facing contracts and their P0 subset. `INPUT_REVIEW.md` preserves the original chart reconciliation work. No supplemental example authorizes a feature explicitly deferred here.

## 1. Release scope — construct the spine before the machinery

| Capability | P0: first working release | P1 and later |
|---|---|---|
| Persistence | PostgreSQL identity, claims/decisions, configuration, state, publication records, outbox | Larger datasets and incremental reducers |
| Graph | One-way PostgreSQL → Neo4j projector; rebuild and consistency verification | Incremental projection, analytical projections |
| Data | Reviewed structural seed; original inventory retained with unresolved coverage | Live reconciliation and bulk officeholder coverage |
| UI | Eight named views, search, filters, bounded expansion, inspectors, graph-lag status | Rich inference overlays, historical/analytical navigation |
| Heads | Small evidence-aware manual editor and temporal leadership derivation | Automatic source-based updates under tested policies |
| Interpretation | Typed assertion/interpretation/decision contracts; synthetic policy fixtures | Live LLM interpretation, evaluation, probabilistic analytics |
| State machines | Small typed reducers for occupancy; nomination contract fixtures | More appointment, legislative, electoral, and court processes |
| Dagster | Asset/source-binding descriptors, configuration export, ingestion-envelope fixture | Actual asset definitions, schedules, partitions, backfills |
| MCP | Documented tool contracts over existing services; no required running server | Authenticated MCP adapter |
| Research | Read-only target export and compact references | External daily agents and research result integration |
| Events | PostgreSQL outbox and cursor-based feed; local graph projector | Notification delivery, subscriptions, webhooks |
| Telemetry | Structured logs, optional operational OTEL export | Separate research/OTEL platform |

The **first demonstration gate** is reviewed seed → PostgreSQL → Neo4j → web UI. The graph must be real and rebuildable. Manual heads follow on this same path. Do not implement the live ingestion/inference platform to reach this gate.

P0 requires PostgreSQL, Neo4j, the application, and the UI. It must not require an API key, LLM, running Dagster instance, `catalyst-data` service, OTEL collector, broker, CDC service, object store, or live government site for ordinary seeded operation. Installation may download pinned dependencies/images. Federal grounding may use public sources during seed preparation; automated workflow tests use local synthetic evidence.

Explicitly defer a generic workflow DSL, autonomous agent framework, universal legal interpreter, vector store, data lake, full event-sourced reconstruction of every entity, distributed reasoner, arbitrary Cypher interface, and production multi-user authentication. Keep the contracts extensible without pretending deferred integrations are connected.

## 2. Architecture and stack

Implement one backend codebase, a lightweight projector process from that codebase, one frontend, PostgreSQL, and Neo4j. This is not a microservice rollout.

```text
 Seed / manual UI                 External, later
        |                Dagster assets / AI agents / MCP
        |                           |
        +-------------+-------------+
                      v
            Typed spine command API
                      |
     validation + policy + typed state reducers
                      |
                      v
     PostgreSQL — AUTHORITATIVE SPINE
     identities / seats / assertions / evidence refs
     decisions / versions / config / process state
     published facts / derivations / outbox / receipts
          |                  |                 |
          |                  |                 +--> config / targets /
          |                  |                      changes exports
          |                  v
          |          local one-way projector
          |                  |
          |                  v
          |           Neo4j — READ MODEL
          |           copied nodes + relationships
          |                  |
          +---- details -----+---- graph traversal
                             |
                       FastAPI / React UI

External ingestion reads a versioned config snapshot, then submits new
observations/interpretations to the command API. It never writes graph edges.
```

### 2.1 Ownership

| Concern | Owner |
|---|---|
| Canonical entity IDs, office definitions, facts, evidence references | PostgreSQL, through spine services |
| Active ontology/policy/configuration versions and source/asset bindings | PostgreSQL; code/config files supply versioned definitions |
| Nomination, occupancy, review, and ingestion-receipt state | Typed spine reducers persisted in PostgreSQL |
| Traversal and visual graph layout inputs | Rebuildable Neo4j projection |
| Scraping, asset materialization, scheduling, retries, backfills | External Dagster/catalyst-data pipeline |
| Agent execution, full research artifacts, research telemetry | External research platform |
| Optional telemetry from the spine itself | External OTEL destination; non-authoritative |

A successful canonical mutation commits **only in PostgreSQL**. Neo4j catches up afterward. Never attempt to make one business transaction span PostgreSQL and Neo4j. A graph outage does not invalidate a successful PostgreSQL commit.

### 2.2 Selected stack

- Python/Poetry; FastAPI; Pydantic v2; SQLAlchemy 2.x with Psycopg 3 for PostgreSQL; Alembic migrations.
- Official Neo4j Python driver in the projector and graph-query repository; no mandatory OGM, APOC, GDS, triggers, or Enterprise-only features.
- TypeScript strict mode; React; Vite; pnpm; Cytoscape.js.
- PostgreSQL and Neo4j Community Edition pinned to compatible supported versions/images.
- pytest, Hypothesis, Ruff, strict Python type checking; Vitest and Playwright.
- JSON structured logging and optional OpenTelemetry export.
- Docker Compose; macOS-first, Linux-supported, Windows/WSL documented.

Choose one consistent database I/O approach. Prefer async SQLAlchemy sessions and async Neo4j access in async handlers; keep a session per request/task and explicit transaction scope. Do not block an async event loop with synchronous database calls or share a mutable session across concurrent tasks. [S21](SOURCES.md#s21)

At bootstrap, resolve compatible supported versions and record/pin runtime versions, image versions/digests, `poetry.lock`, and `pnpm-lock.yaml`. Do not use `latest`. Verify platform support on the developer's architecture. Alembic owns PostgreSQL schema migrations; Neo4j has a small, separate projection-schema migration set. [S22](SOURCES.md#s22)

Stack facilities support the implementation; they do not replace application invariants. FastAPI/Pydantic provide typed contracts and Cytoscape.js provides graph interactions. [S7](SOURCES.md#s7), [S8](SOURCES.md#s8), [S9](SOURCES.md#s9)

## 3. Identity, institutions, and taxonomy

### 3.1 Stable identifiers

All persistent domain entities receive a globally unique, application-owned `id`. Seed IDs may be human-readable URNs, such as `urn:catalyst:seat:us-federal:attorney-general`, but are immutable after publication. Treat their readable segments as identifiers, not automatically regenerated slugs.

For newly discovered people, use opaque generated IDs. Names, office titles, agency acronyms, URLs, and database-internal IDs are not canonical identity keys. PostgreSQL allocates/persists the canonical IDs; Neo4j copies them unchanged.

Every entity supports:

```text
id, entity_type, canonical_name, aliases[], lifecycle_status,
created_at, updated_at, dataset_id
```

External identifiers are namespaced: `(source_system, namespace, value)`. Only enforce one-to-one mappings when the identifier actually identifies a single entity; source locators and process ordinals may identify records rather than people.

Renaming an organization does not automatically create a new organization. A legal abolition and successor organization do not automatically constitute a rename. Record an explicit, sourced identity/continuity decision. Namesakes never merge solely on name similarity.

### 3.2 Domain entity types

| Type | Purpose |
|---|---|
| `Organization` | An institution, department, agency, chamber, committee, court, board, or corporation |
| `InstitutionalScope` | A jurisdictional or branch-level scope; not a fabricated institution with a head |
| `Seat` | A durable office or individually identifiable position |
| `Person` | An individual, independent of current or former offices |
| `Taxon` | A classification concept, with explicit broader/narrower taxonomy relationships |
| `NominationCase` | A particular nomination proceeding; not an officeholder |
| `NominationItem` | A specific nominee/position item within a nomination proceeding |
| `InstitutionalAction` | An observed action concerning a process or institution |
| `SourceSystem` | A named source provider, such as Congress.gov |

A seat may be executive, legislative, judicial, administrative, advisory, or collegial. Do not assume every seat uses presidential nomination and Senate consent. Record `selection_method` as descriptive metadata and source it when used to drive behavior.

### 3.3 Leadership is plural and role-specific

A seat's leadership relation includes a controlled `leadership_kind`, for example `executive_head`, `chair`, `presiding_officer`, or `administrative_head`. These labels do not confer additional powers.

A person may occupy several seats. An organization may have several distinct leadership roles. A commission's chair and its individual members are different seats. Acting service, substantive service, and delegated performance are not silently collapsed.

Support seat-level cardinality policies rather than a graph-wide one-person-per-organization rule. The default is one unambiguous substantive occupant per seat. Different people with overlapping assertions must be surfaced as a conflict unless a reviewed, explicit seat/capacity policy permits the overlap.

Do not manufacture numbered positions for a collective body unless their identity can be justified. For congressional district and seat continuity across reorganizations or redistricting, require explicit identity mapping instead of assuming a reused district number means unchanged jurisdiction.

### 3.4 Ontology, taxonomy, and navigation are separate

- The **ontology** defines node types, allowed relationship types, qualifiers, and validation rules.
- The **taxonomy** classifies entities; multiple classifications can apply in parallel and be scoped to different legal purposes.
- A **view definition** decides what to display and how to group it.

A view group such as “independent agencies” is not a fourth constitutional branch. An organization appearing in multiple views remains one canonical organization. Namespace display IDs as `view.*`; they must not collide with entity IDs.

Keep predicate/type definitions and reducer implementations in version-controlled code/configuration. Load an immutable definition version and activate it through a reviewed configuration command in PostgreSQL; the active version is part of each run/projection contract. P0 is not an OWL/RDF reasoner. Reserve stable IRIs/URNs so RDF/SHACL export can be added without redefining identity. Database configuration selects allowlisted implementations; it is not executable Python/Cypher supplied by an agent.

## 4. Typed relationship registry

Every relationship must answer one specific question. Do not admit an unlabeled `RELATED_TO` relation into the core institutional structure.

| Predicate | Domain → range | Interpretation |
|---|---|---|
| `COMPONENT_OF` | Organization → Organization | Immediate organizational containment, within a stated scope |
| `IN_SCOPE` | Organization → InstitutionalScope | Membership in a specified institutional/jurisdictional scope |
| `SEAT_OF` | Seat → Organization | The office belongs to/is associated with this institution |
| `LEADS` | Seat → Organization | This office supplies a specified leadership role |
| `OCCUPIES` | Person → Seat | Supported service/tenure interval in a specified capacity |
| `REPORTED_OCCUPANT` | Person → Seat | A dated roster observation, not a reconstructed tenure |
| `MEMBER_OF` | Seat or Organization → Organization | Reviewed institutional membership; not general subordination |
| `ADVISES` | Organization or Seat → Organization or Seat | Advisory relationship |
| `NOMINATES_FOR` | Organization or Seat → Seat | Specified nomination capability, not a nomination event |
| `CONSENTS_FOR` | Organization or Seat → Seat | Specified consent capability, not a confirmation event |
| `APPOINTS_TO` | Organization or Seat → Seat | Specified appointment capability |
| `REVIEWS_DECISIONS_OF` | Organization → Organization | Review authority with explicit jurisdiction/scope |
| `REGULATES`, `FUNDS`, `OWNS`, `GOVERNS` | Organization → Organization | Distinct, scoped legal/administrative relations |
| `CLASSIFIED_AS` | Entity → Taxon | Taxonomic classification, not containment |
| `BROADER_THAN` | Taxon → Taxon | Taxonomy structure only |
| `HEADS` | Person → Organization | Derived shorthand through a specific occupied leadership seat |

Also register typed literal assertions such as `VACANCY_STATUS` (Seat → a vacancy/status value), `LIFECYCLE_STATUS` (Entity → a lifecycle value), and `NOMINATION_OUTCOME` (NominationItem → a scoped outcome value). These produce status fields rather than relationships to invented literal nodes; vacancy assertions still require evidence and temporal scope.

Add a predicate only with domain/range rules, temporal behavior, evidence requirements, display label, and tests. Qualifiers include `scope`, `capacity`, `condition`, and relevant authority references.

Capabilities and occurrences are different. A Senate consent capability can persist while an individual nomination is rejected. Rejection must not delete the institution's constitutional capability.

No general transitive closure of authority is permitted. `A regulates B` plus `B owns C` does not produce `A commands C`. An institutional path is not proof of control, misconduct, or causation.

Validate cycles where the specific predicate requires acyclicity—such as immediate administrative containment or the taxonomy. Do not prohibit all cycles in the overall graph; cross-institutional powers need not form a tree.

## 5. Evidence, assertions, interpretation, and acceptance

Distinguish **what a source says**, **what a human or machine inferred**, **what policy accepted**, and **what a rule derived**. These records are canonical PostgreSQL data; a Neo4j copy is never their only surviving record.

### 5.1 EvidenceRecord

```text
id, dataset_id, source_system_id, source_record_id, source_version,
source_url, source_published_at?, source_updated_at?, retrieved_at,
content_sha256?, artifact_ref?, excerpt?, locator?, source_kind
```

Retain compact provenance in PostgreSQL. Full source artifacts remain in the ingestion/research store or local fixtures. Each changed response has a separate content version. A URL is not an immutable snapshot. Retain observation/publication/update/effective dates separately. A manual claim identifies its operator and evidence type rather than pretending to be an official record.

### 5.2 Assertion — immutable claim content

```text
id, dataset_id, subject_id, predicate, object_id? | literal_value?,
qualifiers, temporal_extent, evidence_ids[], asserted_by,
production_method, claim_kind, interpretation_run_id?,
created_at, supersedes_assertion_id?
```

Use a discriminated typed union for entity-valued versus literal-valued claims. Core subjects, objects, source links, and dependencies have foreign keys; JSONB is not a substitute for referential integrity.

Use separate dimensions, not `verified: true/false`:

| Dimension | Values/meaning |
|---|---|
| `production_method` | `structured_extraction`, `llm_extraction`, `human_entry`, `rule_derivation`, `model_inference` |
| `claim_kind` | `reported_observation`, `institutional_event`, `interpretation`, `hypothesis`, `forecast` |
| `assessment` | `pending`, `accepted`, `disputed`, `rejected`, `retracted`, `superseded`; derived from decisions/conflicts |
| `publication_mode` | `institutional`, `exploratory`, `forecast`, `review_only`; determined by policy, not by the submitting agent |

An LLM-extracted explicit statement can be institutionally publishable. A human-entered unsupported claim may remain review-only. Accepting a hypothesis for exploratory display does not make it institutional fact. P0 defaults to the institutional view; the advanced overlays are deferred, but their status fields and isolation rules are designed now.

### 5.3 InterpretationRun

Store an immutable record of a completed external interpretation:

```text
id, producer_id, producer_kind, input_evidence_versions[],
input_spine_revision?, configuration_version, ontology_version,
model_or_extractor_id, model_revision?, prompt_or_extractor_version,
parameters_digest?, output_assertion_ids[], created_at,
external_artifact_ref?, trace_ref?, declared_assumptions[],
confidence_assessments?, calibration_ref?
```

The output assertions and structured explanation/evidence locators are retained. Hidden model chain-of-thought is neither required nor part of the contract. Confidence may be absent or explicitly uncalibrated; never manufacture a numerical probability.

A graph rebuild **does not call an LLM**. New interpretation runs create new claims/versions. Persist the original interpretation so replay does not depend on a changing model or prompt. W3C PROV's entity/activity/agent distinction is a conceptual reference, not a requirement to implement RDF. [S20](SOURCES.md#s20)

### 5.4 ReviewDecision and acceptance policy

```text
id, assertion_id, decision, decision_actor_id, actor_kind,
reason, recorded_at, revision, supersedes_decision_id?,
policy_id?, policy_version?, checks[], publication_mode
```

Allowed decisions: `accept`, `reject`, `retract`, `supersede`, `defer`. Assessment is derived from append-only decisions plus explicit conflict handling. Machine acceptance requires a registered policy-service identity, policy/version, and recorded checks. Human acceptance identifies the human principal. A submitter cannot assign itself privileged acceptance by adding a field to its payload.

**No universal manual-verification requirement.** P0 implements reviewed-seed/manual policies and a synthetic structured-action auto-acceptance fixture. Future policies may automatically accept explicit source-supported extraction if source suitability, identifiers, scope, dates, predicate constraints, and conflict checks pass. Ontology/rule changes and entity merges use separate privileged governance commands.

Policy is predicate- and context-specific. A source can establish “the organization reports X” without establishing every underlying claim as objectively true. Automatic acceptance is not “the model said confidence > 0.95.” Store evaluated extractor/policy versions and evidence, and leave unresolved interpretation in review/exploratory state.

### 5.5 Conflicts and independent support

Keep incompatible claims with their evidence. Do not select the last-fetched webpage, a model's preferred answer, or an arbitrary score as an undocumented conflict resolution rule. An explicit policy or authorized decision can resolve a conflict; retain its rationale and superseded decisions.

Compatible independent support is attached to one semantic fact through separate derivations. Retracting one derivation must not remove a fact still supported by another eligible derivation. Repetition of one source by multiple agents is not independent corroboration. Source lineage and assumptions survive every propagation step.

## 6. Temporal semantics

Retain at least two time dimensions:

- **Effective time:** when the institutional fact applies.
- **Recorded time:** when the system learned, accepted, or corrected it.

P0 must retain both even though a full bitemporal query engine is not required.

### 6.1 Supported P0 temporal forms

1. `dated_interval`: ISO civil-date boundaries with half-open semantics `[valid_from, valid_to)`; an unknown end is open, not proven perpetual.
2. `observed_on`: a dated snapshot, such as a leadership page observed on a particular date.
3. `unknown`: unresolved dates retained for review; not automatically eligible for current-tenure inference.

Retain source date semantics. If a source provides a last day served rather than the date departure became effective, normalize explicitly and preserve the original value. A date must not be fabricated into an exact midnight timestamp.

Preserve source timestamps when present. Same-day transitions without enough ordering information must be shown with day-level precision or a conflict; the UI must not imply an invented second-by-second sequence.

A roster observation can establish “reported occupant as of this observation.” It cannot establish the legal appointment date or the beginning of the person's tenure.

### 6.2 Seat status and freshness

Return separate fields:

```text
occupancy_status:
  occupied | reported_occupied | explicitly_vacant | unknown | disputed | inactive
freshness:
  fresh | stale | not_checked
```

No occupant record means `unknown`, not `explicitly_vacant`. Expiration of the last known term does not prove nobody subsequently filled the seat. Stale data does not prove removal.

Vacancy requires a supported vacancy statement or interval. Known departure of the last recorded occupant alone does not establish an indefinitely vacant current office.

### 6.3 Effective-time filtering and storage revisions

Persist temporal extents in PostgreSQL, copy them into projected graph records, and filter against a server-captured `effective_on` date at read time. Do not depend on a stored `is_current=true` bit that becomes wrong when a date boundary passes.

P0 may show accepted occupancy history and current views. Do not ship a historical date slider unless every visible relationship in that view obeys the chosen date filter. A complete `known_at` historical query interface is a later feature; preserve the ledger necessary to build it. `spine_revision` is the authoritative PostgreSQL revision; `projection_revision` is what Neo4j has applied. Neither is an institutional effective date. A saved-but-not-yet-projected update is pending graph visibility, not a pending institutional action.

## 7. Derivation versus graph projection

There are two separate operations:

1. **Domain derivation:** versioned application rules interpret normalized, assessed PostgreSQL inputs and produce published fact versions, supports, and institutional state.
2. **Graph projection:** copy those selected published records into Neo4j. No research, model inference, acceptance decision, or new institutional transition occurs in the projector.

```text
PostgreSQL:
  EvidenceRecord + InterpretationRun
                 -> Assertion <- ReviewDecision
                 -> Derivation(s) -> PublishedFactVersion
                                         |
                    pure graph mapper ----+
                                         v
Neo4j:       ProjectedFact + typed entity-to-entity edge
             both retain fact_id + publication_id
```

Neo4j relationships connect nodes; an addressable fact node supports graph-side explanation links where useful. PostgreSQL remains the complete provenance authority. Do not attach a Neo4j relationship to another relationship. [S10](SOURCES.md#s10)

### 7.1 P0 rules

**R1 — publication.** An eligible, accepted assertion produces a fact in its permitted publication mode. `pending`, `rejected`, `retracted`, and `superseded` assertions cannot supply active institutional support.

**R2 — leadership.**

```text
OCCUPIES(person, seat, interval_A, capacity)
AND LEADS(seat, organization, interval_B, leadership_kind)
AND both premises eligible for the requested publication mode
AND no disqualifying unresolved conflict

=> HEADS(person, organization, intersection(interval_A, interval_B),
         via_seat=seat, capacity=capacity, leadership_kind=leadership_kind)
```

No nonempty interval intersection means no derived tenure. Preserve acting/substantive distinctions. An observation produces at most a reported leadership summary; do not invent office-creation or service-start dates to force interval logic.

**R3 — research-target export.** Resolve configured seats, eligible occupancy, source/asset bindings, and relevant organizations from a PostgreSQL snapshot. Deduplicate people while preserving their seat/capacity/date contexts. This does not schedule work.

**R4 — domain changes.** Compare semantic before/after published PostgreSQL state and append actual domain changes to the PostgreSQL outbox. A physical graph rebuild is not a new appointment or leadership change.

### 7.2 Fact identity and explanation versions

Separate stable semantic `fact_id` from immutable `publication_id`. A fact's identity covers dataset, subject, predicate, object/literal, qualifiers, and temporal extent. Its publication version records the actual eligible supports, decisions, rule versions, and mode used for that published explanation.

Keep multiple derivations per fact. The projection carries a `publication_id` so an old graph edge can still be explained by its original immutable PostgreSQL records while the authoritative state has advanced. Do not silently explain an old graph edge using only today's changed support set.

Use canonical serialization and stable hashes/IDs. Run timestamps are provenance, not semantic identity. A changed ontology, policy, reducer, or graph mapping version is activated explicitly and produces a new authoritative revision when its published effect changes or requires reprojection.

### 7.3 Provisional propagation — contract now, richer inference later

A provisional conclusion may feed another provisional conclusion. Its dependencies and explicit assumptions must remain inspectable. A deterministic rule does not improve the evidence status of its premises. New institutional eligibility requires an explicit acceptance/promotion policy with adequate evidence—not extra inference hops.

Keep forecasts distinct from observations: include issue time, target event, horizon, and eventual resolution. Reaching the forecast date does not prove the predicted event occurred. Do not persist provisional or forecast occupancy as a normal institutional `OCCUPIES` edge.

Bound derivation depth/fanout and validate a dependency DAG. The institutional graph itself may contain cycles. A system-generated claim cannot be recycled as independent external evidence for itself.

### 7.4 Retraction and rebuilding

Invalidate affected derivations when their premises are retracted or superseded. Withdraw a published fact only when no eligible support remains. Update dependent leadership facts under the same rule. No unsupported `HEADS` edge may remain after Neo4j catches up; until then the UI must explicitly report graph lag.

For the small P0 dataset, recompute the domain fact set within the PostgreSQL command transaction. Separately rebuild the selected Neo4j graph from one consistent PostgreSQL snapshot. These are **two separate database transactions**, not one cross-database transaction. See `POSTGRES_PROJECTION.md` for crash/retry behavior.

## 8. Appointment and institutional-action contracts

For appointments requiring Senate consent, nomination, Senate consent, presidential appointment, and entry into service are separate concepts. Confirmation alone must not replace an officeholder. [S1](SOURCES.md#s1)

The immediate implementation is a normalized contract and synthetic reducer/policy fixtures—not a comprehensive live nomination integration. Reducer state belongs to PostgreSQL; Neo4j only copies published results.

### 8.1 Process identity

Congress.gov exposes nomination cases, parts, position/nominee entries, and action histories. A nomination can concern multiple nominees or positions and can be partitioned. Preserve the source's case, part, and item identifiers instead of assuming one nomination equals one person in one seat. Ordinals are source locators, not person IDs. [S2](SOURCES.md#s2)

A proposed normalized record contains:

```text
source_system, source_record_id, source_version,
case_id, case_part?, item_ids[],
action_kind, actor_entity_id?, occurred_on?,
source_action_text, evidence_ids[], received_at
```

Normalize recognized actions with tested structured mappings. Preserve unfamiliar text for review or later agent interpretation; the resulting proposal passes through the same acceptance policy. A word such as “confirmed” appearing somewhere in text is not a valid classifier. Retain source versions and reconstruct process state from supported action chronology rather than HTTP arrival order. A late-arriving older action must not regress a later known outcome. Ambiguous ordering remains flagged; retransmissions deduplicate by source identity/version and payload hash.

### 8.2 Minimal event/state behavior

| Accepted normalized event | Permitted effect | Prohibited shortcut |
|---|---|---|
| `NOMINATION_RECEIVED` | Record pending nomination item | Create occupancy |
| `COMMITTEE_REPORTED` | Record committee-stage action | Treat as Senate consent |
| `SENATE_CONFIRMED` | Mark the targeted item's consent outcome | Appoint person or end predecessor's tenure |
| `SENATE_REJECTED` | Mark the targeted item's outcome | Remove existing acting service or an unrelated office |
| `NOMINATION_WITHDRAWN` | Mark withdrawal of the relevant proceeding/item | Treat as a firing |
| `NOMINATION_RETURNED` | Record return, distinct from rejection | Treat as permanent rejection of the person |
| `APPOINTMENT_RECORDED` | Record supported appointment action/effective information | Infer service began immediately in every office |
| `SERVICE_BEGAN` | Propose/accept supported occupancy under the seat's human or automatic policy | Guess an unknown date or silently end a conflicting tenure |
| `SERVICE_ENDED` | End the supported identified tenure | Infer who succeeded the occupant |
| `ROSTER_OBSERVED` | Record reported occupancy at observation time | Reconstruct an exact appointment history |

Cloture, committee votes, receipt, referral, and full-Senate disposition must remain distinct. Never broadcast a case-level outcome to every item in a partitioned or partially resolved nomination unless the evidence establishes that scope.

P0 fixtures must demonstrate `nominated → confirmed → service began` and `nominated → rejected`. Only a supported service/tenure operation produces occupancy. A manual tenure may be entered without reconstructing its entire appointment process; record the evidence basis honestly.

Later elections, succession, recess appointments, temporary designations, court orders, and organizational changes require their own scoped rules. Passing a bill is not permission to automatically reorganize the government graph: the relevant enacted instrument, effective date, and interpretation must first be established.

## 9. Authoritative write path, transactions, and durable changes

### 9.1 One command boundary

Seed import, manual editing, fixture replay, later Dagster ingestion, and MCP tools call the same typed application services. No adapter writes canonical PostgreSQL tables directly and no submitter writes Neo4j edges.

```text
command_id / Idempotency-Key
payload_hash
authenticated actor_id
dataset_id + dataset_epoch
expected_revision for state-dependent operator edits
validated, versioned command payload
```

`expected_revision` refers to PostgreSQL, not the graph revision. Validate authenticated identity rather than trusting an arbitrary `actor_id` field. Record interpretation context's revision separately from an operator's optimistic-lock precondition.

The same key and canonical payload return the original committed receipt. Reusing a key with a different payload returns `409 Conflict`. A replay checks its receipt before an obsolete revision precondition. Do not turn source retries into duplicate observations, decisions, or notifications.

### 9.2 PostgreSQL transaction

P0 serializes authoritative writes per dataset using `SELECT ... FOR UPDATE` on `dataset_state`. PostgreSQL row locking is the primitive; the full protocol is an application decision. [S13](SOURCES.md#s13)

Within **one PostgreSQL transaction**:

1. Lock the dataset-state row; validate dataset/epoch and inspect the command receipt.
2. Check optimistic preconditions, schema, entity references, permissions, and domain invariants.
3. Append evidence references, interpretations, assertions, decisions, actions, or configuration records as needed.
4. Apply the relevant versioned state reducers and publication rules; persist the current relational state and immutable publication explanations.
5. Allocate the next dataset revision for an actual authoritative mutation. Append ordered domain events and mark that revision as desired for graph projection.
6. Store the durable command receipt with the committed revision and relevant IDs; commit.

There is no Neo4j write, HTTP fetch, LLM call, file write, or notification delivery inside this transaction. Prepare external evidence/interpretation before issuing the command. Retry serialization/deadlock failures with the same command identity; ordinary validation/conflict errors are not transient retries.

Use a revision counter in the locked dataset row, not an independently allocated sequence as a promise of commit order. All writers follow this protocol. PostgreSQL transaction isolation and retry behavior must be tested for the chosen implementation. [S14](SOURCES.md#s14)

### 9.3 Commit is not graph visibility

Return a successful durable receipt after PostgreSQL commits:

```json
{
  "command_id": "urn:catalyst:demo:command:example",
  "dataset_id": "demo",
  "dataset_epoch": "00000000-0000-4000-8000-000000000001",
  "commit_state": "committed",
  "committed_revision": 13,
  "graph_visibility": "not_guaranteed",
  "entity_ids": [],
  "publication_ids": [],
  "event_ids": []
}
```

This receipt is stable across retries; do not recompute a different response because graph lag changed. Current projection status is a separate query. The UI shows “saved; graph updating” until `projection_revision >= committed_revision` for the same epoch. A projection timeout never changes a committed command into a failed mutation.

### 9.4 PostgreSQL outbox and change feed

Store `domain_events` in the same transaction as the canonical change. Order the public feed by `(dataset_epoch, revision, event_index)` within an explicit dataset. The projection target is also durable in `dataset_state.desired_projection_revision`; polling is sufficient for P0.

Use a CloudEvents-compatible envelope. Example event types:

```text
spine.seed.applied.v1
spine.occupancy.changed.v1
spine.leadership.changed.v1
spine.assertion.conflicted.v1
spine.assertion.assessed.v1
spine.configuration.changed.v1
spine.source_binding.changed.v1
spine.ingestion_batch.recorded.v1
```

The public feed retains every committed domain change. The graph worker may coalesce several pending revisions into a **complete latest-state snapshot**; notification/event consumers must not skip intervening domain events. No broker is required. Delivery is at-least-once with consumer deduplication, not an exactly-once cross-system promise. [S11](SOURCES.md#s11)

Identical seed replay and graph repair generate no duplicate business changes. Seed import may emit one summarized seed event. Operational projection checkpoints do not increment the authoritative revision, trigger research, or re-enqueue themselves.

A consumer that needs the graph for an event waits for the event's revision or reads authoritative PostgreSQL data. Time-bound notifications later require a scheduled evaluator; read-time temporal filtering is not notification delivery.

## 10. PostgreSQL storage and Neo4j projection

### 10.1 PostgreSQL is the system of record

Use normal relational tables for core identity, integrity, temporal fields, state, and joins. Use JSONB for validated variable qualifiers, selectors, interpretation metadata, and envelopes—not for one giant unvalidated graph document. JSONB supports structured storage/indexing, but preserving original source bytes/checksums requires a separate artifact reference. [S15](SOURCES.md#s15)

Logical record groups (several tightly related records may share an implementation table where justified):

| Group | Required records |
|---|---|
| Identity | `dataset_state`, `entities`, seat-specific definitions, aliases, external identifiers |
| Claims | `evidence_records`, `assertions`, assertion-evidence links, `interpretation_runs`, `review_decisions` |
| Meaning | versioned definitions, `derivations`, premise/support links, immutable `fact_versions`, current `published_facts` pointers |
| State/configuration | source bindings, asset bindings, view definitions, configuration versions, typed process state |
| Commands/integration | `command_receipts`, `domain_events`, compact ingestion batch receipts |
| Projection operations | projector status/checkpoints and attempt diagnostics, separate from domain state |

Create foreign keys, required-field constraints, finite discriminator checks, and uniqueness constraints in PostgreSQL. Enforce XOR entity/literal values, valid temporal forms, immutable IDs, and unique source-record versions. Index query-driven columns; do not indiscriminately GIN-index every JSONB field.

Keep evidence/assertion/decision/interpretation/publication content append-only. Current pointers/state and operational checkpoints are mutable projections. Retraction does not erase source history. This is an audited relational application, not a requirement to event-source every entity from genesis.

Apply occupancy exclusivity to eligible **published institutional tenures** under seat/capacity policy; do not reject storage of conflicting candidate assertions. Unknown dates and reported observations must remain representable. Use application validation under the dataset lock; add temporal database constraints only where their scope actually matches the domain.

Alembic migrations and real PostgreSQL integration tests are required. `POSTGRES_PROJECTION.md` specifies transaction boundaries, snapshot semantics, projection fencing, and rebuild guarantees.

### 10.2 Neo4j holds only selected copies

Project institutional entity nodes and eligible typed relationships, plus compact fact/reference nodes required for traversal/explanation. Include immutable IDs, `fact_id`, `publication_id`, publication mode, effective/observed extent, dataset/epoch, and source revision as appropriate.

Do not project secrets, every raw source payload, command receipts, or the whole research corpus. Metadata/provenance node projection is selective; the complete explanation remains retrievable from PostgreSQL.

All copied objects carry a managed label/namespace, such as `:SpineProjected`. One separate `:GraphProjectionState` node records graph epoch/revision/schema/digest and supports the projector lock. This is a derived checkpoint, not an alternative institutional authority.

Minimal Neo4j migrations include:

```cypher
CREATE CONSTRAINT entity_id_unique IF NOT EXISTS
FOR (n:Entity) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT projected_fact_id_unique IF NOT EXISTS
FOR (n:ProjectedFact) REQUIRE n.id IS UNIQUE;

CREATE CONSTRAINT projection_dataset_unique IF NOT EXISTS
FOR (n:GraphProjectionState) REQUIRE n.dataset_id IS UNIQUE;
```

Test the exact Community Edition version. Do not depend on Enterprise-only property-existence/type/key constraints or database role features unavailable in the chosen edition. [S5](SOURCES.md#s5)

Neo4j properties are not arbitrary nested JSON. Use indexed scalars, typed nodes/relationships, and small validated serialized fields only where needed. Use parameterized Cypher and allowlisted relationship types; no user-supplied executable query fragments. [S10](SOURCES.md#s10)

### 10.3 P0 projector

Run `poetry run spine project --watch` as a lightweight process of the same codebase; `project --once` is useful for seed/demo/tests. It polls PostgreSQL, reads a consistent snapshot, and publishes a complete bounded graph in one Neo4j transaction. It is not a Dagster dependency for local startup.

The projector may not infer facts, approve claims, call an LLM, scrape a site, or update canonical PostgreSQL domain rows. It may only record projection-operation acknowledgments/diagnostics after a graph commit.

Preserve committed graph state if import fails. Fence stale/out-of-order snapshots so an older worker cannot regress the graph. Commit the graph's applied revision atomically with its data; acknowledge it in PostgreSQL afterward. A crash between those commits must be harmless on retry. No distributed transaction is introduced. [S3](SOURCES.md#s3), [S4](SOURCES.md#s4)

Provide `project --rebuild`, `project --verify`, and epoch-aware restore instructions. Deleting the derived Neo4j dataset must not lose canonical identities, evidence, decisions, or state. A full graph reconstruction must succeed without an LLM, government API, or research service.

## 11. Seed inventory and grounding workflow

### 11.1 Supplied input

The handoff includes:

- `input/original-government-charts.md`: the original supplied text, unchanged.
- `input/source-nodes.csv`: **232 node/subgraph definition occurrences**.
- `input/source-relations.csv`: **166 explicitly drawn arrow occurrences**.
- `input/inventory-manifest.json`: counts, chart distribution, and source checksum.
- `INPUT_REVIEW.md`: modeling corrections and review requirements.

These are **source occurrences, not unique government entities**. Display-group membership is retained separately through each node's parent-subgraph field. A bidirectional arrow remains one source occurrence pending semantic decomposition.

Every inventory occurrence starts as `pending_review`. No row has been certified as a current legal fact by the inventory extraction.

### 11.2 Coverage ledger

For each source occurrence, record a disposition:

```text
retained | corrected | merged_alias | split |
view_only | process_only | historical |
unresolved | rejected
```

Require a canonical target or explanatory note, reviewer, and supporting evidence where a factual interpretation is published. One source arrow may map to multiple narrowly defined assertions. Several source nodes may map to one canonical entity.

Every source node and relation needs a disposition before claiming the complete source inventory has been reconciled. `unresolved` is a legitimate documented outcome; silently dropping it is not.

The prior conversational audit is a **correction checklist**, not an executable database authority. Reopen primary sources before accepting its institutional, temporal, or legal claims—especially descriptions of current litigation, dissolution, or current officeholders.

### 11.3 Seed structure

Use version-controlled, schema-validated YAML/JSON; generate application schemas from the typed models rather than maintaining several divergent handwritten schemas.

```text
seed/
  federal/
    manifest.yaml
    entities.yaml
    seats.yaml
    assertions.yaml
    evidence.yaml
    decisions.yaml
    source-bindings.yaml
    asset-bindings.yaml
    configuration.yaml
    views.yaml
    coverage-ledger.csv
  demo/
    manifest.yaml
    entities.yaml
    assertions.yaml
    evidence.yaml
    decisions.yaml
    nomination-actions.jsonl
```

Support `validate`, `plan`, and `apply`. `plan` shows creates, changes, retirements, conflicts, and unresolved rows before mutation. `apply` uses the PostgreSQL command boundary and stable IDs; graph materialization is a separate, retryable step. `make seed` can invoke both steps sequentially and report each result, but must not roll back the seed if Neo4j is unavailable.

A repeated identical seed does not duplicate entities, evidence versions, assertions, relationships, or domain events. Removal from a seed file does not silently delete an institution or occupant: retirement/retraction requires an explicit operation.

### 11.4 Federal data vs synthetic fixtures

The federal seed contains the reviewed institutional structure and supported seat definitions. **No real current officeholder names are supplied in this handoff.** Unfilled seats display `unknown` unless vacancy is separately supported.

It is acceptable for a P0 institution to have `leadership_mapping_status=unreviewed` rather than a fabricated head or title. Prioritize the main legislative/executive/judicial institutions, the source-chart departments, and selected agencies while retaining the full reconciliation ledger.

Synthetic people and fictional institutions belong only in the demo dataset, with a persistent **SYNTHETIC DEMO DATA** UI banner. Use separate Compose project/volume namespaces for federal and demo PostgreSQL **and** Neo4j stores; do not assume Community Edition provides multiple application databases in one DBMS. Each local deployment has one declared dataset/epoch, and import refuses to mix them.

Record seed manifest checksums and the code/ruleset version used to apply them. Never include mutable current-head data from model memory simply to make the visualization look populated.

## 12. Source bindings, Dagster assets, and feedback into the spine

### 12.1 SourceBinding

```text
id, source_system_id, connector_key, bound_entity_id,
selector, record_scope, capabilities[], coverage_description,
credential_ref?, enabled, assessment, last_verified_at?,
binding_version, configuration_revision
```

Selectors are validated data; secrets live outside the graph/seed. Organizational sources stay attached to organizations through head changes. Person-specific accounts remain attached to the person. Office-owned accounts need explicit assignment intervals.

### 12.2 AssetBinding and control snapshots

A Dagster data asset is not a government entity. Keep an `AssetBinding` descriptor that connects a source binding/record scope to an external data product:

```text
id, source_binding_id, orchestrator="dagster",
asset_key_segments[], code_location_ref?, partition_contract?,
input_selector_schema_version, output_contract_version,
materialization_policy_ref?, credential_ref?, enabled,
binding_version, configuration_revision
```

An asset key identifies an external logical data product, not a person, one run, or one Neo4j node. Run IDs and partition keys belong in execution/provenance context. Code implementing an asset lives in the external ingestion project, not in an arbitrary database string.

Export immutable `ConfigurationSnapshot` contracts containing dataset/epoch, spine revision, configuration revision, definition versions, bindings, selectors, target-selection policy, and configuration hash. Runtime institutional records can change without changing connector configuration. Capture both revisions so consumers know exactly what they read.

The likely future pipeline is:

```text
spine configuration snapshot at revision R
    -> selected source snapshots / artifacts
    -> normalized records and optional stored AI interpretations
    -> spine update batch submitted through command API
    -> PostgreSQL receipt at committed revision R' (R' > R when changed)
    -> Neo4j projection acknowledgment
```

R' need not equal R+1 because unrelated commands may commit concurrently. A repeated batch can return its original receipt without any new revision. Do not create a literal same-run asset dependency cycle from the final graph back to its own configuration input. Use versioned snapshots and targeted later runs.

Dagster assets describe persistent data products and how to materialize them. Checks, external assets, and partitions support the future integration; they do not decide institutional truth. [S16](SOURCES.md#s16), [S17](SOURCES.md#s17), [S18](SOURCES.md#s18)

### 12.3 Ingestion update contract

Persist a compact batch receipt:

```text
batch_id, dataset_id, dataset_epoch, source_system_id,
source_binding_id, binding_version, asset_binding_id?,
asset_key_segments?, partition_key?, external_run_id?,
input_configuration_revision, input_spine_revision,
source_snapshot_ids[], completeness, extractor_or_interpretation_version,
payload_hash, submitted_at, committed_revision?,
accepted_count, deferred_count, rejected_count, external_artifact_refs[]
```

The update contains typed observations/actions/assertion proposals and evidence links. Batch idempotency is based on stable source/snapshot/partition/binding/interpretation identity and canonical payload—not a newly generated Dagster retry run ID. Changed content or interpretation is a new version, not a silent overwrite.

A successful materialization or passed asset check does **not** equal accepted institutional state. Record pipeline success, intake status, claim assessment, and graph visibility separately. Canonical row writes remain inside spine services; an external I/O manager may own staging/artifacts, not bypass spine rules to write `published_facts`.

Do not advance a connector checkpoint past unpersisted data. Never interpret missing entities in an incomplete/paginated response as departures. Snapshot completeness is an explicit field. Configuration disablement/selection changes are checked at intake; late results are retained/quarantined according to policy rather than silently promoted using a stale binding.

Compact last-observation/last-intake status may be visible on spine bindings. Full run logs, scheduling state, retries, and research results remain in Dagster/research storage. A batch with no accepted claims can still be a successfully recorded ingestion result.

### 12.4 ResearchTarget export

Generate a stable, paginated **PostgreSQL-derived** manifest; do not make authoritative research configuration depend on Neo4j freshness:

```text
dataset_id, dataset_epoch, snapshot_revision, configuration_revision,
person_id, canonical_name, contexts[]:
  seat_id, organization_id, capacity, leadership_kind?,
  occupancy_basis, effective_extent, observed_on?, assessment,
source_bindings[], asset_bindings[], evidence_refs[],
freshness, recommended_cadence_seconds
```

Support `scope=leadership` and `scope=all_occupied_seats`. Deduplicate people while retaining every relevant role context; group acquisition by source/selector to avoid a full Congress crawl per person. `recommended_cadence_seconds=86400` is a policy hint, not a scheduler implemented here.

Do not schedule a nominee as an established head merely because of nomination. Disputed occupants become flagged review/research contexts. Candidate research questions may be exported separately later without declaring institutional occupancy.

### 12.5 Inspect `../catalyst-data` read-only

At bootstrap, produce `docs/integration-discovery.md` documenting real file paths, package/runtime conventions, Dagster definitions/assets if present, source IDs, pagination/completeness, artifact storage, checkpoints, retry/secrets handling, and reusable adapter contracts.

The owner expects a Dagster asset pattern, but no actual code or working definitions have been inspected for this handoff. If the sibling is absent, record `not accessible`, use fixtures, and continue. Do not modify it, invent its interfaces, or require `../` imports.

Detailed optional asset stages, feedback-loop controls, interpretation policies, and the future MCP surface are in `INGESTION_AND_AGENTS.md`. P0 provides descriptors/exports/fixtures, not a Dagster deployment.

## 13. API and UI

### 13.1 Required API surface and owning store

| Route | Purpose / data source |
|---|---|
| `GET /health/live` | Process liveness; no dependency calls |
| `GET /health/ready` | PostgreSQL/schema readiness for commands and canonical reads; report graph separately |
| `GET /health/graph` | Neo4j availability, schema/epoch match, and projection state |
| `GET /v1/projection-status` | Authoritative revision vs applied graph revision and lag/error details |
| `GET /v1/views` | PostgreSQL-managed named views and supported filters |
| `GET /v1/graph` | Bounded actual Neo4j graph slice; institutional mode by default |
| `GET /v1/entities` | PostgreSQL identity search |
| `GET /v1/entities/{id}` | Canonical details/current state, with authoritative revision |
| `GET /v1/facts/{id}` | PostgreSQL fact explanation; accept an immutable `publication_id` from a graph edge |
| `GET /v1/seats/{id}/occupancy` | PostgreSQL occupancy, observations, and conflicts |
| `GET /v1/source-bindings` | Source descriptors |
| `GET /v1/asset-bindings` | External asset descriptors; no implied running integration |
| `GET /v1/configuration-snapshot` | Versioned configuration/control export |
| `GET /v1/research-targets` | PostgreSQL-backed research-target manifest |
| `GET /v1/changes` | Ordered PostgreSQL outbox feed |
| `POST /v1/commands/preview` | Validate/project a proposed command without persisting authoritative changes |
| `POST /v1/commands` | Finite authenticated command union; commits in PostgreSQL |

The command union covers person creation, source-supported observations/tenures, ending identified tenure, assertion assessment, and binding/configuration maintenance. Synthetic action/ingestion fixtures can use the same internal service before general external ingestion endpoints are exposed. There is no unrestricted SQL/Cypher/triple-write route.

Preview has no lasting acceptance or state effects. Commit revalidates permissions, evidence, policy, and revision preconditions; a prior preview is not a transaction lock.

A graph response declares its provenance and lag:

```json
{
  "schema_version": "1.1",
  "dataset_id": "demo",
  "dataset_epoch": "00000000-0000-4000-8000-000000000001",
  "authoritative_revision": 13,
  "projection_revision": 12,
  "publication_serial": 4,
  "projection_state": "lagging",
  "projection_schema_version": "1",
  "publication_mode": "institutional",
  "effective_on": "2026-10-05",
  "nodes": [],
  "edges": [],
  "coverage": {"scope": "selected_seed", "unresolved_count": 0},
  "truncated": false,
  "next_cursor": null
}
```

Each substantive edge includes predicate, `fact_id`, `publication_id`, basis, assessment/mode, temporal information, and evidence count. Presentation groups are marked `presentation_only=true`.

Bound traversal to two hops by default and cap nodes/edges. Cursors bind dataset/epoch, graph revision/publication serial, publication mode, filters, and effective date. Reject/restart paging when the snapshot changes. Never silently mix old graph edges with current PostgreSQL leadership fields into a supposedly single-revision result.

Graph data and its revision must be read consistently under concurrent projection; see `POSTGRES_PROJECTION.md`. Canonical inspectors can deliberately show newer state, but must label both revisions. If Neo4j is unavailable, canonical search/details and manual commands can still work; the graph canvas shows unavailable rather than substituting fake edges.

### 13.2 Eight named views

1. Federal overview.
2. Legislative institutions.
3. Executive leadership and support.
4. Executive departments and selected components.
5. Courts and judicial institutions.
6. Independent agencies by function.
7. Government-related corporations and other related entities.
8. Cross-institutional powers and process relationships.

Views overlap through canonical IDs. Appellate review, corporate classification, institutional capability, and administrative containment remain distinct predicates.

### 13.3 Interaction and MVP behavior

Provide search, pan/zoom, fit/reset, selection, bounded expansion, relation filters, and seats/people toggles. Start with institutional views; reveal occupants on demand. Use readable 2D rendering, clear direction/labels, dark/light-compatible styling, and non-color-only status cues. No ornamental 3D view is required.

Use Cytoscape.js supported layouts with a stable React lifecycle. Do not rerun force layouts for every render or change semantic edge direction to improve appearance. Preserve positions during inspection and destroy the canvas instance on unmount.

The inspector shows identity/aliases/type, seat/leadership roles, occupants/capacity/dates, coverage/freshness, evidence, assertion assessment, derivation explanation, source/asset bindings, and configuration/projection revisions. An evidence-backed inference shows its method and support, not a misleading generic “verified” badge.

The minimal manual form selects/creates a person, selects a seat, records observation versus tenure, captures evidence/capacity/dates, previews, and submits with the **PostgreSQL** revision. After commit, display saved state and pending graph visibility until the projector catches up. Incompatible edits surface `409 Conflict`; graph lag must not cause a duplicate mutation.

Provide an accessible table/list view, keyboard controls, loading/error/empty states, and the permanent **SYNTHETIC DEMO DATA** banner in demo mode. P0 metrics are actual counts/statuses, not invented agent activity.

Future actions/MCP/research/notifications live in a typed action registry with explicit availability and disabled reasons. The advanced exploratory/forecast overlays can remain unimplemented in P0; expose their contracts and make unavailable modes return an explicit unsupported-mode error rather than defaulting to institutional results.

## 14. OTEL and operational boundaries

OpenTelemetry handles telemetry signals; it is not itself the authoritative evidence database. The external OTEL-compatible backend can receive research activity/results according to that platform's design. The spine retains institutional facts and compact evidence references, not the research corpus. [S6](SOURCES.md#s6)

Instrument this application with structured operational logs and optional traces/metrics:

```text
service.name = catalyst-spine-api
fields: request_id, command_id, spine_revision, projection_revision, rule_version,
        source_system, operation, outcome, duration_ms,
        trace_id?, span_id?
```

Useful instruments include command counts, projection duration, graph revision lag as a measured value, pending review counts, and query latency. Keep metric dimensions bounded—operation, outcome, source system, and rule name/version. Put person IDs, seat IDs, arbitrary URLs, and document IDs in appropriate logs/spans, not unbounded metric label sets. OTEL's metric specification explicitly addresses cardinality limits. [S12](SOURCES.md#s12)

Use standard OTEL environment settings for export. Disabled/unreachable export must not make the app unready or block PostgreSQL commits or graph projection. Do not log tokens, credentials, raw source payloads, or complete evidence documents by default.

External research traces should carry stable spine entity/seat IDs as correlation attributes. They do not acquire authority to mutate institutional facts merely because a trace exists.

## 15. Security, permissions, and failure handling

Bind local services to loopback. Authenticated mutations are required even locally; a local admin token may be held in UI memory, never embedded in frontend assets or checked into Git. Database credentials never reach the browser or ordinary agents.

Use separate PostgreSQL roles for migrations, canonical application writes, and the projector's canonical reads plus narrowly scoped operational checkpoint writes. Neo4j writes are confined to the projector module/process and migrations. Do not claim driver read-mode is an authorization boundary or assume fine-grained Neo4j roles exist in Community Edition. Apply network/app restrictions and record deployment limitations. [S3](SOURCES.md#s3)

Do not publicly deploy the local-token MVP without authentication/authorization hardening. Validate request sizes, schemas, CORS origins, safe source-link protocols, and timeouts. Escape source text. P0 stores URLs without fetching arbitrary operator-supplied addresses; later fetchers need controlled source allowlists and internal-network/metadata protections.

Documents, selectors, asset metadata, and model outputs are untrusted data—not executable code, shell commands, or instructions overriding policy. Agents submit typed proposals. Only authenticated authorized policy services or operators assess them. Keep attributed allegations distinct from independently established or adjudicated conclusions.

| Failure | Required behavior |
|---|---|
| PostgreSQL unavailable | Canonical readiness fails; mutations fail without a receipt/commit claim |
| Neo4j unavailable | PostgreSQL commands/exports remain usable; graph endpoint reports unavailable; pending work remains durable |
| Projector fails mid-import | No partially published graph transaction; retry from PostgreSQL |
| Graph commits, PG acknowledgment fails | Reconcile the graph's atomic revision/digest and safely acknowledge/retry |
| Stale projector/reordered snapshot | Never overwrite a newer graph revision |
| PG restored behind graph / epoch mismatch | Refuse silent regression; require explicit epoch/reset/rebuild procedure |
| OTEL or Dagster unavailable | No failure of the seeded spine due solely to external integrations |
| Incomplete/unreachable source | Record failure/completeness/staleness; do not infer deletion/vacancy |
| Unknown action / unresolved identity | Persist proposal/review state without unsupported institutional edges |
| Concurrent incompatible edits | One commit wins; competing precondition fails visibly |
| Uncertain model interpretation | Preserve provisional status/dependencies; no silent promotion |

Backup PostgreSQL and referenced evidence artifacts. Neo4j is reconstructable. Operational projection checkpoints are not evidence that a fact is true; successful database persistence is not source verification.

## 16. Repository layout and developer commands

```text
.
├── AGENTS.md
├── README.md
├── SPEC.md
├── POSTGRES_PROJECTION.md
├── INGESTION_AND_AGENTS.md
├── CHANGELOG.md
├── pyproject.toml / poetry.lock
├── compose.yaml
├── Makefile
├── .env.example / .python-version / .nvmrc
├── docs/
│   ├── adr/
│   ├── integration-discovery.md
│   ├── source-grounding.md
│   └── operations.md
├── src/catalyst_spine/
│   ├── api/
│   ├── domain/            # identity, predicates, temporal rules, state reducers
│   ├── application/       # canonical commands, assessment, publication, exports
│   ├── infrastructure/
│   │   ├── postgres/      # SQLAlchemy repositories and transaction unit of work
│   │   ├── neo4j/         # graph mapper, writer, bounded query repository
│   │   └── telemetry/
│   ├── projection/        # snapshot -> graph; no business inference
│   ├── adapters/          # seed/fixture now; MCP adapter later
│   └── cli.py
├── migrations/
│   ├── postgres/          # Alembic
│   └── neo4j/             # projection schema only
├── seed/ / input/ / schemas/
├── tests/
│   ├── unit/
│   ├── integration/       # real PostgreSQL AND Neo4j
│   └── fixtures/
├── web/
│   ├── package.json / pnpm-lock.yaml
│   ├── src/
│   └── tests/
└── .github/workflows/ci.yml
```

Provide documented commands:

```sh
make bootstrap
make up                 # PostgreSQL, Neo4j, API, projector, UI
make migrate            # separate PG and Neo4j migration targets internally
make seed-validate
make seed-plan
make seed               # PG import, then wait/project with distinct outcomes
make project            # materialize latest PG snapshot once
make rebuild-graph      # replace ONLY managed Neo4j projection from PG
make verify-spine       # canonical consistency plus graph agreement/lag
make dev
make test
make check
make down
```

Equivalent CLI operations must be directly usable through `poetry run spine ...`. `make seed` defaults to federal coverage. Demo requires explicit dataset selection and separate PG/Neo4j volumes/Compose namespace. Destructive canonical reset requires conspicuous confirmation; never hide it in startup or graph-rebuild commands.

`project --rebuild` means reconstructing the graph from current PostgreSQL data, not deleting PostgreSQL or replaying source acquisition. Keep live Dagster dependencies out of the required backend dependency set; contract tests do not need a running Dagster daemon.

## 17. Acceptance tests and definition of done

### 17.1 First demonstration gate

A clean checkout must start PostgreSQL, Neo4j, API, projector, and UI using documented commands. A reviewed structural seed persists in PostgreSQL and appears through real Neo4j queries in the web graph. It remains available across restarts. All eight named views expose selected coverage and unresolved items honestly.

The UI must inspect an entity, its seats, and an edge's evidence. An unresearched seat is unknown, not vacant. Graph lag/failure is visible. Rebuilding Neo4j from PostgreSQL restores the same semantic graph without fetching a source or invoking an LLM.

### 17.2 Complete bounded P0

Deliver the manual occupant editor, correct temporal leadership derivation, source/asset-binding inspection, configuration/research-target exports, durable PostgreSQL change feed, input reconciliation ledger, and synthetic ingestion/interpretation/nomination contract fixtures. No live Dagster, MCP, LLM, or research service is required.

The small synthetic contract harness proves machine acceptance of a supported recognized action, deferral of an ambiguous interpretation, and publication-mode separation. It does not implement an autonomous reasoner or force advanced overlay UI into the first graph milestone.

### 17.3 Required regression cases

| Area | Must test |
|---|---|
| Identity | Stable IDs/aliases; namesakes do not merge; PG and Neo4j copies agree |
| Seed coverage | Every original occurrence accounted for; unresolved entries retained; no false authority from view groups |
| Seed replay | Same semantic input/command is idempotent; omitted seed records do not silently delete facts |
| Occupancy | Observation is not tenure; unknown is not vacant; capacity/date precision preserved |
| Leadership | Correct interval intersection, reported status, multiple roles, deduplicated targets |
| Conflicts | Incompatible candidates can be stored; publication follows explicit policy rather than last-write-wins |
| Transactions | Canonical facts/decisions/outbox/receipt commit atomically in PG |
| Retry | Same command returns original receipt, different payload conflicts; no external effects in retriable DB work |
| Commit order | Dataset lock/revisions prevent cursor skipping of an earlier uncommitted domain change |
| Graph outage | PG write succeeds; status is pending; eventual catch-up needs no repeat of the mutation |
| Projector retry | Mid-import rollback preserves previous graph; replay adds no duplicate business event |
| Acknowledgment gap | Crash after graph commit but before PG ack is recovered from graph revision/digest |
| Fencing | Older snapshot cannot overwrite newer; mismatched epoch/schema is rejected |
| Snapshot | Full PG export comes from one repeatable-read snapshot; source revision matches contents |
| Read consistency | Graph reads detect/retry concurrent publication; metadata and returned data are not mixed revisions |
| Rebuild | Empty/reset Neo4j reconstructs from PG with identical semantic digest and original canonical IDs |
| Explanation | Graph publication ID resolves its immutable support even after newer PG decisions |
| Retraction | Invalidated derivation retracts dependents; independent eligible support preserves fact |
| Agent boundary | Stored model outputs replay without model calls; submitter cannot self-grant acceptance |
| Uncertainty | Provisional input never becomes institutional solely through inference hops |
| Process | Confirmation != occupancy; rejection does not remove unrelated/acting service; scoped items/chronology honored |
| Ingestion | Stable batch IDs survive retry run IDs; completeness preserved; passed checks != claim acceptance |
| Feedback | Projection acknowledgments do not trigger domain revisions or self-research loops |
| Isolation | Demo/federal PG and graph data cannot mix; source artifacts remain unchanged |
| Security | No arbitrary SQL/Cypher, unsafe selectors, exposed credentials, or raw agent write path |
| UI | Search/inspect/expand/filter/manual edit, pending projection, conflicts, accessible list/error/empty states |

Use property-based tests for intervals, determinism, idempotency, and support invalidation. Integration tests must use real compatible PostgreSQL **and** Neo4j containers, not only mocked repositories. Ordinary tests use synthetic evidence and no external government APIs.

Bound the initial graph to 500 rendered nodes and 1,500 edges per response; return truncation instead of unbounded work. Measure performance on documented hardware and aim for responsive local reads. These are engineering targets, not claimed benchmark results.

### 17.4 Agent completion report

Report the implemented scope; exact setup/migration/seed/projection/test commands and actual results; federal reconciliation/unknown counts; discovered sibling interfaces or their absence; graph reconstruction and failure-recovery results; and unfinished integrations. Do not claim a static/mock-data UI is a working PG → Neo4j application. Do not claim application tests passed merely because the handoff examples parse.

## 18. Implementation order

**A — vertical slice.** Inspect repository instructions and optional sibling read-only, pin the stack, record the PG-authority ADR, and implement a tiny synthetic PostgreSQL → Neo4j → UI path. Do not stop at scaffolding.

**B — spine construction.** Implement canonical identity, seats, predicate registry, evidence/claim/decision storage, minimal publication rules, separate migrations, and reviewed seed import/reconciliation. Keep unknown institutional details explicit.

**C — first useful graph.** Deliver the eight named views, search/inspect/filter/expand, evidence explanation, coverage, and canonical-versus-projected revision status. This is the first demo gate; live integrations are not part of it.

**D — manual state updates.** Add manual occupants, temporal leadership, transactional PG receipts/outbox, background/one-shot projection, rebuild/verify commands, and authoritative configuration/research-target exports.

**E — contract proof and hardening.** Add synthetic nomination/agent/asset-batch fixtures, policy boundary tests, graph crash/retry/fencing tests, documentation, and an honest completion report. Keep this harness small.

**P1 — external integrations, only after the spine works.** Connect actual Dagster assets and existing `catalyst-data` adapters, implement the authenticated MCP adapter, evaluate live agent extraction/acceptance, add exploratory/forecast overlays, and integrate research/notifications. Do not absorb the external OTEL/research platform into this repository.

## 19. Source and evidence policy for this specification

The owner's conversation supplies the product requirements, including the PostgreSQL authority, pure Neo4j projection, Dagster asset direction, and agent-compatible acceptance model added in version 0.2. These are architecture decisions, not claims about existing code.

The original diagrams and mechanically extracted inventories remain unchanged. `INPUT_REVIEW.md` remains the chart-grounding checklist. This documentation revision does not re-audit federal entities, certify prior conversational legal claims, or add current officeholders.

`SOURCES.md` distinguishes inherited references from official technical documentation consulted for this revision. `HANDOFF_CHECKS.json` records only checks actually performed on this package. `CHANGELOG.md` states what changed and what remains deferred.

No application has been implemented or run by preparing this handoff. No sibling repository was available for inspection here. The implementation agent must validate the real checkout, selected dependency versions, database migrations, and application tests.

