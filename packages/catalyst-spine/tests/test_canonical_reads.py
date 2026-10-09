"""The canonical read surface, and the three distinctions it exists to keep apart.

EVERY TEST HERE RUNS OFFLINE against a stub `SpineReads`. That is deliberate and it is the
reason the file can be trusted: the properties being asserted —

    sourced-vacant   versus   unknown
    an open bound    versus   a nullable date
    unevaluated      versus   enforced exclusivity

— are properties of the MAPPING layer, not of the SQL. A test that needed a container to
assert one of them would be a test that gets skipped on the day it matters, and the
integration file next door covers the SQL separately.

WHAT EACH BLOCK WOULD CATCH, stated so a later reader can tell whether a change is safe:

1. `occupancy.status` collapsing to a nullable occupant. The moment `unknown` and
   `explicitly_vacant` share a wire shape, a reader takes silence for a finding. Several
   tests below compare the two serialised payloads directly and assert they have no route
   from one to the other by nulling a field.
2. A discriminator flattened into a boolean. `test_no_served_model_flattens_a_discriminator`
   scans the whole emitted OpenAPI document for a boolean named like `is_current`, so it
   fails for a model nobody thought to test.
3. `exclusivity_state = not_evaluated` becoming invisible. "Published and silently
   unchecked" must not be byte-indistinguishable from "published and verified".

The fixtures are SYNTHETIC and obviously so: `example:` scope, `Example Person N`,
placeholder dates. Nothing here is a claim about any real office or officeholder.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from catalyst_spine.api import main, reads, schemas
from catalyst_spine.api.main import app
from catalyst_spine.domain.enums import (
    Capacity,
    CardinalityOpenness,
    EndOpenness,
    ExclusivityState,
    LifecycleStatus,
    OccupancyStatus,
    PublicationMode,
    SelectionMethod,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.domain.temporal import MAX_QUERYABLE_DATE, Containment

#: The date every handler is pinned to, so an assertion about currency does not change
#: meaning tomorrow. SPEC §6.3 requires a SERVER-captured effective date; this replaces the
#: server's clock rather than adding a client parameter.
EFFECTIVE_ON = date(2026, 6, 1)

DATASET = "federal"
EPOCH = "00000000-0000-4000-8000-00000000beef"

#: The `Evidence` value for a fact whose chain resolved and reached no evidence record.
#: These occupancy tests are about CARDINALITY and CAPACITY, not about sourcing, so they need
#: the value that says "looked, found nothing" rather than the one that says "could not look"
#: — the builders take it as a REQUIRED argument precisely so a test cannot leave it to a
#: default that would quietly claim one of the two.
NONE_LINKED = schemas.EvidenceNoneLinked(
    resolution=schemas.EvidenceResolution.NONE_LINKED,
    reason=reads.EVIDENCE_NONE_LINKED_REASON,
)

SEAT = "urn:catalyst:gov-os:seat:example:seat-one"
OTHER_SEAT = "urn:catalyst:gov-os:seat:example:seat-two"
PERSON = "urn:catalyst:gov-os:person:example:person-one"


# ──────────────────────────────────────────────────────────────────────────────
# A stub store
# ──────────────────────────────────────────────────────────────────────────────


@dataclass
class StubReads:
    """An in-memory `SpineReads`. Returns exactly what it is given, in order.

    Not a mock: it holds rows of the same frozen value types `PostgresReads` produces, so a
    test constructs the DATABASE'S OUTPUT rather than the handler's. If a row shape changes,
    these tests stop compiling instead of silently testing a shape the database no longer
    emits.
    """

    header: reads.DatasetHeader | None = reads.DatasetHeader(DATASET, EPOCH, 42)
    seat_rows: list[reads.SeatRow] = field(default_factory=list)
    tenure_rows: list[reads.TenureFactRow] = field(default_factory=list)
    observation_rows: list[reads.ObservationFactRow] = field(default_factory=list)
    vacancy_rows: list[reads.VacancyFactRow] = field(default_factory=list)
    evidence_rows: list[reads.EvidenceRow] = field(default_factory=list)
    #: Facts with NO eligible `derivations` row — the support chain cannot be walked for
    #: these, so nothing is known about their evidence. Spelled as the NEGATIVE so the
    #: default models an intact ledger: a fact with no evidence rows then serves
    #: `none_linked` ("looked, found nothing") rather than `unresolvable` ("could not
    #: look"), which is what every test here that does not mention evidence means.
    unsupported_facts: set[str] = field(default_factory=set)
    alias_rows: dict[str, list[str]] = field(default_factory=dict)
    finding_rows: list[reads.FindingRow] = field(default_factory=list)
    people_rows: list[reads.PersonRow] = field(default_factory=list)

    def dataset(self) -> reads.DatasetHeader | None:
        return self.header

    def seats(self, *, after: str | None, limit: int) -> list[reads.SeatRow]:
        rows = sorted(self.seat_rows, key=lambda r: r.seat_id)
        if after is not None:
            rows = [r for r in rows if r.seat_id > after]
        return rows[:limit]

    def seat(self, seat_id: str) -> reads.SeatRow | None:
        return next((r for r in self.seat_rows if r.seat_id == seat_id), None)

    def aliases(self, entity_id: str) -> list[str]:
        return self.alias_rows.get(entity_id, [])

    def tenure_facts_for_seats(self, seat_ids: Sequence[str]) -> list[reads.TenureFactRow]:
        return [r for r in self.tenure_rows if r.seat_id in set(seat_ids)]

    def tenure_facts_for_people(self, person_ids: Sequence[str]) -> list[reads.TenureFactRow]:
        return [r for r in self.tenure_rows if r.person_id in set(person_ids)]

    def observation_facts_for_seats(
        self, seat_ids: Sequence[str]
    ) -> list[reads.ObservationFactRow]:
        return [r for r in self.observation_rows if r.seat_id in set(seat_ids)]

    def vacancy_facts_for_seats(self, seat_ids: Sequence[str]) -> list[reads.VacancyFactRow]:
        return [r for r in self.vacancy_rows if r.seat_id in set(seat_ids)]

    def evidence_for_facts(self, fact_ids: Sequence[str]) -> reads.FactEvidence:
        requested = set(fact_ids)
        return reads.FactEvidence(
            requested=tuple(fact_ids),
            rows=tuple(r for r in self.evidence_rows if r.fact_id in requested),
            supported=frozenset(requested - self.unsupported_facts),
        )

    def published_officeholders(self, *, after: str | None, limit: int) -> list[reads.PersonRow]:
        rows = sorted(self.people_rows, key=lambda r: r.person_id)
        if after is not None:
            rows = [r for r in rows if r.person_id > after]
        return rows[:limit]

    def findings(self, *, after: tuple[int, str] | None, limit: int) -> list[reads.FindingRow]:
        rows = sorted(self.finding_rows, key=lambda r: (r.first_seen_revision, r.finding_id))
        if after is not None:
            rows = [r for r in rows if (r.first_seen_revision, r.finding_id) > after]
        return rows[:limit]


def seat_row(
    seat_id: str = SEAT,
    *,
    name: str = "Example Seat One",
    lifecycle: LifecycleStatus = LifecycleStatus.ACTIVE,
    cardinality: int = 1,
    basis: str | None = "Example Act of an example year, §1",
    openness: CardinalityOpenness = CardinalityOpenness.FIXED,
) -> reads.SeatRow:
    return reads.SeatRow(
        seat_id=seat_id,
        canonical_name=name,
        lifecycle_status=lifecycle.value,
        cardinality=cardinality,
        cardinality_basis=basis,
        cardinality_openness=openness.value,
        selection_method=SelectionMethod.UNKNOWN.value,
    )


def tenure_row(
    *,
    fact_id: str = "urn:fact:example:occupies-one",
    seat_id: str = SEAT,
    person_id: str = PERSON,
    person_name: str = "Example Person One",
    valid_from: date | None = date(2025, 1, 1),
    valid_to: date | None = None,
    end_openness: EndOpenness | None = EndOpenness.CONTINUES,
    start_openness: StartOpenness | None = None,
    capacity: Capacity | None = Capacity.SUBSTANTIVE,
    exclusivity: ExclusivityState = ExclusivityState.ENFORCED_BY_DATABASE,
    exclusivity_note: str | None = None,
) -> reads.TenureFactRow:
    return reads.TenureFactRow(
        fact_id=fact_id,
        publication_id=f"{fact_id}#pub",
        publication_mode=PublicationMode.INSTITUTIONAL.value,
        revision=7,
        seat_id=seat_id,
        seat_name="Example Seat One",
        person_id=person_id,
        person_name=person_name,
        capacity=capacity.value if capacity else None,
        temporal_kind=TemporalKind.DATED_INTERVAL.value,
        valid_from=valid_from,
        valid_to=valid_to,
        end_openness=end_openness.value if end_openness else None,
        start_openness=start_openness.value if start_openness else None,
        exclusivity_state=exclusivity.value,
        exclusivity_note=exclusivity_note,
    )


def vacancy_row(
    *,
    fact_id: str = "urn:fact:example:vacancy-one",
    seat_id: str = SEAT,
    status: OccupancyStatus = OccupancyStatus.EXPLICITLY_VACANT,
    valid_from: date | None = date(2026, 1, 1),
    valid_to: date | None = None,
    end_openness: EndOpenness | None = EndOpenness.CONTINUES,
) -> reads.VacancyFactRow:
    return reads.VacancyFactRow(
        fact_id=fact_id,
        publication_id=f"{fact_id}#pub",
        publication_mode=PublicationMode.INSTITUTIONAL.value,
        seat_id=seat_id,
        literal_value=status.value,
        temporal_kind=TemporalKind.DATED_INTERVAL.value,
        valid_from=valid_from,
        valid_to=valid_to,
        end_openness=end_openness.value if end_openness else None,
        start_openness=None,
        observed_on=None,
    )


def evidence_row(fact_id: str) -> reads.EvidenceRow:
    return reads.EvidenceRow(
        fact_id=fact_id,
        evidence_id="urn:catalyst:gov-os:source_system:example:evidence-one",
        source_system_id="urn:catalyst:gov-os:source_system:example:system-one",
        source_kind="official_publication",
        source_url="https://example.invalid/notice",
        retrieved_at=datetime(2026, 5, 1, tzinfo=UTC),
        excerpt="An example excerpt.",
        content_sha256="0" * 64,
        artifact_ref="eco://sha256/" + "0" * 64,
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A client whose store is injected and whose effective date is pinned."""
    monkeypatch.setattr(main, "_effective_on", lambda: EFFECTIVE_ON)
    with TestClient(app) as c:
        yield c


