"""Writing an intake batch — the first production caller of the command boundary.

SPEC §9.1: "Seed import, manual editing, fixture replay, **later Dagster ingestion**, and
MCP tools call the same typed application services. No adapter writes canonical PostgreSQL
tables directly." This module is the ingestion half of that sentence: it builds a command
body and hands it to `execute()`, which owns the lock, the idempotency decision, the
revision and the receipt.

It imports `domain/` and SQLAlchemy and nothing else — no YAML, no filesystem, no adapter.
The batch arrives as a value. That is what keeps SPEC §9.2's prohibition ("no HTTP fetch,
LLM call, file write ... inside this transaction") true of this module by construction
rather than by discipline, and it is why `infrastructure/intake/` does the reading.

IDEMPOTENCE — THREE INDEPENDENT LAYERS, EACH SUFFICIENT FOR A DIFFERENT CASE
───────────────────────────────────────────────────────────────────────────

1. **The same bytes.** `envelope()` derives `command_id` from the batch's snapshot digests,
   so a re-run over an unchanged snapshot is a REPLAY: `execute()` returns the original
   receipt, the body never runs, no revision is allocated. SPEC §12.3 asks for exactly this
   — "batch idempotency is based on stable source/snapshot/partition/binding/interpretation
   identity and canonical payload, **not a newly generated Dagster retry run ID**."

2. **The same record in different bytes.** A new snapshot in which one record changed
   replays nothing (new digest, new command), and then every UNCHANGED record finds its
   `evidence_records` row already present under its content-derived id — which is derived
   from the same four columns as `uq_evidence_records_source_record_version`. One changed
   record costs one evidence row, not 1,340.

3. **The same claim.** `assertion_id` is content-derived, so an observation whose subject,
   predicate, object, qualifiers, temporal extent and two claim dimensions are unchanged
   finds its own primary key already taken and is skipped. This is the layer that matters
   when two sources report the same thing: the claim is ONE row with TWO
   `assertion_evidence` links, not two rows.

`Mutation.state_changed` is `False` when all three layers find everything present, so even
a command with a fresh id allocates no revision and emits nothing. POSTGRES_PROJECTION.md
§3 requires that: a replay "must not create duplicate domain facts/events or an unnecessary
authoritative revision."

WHAT THIS DELIBERATELY DOES NOT WRITE
─────────────────────────────────────

**No `review_decisions`.** Every assertion lands `pending`, and nothing here can change
that. SPEC §5.4: "A submitter cannot assign itself privileged acceptance by adding a field
to its payload", and ADR-0014's gate G7 adds that "no roster difference may auto-accept as
a tenure change — or a tenure END". An intake run therefore publishes nothing; a reviewer
or a registered policy service does, separately, with its own actor and recorded checks.

**No `domain_events`.** ADR-0014 is explicit that the spine's feed carries only committed
DOMAIN changes, written by the publication diff and "never hand-emitted", and that no new
`spine.*` event type is added. Intake moves no published fact, so by gate G10 it emits
nothing.

**No `interpretation_runs`.** SPEC §5.3 scopes that table to "a completed external
interpretation" with a model or extractor, a prompt version and declared assumptions. A
deterministic YAML parse is not one, and three of its NOT NULL columns
(`configuration_version`, `ontology_version`, `prompt_or_extractor_version`) would have to
be filled with values nothing supplies. The adapter's identity goes in
`evidence_records.locator` instead, where no column has to be invented.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import Connection, text

from catalyst_spine.application.command_boundary import CommandContext, Mutation
from catalyst_spine.domain.commands import CommandEnvelope, CommandKind
from catalyst_spine.domain.enums import EntityType
from catalyst_spine.domain.fact_identity import assertion_id, evidence_id
from catalyst_spine.domain.identifiers import Urn, mint_person
from catalyst_spine.domain.intake import (
    INTAKE_CLAIM_KIND,
    INTAKE_PRODUCTION_METHOD,
    EntityKey,
    IntakeBatch,
    ProposedEntity,
    ProposedObservation,
    SourceRecord,
    SourceSnapshot,
)
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import Observation

#: The jurisdiction every C0 identifier is scoped by. ADR-0018 §2: `<scope>` is a
#: JURISDICTION, not a dataset — `us-federal` here, `federal`/`demo` in `dataset_id`.
DEFAULT_SCOPE = "us-federal"


@dataclass(frozen=True, slots=True)
class IntakeResult:
    """What one intake run changed. Counted, so an operator can see nothing happened.

    Every counter is of rows WRITTEN, never of rows considered. A run that writes nothing
    reports zeroes, and that is the expected outcome of a second run over the same snapshot
    — ADR-0008 §3's "'this response has not changed in six weeks' becomes a recorded fact
    rather than an absence", seen from the spine's side.
    """

    entities_created: int = 0
    external_identifiers_created: int = 0
    evidence_created: int = 0
    assertions_created: int = 0
    evidence_links_created: int = 0
    findings: int = 0

    @property
    def changed(self) -> bool:
        return bool(
            self.entities_created
            or self.external_identifiers_created
            or self.evidence_created
            or self.assertions_created
            or self.evidence_links_created
        )


def envelope(
    batch: IntakeBatch,
    *,
    dataset_id: str,
    dataset_epoch: str,
    expected_revision: int | None = None,
) -> CommandEnvelope:
    """The command envelope for one batch. `command_id` is DERIVED, never generated.

    A `uuid4()` command id would make every re-run a new command, and the only thing then
    standing between an unchanged snapshot and 1,340 duplicate claims would be the row-level
    checks. They would hold — but a derived id means the duplicate work never starts, and
    SPEC §12.3 names the generated-run-id version as the wrong answer explicitly.

    The id has EIGHT colon-separated segments, so `identifiers.parse()` refuses it. That is
    the same property `command_boundary.event_id` has and for the same reason: a command is
    not an institutional entity and must not be resolvable as one.

    `expected_revision` defaults to `None`. SPEC §9.1 calls that "no precondition, which is
    correct for an idempotent import and wrong for an operator edit". An import is the first
    case: its effect is a function of its input, so it is safe at any revision.
    """
    return CommandEnvelope(
        command_id=f"urn:catalyst:gov-os:command:intake:{batch.batch_digest}",
        dataset_id=dataset_id,
        dataset_epoch=dataset_epoch,
        kind=CommandKind.RECORD_INGESTION_BATCH,
        payload={
            "source_system": batch.source_system.key.value,
            "snapshots": sorted([s.source_key, s.content_sha256] for s in batch.snapshots),
            "entities": len(batch.entities),
            "observations": len(batch.observations),
        },
        expected_revision=expected_revision,
    )


@dataclass(slots=True)
class IntakeRun:
    """One batch, ready to execute, with its counters afterwards.

    A handle rather than a bare function because `CommandBody` is typed
    `(CommandContext) -> Mutation` and the counters have to come back somehow. A per-run
    object keeps them out of module state, so two datasets written in one process cannot
    read each other's — and the authoritative result is still the receipt `execute()`
    returns, never this. `result` stays `None` on a REPLAY, which is correct: the body did
    not run, so there are no counters, and a zero-filled result would be indistinguishable
    from a body that ran and changed nothing.
    """

    batch: IntakeBatch
    scope: str = DEFAULT_SCOPE
    result: IntakeResult | None = field(default=None, init=False)

    def body(self, context: CommandContext) -> Mutation:
        """The command body. Matches `CommandBody` exactly."""
        result, mutation = _apply(context, self.batch, scope=self.scope)
        self.result = result
        return mutation


def _apply(
    context: CommandContext, batch: IntakeBatch, *, scope: str
) -> tuple[IntakeResult, Mutation]:
    connection = context.connection
    dataset_id = context.envelope.dataset_id

    # The source system first: every external identifier is namespaced under it and every
    # evidence row has a foreign key to it. Its own identifiers are namespaced under
    # itself, which is legitimate — SPEC §3.1 keys an external identifier by
    # `(source_system, namespace, value)`, and a repository's slug is a statement the
    # repository makes about itself.
    source_system_id = str(_urn(batch.source_system, scope=scope))
    source_system = _entity_row(
        connection,
        dataset_id=dataset_id,
        entity=batch.source_system,
        source_system_id=source_system_id,
        scope=scope,
    )
    source_system_id = source_system.entity_id

    resolved: dict[EntityKey, str] = {batch.source_system.key: source_system_id}
    entities_created = int(source_system.created)
    identifiers_created = source_system.identifiers_created

    for entity in batch.entities:
        written = _entity_row(
            connection,
            dataset_id=dataset_id,
            entity=entity,
            source_system_id=source_system_id,
            scope=scope,
        )
        resolved[entity.key] = written.entity_id
        entities_created += int(written.created)
        identifiers_created += written.identifiers_created

    # Evidence before claims: an assertion's `observed_on` comes from the evidence row that
    # carries its record version, which on a re-ingest is the FIRST retrieval's date rather
    # than this run's. Writing the claim first would date it to the wrong observation.
    evidence: dict[str, _StoredEvidence] = {}
    evidence_created = 0
    for record_id, record in sorted(batch.records().items()):
        stored = _evidence_row(
            connection,
            dataset_id=dataset_id,
            source_system_id=source_system_id,
            record=record,
            snapshot=_snapshot_for(batch, record),
        )
        evidence[record_id] = stored
        evidence_created += int(stored.created)

    assertions_created = 0
    links_created = 0
    for observation in batch.observations:
        stored = evidence[observation.record.source_record_id]
        written_assertion = _assertion_row(
            connection,
            dataset_id=dataset_id,
            subject_id=resolved[observation.subject],
            object_id=resolved[observation.object],
            observation=observation,
            observed_on=stored.observed_on,
            asserted_by=source_system_id,
        )
        assertions_created += int(written_assertion.created)
        links_created += int(
            _link_row(
                connection,
                dataset_id=dataset_id,
                assertion=written_assertion.assertion_id,
                evidence=stored.evidence_id,
            )
        )

    result = IntakeResult(
        entities_created=entities_created,
        external_identifiers_created=identifiers_created,
        evidence_created=evidence_created,
        assertions_created=assertions_created,
        evidence_links_created=links_created,
        findings=len(batch.findings),
    )
    mutation = Mutation(
        state_changed=result.changed,
        entity_ids=tuple(sorted(resolved.values())),
        # No events. ADR-0014: the spine's feed carries committed DOMAIN changes written by
        # the publication diff, and intake moves no published fact.
        events=(),
    )
    return result, mutation


# ──────────────────────────────────────────────────────────────────────────────
# Row writers. SELECT-then-INSERT throughout, which is race-free under the dataset lock
# `execute()` already holds — SPEC §9.2 serialises authoritative writes per dataset, so no
# second writer can insert between the read and the write.
# ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _WrittenEntity:
    entity_id: str
    created: bool
    identifiers_created: int


@dataclass(frozen=True, slots=True)
class _StoredEvidence:
    evidence_id: str
    observed_on: Observation
    created: bool


@dataclass(frozen=True, slots=True)
class _WrittenAssertion:
    assertion_id: str
    created: bool


def _entity_row(
    connection: Connection,
    *,
    dataset_id: str,
    entity: ProposedEntity,
    source_system_id: str,
    scope: str,
) -> _WrittenEntity:
    """Resolve an entity by its SOURCE key, minting a URN only on first sight.

    THIS IS WHERE RE-INGEST STABILITY LIVES. The lookup is on
    `external_identifiers (dataset_id, source_system_id, namespace, value)` where
    `identifies_entity` — the partial unique index SPEC §3.1 describes — so a second pull
    finds the row the first pull wrote and reuses its identifier. Nothing recomputes a slug
    for an existing row, which is what makes ADR-0005 §3's rule hold: "a rename keeps one
    IRI and gets no ChangeEvent."

    A Person's URN is `mint_person(uuid4())`. The UUID is generated HERE rather than in
    `domain/`, which takes it as an argument to stay a pure function — and SPEC §3.1 forbids
    deriving a person's identifier from anything readable: "Names, office titles, agency
    acronyms, URLs, and database-internal IDs are not canonical identity keys."

    `canonical_name` AND `lifecycle_status` ARE NOT UPDATED on an existing row. A source's
    new spelling of a name is a rename claim, and SPEC §3.1 requires an explicit sourced
    decision for one ("A legal abolition and successor organization do not automatically
    constitute a rename"). Overwriting silently would make that decision by default, in the
    permissive direction — and it would let a `lifecycle_status` a reviewer raised to
    `active` be knocked back to `unresolved` by the next pull.
    """
    existing = connection.execute(
        text(
            "SELECT entity_id FROM external_identifiers"
            " WHERE dataset_id = :dataset_id AND source_system_id = :source_system"
            " AND namespace = :namespace AND value = :value AND identifies_entity"
        ),
        {
            "dataset_id": dataset_id,
            "source_system": source_system_id,
            "namespace": entity.key.namespace,
            "value": entity.key.value,
        },
    ).one_or_none()

    created = False
    if existing is not None:
        entity_id = str(existing[0])
    else:
        entity_id = str(_urn(entity, scope=scope))
        inserted = connection.execute(
            text(
                "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
                " lifecycle_status) VALUES (:id, :dataset_id, :entity_type, :name, :status)"
                " ON CONFLICT (id) DO NOTHING RETURNING id"
            ),
            {
                "id": entity_id,
                "dataset_id": dataset_id,
                "entity_type": entity.key.entity_type.value,
                "name": entity.canonical_name,
                "status": entity.lifecycle_status.value,
            },
        ).one_or_none()
        # `DO NOTHING` returns no row when the URN exists already WITHOUT an identifying
        # external id — a readable slug minted by the seed or by an earlier import that did
        # not record this crosswalk. Adopting it is right: the URN is the identity, and the
        # external id is attached immediately below, so the next pull resolves by key.
        created = inserted is not None

    identifiers_created = 0
    for external in entity.external_ids:
        identifiers_created += int(
            _external_identifier_row(
                connection,
                dataset_id=dataset_id,
                entity_id=entity_id,
                source_system_id=source_system_id,
                namespace=external.namespace,
                value=external.value,
                identifies_entity=external.identifies_entity,
            )
        )
    return _WrittenEntity(
        entity_id=entity_id, created=created, identifiers_created=identifiers_created
    )


def _urn(entity: ProposedEntity, *, scope: str) -> Urn:
    if entity.key.entity_type is EntityType.PERSON:
        return mint_person(uuid.uuid4(), scope=scope)
    return entity.urn(scope=scope)


def _external_identifier_row(
    connection: Connection,
    *,
    dataset_id: str,
    entity_id: str,
    source_system_id: str,
    namespace: str,
    value: str,
    identifies_entity: bool,
) -> bool:
    """One `external_identifiers` row. Returns whether it was created."""
    existing = connection.execute(
        text(
            "SELECT 1 FROM external_identifiers WHERE dataset_id = :dataset_id"
            " AND entity_id = :entity_id AND source_system_id = :source_system"
            " AND namespace = :namespace AND value = :value"
        ),
        {
            "dataset_id": dataset_id,
            "entity_id": entity_id,
            "source_system": source_system_id,
            "namespace": namespace,
            "value": value,
        },
    ).one_or_none()
    if existing is not None:
        return False
    connection.execute(
        text(
            "INSERT INTO external_identifiers (id, dataset_id, entity_id, source_system_id,"
            " namespace, value, identifies_entity)"
            " VALUES (:id, :dataset_id, :entity_id, :source_system, :namespace, :value,"
            " :identifies)"
        ),
        {
            # Derived from the row's own content, so a retry cannot create a second row for
            # one identifier under a different random id. Not a content-ADDRESSED id — this
            # table is mutable current state, not an append-only claim — but it is stable,
            # which is the property a re-run needs.
            "id": f"{entity_id}#{namespace}:{value}",
            "dataset_id": dataset_id,
            "entity_id": entity_id,
            "source_system": source_system_id,
            "namespace": namespace,
            "value": value,
            "identifies": identifies_entity,
        },
    )
    return True


def _snapshot_for(batch: IntakeBatch, record: SourceRecord) -> SourceSnapshot:
    """The snapshot a record was read from, named by the record's own locator.

    A batch may draw on several files — `congress-legislators` needs three — and a record's
    retrieval date comes from ITS OWN file. Taking the batch's newest snapshot would date a
    claim to a file it was not read from.
    """
    key = record.locator.get("snapshot")
    index = {s.source_key: s for s in batch.snapshots}
    if not isinstance(key, str) or key not in index:
        raise ValueError(
            f"source record {record.source_record_id!r} does not name its snapshot in "
            f"`locator['snapshot']`, so its retrieval date and digest cannot be recorded."
        )
    return index[key]


def _evidence_row(
    connection: Connection,
    *,
    dataset_id: str,
    source_system_id: str,
    record: SourceRecord,
    snapshot: SourceSnapshot,
) -> _StoredEvidence:
    """One `evidence_records` row, or the one already there.

    **`observed_on` is read back from the stored row, never recomputed.** A record whose
    content has not changed keeps the retrieval date of the observation that first produced
    that content — so re-running on a later snapshot does not re-date an unchanged claim to
    today. Stamping this run's date would assert an observation that, for this record
    version, nothing distinguishes from the first; and because the table is append-only, the
    first retrieval date would stay in the evidence while a later one went into the claim.

    `artifact_ref` is left NULL. It is a content address into the stone layer
    (`eco://sha256/<hex>`, ADR-0013) that `congress-wtf` owns, and the spine has not seen
    that store. Writing one would claim these bytes are retrievable from an archive nothing
    here has verified exists. The digest, which IS verified against the bytes on disk, goes
    in `content_sha256` — ADR-0013 §5 is explicit that an evidence record "is complete and
    useful without the bytes".
    """
    identifier = evidence_id(
        dataset_id=dataset_id,
        source_system_id=source_system_id,
        source_record_id=record.source_record_id,
        source_version=record.source_version,
    )
    existing = connection.execute(
        text("SELECT retrieved_at FROM evidence_records WHERE id = :id"),
        {"id": identifier},
    ).one_or_none()
    if existing is not None:
        return _StoredEvidence(
            evidence_id=identifier,
            observed_on=_observation(snapshot, retrieved_at=existing[0]),
            created=False,
        )

    connection.execute(
        text(
            "INSERT INTO evidence_records (id, dataset_id, source_system_id,"
            " source_record_id, source_version, source_kind, source_url,"
            " source_published_at, retrieved_at, content_sha256, excerpt, locator)"
            " VALUES (:id, :dataset_id, :source_system, :record_id, :version, :kind, :url,"
            " :published_at, :retrieved_at, :sha256, :excerpt, CAST(:locator AS jsonb))"
        ),
        {
            "id": identifier,
            "dataset_id": dataset_id,
            "source_system": source_system_id,
            "record_id": record.source_record_id,
            "version": record.source_version,
            "kind": snapshot.source_kind.value,
            "url": snapshot.url,
            # SPEC §5.1 keeps the four dates separate: this is what the SOURCE says about
            # its own currency, which for all four `congress-legislators` files is nothing.
            "published_at": _published_at(snapshot),
            "retrieved_at": snapshot.retrieved_at,
            "sha256": snapshot.content_sha256,
            "excerpt": record.excerpt,
            "locator": _locator(record, snapshot),
        },
    )
    return _StoredEvidence(evidence_id=identifier, observed_on=snapshot.observed_on, created=True)


def _published_at(snapshot: SourceSnapshot) -> datetime | None:
    """The source's own currency date as an instant, or None when it publishes none.

    Midnight in the retrieval's own zone. A civil date has no instant of its own and the
    column is `timestamptz`; using the retrieval's zone keeps the two dates comparable
    without introducing a third zone nothing recorded.
    """
    if snapshot.as_of is None:
        return None
    return datetime.combine(
        snapshot.as_of, datetime.min.time(), tzinfo=snapshot.retrieved_at.tzinfo
    )


def _observation(snapshot: SourceSnapshot, *, retrieved_at: datetime) -> Observation:
    """The observation extent for an evidence row already in the database.

    The source's own `as_of` still wins when it has one; otherwise the STORED `retrieved_at`
    is used rather than the snapshot's, which is the whole point of reading the row back.
    """
    if snapshot.as_of is not None:
        return Observation(observed_on=snapshot.as_of)
    return Observation(observed_on=retrieved_at.date())


def _locator(record: SourceRecord, snapshot: SourceSnapshot) -> str:
    """The `locator` JSONB: where the record is, and what the batch claimed about coverage.

    `population_scope` and `window` ride here because SPEC §12.3 puts them on a BATCH
    RECEIPT and no such table exists in the schema. ADR-0014's decision 6 forbids the other
    obvious home — predicate `qualifiers` — because qualifiers are part of fact identity, so
    "re-observing the same row with a different completeness verdict would mint a different
    `fact_id`". `locator` has neither problem: it is per-evidence provenance and nothing
    hashes it.
    """
    return json.dumps(
        {
            **{k: v for k, v in record.locator.items() if v is not None},
            "source_key": snapshot.source_key,
            "local_path": snapshot.local_path,
            "population_scope": snapshot.population_scope,
            "window": snapshot.window,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _assertion_row(
    connection: Connection,
    *,
    dataset_id: str,
    subject_id: str,
    object_id: str,
    observation: ProposedObservation,
    observed_on: Observation,
    asserted_by: str,
) -> _WrittenAssertion:
    """One `assertions` row, or the one already there.

    `temporal_kind` is `observed_on` and the three interval columns stay NULL — required by
    `assertions_temporal_shape_matches_its_kind`, and by the predicate registry before that.
    There is no `end_openness` to set because there is no end to be open about: an
    observation has no end, which is why ADR-0009's openness discriminators do not apply to
    this shape at all. **A missing end here is not "still in office"; there is no interval,
    so nothing downstream can read one as continuing.** The seat-level consequence is SPEC
    §6.2's: with no tenure, computed occupancy is `unknown` — never `explicitly_vacant`, and
    never `occupied`.
    """
    identifier = assertion_id(
        dataset_id=dataset_id,
        subject_id=subject_id,
        predicate=observation.predicate,
        value_kind=ValueKind.ENTITY,
        value=object_id,
        qualifiers=dict(observation.qualifiers),
        temporal=observed_on,
        production_method=INTAKE_PRODUCTION_METHOD.value,
        claim_kind=INTAKE_CLAIM_KIND.value,
    )
    existing = connection.execute(
        text("SELECT 1 FROM assertions WHERE id = :id"), {"id": identifier}
    ).one_or_none()
    if existing is not None:
        return _WrittenAssertion(assertion_id=identifier, created=False)

    connection.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " qualifiers, temporal_kind, observed_on, asserted_by, production_method,"
            " claim_kind)"
            " VALUES (:id, :dataset_id, :subject, :predicate, :object,"
            " CAST(:qualifiers AS jsonb), 'observed_on', :observed_on, :asserted_by,"
            " :production_method, :claim_kind)"
        ),
        {
            "id": identifier,
            "dataset_id": dataset_id,
            "subject": subject_id,
            "predicate": observation.predicate.value,
            "object": object_id,
            "qualifiers": json.dumps(
                dict(observation.qualifiers), sort_keys=True, separators=(",", ":")
            ),
            "observed_on": observed_on.observed_on,
            # The SOURCE SYSTEM is the asserter. It is the party whose statement this is;
            # the spine only relayed it. Recording the importing process instead would make
            # the spine the author of every claim it stored.
            "asserted_by": asserted_by,
            "production_method": INTAKE_PRODUCTION_METHOD.value,
            "claim_kind": INTAKE_CLAIM_KIND.value,
        },
    )
    return _WrittenAssertion(assertion_id=identifier, created=True)


def _link_row(
    connection: Connection,
    *,
    dataset_id: str,
    assertion: str,
    evidence: str,
) -> bool:
    """One `assertion_evidence` row. Returns whether it was created.

    Two sources reporting one claim produce two rows HERE and one row in `assertions` —
    SPEC §5.5 requires "source lineage and assumptions survive every propagation step", and
    SPEC §10.1 insists on a real link table because "JSONB is not a substitute for
    referential integrity": an evidence id in an array can dangle, and this one cannot.
    """
    existing = connection.execute(
        text(
            "SELECT 1 FROM assertion_evidence WHERE assertion_id = :assertion"
            " AND evidence_id = :evidence"
        ),
        {"assertion": assertion, "evidence": evidence},
    ).one_or_none()
    if existing is not None:
        return False
    connection.execute(
        text(
            "INSERT INTO assertion_evidence (assertion_id, evidence_id, dataset_id)"
            " VALUES (:assertion, :evidence, :dataset_id)"
        ),
        {"assertion": assertion, "evidence": evidence, "dataset_id": dataset_id},
    )
    return True
