"""The canonical read surface against a REAL PostgreSQL — SPEC §17.3.

The offline file next door asserts the mapping: that `unknown` and `explicitly_vacant` cannot
collapse, that an open bound states its reason, that `not_evaluated` stays visible. None of
that needs a database and all of it would pass against SQL that returns the wrong rows.

**THIS FILE ASSERTS THE OTHER HALF: that the SQL selects exactly the published set.** The
cases below are the ones where a plausible query is wrong in the DANGEROUS direction —
asserting a fact the record does not support:

| Case | What a careless query does |
|---|---|
| a withdrawn fact | the pointer is deleted, so a query reading `fact_versions` alone still draws the retracted edge (SPEC §7.4) |
| an `exploratory` fact | renders a hypothesis on the institutional map (SPEC §5.2) |
| a stored assertion that never published | presents a candidate claim as institutional fact |
| a seat in another dataset | mixes demo and federal data (SPEC §17.3's isolation row) |
| an ineligible derivation | counts a retracted support path as evidence (SPEC §7.4) |

Each is exercised end to end through the HTTP handler over the real connection, so the
assertion covers the query, the mapping and the response model together.

The fixtures are synthetic. Seat and person names are placeholders in an `us-federal` scope
because `entities`' URN CHECK requires six segments; nothing here is a claim about a real
office or officeholder.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from catalyst_spine.api import main, reads
from catalyst_spine.api.main import app
from catalyst_spine.domain.enums import (
    Capacity,
    CardinalityOpenness,
    ClaimKind,
    EndOpenness,
    EntityType,
    ExclusivityState,
    LifecycleStatus,
    OccupancyStatus,
    Predicate,
    ProductionMethod,
    PublicationMode,
    SelectionMethod,
    SourceKind,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.settings import settings

pytestmark = pytest.mark.integration

#: Duplicated from `conftest.py` rather than imported: pytest runs with
#: `--import-mode=importlib`, under which `from conftest import ...` is not a supported path.
DATASET = "test"
EPOCH = "00000000-0000-4000-8000-000000000001"

EFFECTIVE_ON = date(2026, 6, 1)


# ──────────────────────────────────────────────────────────────────────────────
# Row builders
# ──────────────────────────────────────────────────────────────────────────────


def _urn(entity_type: EntityType, slug: str) -> str:
    return f"urn:catalyst:gov-os:{entity_type.value}:us-federal:{slug}"


def _entity(
    db: Connection,
    entity_type: EntityType,
    slug: str,
    *,
    dataset: str = DATASET,
    lifecycle: LifecycleStatus = LifecycleStatus.ACTIVE,
) -> str:
    entity_id = _urn(entity_type, slug)
    db.execute(
        text(
            "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
            " lifecycle_status) VALUES (:i, :d, :t, :n, :l)"
        ),
        {
            "i": entity_id,
            "d": dataset,
            "t": entity_type.value,
            "n": slug.replace("-", " ").title(),
            "l": lifecycle.value,
        },
    )
    return entity_id


def _seat(
    db: Connection,
    slug: str,
    *,
    dataset: str = DATASET,
    cardinality: int = 1,
    openness: CardinalityOpenness = CardinalityOpenness.FIXED,
    basis: str | None = "An example establishing instrument, §1",
    lifecycle: LifecycleStatus = LifecycleStatus.ACTIVE,
) -> str:
    seat_id = _entity(db, EntityType.SEAT, slug, dataset=dataset, lifecycle=lifecycle)
    db.execute(
        text(
            "INSERT INTO seats (id, dataset_id, entity_type, cardinality,"
            " cardinality_basis, cardinality_openness, selection_method)"
            " VALUES (:i, :d, 'seat', :c, :b, :o, :s)"
        ),
        {
            "i": seat_id,
            "d": dataset,
            "c": cardinality,
            "b": basis,
            "o": openness.value,
            "s": SelectionMethod.UNKNOWN.value,
        },
    )
    return seat_id


def _publish(
    db: Connection,
    *,
    subject_id: str,
    predicate: Predicate,
    object_id: str | None = None,
    literal_value: str | None = None,
    fact_id: str | None = None,
    temporal_kind: TemporalKind = TemporalKind.DATED_INTERVAL,
    valid_from: date | None = date(2025, 1, 1),
    valid_to: date | None = None,
    end_openness: EndOpenness | None = EndOpenness.CONTINUES,
    start_openness: StartOpenness | None = None,
    observed_on: date | None = None,
    mode: PublicationMode | None = PublicationMode.INSTITUTIONAL,
    exclusivity: ExclusivityState = ExclusivityState.NOT_EVALUATED,
    exclusivity_note: str | None = "test fixture: exclusivity deliberately not evaluated",
    qualifiers: str = '{"capacity": "substantive"}',
    point: bool = True,
) -> tuple[str, str]:
    """Append a `fact_versions` row and (unless `point=False`) its `published_facts` pointer.

    `point=False` is how a WITHDRAWN fact is spelled: the version stays addressable and the
    pointer is absent, which is the protocol `models/meaning.py` describes — and the case a
    query reading `fact_versions` alone gets wrong.
    """
    fact = fact_id or f"urn:fact:{uuid.uuid4()}"
    publication_id = f"urn:publication:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
            " predicate, object_id, literal_value, qualifiers, temporal_kind, valid_from,"
            " valid_to, end_openness, start_openness, observed_on, publication_mode,"
            " revision, exclusivity_state, exclusivity_note)"
            " VALUES (:p, :d, :f, :s, :pr, :o, :lv, CAST(:q AS jsonb), :k, :vf, :vt, :eo,"
            " :so, :ob, :m, 1, :xs, :xn)"
        ),
        {
            "p": publication_id,
            "d": DATASET,
            "f": fact,
            "s": subject_id,
            "pr": predicate.value,
            "o": object_id,
            "lv": literal_value,
            "q": qualifiers,
            "k": temporal_kind.value,
            "vf": valid_from,
            "vt": valid_to,
            "eo": end_openness.value if end_openness else None,
            "so": start_openness.value if start_openness else None,
            "ob": observed_on,
            "m": mode.value if mode else None,
            "xs": exclusivity.value,
            "xn": exclusivity_note,
        },
    )
    if point:
        db.execute(
            text(
                "INSERT INTO published_facts (dataset_id, fact_id, publication_id, revision)"
                " VALUES (:d, :f, :p, 1)"
            ),
            {"d": DATASET, "f": fact, "p": publication_id},
        )
    return fact, publication_id


def _evidence_chain(db: Connection, *, fact_id: str, eligible: bool = True) -> str:
    """Wire `fact → derivation → premise assertion → assertion_evidence → evidence_records`.

    The whole chain, because `assertion_evidence` links evidence to ASSERTIONS: there is no
    shortcut from a published fact to its evidence in this schema, which is SPEC §5.5's
    "source lineage and assumptions survive every propagation step" expressed as foreign keys.
    """
    source_system = _entity(db, EntityType.SOURCE_SYSTEM, f"system-{uuid.uuid4().hex[:8]}")
    person = _entity(db, EntityType.PERSON, f"premise-person-{uuid.uuid4().hex[:8]}")
    seat = _seat(db, f"premise-seat-{uuid.uuid4().hex[:8]}")

    evidence_id = f"urn:evidence:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO evidence_records (id, dataset_id, source_system_id, source_record_id,"
            " source_kind, source_url, retrieved_at, excerpt)"
            " VALUES (:i, :d, :ss, :sr, :sk, :u, :r, :x)"
        ),
        {
            "i": evidence_id,
            "d": DATASET,
            "ss": source_system,
            "sr": f"record-{uuid.uuid4().hex[:8]}",
            "sk": SourceKind.OFFICIAL_PUBLICATION.value,
            "u": "https://example.invalid/notice",
            "r": datetime(2026, 5, 1, tzinfo=UTC),
            "x": "An example excerpt from a synthetic fixture.",
        },
    )

    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, asserted_by, production_method,"
            " claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, :p, :o, :k, :vf, :vt, 'test',"
            ' :pm, :ck, CAST(\'{"capacity": "substantive"}\' AS jsonb))'
        ),
        {
            "i": assertion_id,
            "d": DATASET,
            "s": person,
            "p": Predicate.OCCUPIES.value,
            "o": seat,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": date(2025, 1, 1),
            "vt": date(2025, 6, 1),
            "pm": ProductionMethod.STRUCTURED_EXTRACTION.value,
            "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
        },
    )
    db.execute(
        text(
            "INSERT INTO assertion_evidence (assertion_id, evidence_id, dataset_id)"
            " VALUES (:a, :e, :d)"
        ),
        {"a": assertion_id, "e": evidence_id, "d": DATASET},
    )

    rule_id, rule_version = "r1", "v1"
    db.execute(
        text(
            "INSERT INTO rule_registry (dataset_id, rule_id, rule_version, artifact_digest,"
            " note) VALUES (:d, :r, :v, :g, 'registered by a test')"
            " ON CONFLICT DO NOTHING"
        ),
        {"d": DATASET, "r": rule_id, "v": rule_version, "g": "a" * 64},
    )
    derivation_id = f"urn:derivation:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO derivations (id, dataset_id, fact_id, rule_id, rule_version,"
            " eligible, revision) VALUES (:i, :d, :f, :r, :v, :e, 1)"
        ),
        {
            "i": derivation_id,
            "d": DATASET,
            "f": fact_id,
            "r": rule_id,
            "v": rule_version,
            "e": eligible,
        },
    )
    db.execute(
        text("INSERT INTO derivation_premises (derivation_id, assertion_id) VALUES (:dv, :a)"),
        {"dv": derivation_id, "a": assertion_id},
    )
    return evidence_id


@pytest.fixture
def client(db: Connection, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The real handlers over the test transaction, with the effective date pinned.

    The dependency is overridden with a `PostgresReads` built on the fixture's connection, so
    the whole stack — SQL, mapping, response model — runs against the migrated database and
    every write is rolled back afterwards.
    """
    monkeypatch.setattr(main, "_effective_on", lambda: EFFECTIVE_ON)
    monkeypatch.setattr(settings, "dataset_id", DATASET)
    app.dependency_overrides[main.canonical_reads] = lambda: reads.PostgresReads(db, DATASET)
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()