def use(client: TestClient, store: StubReads) -> None:
    app.dependency_overrides[main.canonical_reads] = lambda: store
    client.app.dependency_overrides = app.dependency_overrides  # type: ignore[union-attr]


@pytest.fixture(autouse=True)
def _clear_overrides() -> Iterator[None]:
    yield
    app.dependency_overrides.clear()


def occupancy_of(payload: dict[str, Any], index: int = 0) -> dict[str, Any]:
    occupancy = payload["data"]["items"][index]["occupancy"]
    assert isinstance(occupancy, dict)
    return occupancy


# ──────────────────────────────────────────────────────────────────────────────
# 1. SOURCED-VACANT versus UNKNOWN — the load-bearing distinction
# ──────────────────────────────────────────────────────────────────────────────


def test_a_seat_with_nothing_published_is_unknown_and_never_vacant(client: TestClient) -> None:
    """SPEC §6.2: "No occupant record means `unknown`, not `explicitly_vacant`."

    The assertion is not only on the status string. The payload must carry NO occupant-shaped
    field at all, because a `null` one is what a reader converts into "empty office".
    """
    use(client, StubReads(seat_rows=[seat_row()]))
    response = client.get("/v1/seats")
    assert response.status_code == 200, response.text
    occupancy = occupancy_of(response.json())

    assert occupancy["status"] == "unknown"
    assert occupancy["reason"] == "no_published_occupancy_fact"
    for forbidden in ("occupant", "occupants", "sourced_by", "vacant", "is_vacant"):
        assert forbidden not in occupancy, (
            f"`{forbidden}` appeared on an UNKNOWN occupancy. An unknown seat must carry no "
            f"occupant-shaped field: a null one is exactly what a reader reads as 'empty'."
        )
    assert "vacant" not in json.dumps(occupancy), (
        "the word 'vacant' reached an unknown occupancy payload — unresearched must not read "
        "as a vacancy finding"
    )


def test_a_sourced_vacancy_is_explicitly_vacant_and_names_its_statement(
    client: TestClient,
) -> None:
    """The ONLY route to `explicitly_vacant`: a published VACANCY_STATUS fact covering today."""
    use(client, StubReads(seat_rows=[seat_row()], vacancy_rows=[vacancy_row()]))
    occupancy = occupancy_of(client.get("/v1/seats").json())

    assert occupancy["status"] == "explicitly_vacant"
    assert len(occupancy["sourced_by"]) == 1
    statement = occupancy["sourced_by"][0]
    assert statement["status_asserted"] == "explicitly_vacant"
    assert statement["covers_effective_on"] == "yes"
    assert statement["fact_id"] == "urn:fact:example:vacancy-one"


