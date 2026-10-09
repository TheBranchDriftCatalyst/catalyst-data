"""The schema's BEHAVIOUR, against a real PostgreSQL. SPEC §17.3.

Marked `integration`, so a clean checkout with no Docker still passes `pytest` — SPEC
§17.1's clean-checkout property. Run with `make test-integration`.

These are the assertions that metadata cannot make. `test_models.py` proves an
exclusion constraint exists on `published_tenures` and nowhere else; only a live
database can prove that a contradictory assertion actually INSERTS while a second
substantive occupant of a singular seat is actually REFUSED. That pair is the single
most important behaviour in the storage layer:

    "Apply occupancy exclusivity to eligible published institutional tenures under
    seat/capacity policy; **do not reject storage of conflicting candidate
    assertions**." — SPEC §10.1

A throwaway container rather than the developer's database, and the URL is passed to
`migrate.upgrade()` explicitly — so a misconfigured environment cannot cause these
tests to migrate or truncate anything real.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, text

from catalyst_spine.domain import enums
from catalyst_spine.domain.enums import (
    ActorKind,
    Capacity,
    CardinalityOpenness,
    ClaimKind,
    ConflictKind,
    DecisionKind,
    EndOpenness,
    EntityType,
    ExclusivityState,
    LifecycleStatus,
    OccupancyStatus,
    PositionKind,
    Predicate,
    ProductionMethod,
    PublicationMode,
    SelectionMethod,
    SourceKind,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.infrastructure.db import migrate

pytestmark = pytest.mark.integration

# The container and transaction fixtures live in `conftest.py`, shared with
# `test_command_boundary_integration.py` so ONE container serves the whole session.
# These two constants are duplicated there rather than imported: pytest runs with
# `--import-mode=importlib`, under which `from conftest import ...` is not a supported
# import path, and two string literals are cheaper than a shared-support package.
DATASET = "test"
EPOCH = "00000000-0000-4000-8000-000000000001"

# ──────────────────────────────────────────────────────────────────────────────
# Row builders — minimal valid rows, so a failure is about the thing under test
# ──────────────────────────────────────────────────────────────────────────────


def _urn(entity_type: EntityType, slug: str) -> str:
    return f"urn:catalyst:gov-os:{entity_type.value}:us-federal:{slug}"


def _seed_dataset(db: Connection) -> None:
    db.execute(
        text(
            "INSERT INTO dataset_state (dataset_id, dataset_epoch, configuration_digest)"
            " VALUES (:d, :e, 'test')"
        ),
        {"d": DATASET, "e": EPOCH},
    )


def _entity(db: Connection, entity_type: EntityType, slug: str) -> str:
    entity_id = _urn(entity_type, slug)
    db.execute(
        text(
            "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
            " lifecycle_status) VALUES (:i, :d, :t, :n, :l)"
        ),
        {
            "i": entity_id,
            "d": DATASET,
            "t": entity_type.value,
            "n": slug.replace("-", " ").title(),
            "l": LifecycleStatus.ACTIVE.value,
        },
    )
    return entity_id


def _seat(
    db: Connection,
    slug: str,
    *,
    cardinality: int = 1,
    openness: CardinalityOpenness = CardinalityOpenness.FIXED,
    basis: str | None = "28 U.S.C. §1",
) -> str:
    seat_id = _entity(db, EntityType.SEAT, slug)
    db.execute(
        text(
            "INSERT INTO seats (id, dataset_id, entity_type, cardinality,"
            " cardinality_basis, cardinality_openness, selection_method)"
            " VALUES (:i, :d, 'seat', :c, :b, :o, :s)"
        ),
        {
            "i": seat_id,
            "d": DATASET,
            "c": cardinality,
            "b": basis,
            "o": openness.value,
            "s": SelectionMethod.PRESIDENTIAL_NOMINATION_SENATE_CONSENT.value,
        },
    )
    return seat_id


def _assertion(
    db: Connection,
    subject_id: str,
    predicate: Predicate,
    object_id: str,
    *,
    valid_from: date | None = None,
    valid_to: date | None = None,
    end_openness: EndOpenness | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    if valid_from is None and valid_to is None and end_openness is None:
        kind, valid_from, end_openness = TemporalKind.DATED_INTERVAL, date(2021, 1, 20), None
        valid_to = date(2025, 1, 20)
    else:
        kind = TemporalKind.DATED_INTERVAL
    params: dict[str, Any] = {
        "i": assertion_id,
        "d": DATASET,
        "s": subject_id,
        "p": predicate.value,
        "o": object_id,
        "k": kind.value,
        "vf": valid_from,
        "vt": valid_to,
        "eo": end_openness.value if end_openness else None,
        "pm": ProductionMethod.STRUCTURED_EXTRACTION.value,
        "ck": ClaimKind.INSTITUTIONAL_EVENT.value,
        "q": '{"capacity": "substantive"}',
    }
    params.update(extra or {})
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, end_openness, asserted_by,"
            " production_method, claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, :p, :o, :k, :vf, :vt, :eo, 'test', :pm, :ck, :q)"
        ),
        params,
    )
    return assertion_id


def _fact_version(
    db: Connection,
    subject_id: str,
    object_id: str,
    *,
    fact_id: str | None = None,
    exclusivity_state: ExclusivityState = ExclusivityState.NOT_EVALUATED,
    exclusivity_note: str | None = "test fixture: exclusivity deliberately not evaluated",
) -> str:
    """Insert a `fact_versions` row, optionally for a NAMED proposition.

    `fact_id` is a parameter because republication means two VERSIONS OF ONE proposition.
    This helper used to stamp a fresh uuid4 fact_id on every row, which made the
    republication test point one `published_facts` pointer at two versions of two DIFFERENT
    facts — and it passed, because `published_facts` had no constraints at all (gov_os-ijv).

    `exclusivity_state` defaults to `NOT_EVALUATED` with a note, rather than to a value that
    claims the check ran. A fixture that silently claimed `ENFORCED_BY_DATABASE` would be a
    fabricated assurance in 22 tests, and the biconditional
    `an_unevaluated_exclusivity_states_why` exists precisely to stop "nobody looked" being
    recorded without a reason — so the honest default has to carry one.
    """
    publication_id = f"urn:publication:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
            " predicate, object_id, temporal_kind, valid_from, valid_to,"
            " publication_mode, revision, exclusivity_state, exclusivity_note)"
            " VALUES (:p, :d, :f, :s, :pr, :o, :k, :vf, :vt, :m, 1, :xs, :xn)"
        ),
        {
            "p": publication_id,
            "d": DATASET,
            "f": fact_id or f"urn:fact:{uuid.uuid4()}",
            "s": subject_id,
            "pr": Predicate.OCCUPIES.value,
            "o": object_id,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": date(2021, 1, 20),
            "vt": date(2025, 1, 20),
            "m": PublicationMode.INSTITUTIONAL.value,
            "xs": exclusivity_state.value,
            "xn": exclusivity_note,
        },
    )
    return publication_id


def _tenure(
    db: Connection,
    seat_id: str,
    person_id: str,
    span: str,
    *,
    capacity: Capacity = Capacity.SUBSTANTIVE,
    cardinality: int = 1,
    end_openness: EndOpenness | None = None,
) -> None:
    """Insert a published tenure.

    `end_openness` defaults to CONTINUES for an open-upper span, because the schema
    requires an open tenure to state WHY it is open — ADR-0009's biconditional, and this
    helper originally omitted it and was correctly refused. Keeping the derivation here
    rather than at every call site means a test about exclusivity is not also a test
    about remembering the discriminator.
    """
    if end_openness is None and span.rstrip().endswith(",)"):
        end_openness = EndOpenness.CONTINUES
    db.execute(
        text(
            "INSERT INTO published_tenures (id, dataset_id, seat_id, person_id, capacity,"
            " tenure, cardinality_at_publication, exclusivity_enforced, publication_id,"
            " end_openness, revision)"
            " VALUES (:i, :d, :s, :p, :c, CAST(:t AS daterange), :n, :x, :pub, :eo, 1)"
        ),
        {
            "i": f"urn:tenure:{uuid.uuid4()}",
            "d": DATASET,
            "s": seat_id,
            "p": person_id,
            "c": capacity.value,
            "t": span,
            "eo": end_openness.value if end_openness else None,
            "n": cardinality,
            "x": cardinality == 1,
            "pub": _fact_version(db, person_id, seat_id),
        },
    )


def _rule(
    db: Connection,
    rule_id: str = "r2",
    rule_version: str = "v1",
    *,
    digest: str | None = None,
    active: bool = False,
    note: str = "registered by a test",
) -> str:
    """Register a rule artifact. ADR-0009's `rule_registry` (gov_os-m2y.6.6).

    `rule_id` and `rule_version` default to the shapes ADR-0009's Verification outcome
    names — `rules/r1…r4` — and they are LOWERCASE because the registry's CHECK requires
    `^[a-z][a-z0-9_]*$`: these two columns are concatenated into a filename by the loader,
    so anything admitting a separator or a `..` would resolve outside its artifacts
    directory.
    """
    artifact_digest = digest or hashlib.sha256(f"{rule_id}.{rule_version}".encode()).hexdigest()
    db.execute(
        text(
            "INSERT INTO rule_registry (dataset_id, rule_id, rule_version, artifact_digest,"
            " active, activated_at, note)"
            " VALUES (:d, :r, :v, :g, :a, :at, :n)"
        ),
        {
            "d": DATASET,
            "r": rule_id,
            "v": rule_version,
            "g": artifact_digest,
            "a": active,
            "at": datetime.now(UTC) if active else None,
            "n": note,
        },
    )
    return artifact_digest


def _derivation(
    db: Connection,
    derivation_id: str = "d1",
    *,
    rule_id: str = "r2",
    rule_version: str = "v1",
    fact_id: str = "urn:fact:x",
) -> str:
    db.execute(
        text(
            "INSERT INTO derivations (id, dataset_id, fact_id, rule_id, rule_version,"
            " revision) VALUES (:i, :d, :f, :r, :v, 1)"
        ),
        {"i": derivation_id, "d": DATASET, "f": fact_id, "r": rule_id, "v": rule_version},
    )
    return derivation_id


def _withdraw(
    db: Connection,
    *,
    fact_id: str,
    subject_id: str,
    object_id: str,
    reason: str | None = "no eligible support remains",
    withdrawn: bool = True,
    publication_mode: str | None = None,
) -> str:
    """Append a TERMINAL `fact_versions` row. SPEC §7.4's withdrawal, as stored.

    The terminal version RESTATES the proposition — same `fact_id`, same subject,
    predicate and object, same temporal shape — because every other constraint on the
    table requires it to: `exactly_one_of_object_or_literal` is an XOR,
    `fact_versions_temporal_shape_matches_its_kind` has `ELSE false`, and
    `fact_id_embeds_no_date_or_revision` refuses spelling the withdrawal into a new id.

    The defaults produce the honest shape; the keyword arguments exist so a test can ask
    for a dishonest one and watch it be refused.
    """
    publication_id = f"urn:publication:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
            " predicate, object_id, temporal_kind, valid_from, valid_to,"
            " publication_mode, revision, withdrawn, withdrawal_reason, exclusivity_state,"
            " exclusivity_note)"
            " VALUES (:p, :d, :f, :s, :pr, :o, :k, :vf, :vt, :m, 2, :w, :r, :xs, :xn)"
        ),
        {
            "p": publication_id,
            "d": DATASET,
            "f": fact_id,
            "s": subject_id,
            "pr": Predicate.OCCUPIES.value,
            "o": object_id,
            "k": TemporalKind.DATED_INTERVAL.value,
            "vf": date(2021, 1, 20),
            "vt": date(2025, 1, 20),
            "m": publication_mode,
            "w": withdrawn,
            "r": reason,
            "xs": ExclusivityState.NOT_EVALUATED.value,
            "xn": "test fixture",
        },
    )
    return publication_id


# ──────────────────────────────────────────────────────────────────────────────
# The migration itself
# ──────────────────────────────────────────────────────────────────────────────


def test_the_migration_is_idempotent(migrated_url: str) -> None:
    """`make migrate` on an up-to-date database must be a no-op.

    It runs in container start-up paths and inside `make seed`, so a second run raising
    would make the stack fragile in exactly the situation — a restart — where it must not
    be.
    """
    before = migrate.current_revision(url=migrated_url)
    migrate.upgrade(url=migrated_url)
    assert migrate.current_revision(url=migrated_url) == before
    assert before == migrate.head_revision()


def test_btree_gist_is_installed(db: Connection) -> None:
    """The exclusion constraint cannot exist without it.

    Asserted directly because the failure mode is confusing: the CREATE TABLE fails with
    "data type text has no default operator class for access method gist", which names
    neither the extension nor the constraint.
    """
    installed = db.execute(
        text("SELECT installed_version FROM pg_available_extensions WHERE name = 'btree_gist'")
    ).scalar()
    assert installed, "btree_gist is not installed"


# ──────────────────────────────────────────────────────────────────────────────
# THE PAIR — conflicts store, publication excludes
# ──────────────────────────────────────────────────────────────────────────────


def test_two_contradictory_assertions_both_store(db: Connection) -> None:
    """**The single most important behaviour in the storage layer.**

    SPEC §10.1: "do not reject storage of conflicting candidate assertions." SPEC §5.5:
    "Keep incompatible claims with their evidence."

    Two people claimed as substantive occupants of the same singular seat over the same
    interval is a CONFLICT, which the spine must record and surface — not a rejected
    write. If this ever starts failing, the system has begun deciding conflicts by
    refusing to hear them, which is the undocumented resolution rule §5.5 forbids.
    """
    seat = _seat(db, "attorney-general")
    first = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    second = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _assertion(db, first, Predicate.OCCUPIES, seat)
    _assertion(db, second, Predicate.OCCUPIES, seat)

    stored = db.execute(
        text("SELECT count(*) FROM assertions WHERE object_id = :s"), {"s": seat}
    ).scalar()
    assert stored == 2, "Both candidate claims must be stored so the conflict is visible."


def test_a_second_substantive_occupant_of_a_singular_seat_is_refused(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The other half: exclusivity bites at PUBLICATION. ADR-0016 §3.

    The application is expected to catch this before the database does and record a
    `Conflict` row instead — but the constraint is the backstop that makes "one
    substantive occupant" a property of the data rather than of the code path that
    happened to run.
    """
    seat = _seat(db, "attorney-general")
    first = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    second = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, first, "[2021-01-20,)")
    with refuses("no_two_substantive_occupants_of_a_singular_seat"):
        _tenure(db, seat, second, "[2023-01-01,)")