def _seat_item(client: TestClient, seat_id: str) -> dict[str, Any]:
    response = client.get("/v1/seats", params={"limit": reads.MAX_LIMIT})
    assert response.status_code == 200, response.text
    items = [i for i in response.json()["data"]["items"] if i["seat_id"] == seat_id]
    assert len(items) == 1, f"{seat_id} not found in {response.text}"
    item: dict[str, Any] = items[0]
    return item


# ──────────────────────────────────────────────────────────────────────────────
# The published set
# ──────────────────────────────────────────────────────────────────────────────


def test_a_published_tenure_round_trips_from_postgres(client: TestClient, db: Connection) -> None:
    seat = _seat(db, "round-trip-seat")
    person = _entity(db, EntityType.PERSON, "round-trip-person")
    _publish(db, subject_id=person, predicate=Predicate.OCCUPIES, object_id=seat)

    item = _seat_item(client, seat)
    assert item["occupancy"]["status"] == "occupied"
    occupant = item["occupancy"]["occupants"][0]
    assert occupant["person_id"] == person
    assert occupant["person_name"] == "Round Trip Person"
    assert occupant["capacity"] == "substantive"
    assert occupant["start"] == {"kind": "dated", "on": "2025-01-01"}
    assert occupant["end"] == {"kind": "open", "openness": "continues"}
    assert occupant["covers_effective_on"] == "yes"
    assert occupant["supports_current_tenure"] is True