def test_unknown_and_explicitly_vacant_have_no_route_from_one_to_the_other(
    client: TestClient,
) -> None:
    """**THE TEST THAT FAILS IF THE DISTINCTION IS COLLAPSED.**

    Two seats, identical except that one has a published vacancy statement and the other has
    nothing at all. Were the API to serve `occupant: null` for both, these payloads would be
    EQUAL and this test would fail on the first assertion. Were the status kept but the
    evidence dropped, the third assertion would fail: `explicitly_vacant` has to carry the
    statement that sourced it, and `unknown` has to carry the reason nothing is known.

    Both directions are asserted, because a collapse can be spelled either way — nulling the
    evidence on the vacant side, or inventing a reason on the sourced side.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row(SEAT), seat_row(OTHER_SEAT, name="Example Seat Two")],
            vacancy_rows=[vacancy_row(seat_id=OTHER_SEAT)],
        ),
    )
    items = client.get("/v1/seats").json()["data"]["items"]
    by_id = {item["seat_id"]: item["occupancy"] for item in items}
    unknown, vacant = by_id[SEAT], by_id[OTHER_SEAT]

    assert unknown != vacant, (
        "an unresearched seat and a sourced-vacant seat serialised identically. That is the "
        "collapse SPEC §6.2 forbids: absence of evidence became evidence of absence."
    )
    assert unknown["status"] != vacant["status"]
    assert "sourced_by" in vacant and "sourced_by" not in unknown
    assert "reason" in unknown and "reason" not in vacant
    # Neither payload is reachable from the other by nulling or dropping one field: the key
    # sets are not in a subset relation, which is what a nullable-field collapse would give.
    assert not set(unknown) <= set(vacant)
    assert not set(vacant) <= set(unknown)


def test_an_expired_tenure_is_unknown_not_vacant(client: TestClient) -> None:
    """SPEC §6.2, verbatim: "Expiration of the last known term does not prove nobody
    subsequently filled the seat."

    The seat has a fully dated tenure that definitively ended. The honest answer is `unknown`
    with the reason `last_known_tenure_ended`, and the ended tenure is still served — under
    `prior_tenures`, where it informs without the status claiming anything about today.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row()],
            tenure_rows=[
                tenure_row(
                    valid_from=date(2020, 1, 1), valid_to=date(2024, 1, 1), end_openness=None
                )
            ],
        ),
    )
    occupancy = occupancy_of(client.get("/v1/seats").json())

    assert occupancy["status"] == "unknown"
    assert occupancy["reason"] == "last_known_tenure_ended"
    assert len(occupancy["prior_tenures"]) == 1
    assert occupancy["prior_tenures"][0]["covers_effective_on"] == "no"
    assert occupancy["prior_tenures"][0]["supports_current_tenure"] is False


def test_an_undetermined_end_is_unknown_not_vacant_and_not_occupied(client: TestClient) -> None:
    """`end_unknown` yields neither currency nor vacancy. Both would be inventions.

    This is the shape ADR-0009 exists for: a start in the past and an end recorded as
    `end_unknown`. `supports_current_tenure` is False whatever the dates say, and containment
    is UNKNOWN — so the seat reports `coverage_undetermined`, which is a third answer and not
    a rounding of either neighbour.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row()],
            tenure_rows=[tenure_row(end_openness=EndOpenness.END_UNKNOWN)],
        ),
    )
    occupancy = occupancy_of(client.get("/v1/seats").json())

    assert occupancy["status"] == "unknown"
    assert occupancy["reason"] == "coverage_undetermined"
    assert occupancy["prior_tenures"][0]["covers_effective_on"] == "unknown"
    assert occupancy["prior_tenures"][0]["supports_current_tenure"] is False


def test_explicitly_vacant_cannot_be_built_without_the_statement_that_sourced_it() -> None:
    """The model itself refuses an unsourced vacancy.

    `sourced_by` is `min_length=1`, so there is no value of `OccupancyExplicitlyVacant` that
    asserts a vacancy with nothing behind it. A future handler that tried to emit one fails
    at validation rather than shipping the claim.
    """
    with pytest.raises(ValidationError):
        schemas.OccupancyExplicitlyVacant(status=OccupancyStatus.EXPLICITLY_VACANT, sourced_by=[])


def test_a_vacancy_statement_that_does_not_cover_today_does_not_make_a_seat_vacant() -> None:
    """A vacancy sourced for a PAST interval is not a current vacancy.

    Otherwise a seat vacant in 2024 and filled since would read as vacant forever, which is
    the mirror image of the expired-tenure error.
    """
    occupancy = reads.occupancy_of(
        seat_row(),
        reads.SeatFacts(
            vacancies=[
                reads.sourced_vacancy(
                    vacancy_row(
                        valid_from=date(2024, 1, 1),
                        valid_to=date(2024, 6, 1),
                        end_openness=None,
                    ),
                    effective_on=EFFECTIVE_ON,
                    evidence=NONE_LINKED,
                )
            ]
        ),
        effective_on=EFFECTIVE_ON,
    )
    assert isinstance(occupancy, schemas.OccupancyUnknown)
    assert occupancy.reason is schemas.UnknownOccupancyReason.NO_FACT_COVERS_THE_EFFECTIVE_DATE


def test_a_vacancy_statement_for_a_past_interval_is_still_reported_on_the_detail_view(
    client: TestClient,
) -> None:
    """Withholding it from the STATUS is not the same as hiding it.

    The statement stays in `sourced_vacancies` with its own three-valued coverage, so an
    inspector can see that somebody once sourced a vacancy without the status claiming one.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row()],
            vacancy_rows=[
                vacancy_row(
                    valid_from=date(2024, 1, 1), valid_to=date(2024, 6, 1), end_openness=None
                )
            ],
        ),
    )
    detail = client.get(f"/v1/seats/{SEAT}").json()["data"]
    assert detail["occupancy"]["status"] == "unknown"
    assert len(detail["sourced_vacancies"]) == 1
    assert detail["sourced_vacancies"][0]["covers_effective_on"] == "no"