def test_eight_substantive_occupants_are_correct_for_a_collective_seat(db: Connection) -> None:
    """ADR-0016 §3: "eight accepted substantive occupants of the Associate Justice seat
    is **correct**; a ninth is a surfaced conflict."

    28 U.S.C. §1 fixes the NUMBER of Associate Justices and confers no identity on
    individual justiceships, so there is one Seat with cardinality 8 — not eight Seats.
    The exclusion's `exclusivity_enforced` clause is what lets that be stored; without
    it the constraint would reject the second justice and the only escape would be
    minting the numbered URNs ADR-0016 §3 refused as irreversible.
    """
    seat = _seat(db, "associate-justice", cardinality=8)
    for n in range(8):
        person = _entity(db, EntityType.PERSON, f"cccccccc-0000-4000-8000-00000000000{n}")
        _tenure(db, seat, person, "[2021-01-20,)", cardinality=8)

    published = db.execute(
        text("SELECT count(*) FROM published_tenures WHERE seat_id = :s"), {"s": seat}
    ).scalar()
    assert published == 8


def test_an_acting_official_may_overlap_the_officeholder(db: Connection) -> None:
    """SPEC §3.3: "Acting service, substantive service, and delegated performance are not
    silently collapsed."

    An acting official serving while the office is also substantively held is ordinary
    government, not a conflict. The exclusion is scoped to `capacity = 'substantive'`
    precisely so this inserts.
    """
    seat = _seat(db, "attorney-general")
    holder = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    acting = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, holder, "[2021-01-20,)")
    _tenure(db, seat, acting, "[2021-06-01,2021-09-01)", capacity=Capacity.ACTING)

    assert (
        db.execute(
            text("SELECT count(*) FROM published_tenures WHERE seat_id = :s"), {"s": seat}
        ).scalar()
        == 2
    )


def test_abutting_tenures_do_not_collide(db: Connection) -> None:
    """Half-open `[)` again, and this is where it earns its keep.

    If the range were inclusive on both ends, every ordinary succession — one term
    ending the day the next begins — would trip the exclusion, and the constraint would
    fire on normal government rather than on a conflict.
    """
    seat = _seat(db, "attorney-general")
    outgoing = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    incoming = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, outgoing, "[2017-01-20,2021-01-20)")
    _tenure(db, seat, incoming, "[2021-01-20,)")
    assert (
        db.execute(
            text("SELECT count(*) FROM published_tenures WHERE seat_id = :s"), {"s": seat}
        ).scalar()
        == 2
    )


# ──────────────────────────────────────────────────────────────────────────────
# gov_os-m2y.6.1 — an unrecorded departure date is not an ongoing tenure
# ──────────────────────────────────────────────────────────────────────────────


def test_a_predecessor_with_an_unrecorded_departure_does_not_block_the_successor(
    db: Connection,
) -> None:
    """**THE BUG.** gov_os-m2y.6.1, verified against PostgreSQL 17.6.

    `an_open_tenure_states_why` is a biconditional, so setting `end_openness` FORCES
    `upper_inf(tenure)`. A predecessor whose departure date was never recorded is
    therefore stored UNBOUNDED, and an unbounded range overlaps every later one. With the
    exclusion filtering only on capacity and `exclusivity_enforced`, this exact pair
    raised `ExclusionViolation` on B:

        A on seat S  [1990-01-01,)  end_openness = 'ended_date_unrecorded'
        B on seat S  [2020-01-01,)  end_openness = 'continues'

    There is no conflict there. A ended; we do not know when. The database was answering
    "A still serves and B conflicts with him" — ABSENCE OF A DATE BECOMING PRESENCE OF A
    TENURE, which is the one inversion this project exists to refuse.

    And it fired on the COMMON case. ADR-0014 Decision 3: "any departure licensed by
    absence from a later slate yields `end_openness = ended_date_unrecorded`, never a
    date" — adopted after a proposed date-the-departure rule was shown to date Lindsey
    Graham's Judiciary and EPW departures to 2026-07-21, ten days after he died. Every
    such predecessor blocked its successor.
    """
    seat = _seat(db, "attorney-general")
    predecessor = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    successor = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, predecessor, "[1990-01-01,)", end_openness=EndOpenness.ENDED_DATE_UNRECORDED)
    _tenure(db, seat, successor, "[2020-01-01,)", end_openness=EndOpenness.CONTINUES)

    assert (
        db.execute(
            text("SELECT count(*) FROM published_tenures WHERE seat_id = :s"), {"s": seat}
        ).scalar()
        == 2
    ), "An unrecorded departure date must not be stored as an ongoing tenure."