def test_a_withdrawn_fact_is_withheld_rather_than_drawn(client: TestClient, db: Connection) -> None:
    """SPEC §7.4: "no unsupported HEADS edge may remain" — and the same for occupancy.

    Withdrawal appends a terminal version and DELETES the pointer. A query that read
    `fact_versions` without the pointer join would still find the occupancy and report the
    seat as occupied. This is the dangerous direction: asserting a retracted institutional
    fact, which the model's own comment calls unrecoverable.
    """
    seat = _seat(db, "withdrawn-seat")
    person = _entity(db, EntityType.PERSON, "withdrawn-person")
    fact, _ = _publish(
        db, subject_id=person, predicate=Predicate.OCCUPIES, object_id=seat, point=False
    )

    # The guard that keeps this test from passing vacuously: the VERSION is in the database
    # and only the POINTER is absent, which is exactly the state withdrawal leaves behind.
    # Without this, a query returning nothing at all would look like correct withholding.
    assert (
        db.execute(
            text("SELECT count(*) FROM fact_versions WHERE fact_id = :f"), {"f": fact}
        ).scalar_one()
        == 1
    )
    assert (
        db.execute(
            text("SELECT count(*) FROM published_facts WHERE fact_id = :f"), {"f": fact}
        ).scalar_one()
        == 0
    )

    item = _seat_item(client, seat)
    assert item["occupancy"]["status"] == "unknown"
    assert item["occupancy"]["reason"] == "no_published_occupancy_fact"
    assert item["occupancy"]["prior_tenures"] == []