def test_a_published_tenure_and_a_covering_vacancy_are_disputed_not_silently_resolved(
    client: TestClient,
) -> None:
    """SPEC §5.5 forbids picking a winner by an undocumented rule."""
    use(
        client,
        StubReads(seat_rows=[seat_row()], tenure_rows=[tenure_row()], vacancy_rows=[vacancy_row()]),
    )
    occupancy = occupancy_of(client.get("/v1/seats").json())
    assert occupancy["status"] == "disputed"
    assert len(occupancy["occupants"]) == 1
    assert len(occupancy["sourced_vacancies"]) == 1


def test_a_roster_observation_is_reported_occupied_and_never_a_tenure(client: TestClient) -> None:
    """SPEC §6.1: a roster "cannot establish ... the beginning of the person's tenure".

    So the observation is served with its date and no interval, and the status is
    `reported_occupied` — a fourth answer, distinct from occupied, vacant and unknown.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row()],
            observation_rows=[
                reads.ObservationFactRow(
                    fact_id="urn:fact:example:reported-one",
                    publication_id="urn:fact:example:reported-one#pub",
                    publication_mode=PublicationMode.INSTITUTIONAL.value,
                    seat_id=SEAT,
                    person_id=PERSON,
                    person_name="Example Person One",
                    observed_on=date(2026, 5, 20),
                )
            ],
        ),
    )
    occupancy = occupancy_of(client.get("/v1/seats").json())
    assert occupancy["status"] == "reported_occupied"
    observation = occupancy["observations"][0]
    assert observation["observed_on"] == "2026-05-20"
    for interval_field in ("start", "end", "supports_current_tenure", "covers_effective_on"):
        assert interval_field not in observation, (
            f"an observation carried `{interval_field}`. An observation has a date and no "
            f"interval; giving it one asserts the tenure SPEC §6.1 says it cannot establish."
        )


def test_an_unresolved_seat_is_unknown_with_its_own_reason(client: TestClient) -> None:
    """ADR-0016 §2 leaves referenced seats `unresolved` when the statute was never retrieved.

    Occupancy of an unestablished office is reported as unknown with
    `seat_not_established` — distinguishable from "the office exists and nobody looked",
    because the remedies differ.
    """
    use(client, StubReads(seat_rows=[seat_row(lifecycle=LifecycleStatus.UNRESOLVED)]))
    occupancy = occupancy_of(client.get("/v1/seats").json())
    assert occupancy["status"] == "unknown"
    assert occupancy["reason"] == "seat_not_established"


def test_an_abolished_seat_is_inactive_rather_than_unknown(client: TestClient) -> None:
    """A sourced lifecycle status EXPLAINS the absence, which `unknown` would not."""
    use(client, StubReads(seat_rows=[seat_row(lifecycle=LifecycleStatus.ABOLISHED)]))
    occupancy = occupancy_of(client.get("/v1/seats").json())
    assert occupancy["status"] == "inactive"
    assert occupancy["lifecycle_status"] == "abolished"


# ──────────────────────────────────────────────────────────────────────────────
# 2. DISCRIMINATED ABSENCES — openness and cardinality, never a nullable date
# ──────────────────────────────────────────────────────────────────────────────


def test_an_open_end_states_why_and_carries_no_date(client: TestClient) -> None:
    """ADR-0009: an open end is the absence of `valid_to` PLUS a stated reason."""
    use(client, StubReads(seat_rows=[seat_row()], tenure_rows=[tenure_row()]))
    occupant = occupancy_of(client.get("/v1/seats").json())["occupants"][0]

    assert occupant["end"] == {"kind": "open", "openness": "continues"}
    assert "on" not in occupant["end"], (
        "an open end carried a date. A sentinel upper bound makes every containment query "
        "silently answer 'current' — the trap ADR-0009 exists to close."
    )
    assert occupant["start"] == {"kind": "dated", "on": "2025-01-01"}


def test_an_open_start_states_why_and_withholds_currency(client: TestClient) -> None:
    """An unestablished start cannot support a current tenure, and says which kind it is."""
    use(
        client,
        StubReads(
            seat_rows=[seat_row()],
            tenure_rows=[
                tenure_row(valid_from=None, start_openness=StartOpenness.START_CONTINGENT)
            ],
        ),
    )
    occupancy = occupancy_of(client.get("/v1/seats").json())
    tenure = occupancy["prior_tenures"][0]

    assert tenure["start"] == {"kind": "open", "openness": "start_contingent"}
    assert tenure["supports_current_tenure"] is False
    assert tenure["covers_effective_on"] == "unknown"
    assert occupancy["status"] == "unknown"


@pytest.mark.parametrize(
    ("openness", "expected"),
    [
        (EndOpenness.CONTINUES, "continues"),
        (EndOpenness.END_UNKNOWN, "end_unknown"),
        (EndOpenness.ENDED_DATE_UNRECORDED, "ended_date_unrecorded"),
    ],
)
def test_each_end_openness_survives_the_wire_distinctly(
    openness: EndOpenness, expected: str
) -> None:
    """Three reasons, three wire values. Collapsing any two loses a different rule.

    `continues` is the only one that may support a current tenure; `end_unknown` means we did
    not look; `ended_date_unrecorded` means it ended and we do not know when. A boolean
    `is_open` would make all three the same.
    """
    served = reads.tenure_fact(
        tenure_row(end_openness=openness), effective_on=EFFECTIVE_ON, evidence=NONE_LINKED
    )
    assert served.end.model_dump(mode="json") == {"kind": "open", "openness": expected}


def test_an_unsourced_cardinality_serves_no_count(client: TestClient) -> None:
    """ADR-0016 §3: an unknown N must say so rather than defaulting to 1.

    `seats.cardinality` is NOT NULL with a server default of 1, so the stored row DOES carry
    a 1 — the stub supplies one deliberately. The served payload must not.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row(cardinality=1, basis=None, openness=CardinalityOpenness.UNKNOWN)]
        ),
    )
    cardinality = client.get("/v1/seats").json()["data"]["items"][0]["cardinality"]

    assert cardinality == {"openness": "unknown"}
    assert "count" not in cardinality, (
        "an unsourced cardinality served a count. `seats.cardinality` defaults to 1, so this "
        "is the exact failure ADR-0016 §3 names: 'defaulting to 1 and silently throwing "
        "conflicts on its second occupant'."
    )