def test_two_genuinely_current_occupants_of_a_singular_seat_are_still_refused(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The other half of the narrowing, and the reason it is a NARROWING rather than a
    removal.

    Both tenures say `continues`, so both CLAIM to be current, so they participate and
    the exclusion fires. If this ever stops failing, the fix for gov_os-m2y.6.1 has gone
    too far and the constraint no longer refuses anything — which is indistinguishable
    from dropping it, except that it still appears in `\\d published_tenures`.

    `test_a_second_substantive_occupant_of_a_singular_seat_is_refused` above asserts the
    same thing through the `_tenure` helper's default; this states it with both
    `end_openness` values written out, so the narrowed predicate is exercised explicitly
    rather than by a default that could change.
    """
    seat = _seat(db, "attorney-general")
    first = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    second = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, first, "[2021-01-20,)", end_openness=EndOpenness.CONTINUES)
    with refuses("no_two_substantive_occupants_of_a_singular_seat"):
        _tenure(db, seat, second, "[2023-01-01,)", end_openness=EndOpenness.CONTINUES)


def test_two_closed_overlapping_tenures_of_a_singular_seat_are_still_refused(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """A CLOSED tenure has `end_openness` NULL, so the `IS NULL` disjunct is what keeps it
    inside the exclusion.

    Without that disjunct the narrowing would have REMOVED the ordinary fully-dated case
    from the constraint — silently disabling it for the overwhelming majority of rows,
    while every test naming `end_openness = 'continues'` still passed. This is the test
    that fails if the disjunct is dropped.
    """
    seat = _seat(db, "attorney-general")
    first = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    second = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, first, "[2017-01-20,2021-01-20)", end_openness=None)
    with refuses("no_two_substantive_occupants_of_a_singular_seat"):
        _tenure(db, seat, second, "[2019-01-01,2020-01-01)", end_openness=None)


def test_an_end_unknown_overlap_is_stored_for_the_application_to_surface(
    db: Connection,
) -> None:
    """What the narrowing MOVED, demonstrated rather than asserted in a comment.

    Two substantive tenures overlap and one of them says `end_unknown`. That is a genuine
    candidate conflict, and the database now ADMITS both rows: it cannot tell "A left
    before B arrived" from "A and B overlapped" without inventing A's departure date, and
    refusing the write would hide the overlap instead of reporting it. SPEC §10.1: "Unknown
    dates and reported observations must remain representable. Use application validation
    under the dataset lock; add temporal database constraints only where their scope
    actually matches the domain."

    So the honest handling is a surfaced `Conflict` (SPEC §5.5), and this test asserts the
    storage layer SUPPORTS that handoff — both tenures stored, and a `Conflict` plus its
    members recordable over the two candidate assertions.

    IT DOES NOT ASSERT THAT THE DETECTION EXISTS, because it does not: no reducer yet
    walks `published_tenures` for openness-mediated overlaps. That is gov_os-m2y.6.1's
    remaining half and is filed separately. Saying so here rather than writing a test that
    implies otherwise — a green suite that reads as "conflicts are surfaced" when nothing
    surfaces them is worse than a visible gap.
    """
    seat = _seat(db, "attorney-general")
    first = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    second = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, first, "[2015-01-01,)", end_openness=EndOpenness.END_UNKNOWN)
    _tenure(db, seat, second, "[2020-01-20,)", end_openness=EndOpenness.CONTINUES)
    assert (
        db.execute(
            text("SELECT count(*) FROM published_tenures WHERE seat_id = :s"), {"s": seat}
        ).scalar()
        == 2
    )

    one = _assertion(db, first, Predicate.OCCUPIES, seat)
    two = _assertion(db, second, Predicate.OCCUPIES, seat)
    db.execute(
        text(
            "INSERT INTO conflicts (id, dataset_id, conflict_kind, detected_at_revision)"
            " VALUES ('c1', :d, :k, 1)"
        ),
        {"d": DATASET, "k": ConflictKind.OCCUPANCY_EXCLUSIVITY.value},
    )
    for assertion_id in (one, two):
        db.execute(
            text("INSERT INTO conflict_members (conflict_id, assertion_id) VALUES ('c1', :a)"),
            {"a": assertion_id},
        )
    assert (
        db.execute(text("SELECT count(*) FROM conflict_members WHERE conflict_id = 'c1'")).scalar()
        == 2
    ), "The conflict record is the honest output for an overlap the database cannot judge."


def test_an_unknown_start_published_fact_has_no_representable_tenure_row(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """THE GAP ON THE OTHER END, pinned so it cannot be silently closed or forgotten.

    `fact_versions` admits `valid_from IS NULL` with a `start_openness` — the
    `dated_interval` branch of `_temporal_columns_check` requires exactly that pairing —
    so a published OCCUPIES fact may legitimately have an unestablished beginning.
    `published_tenures.a_published_tenure_has_a_known_start` refuses `lower_inf(tenure)`.
    So such a fact has NO POSSIBLE TENURE ROW, and therefore escapes database exclusivity
    entirely.

    That is the decided behaviour, not an oversight, and the alternative is worse:
    admitting `lower_inf` would store an interval unbounded BELOW, and `&&` would make it
    overlap every predecessor of the seat — the mirror image of gov_os-m2y.6.1, with "we
    did not record when B started" becoming "B conflicts with everyone who ever held the
    seat". `domain/temporal.py::supports_current_tenure` refuses an unknown start outright.

    THE CONSEQUENCE THE APPLICATION MUST COVER: two substantive unknown-start occupants
    of a cardinality-1 seat trip NOTHING here, because neither has a row. An exclusivity
    check written as "SELECT from published_tenures" is incomplete by construction.

    This test fails if someone "fixes" the gap by relaxing the CHECK — which is the
    change that would reintroduce the unbounded-below overlap — so the decision has to be
    re-argued rather than quietly reversed.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")

    # The published fact itself is legitimate and stores.
    db.execute(
        text(
            "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
            " predicate, object_id, temporal_kind, valid_from, valid_to, start_openness,"
            " publication_mode, revision, exclusivity_state,"
            " exclusivity_note)"
            " VALUES (:p, :d, 'urn:fact:unknown-start', :s, 'OCCUPIES', :o,"
            " 'dated_interval', NULL, :vt, :so, 'institutional', 1, :xs, :xn)"
        ),
        {
            "p": f"urn:publication:{uuid.uuid4()}",
            "d": DATASET,
            "s": person,
            "o": seat,
            "vt": date(2025, 1, 20),
            "so": StartOpenness.STARTED_DATE_UNRECORDED.value,
            "xs": ExclusivityState.NOT_EVALUATED.value,
            "xn": "test fixture",
        },
    )

    # ...and no tenure row can represent it, in either spelling of an open lower bound.
    with refuses("a_published_tenure_has_a_known_start"):
        _tenure(db, seat, person, "(,2025-01-20)", end_openness=None)
    with refuses("a_published_tenure_has_a_known_start"):
        _tenure(db, seat, person, "[,2025-01-20)", end_openness=None)


# ──────────────────────────────────────────────────────────────────────────────
# Append-only, enforced by the database
# ──────────────────────────────────────────────────────────────────────────────


def test_an_assertion_cannot_be_updated(db: Connection, refuses: Callable[[str], Any]) -> None:
    """SPEC §10.1 keeps assertion content append-only.

    Enforced by a trigger rather than by convention or role grants, because SPEC §15's
    three-role separation does not exist yet (ROADMAP Phase 5) — a trigger is in force
    whichever role connects.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion_id = _assertion(db, person, Predicate.OCCUPIES, seat)

    with refuses("append-only"):
        db.execute(
            text("UPDATE assertions SET asserted_by = 'someone else' WHERE id = :i"),
            {"i": assertion_id},
        )


def test_an_assertion_cannot_be_deleted(db: Connection, refuses: Callable[[str], Any]) -> None:
    """ "Retraction does not erase source history" — SPEC §10.1.

    A retraction is an appended `ReviewDecision`, never a DELETE.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion_id = _assertion(db, person, Predicate.OCCUPIES, seat)

    with refuses("append-only"):
        db.execute(text("DELETE FROM assertions WHERE id = :i"), {"i": assertion_id})


def test_a_published_fact_pointer_can_be_updated(db: Connection) -> None:
    """The other side of SPEC §10.1's sentence, so the trigger coverage is not blanket.

    "Current pointers/state and operational checkpoints are mutable projections." If
    `published_facts` were append-only, republishing a fact would be impossible and the
    whole fact_versions/published_facts split would be pointless.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")
    # BOTH versions name the SAME proposition, which is what republication IS. The composite
    # FK now enforces it: a pointer can only ever address a version of its own fact, in its
    # own dataset. Before that constraint existed this test passed while pointing at two
    # unrelated propositions — so it demonstrated repointing without demonstrating that the
    # pointer points at the right thing.
    fact_id = "urn:fact:stable"
    first = _fact_version(db, person, seat, fact_id=fact_id)
    second = _fact_version(db, person, seat, fact_id=fact_id)

    db.execute(
        text(
            "INSERT INTO published_facts (dataset_id, fact_id, publication_id, revision)"
            " VALUES (:d, :f, :p, 1)"
        ),
        {"d": DATASET, "f": fact_id, "p": first},
    )
    db.execute(
        text(
            "UPDATE published_facts SET publication_id = :p, revision = 2"
            " WHERE dataset_id = :d AND fact_id = :f"
        ),
        {"d": DATASET, "f": fact_id, "p": second},
    )
    assert (
        db.execute(
            text("SELECT publication_id FROM published_facts WHERE fact_id = :f"), {"f": fact_id}
        ).scalar()
        == second
    )


def test_a_derivation_may_be_invalidated_but_not_rewritten(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The third classification, and the tension that created it.

    SPEC §7.4 requires derivations to be INVALIDATED — so `eligible` must be writable.
    SPEC §7.2 requires an old graph edge to stay explainable by its ORIGINAL records —
    so the rule binding must not be. A fully mutable table would let `rule_version` be
    rewritten under a published `fact_versions.explanation` that cites it, which is a
    corrupted audit trail nothing would report.

    The rules are now REGISTERED first. This test used to insert `rule_id = 'R2'` with no
    registry row at all — which `fk_derivations_cites_a_registered_rule` (gov_os-m2y.6.6)
    now refuses, and `R2` additionally fails the registry's `^[a-z][a-z0-9_]*$` CHECK.
    Both were real defects in the fixture rather than in the test's claim: ADR-0009's own
    rule names are lowercase (`rules/r1…r4`).
    """
    _rule(db, "r2", "v1")
    _rule(db, "r2", "v2")
    _derivation(db, "d1", rule_id="r2", rule_version="v1")

    db.execute(text("UPDATE derivations SET eligible = false WHERE id = 'd1'"))
    assert db.execute(text("SELECT eligible FROM derivations WHERE id = 'd1'")).scalar() is False

    # `v2` IS registered, so the refusal below can only come from the immutability
    # trigger — not from the new foreign key. Without registering it, this test would pass
    # for the wrong reason and would stop testing immutability at all.
    #
    # The match was the bare word "immutable", and it had to be narrowed: there are now TWO
    # trigger functions whose messages contain it — `spine_derivation_identity_is_immutable`
    # and the generic `spine_frozen_columns_are_immutable` added for `rule_registry`. A
    # match that both satisfy passes when the WRONG guard fires, which is how an over-broad
    # refusal test stops distinguishing anything.
    with refuses("rule binding are immutable"):
        db.execute(text("UPDATE derivations SET rule_version = 'v2' WHERE id = 'd1'"))


def test_a_derivation_is_never_deleted(db: Connection, refuses: Callable[[str], Any]) -> None:
    _rule(db, "r2", "v1")
    _derivation(db, "d1", rule_id="r2", rule_version="v1")
    # Narrowed from "never deleted" for the same reason as above — the generic trigger says
    # "a row of <table> is never deleted", so the bare phrase no longer names one guard.
    with refuses("a derivation is never deleted"):
        db.execute(text("DELETE FROM derivations WHERE id = 'd1'"))


# ──────────────────────────────────────────────────────────────────────────────
# Identity integrity
# ──────────────────────────────────────────────────────────────────────────────


def test_an_entity_id_must_agree_with_its_type(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """A Seat URN cannot be stored in a row typed `organization`.

    Without the CHECK the two could disagree and every query trusting one would be wrong
    about the other — and because both values look plausible in isolation, nothing would
    surface it.
    """
    with refuses("type_segment_matches"):
        db.execute(
            text(
                "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
                " lifecycle_status) VALUES (:i, :d, 'organization', 'Mislabelled', 'active')"
            ),
            {"i": _urn(EntityType.SEAT, "attorney-general"), "d": DATASET},
        )


def test_a_url_cannot_be_stored_as_an_entity_id(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """ADR-0005's hard rule, enforced on WRITE as well as on read.

    `identifiers.parse()` refuses locators when reading; this refuses them when writing.
    Either alone leaves the other path open.
    """
    with refuses("six_segments|type_segment_matches"):
        db.execute(
            text(
                "INSERT INTO entities (id, dataset_id, entity_type, canonical_name,"
                " lifecycle_status) VALUES (:i, :d, 'seat', 'Via URL', 'active')"
            ),
            {"i": "https://catalyst.io/id/seat/us-federal/attorney-general", "d": DATASET},
        )


def test_seat_metadata_cannot_attach_to_a_non_seat(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """POSTGRES_PROJECTION.md §2's "constrained extension", proven constrained.

    The three-column foreign key is what does it. Without the redundant `entity_type` in
    the key, cardinality fields could be attached to an organisation — which has no
    occupants, so the exclusivity policy would be computed over nothing.
    """
    org = _entity(db, EntityType.ORGANIZATION, "department-of-justice")
    with refuses("fk_seats_parent_is_an_entity_typed_seat"):
        db.execute(
            text(
                "INSERT INTO seats (id, dataset_id, entity_type, cardinality,"
                " cardinality_openness, selection_method)"
                " VALUES (:i, :d, 'seat', 1, 'unknown', 'unknown')"
            ),
            {"i": org, "d": DATASET},
        )


def test_fixed_cardinality_requires_a_retrieved_basis(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """ADR-0016 §3: `fixed` means N is fixed AND the authority fixing it was retrieved.

    This CHECK is what keeps `fixed_basis_unretrieved` from being skipped. The Associate
    Justice seat is exactly that case — GOVMAN says the number "has been fixed at eight"
    but that is an edition's "currently", not 28 U.S.C. §1, which has not been retrieved
    (gov_os-e6r).
    """
    with refuses("fixed_cardinality_requires_a_retrieved_basis"):
        _seat(
            db, "associate-justice", cardinality=8, openness=CardinalityOpenness.FIXED, basis=None
        )

    # ...and the honest form stores fine.
    _seat(
        db,
        "associate-justice",
        cardinality=8,
        openness=CardinalityOpenness.FIXED_BASIS_UNRETRIEVED,
        basis=None,
    )


def test_an_assertion_cannot_be_both_entity_and_literal_valued(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """POSTGRES_PROJECTION.md §2: "exactly one of object_id / typed_literal_value".

    XOR rather than "at least one", because both being set leaves every reader choosing
    which to believe — and the two readers would choose differently.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    with refuses("exactly_one_of_object_or_literal"):
        _assertion(
            db,
            person,
            Predicate.OCCUPIES,
            seat,
            extra={"q": '{"capacity": "substantive"}'},
        ) and db.execute(
            text(
                "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
                " literal_value, temporal_kind, asserted_by, production_method, claim_kind)"
                " VALUES (:i, :d, :s, 'OCCUPIES', :o, 'also a literal', 'unknown', 't',"
                " 'human_entry', 'interpretation')"
            ),
            {"i": "urn:assertion:both", "d": DATASET, "s": person, "o": seat},
        )


def test_a_fact_id_cannot_embed_a_revision_or_a_date(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """POSTGRES_PROJECTION.md §2: a `fact_id` "does not contain an officeholder's display
    name, a model-run timestamp, or a graph's current revision."

    THE BEHAVIOURAL TEST, and the only kind that could have caught the real bug. The
    constraint was written `fact_id !~ ':rev[0-9]+'` and SQLAlchemy compiled it to
    `fact_id !~ 'NULL[0-9]+'`, so the deployed database rejected the literal "NULL42" and
    ACCEPTED `urn:fact:x:rev42`. Model and migration agreed on the wrong text, so
    `alembic check` saw no drift and a model-vs-migration comparison would have passed
    too. Only asserting the behaviour against a real database distinguishes the two.

    WHY IT MATTERS: a `fact_id` that moves when a revision moves makes every
    republication look like a NEW proposition. §7.2's whole point — that an old graph edge
    stays explainable by its original records while the canonical state advances — needs
    the proposition's identity to be stable across revisions. A revision baked into the
    id destroys that silently, because each republication simply appears as a different
    fact.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")

    def publish(fact_id: str) -> None:
        db.execute(
            text(
                "INSERT INTO fact_versions (publication_id, dataset_id, fact_id,"
                " subject_id, predicate, object_id, temporal_kind, valid_from, valid_to,"
                " publication_mode, revision, exclusivity_state,"
                " exclusivity_note)"
                " VALUES (:p, :d, :f, :s, 'OCCUPIES', :o, 'dated_interval', :vf, :vt,"
                " 'institutional', 1, :xs, :xn)"
            ),
            {
                "p": f"urn:publication:{uuid.uuid4()}",
                "d": DATASET,
                "f": fact_id,
                "s": person,
                "o": seat,
                "vf": date(2021, 1, 20),
                "vt": date(2025, 1, 20),
                "xs": ExclusivityState.NOT_EVALUATED.value,
                "xn": "test fixture",
            },
        )

    with refuses("fact_id_embeds_no_date_or_revision"):
        publish("urn:catalyst:gov-os:fact:us-federal:ag-occupancy:rev42")
    with refuses("fact_id_embeds_no_date_or_revision"):
        publish("urn:catalyst:gov-os:fact:us-federal:ag-occupancy-rev7")
    with refuses("fact_id_embeds_no_date_or_revision"):
        publish("urn:catalyst:gov-os:fact:us-federal:ag-occupancy:2026-10-06")

    # ...and no false positive on a real institution whose name contains "rev".
    publish("urn:catalyst:gov-os:fact:us-federal:internal-revenue-service-component")
    assert db.execute(text("SELECT count(*) FROM fact_versions")).scalar_one() == 1


# ──────────────────────────────────────────────────────────────────────────────
# Temporal integrity — ADR-0009 at the storage layer
# ──────────────────────────────────────────────────────────────────────────────


def test_an_open_ended_interval_must_state_why(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """ADR-0009's biconditional, in the database.

    An absent end with no reason is the collapsed nullable field the discriminator exists
    to prevent: a rule reading it has to choose between "still serving" and "we never
    looked", and the convenient choice publishes an officeholder nobody established.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    with refuses("temporal_shape_matches_its_kind"):
        _assertion(
            db, person, Predicate.OCCUPIES, seat, valid_from=date(2021, 1, 20), end_openness=None
        )


def test_a_known_end_cannot_also_carry_a_reason(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The contradiction in the other direction, equally refused."""
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    with refuses("temporal_shape_matches_its_kind"):
        _assertion(
            db,
            person,
            Predicate.OCCUPIES,
            seat,
            valid_from=date(2021, 1, 20),
            valid_to=date(2025, 1, 20),
            end_openness=EndOpenness.CONTINUES,
        )


def test_a_sentinel_date_is_refused(db: Connection, refuses: Callable[[str], Any]) -> None:
    """ADR-0009's open-interval trap, closed at the storage layer.

    `daterange(x, '9999-12-31') @> DATE '9999-12-30'` is true, so a sentinel makes every
    containment query derived from the row silently answer "current". The row cannot
    exist, so the query cannot be wrong.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    with refuses("no_sentinel_dates"):
        _assertion(
            db,
            person,
            Predicate.OCCUPIES,
            seat,
            valid_from=date(2021, 1, 20),
            valid_to=date(9999, 12, 31),
        )


def test_postgres_canonicalises_an_inclusive_upper_bound(db: Connection) -> None:
    """`daterange` is DISCRETE, so `[a,b]` is silently stored as `[a,b+1)`.

    This test exists because a CHECK constraint was written to forbid the inclusive form
    — `lower_inc(tenure) AND NOT upper_inc(tenure)` — and it was VACUOUS. PostgreSQL
    canonicalises on input, so the predicate is true for every possible row and the
    constraint could never fail. It was removed; this replaced it.

    The hazard is real but it is not a storage hazard: the upper bound GAINS A DAY. A
    tenure written `[2017-01-20,2021-01-20]` covers 2021-01-20, overlaps a successor
    starting that day, and trips the exclusion constraint on an ordinary succession. No
    constraint can catch it — the row is already normalised by the time one runs — so it
    belongs to the application boundary, and this pins the behaviour it must account for.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    _tenure(db, seat, person, "[2017-01-20,2021-01-20]", end_openness=None)

    stored = db.execute(
        text("SELECT tenure::text, upper(tenure) FROM published_tenures WHERE seat_id = :s"),
        {"s": seat},
    ).one()
    assert stored[0] == "[2017-01-20,2021-01-21)", (
        "PostgreSQL normalised the inclusive bound. If this ever changes, the day-shift "
        "hazard below changes with it."
    )
    assert stored[1] == date(2021, 1, 21), "the upper bound gained a day"


def test_the_day_shift_makes_an_ordinary_succession_collide(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The consequence of the canonicalisation above, demonstrated rather than asserted.

    Two tenures a human would describe as "served through 2021-01-20" and "took office
    2021-01-20" COLLIDE if the first is written with an inclusive upper bound — and the
    collision surfaces as an exclusion violation on a perfectly normal handover, which
    reads like a conflict in the data rather than a bug in the caller.

    `test_abutting_tenures_do_not_collide` is the same pair written correctly. The two
    together are the argument for the application never emitting `[]`.
    """
    seat = _seat(db, "attorney-general")
    outgoing = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    incoming = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")

    _tenure(db, seat, outgoing, "[2017-01-20,2021-01-20]", end_openness=None)
    with refuses("no_two_substantive_occupants_of_a_singular_seat"):
        _tenure(db, seat, incoming, "[2021-01-20,)")


def test_a_pointer_cannot_address_another_proposition(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """**The constraint `published_facts` had none of** (gov_os-ijv).

    A pointer naming fact A resolving to a `fact_versions` row for fact B would make SPEC
    §7.2's guarantee — "an old graph edge can still be explained by its original immutable
    records" — meaningless, because the records it resolves to would be about something else.

    The composite FK ties `(publication_id, dataset_id, fact_id)` together, so the pointer and
    the version must agree on both the proposition and the dataset. SPEC §17.3's Isolation
    row requires the second half: "Demo/federal PG and graph data cannot mix."
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")
    other_version = _fact_version(db, person, seat, fact_id="urn:fact:something-else")

    with refuses("fk_published_facts_version_of_the_same_fact"):
        db.execute(
            text(
                "INSERT INTO published_facts (dataset_id, fact_id, publication_id, revision)"
                " VALUES (:d, 'urn:fact:mine', :p, 1)"
            ),
            {"d": DATASET, "p": other_version},
        )


def test_a_decision_cannot_supersede_one_on_another_assertion(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """gov_os-bwo's second half. The FK targeted `id` alone, so a decision on assertion A
    could supersede a decision on assertion B — and B's reduction, which queries by
    `assertion_id`, would never see the override.

    The consequence is subtle and bad: B's standing set would keep including a decision
    somebody had already reversed, so B would stay published on a decision that no longer
    stands. Widening the FK to `(id, assertion_id)` makes it referentially impossible.
    """
    seat = _seat(db, "attorney-general")
    one = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    two = _entity(db, EntityType.PERSON, "bbbbbbbb-0000-4000-8000-000000000002")
    first = _assertion(db, one, Predicate.OCCUPIES, seat)
    second = _assertion(db, two, Predicate.OCCUPIES, seat)

    def decide(assertion_id: str, decision_id: str, supersedes: str | None) -> None:
        db.execute(
            text(
                "INSERT INTO review_decisions (id, dataset_id, assertion_id, decision,"
                " decision_actor_id, actor_kind, reason, recorded_at, revision,"
                " supersedes_decision_id, publication_mode)"
                " VALUES (:i, :d, :a, 'accept', 'a-human', 'human', 'because', :now, 1, :s,"
                " 'institutional')"
            ),
            {
                "i": decision_id,
                "d": DATASET,
                "a": assertion_id,
                "now": datetime.now(UTC),
                "s": supersedes,
            },
        )

    decide(first, "dec-1", None)
    with refuses("fk_review_decisions_supersedes_same_assertion"):
        decide(second, "dec-2", "dec-1")


def test_only_an_accept_may_carry_a_publication_mode(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """gov_os-9oz. The column was NOT NULL, so a `supersede` closing a tenure had to stamp an
    affirmative publication grant it does not make.

    Either value was wrong: `institutional` and a reducer reading the mode off the latest
    decision publishes a fact that decision had just ended; `review_only` and the same reducer
    drops a thirty-year sourced tenure from the institutional view. Nullable with a
    biconditional means the absence is now a stated fact rather than a forced lie.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion_id = _assertion(db, person, Predicate.OCCUPIES, seat)

    def decide(decision: str, mode: str | None, decision_id: str) -> None:
        db.execute(
            text(
                "INSERT INTO review_decisions (id, dataset_id, assertion_id, decision,"
                " decision_actor_id, actor_kind, reason, recorded_at, revision, publication_mode)"
                " VALUES (:i, :d, :a, :k, 'a-human', 'human', 'because', :now, 1, :m)"
            ),
            {
                "i": decision_id,
                "d": DATASET,
                "a": assertion_id,
                "k": decision,
                "m": mode,
                "now": datetime.now(UTC),
            },
        )

    decide("accept", "institutional", "d-ok")
    decide("supersede", None, "d-also-ok")
    with refuses("only_an_accept_grants_a_publication_mode"):
        decide("supersede", "institutional", "d-bad")
    with refuses("only_an_accept_grants_a_publication_mode"):
        decide("accept", None, "d-also-bad")


def test_only_heads_names_a_via_seat(db: Connection, refuses: Callable[[str], Any]) -> None:
    """gov_os-bz6's storage half, as a biconditional so neither side can drift.

    `fact_versions` is APPEND-ONLY, so a HEADS row published without its seat could never be
    corrected — only superseded, with every later fact_id for the same proposition differing
    from it. And a non-HEADS row carrying one would mean the column's meaning depended on
    which predicate you happened to be looking at.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")
    org = _entity(db, EntityType.ORGANIZATION, "department-of-justice")

    def publish(predicate: str, object_id: str, via_seat: str | None, fact: str) -> None:
        db.execute(
            text(
                "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
                " predicate, object_id, temporal_kind, valid_from, valid_to, publication_mode,"
                " revision, via_seat_id, exclusivity_state,"
                " exclusivity_note)"
                " VALUES (:p, :d, :f, :s, :pr, :o, 'dated_interval', :vf, :vt, 'institutional',"
                " 1, :vs, :xs, :xn)"
            ),
            {
                "p": f"urn:publication:{uuid.uuid4()}",
                "d": DATASET,
                "f": fact,
                "s": person,
                "pr": predicate,
                "o": object_id,
                "vf": date(2021, 1, 20),
                "vt": date(2025, 1, 20),
                "vs": via_seat,
                "xs": ExclusivityState.NOT_EVALUATED.value,
                "xn": "test fixture",
            },
        )

    publish("HEADS", org, seat, "urn:fact:heads-ok")
    publish("OCCUPIES", seat, None, "urn:fact:occupies-ok")
    with refuses("only_heads_names_a_via_seat"):
        publish("HEADS", org, None, "urn:fact:heads-no-seat")
    with refuses("only_heads_names_a_via_seat"):
        publish("OCCUPIES", seat, seat, "urn:fact:occupies-with-seat")


def test_an_empty_interval_is_refused(db: Connection, refuses: Callable[[str], Any]) -> None:
    """SQL:2011 requires a period's end to be strictly greater than its start; the CHECK was
    `>=` and admitted `[d, d)`.

    An empty interval is not "served for zero days", it is "nothing happened" — a fact that
    held at no moment. `domain/temporal.py` refuses it too, so a value the application cannot
    construct is also one the database will not store.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    with refuses("end_after_start"):
        _assertion(
            db,
            person,
            Predicate.OCCUPIES,
            seat,
            valid_from=date(2021, 1, 20),
            valid_to=date(2021, 1, 20),
        )


# ──────────────────────────────────────────────────────────────────────────────
# Withdrawal — SPEC §7.4, as an append plus a pointer DELETE
# ──────────────────────────────────────────────────────────────────────────────


def test_withdrawal_appends_a_terminal_version_and_deletes_the_pointer(db: Connection) -> None:
    """SPEC §7.4: "Withdraw a published fact only when no eligible support remains."

    The whole protocol, end to end: append a TERMINAL `fact_versions` row restating the
    proposition, then DELETE the `published_facts` pointer.

    **Deleting the pointer rather than repointing it is the load-bearing choice**, and the
    reason is a projector failure mode. POSTGRES_PROJECTION.md §2 has the projector read
    `published_facts` joined to `fact_versions`. Under REPOINTING, a projector that forgot
    a `WHERE NOT withdrawn` filter would DRAW the withdrawn edge — SPEC §7.4's "no
    unsupported HEADS edge may remain". With the pointer deleted, the same forgotten filter
    makes the row absent from the join, so the projector WITHHOLDS. Withholding is
    recoverable; asserting a withdrawn institutional fact is not.

    And the terminal version stays ADDRESSABLE by `publication_id`, which is what §7.2
    needs: an edge still sitting in a lagging Neo4j can be resolved to the record that
    ended it, rather than to nothing at all.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")
    fact_id = "urn:fact:ag-occupancy"

    live = _fact_version(db, person, seat, fact_id=fact_id)
    db.execute(
        text(
            "INSERT INTO published_facts (dataset_id, fact_id, publication_id, revision)"
            " VALUES (:d, :f, :p, 1)"
        ),
        {"d": DATASET, "f": fact_id, "p": live},
    )

    terminal = _withdraw(
        db, fact_id=fact_id, subject_id=person, object_id=seat, reason="premise retracted"
    )
    db.execute(
        text("DELETE FROM published_facts WHERE dataset_id = :d AND fact_id = :f"),
        {"d": DATASET, "f": fact_id},
    )

    assert (
        db.execute(
            text("SELECT count(*) FROM published_facts WHERE fact_id = :f"), {"f": fact_id}
        ).scalar()
        == 0
    ), "A projector reading published_facts must find nothing to draw."
    # BOTH versions survive — the original explanation and the record that ended it.
    rows = dict(
        db.execute(
            text("SELECT publication_id, withdrawn FROM fact_versions WHERE fact_id = :f"),
            {"f": fact_id},
        ).all()
    )
    assert rows == {live: False, terminal: True}
    assert (
        db.execute(
            text("SELECT withdrawal_reason FROM fact_versions WHERE publication_id = :p"),
            {"p": terminal},
        ).scalar()
        == "premise retracted"
    )


def test_a_withdrawn_version_cannot_claim_a_publication_mode(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The biconditional, both ways. `publication_mode` was NOT NULL, so withdrawal had no
    honest shape at all: a terminal version had to stamp an affirmative publication grant
    the withdrawal had just revoked.

    Either forced value was wrong in the same way `review_decisions.publication_mode` was
    (gov_os-9oz): `institutional` and a reducer reading the mode off the latest version
    republishes the fact BECAUSE it was withdrawn; `review_only` and the same reducer
    demotes a live one. `PublicationMode` has no non-publishing member and adding one
    "would mean inventing a vocabulary entry to paper over a nullability bug"
    (`models/claims.py`).

    So both halves are refused, and both are asserted — a one-way implication would admit
    a LIVE version with no mode, which a reducer reading the mode would drop silently.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")

    with refuses("only_a_live_version_has_a_publication_mode"):
        _withdraw(
            db,
            fact_id="urn:fact:withdrawn-and-published",
            subject_id=person,
            object_id=seat,
            publication_mode=PublicationMode.INSTITUTIONAL.value,
        )
    with refuses("only_a_live_version_has_a_publication_mode"):
        _withdraw(
            db,
            fact_id="urn:fact:live-with-no-mode",
            subject_id=person,
            object_id=seat,
            withdrawn=False,
            reason=None,
            publication_mode=None,
        )
    # ...and both honest shapes store.
    _withdraw(db, fact_id="urn:fact:terminal", subject_id=person, object_id=seat)
    _withdraw(
        db,
        fact_id="urn:fact:live",
        subject_id=person,
        object_id=seat,
        withdrawn=False,
        reason=None,
        publication_mode=PublicationMode.INSTITUTIONAL.value,
    )


def test_a_withdrawal_must_state_a_non_empty_reason(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """ADR-0009's discriminator pattern on the withdrawal: the absence of a publication
    carries its own reason.

    Three dishonest shapes, each refused by a SEPARATELY NAMED constraint so the message
    says which half failed:

    * withdrawn with no reason — "withdrawn, but we did not record why", which is the
      collapsed nullable field the pattern exists to forbid.
    * a reason with no withdrawal — a row that explains an event that did not happen.
    * an EMPTY reason, which satisfies `IS NOT NULL` and records nothing. Without the
      length CHECK this would be a structurally valid withdrawal with no stated cause,
      exactly the hole `review_decisions.a_decision_states_its_reason` closes.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")

    with refuses("a_withdrawal_states_its_reason"):
        _withdraw(db, fact_id="urn:fact:no-reason", subject_id=person, object_id=seat, reason=None)
    with refuses("a_withdrawal_states_its_reason"):
        _withdraw(
            db,
            fact_id="urn:fact:reason-no-withdrawal",
            subject_id=person,
            object_id=seat,
            withdrawn=False,
            reason="but nothing was withdrawn",
            publication_mode=PublicationMode.INSTITUTIONAL.value,
        )
    with refuses("a_withdrawal_reason_is_not_empty"):
        _withdraw(db, fact_id="urn:fact:empty-reason", subject_id=person, object_id=seat, reason="")


def test_a_terminal_version_still_satisfies_every_other_constraint(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """A withdrawal must RESTATE the proposition, not blank it — and that is enforced by
    constraints that already existed rather than being a convention.

    Withdrawal of a HEADS fact is the sharpest case: `only_heads_names_a_via_seat` is a
    biconditional, so a terminal HEADS row that dropped `via_seat_id` "because it is being
    withdrawn anyway" is refused. The surviving record would otherwise no longer say
    through WHICH office the leadership ran, which is the question R2's output signature
    exists to answer — and `fact_versions` is append-only, so it could never be corrected.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")
    org = _entity(db, EntityType.ORGANIZATION, "department-of-justice")

    def withdraw_heads(via_seat: str | None, fact: str) -> None:
        db.execute(
            text(
                "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
                " predicate, object_id, temporal_kind, valid_from, valid_to,"
                " publication_mode, revision, via_seat_id, withdrawn, withdrawal_reason, exclusivity_state,"
                " exclusivity_note)"
                " VALUES (:p, :d, :f, :s, 'HEADS', :o, 'dated_interval', :vf, :vt, NULL, 2,"
                " :vs, true, 'no eligible support remains', :xs, :xn)"
            ),
            {
                "p": f"urn:publication:{uuid.uuid4()}",
                "d": DATASET,
                "f": fact,
                "s": person,
                "o": org,
                "vf": date(2021, 1, 20),
                "vt": date(2025, 1, 20),
                "vs": via_seat,
                "xs": ExclusivityState.NOT_EVALUATED.value,
                "xn": "test fixture",
            },
        )

    with refuses("only_heads_names_a_via_seat"):
        withdraw_heads(None, "urn:fact:heads-withdrawn-without-its-seat")
    withdraw_heads(seat, "urn:fact:heads-withdrawn")

    # The temporal shape is equally non-negotiable: `ELSE false` means a terminal row
    # cannot escape by declaring an unrecognised kind, and `dated_interval` still needs its
    # openness biconditionals satisfied.
    with refuses("temporal_shape_matches_its_kind"):
        db.execute(
            text(
                "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
                " predicate, object_id, temporal_kind, valid_from, valid_to,"
                " publication_mode, revision, withdrawn, withdrawal_reason, exclusivity_state,"
                " exclusivity_note)"
                " VALUES (:p, :d, 'urn:fact:shapeless', :s, 'OCCUPIES', :o,"
                " 'dated_interval', :vf, NULL, NULL, 2, true, 'retracted', :xs, :xn)"
            ),
            {
                "p": f"urn:publication:{uuid.uuid4()}",
                "d": DATASET,
                "s": person,
                "o": seat,
                "vf": date(2021, 1, 20),
                "xs": ExclusivityState.NOT_EVALUATED.value,
                "xn": "test fixture",
            },
        )


def test_a_terminal_version_cannot_be_edited_or_deleted(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """`fact_versions` is in APPEND_ONLY_TABLES, and withdrawal does not change that.

    Asserted because withdrawal is the first operation that makes an UPDATE here LOOK
    reasonable — "just set withdrawn = true on the existing row" is the obvious shortcut,
    and it would destroy §7.2's guarantee that an old graph edge stays explainable by its
    ORIGINAL records: the explanation the edge cites would silently become a withdrawal
    notice.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    seat = _seat(db, "attorney-general")
    live = _fact_version(db, person, seat, fact_id="urn:fact:ag-occupancy")

    with refuses("append-only"):
        db.execute(
            text(
                "UPDATE fact_versions SET withdrawn = true,"
                " withdrawal_reason = 'shortcut', publication_mode = NULL"
                " WHERE publication_id = :p"
            ),
            {"p": live},
        )
    with refuses("append-only"):
        db.execute(text("DELETE FROM fact_versions WHERE publication_id = :p"), {"p": live})


# ──────────────────────────────────────────────────────────────────────────────
# rule_registry — ADR-0009's Verification outcome (gov_os-m2y.6.6)
# ──────────────────────────────────────────────────────────────────────────────


def test_a_derivation_citing_an_unregistered_rule_is_refused(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """ADR-0009's Verification outcome: rules are "registered in a `rule_registry` table,
    with `rule_name`/`rule_version` as foreign keys on `derivations`".

    B4 built `rule_id` and `rule_version` as free Text and never built the thing they
    point at, so a derivation could cite a rule that never existed — and
    `fact_versions.explanation` snapshots that rule version, making §7.2's "an old graph
    edge can still be explained by its ORIGINAL records" resolve to NOTHING. The
    explanation looked complete and pointed nowhere. That is the silent failure the FK
    converts into a refused write.
    """
    with refuses("fk_derivations_cites_a_registered_rule"):
        _derivation(db, "d-unregistered", rule_id="r9", rule_version="v1")

    # The VERSION matters, not just the rule: citing v2 of a rule only registered at v1
    # is the same corruption with a subtler cause.
    _rule(db, "r2", "v1")
    with refuses("fk_derivations_cites_a_registered_rule"):
        _derivation(db, "d-wrong-version", rule_id="r2", rule_version="v2")

    _derivation(db, "d-ok", rule_id="r2", rule_version="v1")
    assert db.execute(text("SELECT count(*) FROM derivations")).scalar() == 1


def test_a_registered_rule_belongs_to_one_dataset(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """SPEC §17.3's Isolation row: "Demo/federal PG and graph data cannot mix."

    The FK is composite on `dataset_id`, so a rule registered in one dataset is not citable
    from another. A single-column FK on `(rule_id, rule_version)` would have let a
    `demo`-registered rule explain a `federal` derivation, and the digest check would
    happily pass — the artifact is the same file.
    """
    other = "other-dataset"
    db.execute(
        text(
            "INSERT INTO dataset_state (dataset_id, dataset_epoch, configuration_digest)"
            " VALUES (:d, :e, 'test')"
        ),
        {"d": other, "e": "00000000-0000-4000-8000-000000000002"},
    )
    db.execute(
        text(
            "INSERT INTO rule_registry (dataset_id, rule_id, rule_version, artifact_digest,"
            " note) VALUES (:d, 'r2', 'v1', :g, 'elsewhere')"
        ),
        {"d": other, "g": "0" * 64},
    )
    with refuses("fk_derivations_cites_a_registered_rule"):
        _derivation(db, "d-cross-dataset", rule_id="r2", rule_version="v1")


def test_an_artifact_digest_cannot_be_updated(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """**Without this the digest check is theatre.** gov_os-m2y.6.6.

    If `rule_registry` were MUTABLE, `UPDATE rule_registry SET artifact_digest = ...`
    would be legal, and the loader would then verify an artifact file against a number
    somebody had just changed to match it — a check that ALWAYS PASSES, which is worse
    than no check because it reports success. It is the same corruption
    `spine_derivation_identity_is_immutable` exists to prevent one table over.

    `active` and `activated_at` ARE writable, and that is asserted in the same test: a
    trigger that froze them would make activation impossible, so "refuses the digest" and
    "permits activation" are two halves of one claim. A blanket append-only trigger would
    pass the first assertion and fail the second.
    """
    _rule(db, "r2", "v1", digest="a" * 64)

    with refuses("artifact_digest is frozen"):
        db.execute(
            text(
                "UPDATE rule_registry SET artifact_digest = :g"
                " WHERE dataset_id = :d AND rule_id = 'r2' AND rule_version = 'v1'"
            ),
            {"g": "b" * 64, "d": DATASET},
        )

    # Activation is the one legitimate state change.
    db.execute(
        text(
            "UPDATE rule_registry SET active = true, activated_at = :now"
            " WHERE dataset_id = :d AND rule_id = 'r2' AND rule_version = 'v1'"
        ),
        {"now": datetime.now(UTC), "d": DATASET},
    )
    assert (
        db.execute(text("SELECT active FROM rule_registry WHERE rule_id = 'r2'")).scalar() is True
    )
    assert (
        db.execute(text("SELECT artifact_digest FROM rule_registry WHERE rule_id = 'r2'")).scalar()
        == "a" * 64
    )


def test_a_registered_rule_identity_is_frozen_and_the_row_is_never_deleted(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The rest of the frozen set, and the DELETE refusal.

    `rule_id` / `rule_version` identify the ARTIFACT FILE the loader resolves, so a
    rewritable key would repoint a registered rule at a DIFFERENT file without changing
    its digest — the digest would then be checked against the wrong artifact entirely.
    `registered_at` is frozen because it is the audit timestamp; a rewritable one lets a
    registration be backdated under derivations that already cite it.

    DELETE is refused because `derivations` cites these rows: deleting one would be
    blocked by the FK for existing derivations, but for a rule with none it would silently
    erase the record that a version ever existed — and a `fact_versions.explanation`
    naming it would then resolve to nothing.
    """
    _rule(db, "r2", "v1")

    for column, value in (("rule_id", "'r3'"), ("rule_version", "'v2'")):
        with refuses(f"{column} is frozen"):
            db.execute(
                text(
                    f"UPDATE rule_registry SET {column} = {value}"
                    " WHERE dataset_id = :d AND rule_id = 'r2' AND rule_version = 'v1'"
                ),
                {"d": DATASET},
            )
    with refuses("registered_at is frozen"):
        db.execute(
            text(
                "UPDATE rule_registry SET registered_at = :then"
                " WHERE dataset_id = :d AND rule_id = 'r2' AND rule_version = 'v1'"
            ),
            {"then": datetime(2000, 1, 1, tzinfo=UTC), "d": DATASET},
        )
    with refuses("rule_registry is never deleted"):
        db.execute(
            text("DELETE FROM rule_registry WHERE dataset_id = :d AND rule_id = 'r2'"),
            {"d": DATASET},
        )

    # `note` is NOT frozen and NOT asserted as frozen — it carries no identity and nothing
    # resolves through it. Stated so the omission reads as a decision rather than a gap.
    db.execute(
        text(
            "UPDATE rule_registry SET note = 'corrected' WHERE dataset_id = :d"
            " AND rule_id = 'r2' AND rule_version = 'v1'"
        ),
        {"d": DATASET},
    )


@pytest.mark.parametrize(
    "rule_id",
    [
        "../r2",  # path traversal — fails only because the pattern is anchored with ^
        "r2/x",  # a separator — fails only because the pattern is anchored with $
        "r2.v1",  # a dot, which would collide with the loader's own filename separator
        "R2",  # uppercase; ADR-0009's rule names are lowercase
        "2r",  # must start with a letter, so a bare number cannot name a rule
        "",  # empty, which would resolve to `.v1.sql`
    ],
)
def test_a_rule_id_that_could_escape_the_artifacts_directory_is_refused(
    db: Connection, refuses: Callable[[str], Any], rule_id: str
) -> None:
    """The loader resolves `{rule_id}.{rule_version}.sql` inside its own artifacts
    directory, and there is DELIBERATELY NO PATH COLUMN — a database row must never be
    able to direct a filesystem read (SPEC §17.3's security regression: no arbitrary-SQL
    path may exist).

    The pattern is what makes traversal UNREPRESENTABLE rather than merely refused at read
    time. Each case above pins a different single-character mutation of
    `^[a-z][a-z0-9_]*$`:

    * `../r2` passes if `^` is deleted — PostgreSQL's `~` is a SEARCH, not a match, so an
      unanchored pattern matches the `r2` inside it.
    * `r2/x` passes if `$` is deleted, for the same reason at the other end.

    Those two are the whole reason this is a parametrised list rather than one case.
    """
    with refuses("rule_id_is_a_bare_identifier"):
        _rule(db, rule_id, "v1")


@pytest.mark.parametrize("rule_version", ["v1/x", "xv1", "v1.2", "v", "1", "V1"])
def test_a_rule_version_that_is_not_a_bare_version_is_refused(
    db: Connection, refuses: Callable[[str], Any], rule_version: str
) -> None:
    """The second half of the filename, under the same rule. `v1/x` catches a deleted `$`
    and `xv1` catches a deleted `^`; `v` and `1` catch a `+` weakened to `*` or the `v`
    prefix being dropped.
    """
    with refuses("rule_version_is_a_bare_version"):
        _rule(db, "r2", rule_version)


def test_a_rule_digest_must_be_lowercase_sha256(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """Same spelling as `evidence_records.content_sha256` and
    `command_receipts.payload_hash`, so a digest comparison anywhere in the system is a
    plain string equality and no caller has to decide about case.

    An uppercase digest is the dangerous one: it is a VALID sha256 of the right artifact
    that compares unequal to `hashlib.sha256(...).hexdigest()`, so the loader would reject
    a correct file and report a tampered artifact.
    """
    with refuses("artifact_digest_is_lowercase_sha256"):
        _rule(db, "r2", "v1", digest="A" * 64)
    with refuses("artifact_digest_is_lowercase_sha256"):
        _rule(db, "r3", "v1", digest="abc")
    _rule(db, "r4", "v1", digest="f" * 64)


def test_at_most_one_version_of_a_rule_is_active(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """Mirrors `uq_configuration_versions_one_active_per_kind`, and for the same reason:
    two simultaneously active versions of one rule make "which rule produced this
    derivation" answerable two ways, and the divergence surfaces as nondeterministic
    derivation output rather than as an error.

    A PARTIAL unique index, so INACTIVE versions accumulate freely — which they must, or
    an old version could not be retained for the derivations that still cite it (SPEC
    §7.2).
    """
    _rule(db, "r2", "v1", active=True)
    with refuses("uq_rule_registry_one_active_per_rule"):
        _rule(db, "r2", "v2", active=True)

    # Inactive versions of the SAME rule: unlimited.
    _rule(db, "r2", "v3", active=False)
    _rule(db, "r2", "v4", active=False)
    # A different rule may have its own active version.
    _rule(db, "r1", "v1", active=True)
    assert db.execute(text("SELECT count(*) FROM rule_registry WHERE active")).scalar() == 2


def test_an_active_rule_records_when_it_was_activated(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """`active = false OR activated_at IS NOT NULL`, identical in form and reason to
    `configuration_versions.active_implies_a_date`. An active rule with no activation
    timestamp makes "which rule was in force when this derivation ran" unanswerable.
    """
    with refuses("active_implies_a_date"):
        db.execute(
            text(
                "INSERT INTO rule_registry (dataset_id, rule_id, rule_version,"
                " artifact_digest, active, note) VALUES (:d, 'r2', 'v1', :g, true, 'x')"
            ),
            {"d": DATASET, "g": "0" * 64},
        )


def test_a_registration_states_a_non_empty_note(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """Non-empty, matching `review_decisions.a_decision_states_its_reason`. `IS NOT NULL`
    alone admits `''`, which is a registration with no stated reason wearing the shape of
    one — and registering a rule changes what the derivation layer will execute.
    """
    with refuses("a_registration_states_its_note"):
        _rule(db, "r2", "v1", note="")


def test_a_rule_cannot_be_registered_for_an_unknown_dataset(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """The dataset FK. Without it a rule could be registered against a dataset that was
    never initialised, and the derivations citing it would be unreachable from any
    `dataset_state` the command boundary locks.
    """
    with refuses("fk_rule_registry_dataset"):
        db.execute(
            text(
                "INSERT INTO rule_registry (dataset_id, rule_id, rule_version,"
                " artifact_digest, note) VALUES ('no-such-dataset', 'r2', 'v1', :g, 'x')"
            ),
            {"g": "0" * 64},
        )


# ──────────────────────────────────────────────────────────────────────────────
# Acceptance policy — SPEC §5.4
# ──────────────────────────────────────────────────────────────────────────────


def test_machine_acceptance_requires_a_registered_policy_and_checks(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """SPEC §5.4: "Machine acceptance requires a registered policy-service identity,
    policy/version, and recorded checks."

    The attack this closes is named in the spec: "A submitter cannot assign itself
    privileged acceptance by adding a field to its payload." Claiming
    `actor_kind = 'policy_service'` without a policy, a version and recorded checks is
    exactly that claim, and the database refuses it.
    """
    seat = _seat(db, "attorney-general")
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-000000000001")
    assertion_id = _assertion(db, person, Predicate.OCCUPIES, seat)

    def insert(**overrides: Any) -> None:
        params: dict[str, Any] = {
            "i": f"urn:decision:{uuid.uuid4()}",
            "d": DATASET,
            "a": assertion_id,
            "k": ActorKind.POLICY_SERVICE.value,
            "pid": None,
            "pv": None,
            "c": "[]",
        }
        params.update(overrides)
        db.execute(
            text(
                "INSERT INTO review_decisions (id, dataset_id, assertion_id, decision,"
                " decision_actor_id, actor_kind, reason, recorded_at, revision, policy_id,"
                " policy_version, checks, publication_mode)"
                f" VALUES (:i, :d, :a, '{DecisionKind.ACCEPT.value}', 'svc', :k,"
                " 'auto-accepted', :now, 1, :pid, :pv, CAST(:c AS jsonb),"
                f" '{PublicationMode.INSTITUTIONAL.value}')"
            ),
            {**params, "now": datetime.now(UTC)},
        )

    with refuses("machine_acceptance_needs_policy_and_checks"):
        insert()

    # A HUMAN decision needs no policy — §5.4 identifies the human principal instead.
    insert(k=ActorKind.HUMAN.value)
    # ...and a policy service with all three recorded is accepted.
    insert(pid="seed-policy", pv="v1", c='[{"check": "source_suitability", "passed": true}]')


# ──────────────────────────────────────────────────────────────────────────────
# Source-record versioning
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unversioned_source_record_cannot_be_stored_twice(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """SPEC §10.1 requires "unique source-record versions", and NULLS NOT DISTINCT is
    what makes that true for sources with no version concept.

    Under PostgreSQL's DEFAULT (NULLS DISTINCT) two NULL `source_version` rows do not
    conflict, so the same unversioned record could be inserted unboundedly often —
    precisely the duplicate observation SPEC §9.1 says retries must not create.
    """
    source = _entity(db, EntityType.SOURCE_SYSTEM, "congress-gov")

    def insert() -> None:
        db.execute(
            text(
                "INSERT INTO evidence_records (id, dataset_id, source_system_id,"
                " source_record_id, source_kind, retrieved_at)"
                f" VALUES (:i, :d, :s, 'bill/hr/1', '{SourceKind.OFFICIAL_API.value}', :now)"
            ),
            {
                "i": f"urn:evidence:{uuid.uuid4()}",
                "d": DATASET,
                "s": source,
                "now": datetime.now(UTC),
            },
        )

    insert()
    with refuses("uq_evidence_records_source_record_version"):
        insert()


def test_an_artifact_ref_must_be_content_addressed(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """ADR-0013's stone addressing: `eco://sha256/<hex>`.

    A path or an https URL here would make the artifact's identity depend on where it
    currently happens to live, which is the opposite of what a content-addressed archive
    is for.
    """
    source = _entity(db, EntityType.SOURCE_SYSTEM, "congress-gov")
    with refuses("artifact_ref_is_content_addressed"):
        db.execute(
            text(
                "INSERT INTO evidence_records (id, dataset_id, source_system_id,"
                " source_record_id, source_kind, retrieved_at, artifact_ref)"
                f" VALUES (:i, :d, :s, 'x', '{SourceKind.OFFICIAL_API.value}', :now,"
                " 'https://example.test/blob')"
            ),
            {
                "i": f"urn:evidence:{uuid.uuid4()}",
                "d": DATASET,
                "s": source,
                "now": datetime.now(UTC),
            },
        )


# ──────────────────────────────────────────────────────────────────────────────
# The change feed
# ──────────────────────────────────────────────────────────────────────────────


def test_only_spine_namespaced_events_enter_the_feed(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """ADR-0014 keeps three event kinds in separate namespaces.

    An iron-layer representation DIFFERENCE is not a domain event — "the roster changed"
    rendering as "the member left" is exactly what collapsing them produced. The prefix
    CHECK is what keeps an ingestion-layer name out of the spine's feed.
    """
    with refuses("versioned_spine_event"):
        db.execute(
            text(
                "INSERT INTO domain_events (event_id, dataset_id, dataset_epoch, revision,"
                " event_index, event_type, envelope)"
                " VALUES ('e1', :d, :e, 1, 0, 'congress.roster.diff.v1', '{}'::jsonb)"
            ),
            {"d": DATASET, "e": EPOCH},
        )


def test_the_feed_order_is_unique_per_epoch(db: Connection, refuses: Callable[[str], Any]) -> None:
    """POSTGRES_PROJECTION.md §2: UNIQUE (dataset_id, dataset_epoch, revision, event_index).

    The feed's contract IS its order; two events at the same position would make
    "consumers must not skip intervening domain events" unverifiable.
    """

    def insert(event_id: str) -> None:
        db.execute(
            text(
                "INSERT INTO domain_events (event_id, dataset_id, dataset_epoch, revision,"
                " event_index, event_type, envelope)"
                " VALUES (:i, :d, :e, 1, 0, 'spine.seed.applied.v1', '{}'::jsonb)"
            ),
            {"i": event_id, "d": DATASET, "e": EPOCH},
        )

    insert("e1")
    with refuses("uq_domain_events_feed_order"):
        insert("e2")


def test_a_no_op_receipt_allocates_no_revision(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """SPEC §9.2 step 5: allocate a revision "for an actual authoritative mutation".

    An identical seed replay "must not create duplicate domain facts/events or an
    unnecessary authoritative revision" (POSTGRES_PROJECTION.md §3). A `no_op` receipt
    carrying a revision would mean every replay burned one.
    """
    with refuses("committed_implies_revision"):
        db.execute(
            text(
                "INSERT INTO command_receipts (dataset_id, dataset_epoch, command_id,"
                " payload_hash, actor_id, commit_state, committed_revision, response)"
                " VALUES (:d, :e, 'c1', :h, 'tester', 'no_op', 7, '{}'::jsonb)"
            ),
            {"d": DATASET, "e": EPOCH, "h": "0" * 64},
        )


def test_an_empty_tenure_range_is_refused(db: Connection, refuses) -> None:
    """THE EMPTY RANGE BYPASSED EVERY OTHER CONSTRAINT ON THIS TABLE.

    Measured before `a_published_tenure_covers_at_least_one_day` existed: three
    substantive, `exclusivity_enforced` occupants of ONE cardinality-1 seat inserted
    cleanly, refused by nothing. Three independent documented behaviours combine:

    - `lower_inf`/`upper_inf` return false for an empty range, so
      `a_published_tenure_has_a_known_start` passes and `an_open_tenure_states_why`
      degenerates to `false = false`;
    - `upper()` is NULL for an empty range, so `no_sentinel_upper_bound` evaluates to NULL
      and PostgreSQL satisfies a CHECK on NULL as readily as on true;
    - `&&` is false for an empty range against every range INCLUDING ITSELF, so the
      exclusion index never sees a conflict.

    Reachable from ordinary data rather than crafted: a tenure recorded as starting and
    ending on the same day is `[d, d)`, empty in half-open form. So a one-day appointment
    escaped occupancy exclusivity entirely.
    """
    seat = _seat(db, "empty-range-seat", cardinality=1)
    person = _entity(db, EntityType.PERSON, "empty-range-person")
    with refuses("a_published_tenure_covers_at_least_one_day"):
        _tenure(db, seat, person, "[2020-01-01,2020-01-01)")


def test_the_literal_empty_daterange_is_refused(db: Connection, refuses) -> None:
    """The same hole reached by its other spelling.

    `[d, d)` and `'empty'::daterange` are the SAME stored value, but a reader checking the
    fix would naturally write only the first. Both are pinned so the constraint cannot be
    narrowed to a start/end comparison that misses the literal form.
    """
    seat = _seat(db, "literal-empty-seat", cardinality=1)
    person = _entity(db, EntityType.PERSON, "literal-empty-person")
    with refuses("a_published_tenure_covers_at_least_one_day"):
        _tenure(db, seat, person, "empty")


def test_a_genuine_one_day_tenure_is_still_accepted(db: Connection) -> None:
    """THE CONTROL, and it is not optional.

    Without it the two tests above are satisfied by a constraint that refuses every
    tenure, which would be a far worse defect than the one being fixed — and it would pass
    both of them. A single-day appointment is a real institutional state (an acting
    official for one day), and in half-open form it is `[d, d+1)`, which must store.
    """
    seat = _seat(db, "one-day-seat", cardinality=1)
    person = _entity(db, EntityType.PERSON, "one-day-person")
    _tenure(db, seat, person, "[2020-01-01,2020-01-02)")
    stored = db.execute(
        text("SELECT tenure::text FROM published_tenures WHERE seat_id = :s"), {"s": seat}
    ).scalar_one()
    assert stored == "[2020-01-01,2020-01-02)", stored


# ──────────────────────────────────────────────────────────────────────────────
# Exclusivity state — "nobody looked" must be sayable, and must say why
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unevaluated_exclusivity_must_state_why(db: Connection, refuses) -> None:
    """`not_evaluated` with no note is the state a reader cannot act on.

    The whole reason this column exists is that "published and silently unchecked" is
    indistinguishable from "published and verified". A `not_evaluated` row with no reason
    re-creates that problem one level down: it says a check did not happen without saying which
    check or why, so nobody can tell an unrepresentable tenure from a seat whose cardinality is
    unsourced from a bug.

    Note the server default is `not_evaluated` precisely so a writer who forgets lands on the
    HONEST value — and this constraint then forces them to explain it.
    """
    person = _entity(db, EntityType.PERSON, "xs-no-note-person")
    seat = _seat(db, "xs-no-note-seat")
    with refuses("an_unevaluated_exclusivity_states_why"):
        _fact_version(
            db,
            person,
            seat,
            exclusivity_state=ExclusivityState.NOT_EVALUATED,
            exclusivity_note=None,
        )


def test_an_enforced_exclusivity_must_not_carry_a_reason(db: Connection, refuses) -> None:
    """The OTHER half of the biconditional, and it is not symmetry for its own sake.

    A note alongside `enforced_by_database` is a contradiction: the check ran, so there is no
    reason for it not having run. Permitting it would let a row claim enforcement AND carry an
    excuse, and a reader would have no way to know which half to believe. Same shape as
    `an_open_tenure_states_why` — a reason beside a known value is as wrong as a missing value
    with no reason.
    """
    person = _entity(db, EntityType.PERSON, "xs-note-person")
    seat = _seat(db, "xs-note-seat")
    with refuses("an_unevaluated_exclusivity_states_why"):
        _fact_version(
            db,
            person,
            seat,
            exclusivity_state=ExclusivityState.ENFORCED_BY_DATABASE,
            exclusivity_note="this should not be here",
        )


def test_an_empty_exclusivity_note_is_refused(db: Connection, refuses) -> None:
    """An empty string satisfies `IS NOT NULL` and explains nothing.

    Without this, the biconditional above is satisfiable by `""` — which is the cheapest way to
    silence a constraint that exists to force an explanation.
    """
    person = _entity(db, EntityType.PERSON, "xs-empty-person")
    seat = _seat(db, "xs-empty-seat")
    with refuses("an_exclusivity_note_is_not_empty"):
        _fact_version(
            db,
            person,
            seat,
            exclusivity_state=ExclusivityState.NOT_EVALUATED,
            exclusivity_note="",
        )


@pytest.mark.parametrize(
    ("state", "note"),
    [
        (ExclusivityState.ENFORCED_BY_DATABASE, None),
        (ExclusivityState.ENFORCED_BY_APPLICATION, None),
        (ExclusivityState.NOT_EVALUATED, "no representable tenure row: unknown start"),
        (ExclusivityState.NOT_EVALUATED, "seat cardinality is unsourced"),
    ],
    ids=["db", "application", "unknown-start", "cardinality-unsourced"],
)
def test_every_honest_exclusivity_shape_stores(
    db: Connection, state: ExclusivityState, note: str | None
) -> None:
    """THE CONTROL, and without it the three refusal tests above are satisfied by a constraint
    that refuses everything.

    All four rows are shapes the system must be able to record: the two enforced states with no
    excuse, and the two real not-evaluated reasons — an unknown start (no representable tenure
    row) and an unsourced seat cardinality (no derivable conflict against an unknown N).
    """
    person = _entity(db, EntityType.PERSON, f"xs-ok-{state.value}-{len(note or '')}")
    seat = _seat(db, f"xs-ok-seat-{state.value}-{len(note or '')}")
    publication_id = _fact_version(db, person, seat, exclusivity_state=state, exclusivity_note=note)
    stored = db.execute(
        text(
            "SELECT exclusivity_state, exclusivity_note FROM fact_versions"
            " WHERE publication_id = :p"
        ),
        {"p": publication_id},
    ).one()
    assert stored[0] == state.value
    assert stored[1] == note


def test_an_unknown_exclusivity_state_is_refused(db: Connection, refuses) -> None:
    """The vocabulary is closed, and the CHECK is generated from the enum.

    A free-text state would let a writer invent `"probably_fine"`, which is exactly the
    three-valued honesty this column exists to protect being dissolved by a fourth value nobody
    reviewed.
    """
    person = _entity(db, EntityType.PERSON, "xs-bogus-person")
    seat = _seat(db, "xs-bogus-seat")
    with refuses("exclusivity_state_enum"):
        db.execute(
            text(
                "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
                " predicate, object_id, temporal_kind, valid_from, valid_to,"
                " publication_mode, revision, exclusivity_state)"
                " VALUES (:p, :d, :f, :s, 'OCCUPIES', :o, 'dated_interval', :vf, :vt,"
                " 'institutional', 1, 'probably_fine')"
            ),
            {
                "p": f"urn:publication:{uuid.uuid4()}",
                "d": DATASET,
                "f": f"urn:fact:{uuid.uuid4()}",
                "s": person,
                "o": seat,
                "vf": date(2021, 1, 20),
                "vt": date(2025, 1, 20),
            },
        )


# ──────────────────────────────────────────────────────────────────────────────
# publication_findings — the durable home for what a pass concluded
# ──────────────────────────────────────────────────────────────────────────────


def _assertion_for_finding(db: Connection, slug: str) -> str:
    """A minimal stored assertion a finding can point at."""
    subject = _entity(db, EntityType.PERSON, f"{slug}-person")
    seat = _seat(db, f"{slug}-seat")
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, object_id,"
            " temporal_kind, valid_from, valid_to, end_openness, asserted_by,"
            " production_method, claim_kind, qualifiers)"
            " VALUES (:i, :d, :s, 'OCCUPIES', :o, 'dated_interval', :vf, :vt, NULL,"
            " 'test', 'human_entry', 'institutional_event', '{}')"
        ),
        {
            "i": assertion_id,
            "d": DATASET,
            "s": subject,
            "o": seat,
            "vf": date(2021, 1, 20),
            "vt": date(2025, 1, 20),
        },
    )
    return assertion_id


def _finding(db: Connection, assertion_id: str, **overrides: object) -> str:
    finding_id = overrides.pop("finding_id", f"urn:finding:{uuid.uuid4()}")
    params: dict[str, object] = {
        "d": DATASET,
        "f": finding_id,
        "k": "ambiguous_decisions",
        "a": assertion_id,
        "detail": "a standing accept coexists with a reject",
        "first": 1,
        "last": 1,
    }
    params.update(overrides)
    db.execute(
        text(
            "INSERT INTO publication_findings (dataset_id, finding_id, kind, assertion_id,"
            " detail, first_seen_revision, last_seen_revision)"
            " VALUES (:d, :f, :k, :a, :detail, :first, :last)"
        ),
        params,
    )
    return str(finding_id)


def test_a_finding_stores_and_reads_back(db: Connection) -> None:
    """THE CONTROL for the refusal tests below, and the baseline shape.

    Without it, a constraint that refused every finding would satisfy all four refusals and the
    queue would be permanently empty — which is the silent-finding failure one level up from the
    one this table exists to prevent.
    """
    assertion_id = _assertion_for_finding(db, "finding-ok")
    finding_id = _finding(db, assertion_id)
    stored = db.execute(
        text(
            "SELECT kind, assertion_id, detail, first_seen_revision, last_seen_revision"
            " FROM publication_findings WHERE dataset_id = :d AND finding_id = :f"
        ),
        {"d": DATASET, "f": finding_id},
    ).one()
    assert stored[0] == "ambiguous_decisions"
    assert stored[1] == assertion_id
    assert stored[2]


def test_a_finding_cannot_name_an_assertion_from_another_dataset(db: Connection, refuses) -> None:
    """The composite foreign key, and the reason it is composite.

    A single-column FK on `assertion_id` would let a finding in `demo` point at an assertion in
    `federal`. SPEC §17.3 requires that demo and federal data cannot mix, and this schema already
    carries two known instances of that leak (`assertion_evidence`,
    `published_tenures.publication_id`) — there was no reason to add a third.
    """
    assertion_id = _assertion_for_finding(db, "finding-xds")
    db.execute(
        text(
            "INSERT INTO dataset_state (dataset_id, dataset_epoch, configuration_digest)"
            " VALUES ('other-dataset', '00000000-0000-4000-8000-0000000000ff', 'test')"
        )
    )
    with refuses("fk_publication_findings_assertion"):
        _finding(db, assertion_id, d="other-dataset")


def test_a_finding_with_no_detail_is_refused(db: Connection, refuses) -> None:
    """A row saying something was found but not what.

    The queue's entire value is that a reviewer can act on an entry without re-running the pass,
    and an empty detail makes the row a notification that work exists somewhere.
    """
    assertion_id = _assertion_for_finding(db, "finding-empty")
    with refuses("a_finding_states_what_it_found"):
        _finding(db, assertion_id, detail="")


def test_last_seen_cannot_precede_first_seen(db: Connection, refuses) -> None:
    """Keeps "how long has this been outstanding" always answerable.

    `first_seen_revision` is what makes the queue actionable rather than merely present — a
    finding outstanding for two hundred revisions is a different problem from one raised by the
    command just run — so an incoherent pair would silently destroy the only triage signal the
    table has.
    """
    assertion_id = _assertion_for_finding(db, "finding-order")
    with refuses("last_seen_is_not_before_first_seen"):
        _finding(db, assertion_id, first=9, last=4)


def test_the_same_finding_cannot_be_stored_twice(db: Connection, refuses) -> None:
    """Content-derived ids make re-detection idempotent, and the PK is what enforces it.

    A publication pass recomputes the WHOLE dataset, so the same finding is re-derived every
    pass. With a random id each pass would insert a duplicate and the queue would grow by its own
    length every time anything was written — the oscillation `conflict_id` exists to prevent, one
    table over. The primary key is what turns a re-detection into a no-op.
    """
    assertion_id = _assertion_for_finding(db, "finding-dup")
    finding_id = _finding(db, assertion_id)
    with refuses("pk_publication_findings"):
        _finding(db, assertion_id, finding_id=finding_id, last=2)


# ──────────────────────────────────────────────────────────────────────────────
# `RECORDED_POSITION` — the one literal vocabulary the schema closes
# ──────────────────────────────────────────────────────────────────────────────


def _recorded_position(db: Connection, subject_id: str, literal_value: str) -> str:
    """One `RECORDED_POSITION` assertion. `observed_on`, because a vote is a point act."""
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, literal_value,"
            " temporal_kind, observed_on, asserted_by, production_method, claim_kind,"
            " qualifiers) VALUES (:i, :d, :s, 'RECORDED_POSITION', :lv, 'observed_on',"
            " :od, 'test', 'structured_extraction', 'reported_observation', :q)"
        ),
        {
            "i": assertion_id,
            "d": DATASET,
            "s": subject_id,
            "lv": literal_value,
            "od": date(2025, 9, 18),
            "q": '{"proceeding_item": "urn:catalyst:gov-os:proceeding_item:us-federal:x"}',
        },
    )
    return assertion_id


@pytest.mark.parametrize(
    "literal_value",
    ["affirmative", "negative", "present", "not_voting", "candidate_selection:Johnson (LA)"],
)
def test_every_well_formed_recorded_position_stores(db: Connection, literal_value: str) -> None:
    """Both levels of the vocabulary, against a real CHECK.

    The candidate case is the one metadata cannot prove: `Johnson (LA)` contains a space and
    parentheses, and the constraint has to accept it verbatim — the display string is the
    clerk's bytes and SPEC §3.1 forbids resolving a person by name, so there is nothing to
    normalise it into.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-00000000000a")
    assertion_id = _recorded_position(db, person, literal_value)
    stored = db.execute(
        text("SELECT literal_value FROM assertions WHERE id = :i"), {"i": assertion_id}
    ).scalar_one()
    assert stored == literal_value, "the display string must survive byte-for-byte"


@pytest.mark.parametrize(
    "literal_value",
    [
        "Yea",
        "Not Voting",
        "aye",
        "candidate_selection",
        "candidate_selection:",
        "candidate_selection:   ",
        "",
    ],
)
def test_a_malformed_recorded_position_is_refused(
    db: Connection, refuses: Callable[[str], Any], literal_value: str
) -> None:
    """The closed half is closed BY THE DATABASE, not only by the Python enum.

    `Yea` / `Not Voting` are the clerk's own spellings and are what a naive adapter stores;
    they are not members of `PositionKind`, and admitting them would put two chambers'
    house styles into one column as a fifth and sixth undeclared vocabulary.

    `candidate_selection` bare and `candidate_selection:` with nothing after it are the
    other half: a selection that names no candidate asserts only that a member chose
    someone. `assertions` is append-only, so such a row could never be corrected.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-00000000000b")
    with refuses("a_recorded_position_names_a_closed_position"):
        _recorded_position(db, person, literal_value)


def test_another_predicates_literal_is_untouched_by_the_position_check(db: Connection) -> None:
    """THE CONTROL, and it is not decoration.

    The constraint is scoped to one predicate because `literal_value` carries every literal
    vocabulary in the system and no CHECK ties it to the asserting predicate's
    `literal_enum` — an open finding this constraint deliberately does not pretend to fix.
    A CHECK that forgot its `predicate <>` arm would reject every `VACANCY_STATUS` row in
    the database, and the message would name a position vocabulary that has nothing to do
    with the write.
    """
    seat = _seat(db, "another-predicate-seat")
    assertion_id = f"urn:assertion:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO assertions (id, dataset_id, subject_id, predicate, literal_value,"
            " temporal_kind, observed_on, asserted_by, production_method, claim_kind)"
            " VALUES (:i, :d, :s, 'VACANCY_STATUS', :lv, 'observed_on', :od, 'test',"
            " 'structured_extraction', 'reported_observation')"
        ),
        {
            "i": assertion_id,
            "d": DATASET,
            "s": seat,
            "lv": OccupancyStatus.EXPLICITLY_VACANT.value,
            "od": date(2025, 9, 18),
        },
    )
    assert (
        db.execute(
            text("SELECT literal_value FROM assertions WHERE id = :i"), {"i": assertion_id}
        ).scalar_one()
        == OccupancyStatus.EXPLICITLY_VACANT.value
    )


def test_the_predicate_check_admits_the_new_predicate_after_migration(db: Connection) -> None:
    """The migrated database's `predicate` CHECK must list every `Predicate` member.

    Asserted behaviourally because the two halves are frozen separately: `enum_check`
    regenerates the MODEL's list from the live enum, while the migration freezes its own
    copy. `test_the_frozen_migration_vocabularies_match_the_live_enums` compares the texts
    offline; this proves the DEPLOYED constraint agrees — the gap a model-vs-migration text
    comparison alone would leave is a migration that was written correctly and never run.
    """
    person = _entity(db, EntityType.PERSON, "aaaaaaaa-0000-4000-8000-00000000000c")
    _recorded_position(db, person, PositionKind.AFFIRMATIVE.value)
    assert (
        db.execute(
            text("SELECT count(*) FROM assertions WHERE predicate = 'RECORDED_POSITION'")
        ).scalar_one()
        == 1
    )


@pytest.mark.parametrize("table", ["assertions", "fact_versions"])
def test_the_deployed_predicate_check_lists_the_whole_live_vocabulary(
    db: Connection, table: str
) -> None:
    """Read out of `pg_constraint` on BOTH tables, member by member.

    The behavioural test above proves the deployed CHECK admits ONE predicate on ONE table.
    This closes the rest: `assertions` holds what a submitter claimed and `fact_versions`
    holds what was published, so a predicate admitted on only one of them would let a claim
    in at intake that publication then refuses — or publish one no submitter could have made.

    Each vocabulary-widening migration rewrites both CHECKs from its OWN frozen list, and a
    revision that updated one table and not the other would still pass every offline text
    comparison. Declaration order is asserted too, because that is the order `enum_check`
    generates and the property that keeps each migration diff an append rather than a
    rewrite of the whole list.
    """
    definition = db.execute(
        text(
            "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c"
            " JOIN pg_class t ON t.oid = c.conrelid"
            " WHERE t.relname = :t AND c.conname = 'ck_' || :t || '_predicate_enum'"
        ),
        {"t": table},
    ).scalar_one()
    listed = re.findall(r"'([A-Z_]+)'", definition)
    assert tuple(listed) == enums.values(enums.Predicate), (
        f"{table}'s deployed predicate CHECK lists {listed} but Predicate declares "
        f"{list(enums.values(enums.Predicate))}. A migration widened the vocabulary on one "
        f"table and not the other, or was never run."
    )
    assert Predicate.REPORTED_COMPONENT_OF.value in listed


@pytest.mark.parametrize("table", ["assertions", "fact_versions"])
def test_the_migrated_database_carries_the_position_check_on_both_tables(
    db: Connection, table: str
) -> None:
    """BOTH tables, read out of `pg_constraint` rather than inferred from the models.

    `assertions` holds what a submitter claimed and `fact_versions` holds what was
    published. A vocabulary closed on only one of them would let a value in at intake that
    publication then refuses — or publish one no submitter could have made. The behavioural
    tests above exercise `assertions`, because a `fact_versions` row needs a publication to
    hang off; this proves the migration created the same constraint on the other table
    instead of leaving the model and the schema to disagree quietly.
    """
    definition = db.execute(
        text(
            "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c"
            " JOIN pg_class t ON t.oid = c.conrelid"
            " WHERE t.relname = :t AND c.conname ="
            " 'ck_' || :t || '_a_recorded_position_names_a_closed_position'"
        ),
        {"t": table},
    ).scalar_one()
    for value in PositionKind:
        if value is PositionKind.CANDIDATE_SELECTION:
            continue
        assert f"'{value.value}'" in definition, f"{table}'s CHECK omits {value.value}"
    assert "candidate_selection:" in definition
    assert "btrim" in definition