@pytest.mark.parametrize(
    "mode", [PublicationMode.EXPLORATORY, PublicationMode.FORECAST, PublicationMode.REVIEW_ONLY]
)
def test_a_non_institutional_fact_is_not_served_on_the_institutional_map(
    client: TestClient, db: Connection, mode: PublicationMode
) -> None:
    """SPEC §5.2: "Accepting a hypothesis for exploratory display does not make it
    institutional fact." A pointer exists and the fact is live; the MODE excludes it."""
    seat = _seat(db, f"mode-seat-{mode.value}")
    person = _entity(db, EntityType.PERSON, f"mode-person-{mode.value}")
    fact, _ = _publish(
        db, subject_id=person, predicate=Predicate.OCCUPIES, object_id=seat, mode=mode
    )

    # Non-vacuous: the pointer EXISTS, so the fact is published and live. Only the mode
    # excludes it, which is the condition under test rather than an absent row.
    assert (
        db.execute(
            text("SELECT count(*) FROM published_facts WHERE fact_id = :f"), {"f": fact}
        ).scalar_one()
        == 1
    )

    item = _seat_item(client, seat)
    assert item["occupancy"]["status"] == "unknown"


def test_a_stored_assertion_that_never_published_is_not_an_occupancy(
    client: TestClient, db: Connection
) -> None:
    """`assertions` stores candidate claims, including conflicting ones (SPEC §10.1).

    Reading occupancy from `assertions` would present a candidate as institutional fact —
    and would also publish both sides of a stored conflict.
    """
    seat = _seat(db, "assertion-only-seat")
    person = _entity(db, EntityType.PERSON, "assertion-only-person")
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, end_openness, asserted_by, production_method,"
            " claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, :p, :o, :k, :vf, :eo, 'test', :pm, :ck,"
            ' CAST(\'{"capacity": "substantive"}\' AS jsonb))'
        ),
        {
            "i": f"urn:assertion:{uuid.uuid4()}",
            "d": DATASET,
            "s": person,
            "p": Predicate.OCCUPIES.value,
            "o": seat,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": date(2025, 1, 1),
            "eo": EndOpenness.CONTINUES.value,
            "pm": ProductionMethod.HUMAN_ENTRY.value,
            "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
        },
    )

    item = _seat_item(client, seat)
    assert item["occupancy"]["status"] == "unknown"
    assert item["occupancy"]["reason"] == "no_published_occupancy_fact"


def test_a_seat_in_another_dataset_is_not_returned(client: TestClient, db: Connection) -> None:
    """SPEC §17.3's isolation row: "Demo/federal PG and graph data cannot mix"."""
    mine = _seat(db, "my-dataset-seat")
    db.execute(
        text(
            "INSERT INTO dataset_state (dataset_id, dataset_epoch, configuration_digest)"
            " VALUES ('other', '00000000-0000-4000-8000-0000000000ff', 'test')"
        )
    )
    theirs = _seat(db, "other-dataset-seat", dataset="other")

    ids = {i["seat_id"] for i in client.get("/v1/seats").json()["data"]["items"]}
    assert mine in ids
    assert theirs not in ids


# ──────────────────────────────────────────────────────────────────────────────
# Sourced vacancy versus unknown, over real rows
# ──────────────────────────────────────────────────────────────────────────────


def test_a_real_vacancy_status_fact_makes_a_seat_explicitly_vacant(
    client: TestClient, db: Connection
) -> None:
    """A literal-valued published fact, as SPEC §4 requires: a status FIELD, not an edge."""
    seat = _seat(db, "sourced-vacant-seat")
    fact, _ = _publish(
        db,
        subject_id=seat,
        predicate=Predicate.VACANCY_STATUS,
        literal_value=OccupancyStatus.EXPLICITLY_VACANT.value,
        qualifiers="{}",
    )

    item = _seat_item(client, seat)
    assert item["occupancy"]["status"] == "explicitly_vacant"
    assert [s["fact_id"] for s in item["occupancy"]["sourced_by"]] == [fact]


