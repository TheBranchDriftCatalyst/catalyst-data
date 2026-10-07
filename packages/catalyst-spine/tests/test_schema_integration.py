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

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, text

from catalyst_spine.domain.enums import (
    ActorKind,
    Capacity,
    CardinalityOpenness,
    ClaimKind,
    DecisionKind,
    EndOpenness,
    EntityType,
    LifecycleStatus,
    Predicate,
    ProductionMethod,
    PublicationMode,
    SelectionMethod,
    SourceKind,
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
    db: Connection, subject_id: str, object_id: str, *, fact_id: str | None = None
) -> str:
    """Insert a `fact_versions` row, optionally for a NAMED proposition.

    `fact_id` is a parameter because republication means two VERSIONS OF ONE proposition.
    This helper used to stamp a fresh uuid4 fact_id on every row, which made the
    republication test point one `published_facts` pointer at two versions of two DIFFERENT
    facts — and it passed, because `published_facts` had no constraints at all (gov_os-ijv).
    """
    publication_id = f"urn:publication:{uuid.uuid4()}"
    db.execute(
        text(
            "INSERT INTO fact_versions (publication_id, dataset_id, fact_id, subject_id,"
            " predicate, object_id, temporal_kind, valid_from, valid_to,"
            " publication_mode, revision)"
            " VALUES (:p, :d, :f, :s, :pr, :o, :k, :vf, :vt, :m, 1)"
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
    """
    db.execute(
        text(
            "INSERT INTO derivations (id, dataset_id, fact_id, rule_id, rule_version,"
            " revision) VALUES ('d1', :d, 'urn:fact:x', 'R2', 'v1', 1)"
        ),
        {"d": DATASET},
    )
    db.execute(text("UPDATE derivations SET eligible = false WHERE id = 'd1'"))
    assert db.execute(text("SELECT eligible FROM derivations WHERE id = 'd1'")).scalar() is False

    with refuses("immutable"):
        db.execute(text("UPDATE derivations SET rule_version = 'v2' WHERE id = 'd1'"))


def test_a_derivation_is_never_deleted(db: Connection, refuses: Callable[[str], Any]) -> None:
    db.execute(
        text(
            "INSERT INTO derivations (id, dataset_id, fact_id, rule_id, rule_version,"
            " revision) VALUES ('d1', :d, 'urn:fact:x', 'R2', 'v1', 1)"
        ),
        {"d": DATASET},
    )
    with refuses("never deleted"):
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
                " publication_mode, revision)"
                " VALUES (:p, :d, :f, :s, 'OCCUPIES', :o, 'dated_interval', :vf, :vt,"
                " 'institutional', 1)"
            ),
            {
                "p": f"urn:publication:{uuid.uuid4()}",
                "d": DATASET,
                "f": fact_id,
                "s": person,
                "o": seat,
                "vf": date(2021, 1, 20),
                "vt": date(2025, 1, 20),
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
                " revision, via_seat_id)"
                " VALUES (:p, :d, :f, :s, :pr, :o, 'dated_interval', :vf, :vt, 'institutional',"
                " 1, :vs)"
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