def test_the_unknown_cardinality_model_has_no_count_field() -> None:
    """Structural, so the absence survives a refactor that stops exercising the branch."""
    assert "count" not in schemas.SeatCardinalityUnknown.model_fields
    assert "count" in schemas.SeatCardinalityFixed.model_fields
    assert "count" in schemas.SeatCardinalityBasisUnretrieved.model_fields
    # Each member carries only the fields that MEAN something in that state. `basis` exists
    # on `fixed` alone, because that is the only state in which an instrument was retrieved.
    assert "basis" in schemas.SeatCardinalityFixed.model_fields
    assert "basis" not in schemas.SeatCardinalityBasisUnretrieved.model_fields
    assert "basis" not in schemas.SeatCardinalityUnknown.model_fields


def test_a_basis_unretrieved_cardinality_keeps_its_count_and_admits_the_gap(
    client: TestClient,
) -> None:
    """The middle value is the whole point: eight, per a statute we have not retrieved."""
    use(
        client,
        StubReads(
            seat_rows=[
                seat_row(
                    cardinality=8,
                    basis=None,
                    openness=CardinalityOpenness.FIXED_BASIS_UNRETRIEVED,
                )
            ]
        ),
    )
    cardinality = client.get("/v1/seats").json()["data"]["items"][0]["cardinality"]
    assert cardinality == {"openness": "fixed_basis_unretrieved", "count": 8}
    assert "basis" not in cardinality, (
        "a basis-unretrieved cardinality carried a basis. The discriminator already says "
        "there is none; re-encoding the absence as a nullable field is the shape this union "
        "replaces."
    )


def test_an_unknown_cardinality_yields_no_cardinality_conflict() -> None:
    """Against an unknown N a second occupant is neither permitted nor excessive.

    ADR-0016 §3: such a seat "must be able to say so rather than defaulting to 1 and silently
    throwing conflicts on its second occupant". So two substantive occupants of an unsourced
    seat report `occupied`, not `disputed` — and the exclusivity state on each says nobody
    checked, which is where the honesty lives.
    """
    occupancy = reads.occupancy_of(
        seat_row(basis=None, openness=CardinalityOpenness.UNKNOWN),
        reads.SeatFacts(
            tenures=[
                reads.tenure_fact(
                    tenure_row(fact_id="urn:fact:example:a"),
                    effective_on=EFFECTIVE_ON,
                    evidence=NONE_LINKED,
                ),
                reads.tenure_fact(
                    tenure_row(fact_id="urn:fact:example:b"),
                    effective_on=EFFECTIVE_ON,
                    evidence=NONE_LINKED,
                ),
            ]
        ),
        effective_on=EFFECTIVE_ON,
    )
    assert isinstance(occupancy, schemas.OccupancyOccupied)
    assert len(occupancy.occupants) == 2


def test_two_substantive_occupants_of_a_singular_seat_are_disputed() -> None:
    """The same input with an ESTABLISHED cardinality of 1 is a conflict, and says so."""
    occupancy = reads.occupancy_of(
        seat_row(cardinality=1, openness=CardinalityOpenness.FIXED),
        reads.SeatFacts(
            tenures=[
                reads.tenure_fact(
                    tenure_row(fact_id="urn:fact:example:a"),
                    effective_on=EFFECTIVE_ON,
                    evidence=NONE_LINKED,
                ),
                reads.tenure_fact(
                    tenure_row(fact_id="urn:fact:example:b"),
                    effective_on=EFFECTIVE_ON,
                    evidence=NONE_LINKED,
                ),
            ]
        ),
        effective_on=EFFECTIVE_ON,
    )
    assert isinstance(occupancy, schemas.OccupancyDisputed)


def test_an_acting_occupant_overlapping_the_officeholder_is_not_a_conflict() -> None:
    """SPEC §3.3: ordinary government, not a conflict. Only SUBSTANTIVE occupancy is exclusive."""
    occupancy = reads.occupancy_of(
        seat_row(cardinality=1, openness=CardinalityOpenness.FIXED),
        reads.SeatFacts(
            tenures=[
                reads.tenure_fact(
                    tenure_row(fact_id="urn:fact:example:a", capacity=Capacity.SUBSTANTIVE),
                    effective_on=EFFECTIVE_ON,
                    evidence=NONE_LINKED,
                ),
                reads.tenure_fact(
                    tenure_row(fact_id="urn:fact:example:b", capacity=Capacity.ACTING),
                    effective_on=EFFECTIVE_ON,
                    evidence=NONE_LINKED,
                ),
            ]
        ),
        effective_on=EFFECTIVE_ON,
    )
    assert isinstance(occupancy, schemas.OccupancyOccupied)
    assert {o.capacity for o in occupancy.occupants} == {Capacity.SUBSTANTIVE, Capacity.ACTING}


def test_no_served_model_flattens_a_discriminator_into_a_boolean() -> None:
    """Scans the WHOLE emitted document, so a model nobody tested still fails.

    ADR-0015 §7: "seat status is a discriminated union rendered by an exhaustive `switch`, so
    `unknown` cannot fall through a default branch into 'vacant'". A boolean named
    `is_current` or `is_vacant` anywhere in the schema reintroduces exactly that fall-through
    — it answers an undetermined question with one of two values.

    `supports_current_tenure` is the deliberate exception and it is listed by name: it is not
    a flattening of the openness discriminator but a SEPARATE domain predicate reported
    ALONGSIDE the three-valued `covers_effective_on`, and both are asserted together in
    `test_an_undetermined_end_is_unknown_not_vacant_and_not_occupied`.
    """
    allowed = {"supports_current_tenure", "artifact_resolved"}
    offenders: list[str] = []
    for name, model in app.openapi()["components"]["schemas"].items():
        for prop, spec in (model.get("properties") or {}).items():
            if prop in allowed or spec.get("type") != "boolean":
                continue
            if prop.startswith("is_") or prop in {
                "current",
                "vacant",
                "occupied",
                "has_occupant",
                "verified",
                "exclusive",
                "open",
                "stale",
                "fresh",
            }:
                offenders.append(f"{name}.{prop}")
    assert not offenders, (
        f"boolean fields flattening a discriminated absence: {offenders}. Each of these "
        f"questions has an undetermined answer, and a boolean has to pick a side."
    )


