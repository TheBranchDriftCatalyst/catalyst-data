# PostgreSQL authority and Neo4j projection protocol

**Version:** 0.2 · **Status:** normative P0 implementation requirements, not implemented code.

This document replaces the v0.1 assumption that commands, evidence, and outbox records are authoritative Neo4j nodes. PostgreSQL now owns the institutional spine. Neo4j is a selected, disposable read model.

## 1. Core invariants

1. Only the spine command service changes authoritative institutional/configuration state.
2. Every accepted mutation, its evidence/decision records, publication changes, receipt, and outbox records commit in one PostgreSQL transaction.
3. Neo4j receives **only committed, selected PostgreSQL state**. The projector performs no policy evaluation, institutional inference, or source acquisition.
4. A PostgreSQL commit is successful even if Neo4j is unavailable. Visibility in the graph is a later, observable condition.
5. A graph import and its applied revision/digest commit in one Neo4j transaction.
6. A graph worker cannot overwrite a newer revision with an older snapshot.
7. The entire managed graph can be reconstructed without live government sources, agent runs, or new interpretations.
8. Physical projection work cannot create institutional domain events or feed itself back into ingestion.

This is a command/read-model separation with eventual graph consistency. Do not introduce two-phase commit, bidirectional replication, mandatory CDC, Kafka, or a generic distributed workflow engine.

## 2. Relational model and integrity

Use PostgreSQL tables, not a single serialized graph document. The minimum record families are listed in `SPEC.md §10`; map them into maintainable SQLAlchemy models and tested Alembic migrations.