def test_an_empty_seat_and_a_sourced_vacant_seat_differ_over_real_rows(
    client: TestClient, db: Connection
) -> None:
    """The load-bearing distinction, asserted against the database rather than a stub."""
    silent = _seat(db, "silent-seat")
    vacant = _seat(db, "vacant-seat")
    _publish(
        db,
        subject_id=vacant,
        predicate=Predicate.VACANCY_STATUS,
        literal_value=OccupancyStatus.EXPLICITLY_VACANT.value,
        qualifiers="{}",
    )

    assert _seat_item(client, silent)["occupancy"] != _seat_item(client, vacant)["occupancy"]
    assert _seat_item(client, silent)["occupancy"]["status"] == "unknown"
    assert _seat_item(client, vacant)["occupancy"]["status"] == "explicitly_vacant"


# ──────────────────────────────────────────────────────────────────────────────
# Exclusivity, and the published class the database cannot cover
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unknown_start_publishes_with_an_unevaluated_exclusivity(
    client: TestClient, db: Connection
) -> None:
    """The class `published_tenures` CANNOT hold, served honestly.

    `fact_versions` admits a `dated_interval` with no `valid_from` plus a `start_openness`,
    but `published_tenures` CHECKs `NOT lower_inf(tenure)` — so such a fact has no
    representable tenure row and the exclusion constraint never sees it. The fact is
    nonetheless published, because the occupancy IS known and suppressing it would
    manufacture a false vacancy. What must travel with it is `not_evaluated` plus the reason.

    Verified here rather than assumed: the insert below is the shape the database accepts,
    and the response carries the unevaluated state.
    """
    seat = _seat(db, "unknown-start-seat")
    person = _entity(db, EntityType.PERSON, "unknown-start-person")
    _publish(
        db,
        subject_id=person,
        predicate=Predicate.OCCUPIES,
        object_id=seat,
        valid_from=None,
        start_openness=StartOpenness.STARTED_DATE_UNRECORDED,
        exclusivity=ExclusivityState.NOT_EVALUATED,
        exclusivity_note="no representable published_tenures row: lower_inf is refused",
    )

    item = _seat_item(client, seat)
    assert item["occupancy"]["status"] == "unknown"
    assert item["occupancy"]["reason"] == "coverage_undetermined"
    tenure = item["occupancy"]["prior_tenures"][0]
    assert tenure["start"] == {"kind": "open", "openness": "started_date_unrecorded"}
    assert tenure["exclusivity"]["state"] == "not_evaluated"
    assert "lower_inf" in tenure["exclusivity"]["note"]


def test_the_database_refuses_an_unevaluated_exclusivity_with_no_note(db: Connection) -> None:
    """The biconditional the API's required `note` mirrors. Asserted, not assumed.

    If this constraint were ever relaxed, `ExclusivityNotEvaluated.note` would start
    receiving nulls and the API's fallback text — rather than the database — would be the
    only thing keeping "nobody looked" readable. Pinning it here means the two halves cannot
    drift apart silently.
    """
    from sqlalchemy.exc import IntegrityError

    seat = _seat(db, "note-less-seat")
    person = _entity(db, EntityType.PERSON, "note-less-person")
    savepoint = db.begin_nested()
    try:
        with pytest.raises(IntegrityError, match="an_unevaluated_exclusivity_states_why"):
            _publish(
                db,
                subject_id=person,
                predicate=Predicate.OCCUPIES,
                object_id=seat,
                exclusivity=ExclusivityState.NOT_EVALUATED,
                exclusivity_note=None,
            )
    finally:
        savepoint.rollback()


def test_an_enforced_exclusivity_round_trips_without_a_note(
    client: TestClient, db: Connection
) -> None:
    seat = _seat(db, "enforced-seat")
    person = _entity(db, EntityType.PERSON, "enforced-person")
    _publish(
        db,
        subject_id=person,
        predicate=Predicate.OCCUPIES,
        object_id=seat,
        exclusivity=ExclusivityState.ENFORCED_BY_DATABASE,
        exclusivity_note=None,
    )

    exclusivity = _seat_item(client, seat)["occupancy"]["occupants"][0]["exclusivity"]
    assert exclusivity == {"state": "enforced_by_database"}