def test_no_served_payload_can_contain_a_sentinel_date(client: TestClient) -> None:
    """A far-future date must never stand in for an open bound.

    The guard is on the SERIALISED payload rather than on the model, because a sentinel's
    whole danger is that it type-checks: `daterange(x, sentinel) @> '9999-12-31'` is true and
    every containment query derived from it silently answers "current".
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row()],
            tenure_rows=[tenure_row(), tenure_row(fact_id="urn:fact:example:b")],
            vacancy_rows=[vacancy_row()],
        ),
    )
    body = client.get(f"/v1/seats/{SEAT}").text
    for sentinel in (str(MAX_QUERYABLE_DATE), "9999-12-31", "2200-01-01"):
        assert sentinel not in body, f"{sentinel} reached a served payload"


# ──────────────────────────────────────────────────────────────────────────────
# 3. EXCLUSIVITY — "nobody looked" must be visible
# ──────────────────────────────────────────────────────────────────────────────


def test_not_evaluated_exclusivity_is_visible_with_its_reason(client: TestClient) -> None:
    """**THE TEST THAT FAILS IF `not_evaluated` IS RENDERED AS VERIFIED.**

    The published fact is real occupancy; it is NOT withheld (suppressing a known occupant
    because one field is unknown manufactures a false vacancy). What must travel with it is
    the fact that nobody checked exclusivity, and why.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row(basis=None, openness=CardinalityOpenness.UNKNOWN)],
            tenure_rows=[
                tenure_row(
                    exclusivity=ExclusivityState.NOT_EVALUATED,
                    exclusivity_note="the seat's cardinality is unsourced, so no excess is derivable",
                )
            ],
        ),
    )
    occupancy = occupancy_of(client.get("/v1/seats").json())

    assert occupancy["status"] == "occupied"
    exclusivity = occupancy["occupants"][0]["exclusivity"]
    assert exclusivity["state"] == "not_evaluated"
    assert exclusivity["note"]
    assert "unsourced" in exclusivity["note"]


def test_not_evaluated_is_not_wire_identical_to_an_enforced_check(client: TestClient) -> None:
    """Published-and-unchecked must not serialise the same as published-and-verified.

    Two seats, identical published occupancy, differing only in `exclusivity_state`. If the
    API dropped the field — or defaulted it — these two payloads would be equal.
    """
    use(
        client,
        StubReads(
            seat_rows=[seat_row(SEAT), seat_row(OTHER_SEAT, name="Example Seat Two")],
            tenure_rows=[
                tenure_row(
                    fact_id="urn:fact:example:a",
                    seat_id=SEAT,
                    exclusivity=ExclusivityState.ENFORCED_BY_DATABASE,
                ),
                tenure_row(
                    fact_id="urn:fact:example:b",
                    seat_id=OTHER_SEAT,
                    exclusivity=ExclusivityState.NOT_EVALUATED,
                    exclusivity_note="no representable tenure row: the start was never established",
                ),
            ],
        ),
    )
    items = client.get("/v1/seats").json()["data"]["items"]
    by_id = {item["seat_id"]: item["occupancy"]["occupants"][0]["exclusivity"] for item in items}

    assert by_id[SEAT] != by_id[OTHER_SEAT], (
        "an unevaluated exclusivity check serialised identically to an enforced one. "
        "'Published and silently unchecked' is then byte-indistinguishable from 'published "
        "and verified', which is the state the three-valued enum exists to prevent."
    )
    assert by_id[SEAT] == {"state": "enforced_by_database"}
    assert by_id[OTHER_SEAT]["state"] == "not_evaluated"
    assert "note" not in by_id[SEAT]


def test_the_not_evaluated_model_requires_a_note() -> None:
    """Mirrors the database's `an_unevaluated_exclusivity_states_why` biconditional."""
    with pytest.raises(ValidationError):
        schemas.ExclusivityNotEvaluated.model_validate({"state": "not_evaluated"})


def test_an_unrecorded_exclusivity_note_still_reports_not_evaluated() -> None:
    """A missing note degrades the TEXT, never the STATE.

    The database refuses `not_evaluated` with no note, so this is unreachable — but the
    direction of the fallback matters: the one thing that must not happen is the state being
    upgraded to an assurance because its explanation was absent.
    """
    exclusivity = reads.exclusivity_of(ExclusivityState.NOT_EVALUATED.value, None)
    assert isinstance(exclusivity, schemas.ExclusivityNotEvaluated)
    assert exclusivity.note


def test_an_unparseable_exclusivity_state_degrades_to_not_evaluated() -> None:
    """Absence may only withhold. A state outside the enum must not claim enforcement."""
    exclusivity = reads.exclusivity_of("enforced_by_vibes", None)
    assert isinstance(exclusivity, schemas.ExclusivityNotEvaluated)


# ──────────────────────────────────────────────────────────────────────────────
# Availability, honesty of the empty state, modes, cursors
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unreachable_database_is_503_and_never_an_empty_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An outage must not be answered with "we looked and there is nothing".

    This is the failure mode an empty list makes invisible, so the assertion is on BOTH
    halves: the status code, and the absence of an `items` array in the body.
    """

    def _fail() -> Any:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(main, "_read_engine", _fail)
    app.dependency_overrides.clear()

    for path in ("/v1/seats", "/v1/officials", "/v1/findings", f"/v1/seats/{SEAT}"):
        response = client.get(path)
        assert response.status_code == 503, f"{path} answered {response.status_code}"
        body = response.json()
        assert "detail" in body
        assert "data" not in body, f"{path} returned a payload for an unreachable database"


def test_a_redacted_503_carries_no_credential(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SPEC §15 forbids logging or returning credentials.

    psycopg echoes the whole DSN — password included — when a reachable server rejects the
    credentials, so the leak is real rather than hypothetical. Asserted on a synthetic
    exception carrying the configured secrets, which is the only way to exercise it offline.
    """
    from catalyst_spine.settings import settings

    def _fail() -> Any:
        raise OperationalError(
            "connect", {}, Exception(f"password={settings.postgres_password} rejected")
        )

    monkeypatch.setattr(main, "_read_engine", _fail)
    app.dependency_overrides.clear()

    response = client.get("/v1/seats")
    assert response.status_code == 503
    assert settings.postgres_password not in response.text
    assert "***" in response.text


def test_an_empty_dataset_is_an_honest_empty_page(client: TestClient) -> None:
    """A migrated-and-seeded dataset with no seats answers 200 with zero items.

    An empty result IS a correct outcome. What makes it honest rather than silent is the
    provenance: a real `authoritative_revision` means "we read the dataset and it holds no
    seats".
    """
    use(client, StubReads())
    payload = client.get("/v1/seats").json()
    assert payload["data"]["items"] == []
    assert payload["data"]["returned"] == 0
    assert payload["data"]["next_cursor"] is None
    assert payload["provenance"] == {
        "store": "canonical",
        "dataset_id": DATASET,
        "dataset_epoch": EPOCH,
        "authoritative_revision": 42,
        "effective_on": "2026-06-01",
    }