Identity rows use stable application IDs. Type-specific seat metadata can be a constrained extension of the entity table. Foreign keys connect subjects, objects, evidence, configuration, and dependencies. Store qualifiers/selectors/envelopes in schema-validated JSONB. Keep indexed dates, types, statuses, revisions, and foreign keys in ordinary columns. [S15](SOURCES.md#s15)

Illustrative database-level constraints to implement (not a complete SQL migration):

```text
entities:
  PRIMARY KEY (id)
  UNIQUE (dataset_id, id)
  NOT NULL entity_type, canonical_name, lifecycle_status

assertions:
  PRIMARY KEY (id)
  FOREIGN KEY (dataset_id, subject_id) -> entities(dataset_id, id)
  FOREIGN KEY (dataset_id, object_id)  -> entities(dataset_id, id), when non-null
  exactly one of object_id / typed_literal_value
  finite predicate, temporal_kind, production_method, claim_kind

review_decisions:
  assertion reference, immutable actor/policy/version/checks
  unique decision identity; append-only content

command_receipts:
  UNIQUE (dataset_id, dataset_epoch, command_id)
  canonical payload hash + immutable committed response

domain_events:
  UNIQUE (dataset_id, dataset_epoch, revision, event_index)
  UNIQUE event_id
```

An explicit JSON null literal is not confused with SQL NULL or an omitted object field. Use a discriminated application schema and an appropriate database check.

Do not attach exclusion constraints to **all candidate claims**: contradictory assertions must remain storable. Temporal/cardinality validation controls eligible institutional publication under the seat/capacity policy. Unknown dates, observations, acting service, and distinct seats must remain representable.

### Dataset state

Maintain one initialized `dataset_state` row per declared local deployment:

```text
dataset_id
dataset_epoch                 # UUID: identifies the database history/reset lineage
revision                      # committed authoritative revision
configuration_revision        # changes only when control configuration changes
active_definition_versions    # ontology, policies, reducers, graph mapping
configuration_digest
desired_projection_revision
```

A fresh database gets a new epoch. Seed replay within that database preserves it. Restoring/rewinding PostgreSQL requires an explicit recovery plan; do not compare revisions from unrelated epochs as though they were a single timeline.

P0 uses one dataset per deployment, with distinct PG/Neo4j volumes for federal and demo. Use consistent dataset references even though the immediate deployment is single-dataset.

### Publication identity

`fact_id` identifies a semantic proposition, including its temporal extent and qualifiers. It does not contain an officeholder's display name, a model-run timestamp, or a graph's current revision.

`publication_id` identifies an immutable explanation snapshot: semantic fact, eligibility/mode, eligible derivations/support, rule versions, and relevant decisions. `published_facts` points to the presently eligible `fact_versions`; the historical versions remain addressable.

A graph edge carries both IDs. An old edge can therefore be explained using its own publication version, even when PostgreSQL has a newer decision. The inspector can additionally show “canonical state has changed at revision N,” but cannot silently swap explanations.

Several eligible derivations may support the same proposition. Retracting one invalidates that support path. Remove institutional publication only if no eligible support remains or the resolution policy explicitly disqualifies it.

## 3. Authoritative command transaction

Use one PostgreSQL transaction with dataset-row serialization. `SELECT ... FOR UPDATE` prevents a second writer from changing the same locked row until the transaction completes. [S13](SOURCES.md#s13)

```text
BEGIN
  lock dataset_state row
  validate authenticated actor and dataset/epoch
  look up command receipt
    same command + same payload -> return original receipt
    same command + changed payload -> conflict
  check expected_revision, where required
  validate typed input / evidence references / permissions
  apply versioned assessment and institutional reducers
  append immutable claim/decision/publication records
  update current relational state and publication pointers
  allocate revision under the dataset lock, if state changed
  append ordered outbox records for actual semantic changes
  set desired_projection_revision
  persist command receipt with committed revision/result
COMMIT
```

The preview API performs the same validation/derivation logic on a read snapshot without storing accepted state or outbox events. Commit revalidates; previews do not reserve state.

Generate command IDs and prepare external evidence before entering retriable work. Do not fetch documents, call an LLM, invoke Neo4j, emit external notifications, or write files inside this transaction. Retry only appropriate transient database failures; keep the same input and idempotency key.

An identical seed imported with a fresh command key may write a new receipt but must not create duplicate domain facts/events or an unnecessary authoritative revision. An exact command replay returns its original immutable receipt before checking today's optimistic revision.

## 4. Snapshot export for projection

The projector observes pending revisions via PostgreSQL polling. A dedicated broker or CDC consumer is not necessary. `desired_projection_revision` is durable; an in-memory wakeup may reduce latency but cannot be the only signal.

Read the projection input in one **read-only REPEATABLE READ transaction**:

1. Capture dataset/epoch, authoritative revision N, and active definition versions.
2. Read the selected entities, current published fact versions, view metadata, and minimal reference data from that same snapshot.
3. Validate references, dataset isolation, publication eligibility, and projection schema.
4. Materialize the bounded export in memory, then close the PostgreSQL read transaction before Neo4j network I/O.

Do not label multiple independent READ COMMITTED queries with a revision captured earlier and claim they represent one snapshot. PostgreSQL documents the visibility differences between READ COMMITTED and REPEATABLE READ. [S14](SOURCES.md#s14)

The snapshot contains the records and versions needed by the mapper. It must not consult mutable current PostgreSQL rows after the snapshot transaction closes to complete its content.

Compute a canonical graph-content digest over sorted, normalized projected records. Exclude attempt times, applied timestamps, worker IDs, and the revision marker itself from this content digest. Include meaningful attributes, publication IDs, and mapping/schema version. The revision remains separate checkpoint metadata.

The graph worker may coalesce revisions N through N+k only by exporting a complete later snapshot. This does not authorize skipping domain events in the public change feed.

## 5. Atomic Neo4j publication and fencing

Initialize one `GraphProjectionState` node for the dataset. Its fields include:

```text
dataset_id, dataset_epoch, applied_revision,
projection_schema_version, content_digest, applied_at,
publication_serial
```

`publication_serial` is an operational counter used to detect any physical graph replacement, including a same-revision repair. It is not an institutional revision and does not feed back into domain state.

Default to one projector worker. Still enforce correctness when two workers overlap:

1. Begin a Neo4j managed write transaction.
2. Acquire a write lock on `GraphProjectionState` **before** reading its applied revision. Use a supported property-write lock pattern for the selected server; no APOC requirement. [S4](SOURCES.md#s4)
3. Check dataset/epoch and mapping-schema compatibility.
4. Compare incoming revision N to applied revision G:
   - **N < G:** do not write an older graph. Report the actual newer applied state.
   - **N = G and digest matches:** ordinary retry is a no-op.
   - **N = G and digest differs:** fail as a determinism/version mismatch; do not silently accept different contents under one revision.
   - **N > G:** atomically replace the managed projection from the complete snapshot.
5. Increment `publication_serial` for an actual replacement; set applied revision/digest/schema in the same transaction as graph records.
6. Commit Neo4j.

Neo4j managed transactions can retry callbacks. The import callback uses an already prepared immutable snapshot and has no external side effects. [S3](SOURCES.md#s3)

For P0, it is acceptable to delete/recreate only the application's `:SpineProjected` dataset records inside **one** transaction, preserving the checkpoint node, and import the complete bounded snapshot. Deletion and recreation must not be separate visible commits. Abort instead of partially importing a dataset that exceeds the configured full-snapshot size limit.

A future staged generation/swap or incremental projector can replace this algorithm after measurement. Do not introduce it into the small seeded MVP.

Every copied entity preserves its PG ID. Every substantive edge carries its PG `fact_id` and `publication_id`. Compact `ProjectedFact` nodes are mapped from publication records; no policy decision occurs during import. Relationship labels come from a controlled registry and all values are parameterized.

A mapping/schema change is an explicit activated version that advances the desired canonical revision. Do not deploy a different mapper and silently generate a new same-revision graph. A repair can reapply the same expected digest under an explicit `--rebuild` path, as described below.

## 6. Acknowledgment and crash recovery

Only **after** the Neo4j commit, record the applied revision/digest in a separate PostgreSQL projection-operations transaction. This is an acknowledgment, not a domain mutation. It does not advance `dataset_state.revision`, alter interpretation, or emit a new appointment event.

| Failure window | Recovery |
|---|---|
| Before PG canonical commit | Roll back; no committed receipt or institutional change |
| After PG commit, before graph work | Durable desired revision remains; worker retries |
| During snapshot read | Retry the read; previous graph unchanged |
| During Neo4j transaction | Graph transaction rolls back; retry from committed PG snapshot |
| After graph commit, before PG acknowledgment | Read graph checkpoint; matching revision/digest permits safe acknowledgment without redoing business mutation |
| Duplicate import attempt | Same revision/digest no-op |
| Older worker finishes later | Lock + revision guard prevents regression |
| Graph data manually altered | Verification detects drift; rebuild from PG; never reverse-sync the edit |
| Graph checkpoint absent after graph loss | Bootstrap an empty graph from the current complete PG snapshot |
| PG epoch changed or restored behind graph | Require explicit operator recovery/reset; never silently choose graph state as authority |

A failed or late acknowledgment must not replace a higher operational checkpoint with a lower one. Query the graph's actual marker when PG and graph checkpoint status disagree. The graph marker is authoritative only about what graph copy was applied, not about institutional facts.

No exactly-once delivery claim is made. Idempotent commands and idempotent graph publication make retries safe; notifications remain at-least-once consumers of the PG outbox.

## 7. Read consistency and UI behavior

Report `authoritative_revision` and `projection_revision` separately. A graph response is explicitly a read model as of its applied revision and selected effective date. Fetch current PG revision after obtaining the graph result when reporting lag; do not pair a newer graph with an earlier sampled PG revision.

Neo4j defaults to read-committed isolation, so merely saying “one read transaction” is not enough to promise an immutable graph snapshot during concurrent replacement. [S4](SOURCES.md#s4)

For P0, bracket the bounded graph read with fully consumed checkpoint reads. Compare `(dataset_epoch, applied_revision, content_digest, publication_serial)` before and after materializing the result. If it changed, discard and retry the read a bounded number of times, otherwise return an explicit graph-updated/retry response. All graph replacements use the marker protocol, including same-revision repair; test concurrent readers/writers. Do not rely on lazy results consumed after the final checkpoint check.

Paging cursors pin dataset/epoch, graph revision, publication serial, mode, filters, and effective date. When that snapshot is no longer available, request restart rather than combining pages from different snapshots.

Canonical entity/occupancy details come from PostgreSQL and label their own revision. An edge explanation uses its immutable publication ID. Never silently enrich an old graph response with today's head and claim the combined output came from one revision.

After a manual command commits at revision N, the UI polls projection status. It displays “Saved in PostgreSQL; graph updating” until the graph reaches N or later for the same epoch. A timeout prompts retry of the **status check**, not resubmission with a new mutation key.

If Neo4j is down, canonical commands, entity details, target/config exports, and changes continue. The graph view reports unavailable. If PostgreSQL is down, canonical readiness and writes fail; any optional retained graph-only display must clearly identify unknown freshness and disable editing. P0 may simply report canonical unavailability instead of implementing an offline mode.

## 8. Rebuild, verification, and backup

Provide:

```sh
poetry run spine project --once
poetry run spine project --watch
poetry run spine project --rebuild
poetry run spine project --verify
```

`--rebuild` exports current authoritative PG state, obtains the projection lock, and replaces only the managed Neo4j projection. It may force a same-revision replacement after verifying the snapshot's expected digest and incrementing `publication_serial`. It does not reset PostgreSQL, rerun a model, re-scrape data, alter canonical decisions, or emit domain changes.

`--verify` recomputes the normalized digest from actual stored graph records, not only the checkpoint's claimed hash. Compare counts, endpoints, identity/type consistency, publication IDs, required properties, epoch, revision, and content digest against an appropriate PG snapshot. If revisions differ, report **lag**, not a false same-revision integrity failure; compare integrity only on matching revision/version input or after controlled catch-up.

Retain PG migrations, configuration/definition versions, canonical rows/ledger, and referenced evidence artifacts. Neo4j backups are optional for recovery speed, not the sole record of institutional knowledge. Destructive canonical reset and restore need explicit instructions and epoch handling.

The P0 rebuild acceptance test uses a synthetic dataset: persist a tenure and derived head, stop/discard only Neo4j data, rebuild, and compare canonical IDs and semantic graph digest. PostgreSQL evidence/decisions/outbox must remain intact with no duplicate business events.