# ──────────────────────────────────────────────────────────────────────────────
# Cardinality, aliases, evidence
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unsourced_cardinality_row_serves_no_count(client: TestClient, db: Connection) -> None:
    """The stored row carries the server default of 1. The response must not."""
    seat = _seat(db, "unsourced-cardinality-seat", openness=CardinalityOpenness.UNKNOWN, basis=None)
    stored = db.execute(
        text("SELECT cardinality FROM seats WHERE id = :i"), {"i": seat}
    ).scalar_one()
    assert stored == 1, "the fixture must exercise the stored default, or the test is vacuous"

    assert _seat_item(client, seat)["cardinality"] == {"openness": "unknown"}


def test_aliases_and_evidence_reach_the_detail_view(client: TestClient, db: Connection) -> None:
    seat = _seat(db, "detailed-seat")
    person = _entity(db, EntityType.PERSON, "detailed-person")
    fact, _ = _publish(db, subject_id=person, predicate=Predicate.OCCUPIES, object_id=seat)
    evidence_id = _evidence_chain(db, fact_id=fact)
    db.execute(
        text(
            "INSERT INTO entity_aliases (id, dataset_id, entity_id, alias) VALUES (:i, :d, :e, :a)"
        ),
        {"i": f"urn:alias:{uuid.uuid4()}", "d": DATASET, "e": seat, "a": "An Example Alias"},
    )

    detail = client.get(f"/v1/seats/{seat}").json()["data"]
    assert detail["aliases"] == ["An Example Alias"]
    tenure = detail["published_tenures"][0]
    assert tenure["evidence"]["resolution"] == "linked"
    assert [e["evidence_id"] for e in tenure["evidence"]["records"]] == [evidence_id]
    assert tenure["evidence"]["records"][0]["source_url"] == "https://example.invalid/notice"
    assert tenure["evidence"]["records"][0]["artifact_resolved"] is False


def test_an_ineligible_derivation_contributes_no_evidence(
    client: TestClient, db: Connection
) -> None:
    """SPEC §7.4: a retracted support path is not support.

    Counting it would make a fact look corroborated by a derivation somebody invalidated —
    the quiet direction, because the evidence list gets longer rather than shorter.

    THE RETRACTED PATH IS THIS FACT'S ONLY ONE, so what is served is not "no evidence" — it
    is `unresolvable`. A published fact with zero eligible support paths should have been
    WITHDRAWN (§7.4), so the honest answer is that the chain cannot be walked and nothing is
    known about its evidence. The claim being tested is unchanged and asserted directly: the
    retracted record appears NOWHERE in the response.
    """
    seat = _seat(db, "ineligible-seat")
    person = _entity(db, EntityType.PERSON, "ineligible-person")
    fact, _ = _publish(db, subject_id=person, predicate=Predicate.OCCUPIES, object_id=seat)
    retracted = _evidence_chain(db, fact_id=fact, eligible=False)

    body = client.get(f"/v1/seats/{seat}").json()
    assert retracted not in json.dumps(body), (
        "a retracted support path contributed its evidence record to the response"
    )
    assert body["data"]["published_tenures"][0]["evidence"]["resolution"] == "unresolvable"


def test_a_retracted_path_beside_a_live_one_leaves_the_fact_evidenced_by_the_live_one(
    client: TestClient, db: Connection
) -> None:
    """THE STRONGER FORM OF THE TEST ABOVE, and the one §7.2 actually describes.

    "Several eligible derivations may support the same proposition. Retracting one
    invalidates that support path." So a fact with two paths, one retracted, is still
    `linked` — and linked to exactly ONE record, not two. The test above cannot make that
    claim, because a fact with no eligible path at all serves `unresolvable` whatever the
    filter does; here the filter is the only thing standing between one record and two.
    """
    seat = _seat(db, "mixed-support-seat")
    person = _entity(db, EntityType.PERSON, "mixed-support-person")
    fact, _ = _publish(db, subject_id=person, predicate=Predicate.OCCUPIES, object_id=seat)
    live = _evidence_chain(db, fact_id=fact, eligible=True)
    retracted = _evidence_chain(db, fact_id=fact, eligible=False)

    evidence = client.get(f"/v1/seats/{seat}").json()["data"]["published_tenures"][0]["evidence"]
    assert evidence["resolution"] == "linked"
    assert [e["evidence_id"] for e in evidence["records"]] == [live], (
        f"expected exactly the live path's record; the retracted one ({retracted}) must not "
        f"be counted, and the fact must not be withdrawn for having lost one of two paths"
    )