def test_an_uninitialised_dataset_reports_a_null_revision_rather_than_zero(
    client: TestClient,
) -> None:
    """ "No `dataset_state` row was read" is not "revision 0".

    Collapsing them would make a database that has never been seeded indistinguishable from a
    freshly seeded one, and the empty seat list would then read as a finding about the
    government rather than about the deployment.
    """
    use(client, StubReads(header=None))
    provenance = client.get("/v1/seats").json()["provenance"]
    assert provenance["authoritative_revision"] is None
    assert provenance["dataset_epoch"] is None


def test_an_unsupported_publication_mode_is_refused_rather_than_answered(
    client: TestClient,
) -> None:
    """SPEC §13.3: an unavailable mode returns an explicit error, never institutional results."""
    use(client, StubReads(seat_rows=[seat_row()]))
    assert client.get("/v1/seats", params={"mode": "institutional"}).status_code == 200
    for mode in ("exploratory", "forecast", "review_only"):
        response = client.get("/v1/seats", params={"mode": mode})
        assert response.status_code == 400, mode
        assert "not implemented" in response.json()["detail"]
        assert "items" not in response.text


def test_a_seat_that_does_not_exist_is_404_and_a_seat_with_nothing_published_is_200(
    client: TestClient,
) -> None:
    """Two different absences, two different answers.

    404 is the absence of the ENTITY. A seat that exists with nothing published is a 200
    whose occupancy is `unknown` — conflating them would make an unresearched office
    indistinguishable from one that was never established.
    """
    use(client, StubReads(seat_rows=[seat_row()]))
    assert client.get("/v1/seats/urn:catalyst:gov-os:seat:example:absent").status_code == 404
    existing = client.get(f"/v1/seats/{SEAT}")
    assert existing.status_code == 200
    assert existing.json()["data"]["occupancy"]["status"] == "unknown"


@pytest.mark.parametrize("encode", [False, True])
def test_a_seat_urn_routes_both_raw_and_percent_encoded(client: TestClient, encode: bool) -> None:
    """A gov-os seat id is a six-segment URN, so the path parameter is full of colons.

    Two things had to be true and neither is obvious. The route needs the `:path` converter —
    without it the route does not match a real identifier AT ALL, and every detail request
    404s for a reason that looks like missing data. And the generated client percent-encodes
    the parameter, so the handler must receive the DECODED urn either way; if it did not, the
    UI would ask for `urn%3Acatalyst%3A...` and be told, truthfully but uselessly, that no
    such seat exists.
    """
    import urllib.parse

    use(client, StubReads(seat_rows=[seat_row()]))
    path = urllib.parse.quote(SEAT, safe="") if encode else SEAT
    response = client.get(f"/v1/seats/{path}")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["seat_id"] == SEAT


def test_officials_lists_only_people_with_a_published_tenure(client: TestClient) -> None:
    """Published occupancy is the membership rule, not a person's existence."""
    use(
        client,
        StubReads(
            people_rows=[reads.PersonRow(PERSON, "Example Person One")],
            tenure_rows=[tenure_row()],
        ),
    )
    payload = client.get("/v1/officials").json()
    assert payload["data"]["returned"] == 1
    official = payload["data"]["items"][0]
    assert official["person_id"] == PERSON
    assert len(official["holdings"]) == 1
    assert official["holdings"][0]["exclusivity"]["state"] == "enforced_by_database"


def test_an_officeholder_with_no_resolvable_holding_is_dropped_not_served_empty(
    client: TestClient,
) -> None:
    """`Official.holdings` is min_length=1, so "an officeholder of nothing" is unserialisable."""
    use(client, StubReads(people_rows=[reads.PersonRow(PERSON, "Example Person One")]))
    payload = client.get("/v1/officials").json()
    assert payload["data"]["items"] == []
    with pytest.raises(ValidationError):
        schemas.Official(person_id=PERSON, person_name="Example Person One", holdings=[])


def test_findings_are_ordered_oldest_outstanding_first(client: TestClient) -> None:
    """`first_seen_revision` ascending — the ordering that column exists for."""
    use(
        client,
        StubReads(
            finding_rows=[
                reads.FindingRow("f-new", "exclusivity_not_evaluated", "a-3", "new", 40, 42),
                reads.FindingRow("f-old", "ambiguous_decisions", "a-1", "old", 3, 42),
                reads.FindingRow("f-mid", "inadmissible_mode", "a-2", "mid", 17, 41),
            ]
        ),
    )
    items = client.get("/v1/findings").json()["data"]["items"]
    assert [item["finding_id"] for item in items] == ["f-old", "f-mid", "f-new"]
    assert [item["first_seen_revision"] for item in items] == [3, 17, 40]
    # Age against the authoritative revision, which is what makes the queue actionable.
    assert [item["age_in_revisions"] for item in items] == [39, 25, 2]


def test_a_findings_age_is_null_when_the_authoritative_revision_is_unknown(
    client: TestClient,
) -> None:
    """An uncomputable age must not render as 0, which reads as "raised just now"."""
    use(
        client,
        StubReads(
            header=None,
            finding_rows=[reads.FindingRow("f-1", "ambiguous_decisions", "a-1", "d", 5, 5)],
        ),
    )
    assert client.get("/v1/findings").json()["data"]["items"][0]["age_in_revisions"] is None


def test_findings_take_no_mode_parameter() -> None:
    """A finding is not published in any mode, so filtering it by one is a category error."""
    paths = app.openapi()["paths"]["/v1/findings"]["get"]
    assert {p["name"] for p in paths.get("parameters", [])} == {"limit", "cursor"}


def test_a_full_page_issues_a_cursor_and_a_short_page_does_not(client: TestClient) -> None:
    use(
        client,
        StubReads(
            seat_rows=[
                seat_row(f"urn:catalyst:gov-os:seat:example:s{i}", name=f"Example Seat {i}")
                for i in range(3)
            ]
        ),
    )
    full = client.get("/v1/seats", params={"limit": 2}).json()["data"]
    assert full["returned"] == 2
    assert full["next_cursor"] is not None

    rest = client.get("/v1/seats", params={"limit": 2, "cursor": full["next_cursor"]}).json()[
        "data"
    ]
    assert rest["returned"] == 1
    assert rest["next_cursor"] is None