def test_an_acting_capacity_qualifier_survives_the_jsonb_read(
    client: TestClient, db: Connection
) -> None:
    """`capacity` comes out of `qualifiers`, and the three capacities are never collapsed."""
    seat = _seat(db, "acting-seat")
    person = _entity(db, EntityType.PERSON, "acting-person")
    _publish(
        db,
        subject_id=person,
        predicate=Predicate.OCCUPIES,
        object_id=seat,
        qualifiers=f'{{"capacity": "{Capacity.ACTING.value}"}}',
    )

    occupant = _seat_item(client, seat)["occupancy"]["occupants"][0]
    assert occupant["capacity"] == "acting"


def test_a_missing_capacity_qualifier_is_reported_not_defaulted(
    client: TestClient, db: Connection
) -> None:
    """A stored fact missing the required qualifier serves `capacity: null`.

    Defaulting to `substantive` would invent the strongest claim of the three, and
    `substantive` is the capacity occupancy exclusivity applies to — so the default would
    also silently create or suppress a conflict.
    """
    seat = _seat(db, "no-capacity-seat")
    person = _entity(db, EntityType.PERSON, "no-capacity-person")
    _publish(db, subject_id=person, predicate=Predicate.OCCUPIES, object_id=seat, qualifiers="{}")

    occupant = _seat_item(client, seat)["occupancy"]["occupants"][0]
    assert occupant["capacity"] is None


# ──────────────────────────────────────────────────────────────────────────────
# Officials and findings
# ──────────────────────────────────────────────────────────────────────────────


def test_officials_lists_published_officeholders_only(client: TestClient, db: Connection) -> None:
    seat = _seat(db, "officials-seat")
    published = _entity(db, EntityType.PERSON, "published-person")
    observed_only = _entity(db, EntityType.PERSON, "observed-person")
    _publish(db, subject_id=published, predicate=Predicate.OCCUPIES, object_id=seat)
    _publish(
        db,
        subject_id=observed_only,
        predicate=Predicate.REPORTED_OCCUPANT,
        object_id=seat,
        temporal_kind=TemporalKind.OBSERVED_ON,
        valid_from=None,
        valid_to=None,
        end_openness=None,
        observed_on=date(2026, 5, 1),
        qualifiers="{}",
    )

    items = client.get("/v1/officials").json()["data"]["items"]
    ids = {o["person_id"] for o in items}
    # The seat NAME comes from a second join in the same query and is what the officials view
    # renders; asserting it here keeps a silently-empty join from reaching the UI as a bare
    # dash where an office name belongs.
    holding = next(o for o in items if o["person_id"] == published)["holdings"][0]
    assert holding["seat_name"] == "Officials Seat"
    assert holding["seat_id"] == seat
    assert published in ids
    assert observed_only not in ids, (
        "a person known only from a roster observation was listed as an officeholder. "
        "SPEC §6.1: a roster cannot establish the beginning of a person's tenure."
    )