def test_a_cursor_from_another_epoch_is_refused(client: TestClient) -> None:
    """SPEC §13.1: "Reject/restart paging when the snapshot changes."

    Paging across epochs would compare revisions from unrelated timelines, which
    POSTGRES_PROJECTION.md §2 forbids in those terms.
    """
    use(client, StubReads(seat_rows=[seat_row()]))
    stale = reads.encode_cursor("00000000-0000-4000-8000-000000000000", [SEAT])
    response = client.get("/v1/seats", params={"cursor": stale})
    assert response.status_code == 409
    assert "epoch" in response.json()["detail"]


@pytest.mark.parametrize("cursor", ["not-base64!!", "", "e30", "W10"])
def test_a_malformed_cursor_is_refused_rather_than_ignored(client: TestClient, cursor: str) -> None:
    """Silently ignoring a bad cursor restarts paging from the top without saying so."""
    use(client, StubReads(seat_rows=[seat_row()]))
    assert client.get("/v1/seats", params={"cursor": cursor}).status_code == 409


def test_a_cursor_round_trips_and_binds_its_epoch() -> None:
    token = reads.encode_cursor(EPOCH, [17, "f-mid"])
    assert reads.decode_cursor(token, EPOCH) == [17, "f-mid"]
    with pytest.raises(reads.CursorError):
        reads.decode_cursor(token, "another-epoch")


def test_the_limit_is_capped(client: TestClient) -> None:
    use(client, StubReads())
    assert client.get("/v1/seats", params={"limit": reads.MAX_LIMIT + 1}).status_code == 422
    assert client.get("/v1/seats", params={"limit": 0}).status_code == 422


def test_evidence_travels_with_the_fact_it_supports(client: TestClient) -> None:
    """An evidence-backed claim shows its support, not a generic badge (ADR-0007)."""
    use(
        client,
        StubReads(
            seat_rows=[seat_row()],
            tenure_rows=[tenure_row()],
            evidence_rows=[evidence_row("urn:fact:example:occupies-one")],
        ),
    )
    occupant = client.get(f"/v1/seats/{SEAT}").json()["data"]["published_tenures"][0]
    assert occupant["evidence"]["resolution"] == "linked"
    assert len(occupant["evidence"]["records"]) == 1
    assert occupant["evidence"]["records"][0]["source_kind"] == "official_publication"
    assert occupant["evidence"]["records"][0]["artifact_resolved"] is False, (
        "the spine stores an artifact ref and does not resolve it; a true value here claims "
        "a verification that did not happen (ADR-0013 §5b)"
    )


# ──────────────────────────────────────────────────────────────────────────────
# "no evidence" versus "evidence unresolvable" — the two must never be one value
# ──────────────────────────────────────────────────────────────────────────────


def test_a_resolved_chain_with_no_evidence_is_not_the_same_value_as_an_unresolvable_one(
    client: TestClient,
) -> None:
    """THE TEST THAT FAILS IF THE TWO ABSENCES COLLAPSE.

    Both facts serve no evidence records. One has eligible support that cites no source; the
    other has no eligible `derivations` row at all, so the chain `published fact ->
    derivation -> premise assertions -> evidence` cannot be walked and NOTHING is known about
    its evidence.

    Before the `Evidence` union both were `evidence: []`, and the frontend rendered both as
    "0 evidence record(s)" — which a reader takes as "this claim is unsupported". The second
    case was every published fact in the dataset, because nothing wrote the derivation
    ledger. An absence rendering as a finding.

    Asserted as INEQUALITY of the whole served value, not just of a discriminator, because a
    discriminator that was present but identical in both would pass a narrower check.
    """
    fact = "urn:fact:example:occupies-one"
    use(client, StubReads(seat_rows=[seat_row()], tenure_rows=[tenure_row()]))
    resolved = client.get(f"/v1/seats/{SEAT}").json()["data"]["published_tenures"][0]["evidence"]

    use(
        client,
        StubReads(seat_rows=[seat_row()], tenure_rows=[tenure_row()], unsupported_facts={fact}),
    )
    unresolvable = client.get(f"/v1/seats/{SEAT}").json()["data"]["published_tenures"][0][
        "evidence"
    ]

    assert resolved != unresolvable, (
        "a fact whose support cites no source and a fact whose support chain cannot be "
        "resolved are being served as the SAME value. That is the collapse the Evidence "
        "union exists to prevent, and it is how 346 published facts rendered as unsupported."
    )
    assert resolved["resolution"] == "none_linked"
    assert unresolvable["resolution"] == "unresolvable"
    # Neither carries a `records` key at all, so there is no empty list for a renderer to
    # count. `EvidenceLinked.records` is the only place records can appear and it is
    # non-empty by constraint.
    assert "records" not in resolved
    assert "records" not in unresolvable
    for absence in (resolved, unresolvable):
        assert absence["reason"], (
            "an absence is not served without the sentence that makes it actionable"
        )


def test_freshness_is_reported_separately_and_says_nobody_checked(client: TestClient) -> None:
    """SPEC §6.2 returns freshness as its own field: "stale data does not prove removal".

    No staleness policy exists in P0, so `not_checked` is the only honest value — and the
    note says why, rather than leaving a reader to assume the data is current.
    """
    use(client, StubReads(seat_rows=[seat_row()], tenure_rows=[tenure_row()]))
    item = client.get("/v1/seats").json()["data"]["items"][0]
    assert item["freshness"] == "not_checked"
    assert "no staleness policy" in item["freshness_note"]


def test_every_canonical_response_declares_which_store_answered(client: TestClient) -> None:
    """ADR-0015 §7's `store` discriminant, and it is REQUIRED rather than defaulted.

    A defaulted discriminant generates an OPTIONAL property in TypeScript, which defeats the
    narrowing it exists for — so the schema is checked as well as the payload.
    """
    use(client, StubReads(seat_rows=[seat_row()]))
    for path in ("/v1/seats", "/v1/officials", "/v1/findings", f"/v1/seats/{SEAT}"):
        payload = client.get(path).json()
        assert payload["provenance"]["store"] == "canonical", path
        assert "projection_revision" not in payload["provenance"], (
            f"{path} mixed a projection revision into a canonical read — SPEC §13.1 forbids "
            f"a supposedly single-revision result built from two stores"
        )
    provenance_schema = app.openapi()["components"]["schemas"]["CanonicalProvenance"]
    assert "store" in provenance_schema["required"]


def test_containment_is_served_three_valued() -> None:
    """The vocabulary itself reaches the wire, so a consumer can switch exhaustively."""
    enum = app.openapi()["components"]["schemas"]["Containment"]["enum"]
    assert set(enum) == {Containment.YES, Containment.NO, Containment.UNKNOWN}