def test_findings_are_served_oldest_first_with_a_real_age(
    client: TestClient, db: Connection
) -> None:
    seat = _seat(db, "findings-seat")
    person = _entity(db, EntityType.PERSON, "findings-person")
    assertion_ids: list[str] = []
    for index in range(2):
        assertion_id = f"urn:assertion:{uuid.uuid4()}"
        db.execute(
            text(
                "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
                " temporal_kind, valid_from, valid_to, asserted_by, production_method,"
                " claim_kind, qualifiers)"
                " VALUES (:i, :d, :s, :p, :o, :k, :vf, :vt, 'test', :pm, :ck,"
                ' CAST(\'{"capacity": "substantive"}\' AS jsonb))'
            ),
            {
                "i": assertion_id,
                "d": DATASET,
                "s": person,
                "p": Predicate.OCCUPIES.value,
                "o": seat,
                "k": TemporalKind.DATED_INTERVAL.value,
                "vf": date(2024, 1, 1),
                "vt": date(2024, 6, 1 + index),
                "pm": ProductionMethod.HUMAN_ENTRY.value,
                "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
            },
        )
        assertion_ids.append(assertion_id)

    db.execute(text("UPDATE dataset_state SET revision = 60 WHERE dataset_id = :d"), {"d": DATASET})
    for finding_id, assertion_id, first_seen in (
        ("f-recent", assertion_ids[0], 55),
        ("f-ancient", assertion_ids[1], 4),
    ):
        db.execute(
            text(
                "INSERT INTO publication_findings (dataset_id, finding_id, kind, assertion_id,"
                " detail, first_seen_revision, last_seen_revision)"
                " VALUES (:d, :f, :k, :a, :t, :fs, 60)"
            ),
            {
                "d": DATASET,
                "f": finding_id,
                "k": "exclusivity_not_evaluated",
                "a": assertion_id,
                "t": "a synthetic finding",
                "fs": first_seen,
            },
        )

    items = client.get("/v1/findings").json()["data"]["items"]
    assert [i["finding_id"] for i in items] == ["f-ancient", "f-recent"]
    assert [i["age_in_revisions"] for i in items] == [56, 5]


def test_findings_page_by_their_composite_sort_key(client: TestClient, db: Connection) -> None:
    """Two findings sharing a `first_seen_revision` must not be skipped by the cursor.

    A keyset on the revision alone would drop every remaining row with the cursor's revision,
    which on a queue where one pass raises many findings at once is most of it.
    """
    seat = _seat(db, "cursor-findings-seat")
    person = _entity(db, EntityType.PERSON, "cursor-findings-person")
    for index in range(3):
        assertion_id = f"urn:assertion:{uuid.uuid4()}"
        db.execute(
            text(
                "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
                " temporal_kind, valid_from, valid_to, asserted_by, production_method,"
                " claim_kind, qualifiers)"
                " VALUES (:i, :d, :s, :p, :o, :k, :vf, :vt, 'test', :pm, :ck,"
                ' CAST(\'{"capacity": "substantive"}\' AS jsonb))'
            ),
            {
                "i": assertion_id,
                "d": DATASET,
                "s": person,
                "p": Predicate.OCCUPIES.value,
                "o": seat,
                "k": TemporalKind.DATED_INTERVAL.value,
                "vf": date(2024, 1, 1),
                "vt": date(2024, 7, 1 + index),
                "pm": ProductionMethod.HUMAN_ENTRY.value,
                "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
            },
        )
        db.execute(
            text(
                "INSERT INTO publication_findings (dataset_id, finding_id, kind, assertion_id,"
                " detail, first_seen_revision, last_seen_revision)"
                " VALUES (:d, :f, 'ambiguous_decisions', :a, 'same revision', 9, 9)"
            ),
            {"d": DATASET, "f": f"f-{index}", "a": assertion_id},
        )

    first = client.get("/v1/findings", params={"limit": 2}).json()["data"]
    assert [i["finding_id"] for i in first["items"]] == ["f-0", "f-1"]
    rest = client.get("/v1/findings", params={"limit": 2, "cursor": first["next_cursor"]}).json()[
        "data"
    ]
    assert [i["finding_id"] for i in rest["items"]] == ["f-2"]


def test_the_provenance_reports_the_real_epoch_and_revision(
    client: TestClient, db: Connection
) -> None:
    db.execute(text("UPDATE dataset_state SET revision = 17 WHERE dataset_id = :d"), {"d": DATASET})
    provenance = client.get("/v1/seats").json()["provenance"]
    assert provenance == {
        "store": "canonical",
        "dataset_id": DATASET,
        "dataset_epoch": EPOCH,
        "authoritative_revision": 17,
        "effective_on": "2026-06-01",
    }


def test_seat_paging_covers_every_seat_exactly_once(client: TestClient, db: Connection) -> None:
    created = {_seat(db, f"paged-seat-{index:02d}") for index in range(7)}
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(10):
        params: dict[str, Any] = {"limit": 3}
        if cursor:
            params["cursor"] = cursor
        page = client.get("/v1/seats", params=params).json()["data"]
        seen.extend(i["seat_id"] for i in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert cursor is None, "paging did not terminate"
    assert len(seen) == len(set(seen)), "a seat was returned twice"
    assert created <= set(seen)
