"""Cross-source identity resolution, against a real PostgreSQL.

THE BUG THESE TESTS PIN
───────────────────────

SPEC §3.1's identity triple is `(source_system, namespace, value)`, and
`uq_external_identifiers_identifying` enforces exactly that triple. Identity resolution was
a source-scoped lookup on it, so a second source system keyed on the SAME identifier — a
Senate adapter keyed on `lis`, say — did not find the `congress-legislators` row for the
same senator. It minted a second person URN and **nothing objected**: no unique violation,
no conflict row, no finding. Both URNs are immutable and both are hashed into `fact_id`s
(which hash `subject_id`), so the split is unrecoverable without supersession.

`ProposedExternalId.cross_source_resolvable` is the adapter's per-namespace declaration that
value-equality in a namespace implies entity-identity across sources.
`uq_external_identifiers_cross_source` is the matching partial unique index. The four tests
below are the four cases that distinguish a fix from a hope:

1. two sources, one cross-source key, the SAME entity  -> one entity, no duplicate URN;
2. two sources, one cross-source key, DIFFERENT entities -> the DATABASE REFUSES IT, loudly;
3. a namespace NOT declared cross-source resolvable -> the old per-source behaviour, intact;
4. the `external_identifiers.id` collision that case 1 makes reachable.

Case 2 is the one that makes case 1 safe. Without the index, the cross-source fallback would
merge on whichever row it happened to find and a genuine collision — two different people
claiming one government-assigned id — would be silently resolved in favour of whoever wrote
first, which is the original defect one layer down.

Synthetic batches rather than the committed fixture, because the fixture has exactly one
source system and the whole subject here is the second one. No network, as everywhere in
this package.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, text

from catalyst_spine.application.command_boundary import execute
from catalyst_spine.application.intake import IntakeRun, envelope
from catalyst_spine.domain.enums import EntityType, LifecycleStatus, SourceKind
from catalyst_spine.domain.intake import (
    EntityKey,
    IntakeBatch,
    ProposedEntity,
    ProposedExternalId,
    SourceRecord,
    SourceSnapshot,
)

from .conftest import DATASET, EPOCH

pytestmark = [pytest.mark.integration]

#: The scope `application/intake.DEFAULT_SCOPE` mints under, spelled out so the expected
#: source-system URNs below can be read without running the code that makes them.
SCOPE = "us-federal"

RETRIEVED = datetime(2026, 10, 5, 20, 48, 57, tzinfo=UTC)

#: Two source systems that both publish legislator crosswalk ids. Deliberately distinctive
#: slugs: this suite shares one container and `test_command_boundary_integration.py`
#: legitimately COMMITS, so every assertion here is scoped to these two URNs rather than
#: counting a whole table.
HOUSE_SLUG = "xsrc-clerk-house-roster"
SENATE_SLUG = "xsrc-senate-rollcall"
THIRD_SLUG = "xsrc-third-party-tracker"


def _urn(slug: str) -> str:
    return f"urn:catalyst:gov-os:source_system:{SCOPE}:{slug}"


def _snapshot(*, source_key: str, digest: str) -> SourceSnapshot:
    return SourceSnapshot(
        source_key=source_key,
        publisher="a publisher",
        name="a roster",
        url=f"https://example.test/{source_key}.yaml",
        local_path=f"{source_key}.yaml",
        source_kind=SourceKind.PUBLIC_DATASET,
        content_sha256=digest,
        retrieved_at=RETRIEVED,
        record_count=1,
        population_scope="every row in the file",
        window="one snapshot",
    )


def _record(*, source_key: str, record_id: str) -> SourceRecord:
    return SourceRecord(
        source_record_id=record_id,
        source_version="b" * 64,
        excerpt='{"a":1}',
        locator={"snapshot": source_key, "pointer": "/0"},
    )


def _source_system(slug: str) -> ProposedEntity:
    return ProposedEntity(
        key=EntityKey(EntityType.SOURCE_SYSTEM, "repository", f"example/{slug}"),
        canonical_name=f"example/{slug}",
        lifecycle_status=LifecycleStatus.ACTIVE,
        external_ids=(
            ProposedExternalId(
                namespace="repository",
                value=f"example/{slug}",
                identifies_entity=True,
                cross_source_resolvable=False,
            ),
        ),
        slug=slug,
    )


def _person(
    *,
    source_key: str,
    key: EntityKey,
    external_ids: tuple[ProposedExternalId, ...],
) -> ProposedEntity:
    return ProposedEntity(
        key=key,
        canonical_name="A Legislator",
        lifecycle_status=LifecycleStatus.ACTIVE,
        external_ids=external_ids,
        record=_record(source_key=source_key, record_id=f"{key.namespace}:{key.value}"),
    )


def _batch(*, slug: str, digest: str, people: tuple[ProposedEntity, ...]) -> IntakeBatch:
    source_key = f"{slug}-roster"
    return IntakeBatch(
        source_system=_source_system(slug),
        snapshots=(_snapshot(source_key=source_key, digest=digest),),
        entities=people,
        observations=(),
    )


def _apply(db: Connection, batch: IntakeBatch) -> IntakeRun:
    run = IntakeRun(batch=batch)
    execute(
        db,
        envelope(batch, dataset_id=DATASET, dataset_epoch=EPOCH),
        actor_id="test:cross-source",
        body=run.body,
    )
    return run


def _people(db: Connection, *slugs: str) -> list[str]:
    """Every PERSON entity reachable from the named source systems, by id.

    Scoped through `external_identifiers.source_system_id` for the same reason
    `test_intake_integration.py` is: the session shares one container and another file
    commits, so a whole-table count would be a count of whatever ran first.
    """
    return list(
        db.execute(
            text(
                "SELECT DISTINCT e.id FROM entities e"
                " JOIN external_identifiers x ON x.entity_id = e.id"
                " WHERE x.source_system_id = ANY(:sources) AND e.entity_type = 'person'"
                " ORDER BY e.id"
            ),
            {"sources": [_urn(slug) for slug in slugs]},
        ).scalars()
    )


# A real senator's crosswalk, taken from the committed fixture: John Cornyn is
# `bioguide: C001056` and `lis: S287`. The House-side source publishes the bioguide; the
# Senate-side source publishes the LIS id, which is what its own roll-call XML carries.
BIOGUIDE = "C001056"
LIS = "S287"


def _bioguide_id(value: str = BIOGUIDE) -> ProposedExternalId:
    """`bioguide` as the adapter declares it: identifying AND cross-source resolvable."""
    return ProposedExternalId(
        namespace="bioguide", value=value, identifies_entity=True, cross_source_resolvable=True
    )


def _lis_id(value: str = LIS) -> ProposedExternalId:
    """`lis` as the adapter declares it. The namespace the reported bug is about."""
    return ProposedExternalId(
        namespace="lis", value=value, identifies_entity=True, cross_source_resolvable=True
    )


def _thomas_id(value: str = "01692") -> ProposedExternalId:
    """`thomas` as the adapter declares it: identifying, NOT cross-source resolvable."""
    return ProposedExternalId(
        namespace="thomas", value=value, identifies_entity=True, cross_source_resolvable=False
    )


# ──────────────────────────────────────────────────────────────────────────────
# 1. Two sources, one cross-source key, the same entity
# ──────────────────────────────────────────────────────────────────────────────


def test_two_sources_sharing_a_cross_source_key_resolve_to_one_entity(db: Connection) -> None:
    """THE BUG, as a test. A Senate source keyed on `lis` must find the row the House source
    wrote for the same senator, and must NOT mint a second person URN.

    The second batch resolves by `lis` ALONE — it never mentions the bioguide — so the only
    thing that can connect the two is the cross-source lookup on `(dataset, namespace,
    value)`. Before the fix this test sees two person URNs and no error at all.
    """
    house = _batch(
        slug=HOUSE_SLUG,
        digest="a" * 64,
        people=(
            _person(
                source_key=f"{HOUSE_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "bioguide", BIOGUIDE),
                external_ids=(_bioguide_id(), _lis_id()),
            ),
        ),
    )
    senate = _batch(
        slug=SENATE_SLUG,
        digest="c" * 64,
        people=(
            _person(
                source_key=f"{SENATE_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "lis", LIS),
                external_ids=(_lis_id(),),
            ),
        ),
    )

    first = _apply(db, house)
    assert first.result is not None
    # The source system plus the one person.
    assert first.result.entities_created == 2

    second = _apply(db, senate)
    assert second.result is not None
    assert second.result.entities_created == 1, (
        "only the Senate SOURCE SYSTEM is new. A second person here is the duplicate URN "
        "this whole change exists to prevent."
    )

    found = _people(db, HOUSE_SLUG, SENATE_SLUG)
    assert len(found) == 1, f"one senator, one URN — got {found}"

    # A declared cross-source key has ONE row per dataset, established by whoever published
    # it first — `uq_external_identifiers_cross_source` admits no second. So the Senate
    # resolved THROUGH the House's row and added no `lis` row of its own; the one identifier
    # it did write is its own source system's `repository` key.
    assert second.result.external_identifiers_created == 1
    rows = db.execute(
        text(
            "SELECT entity_id, source_system_id, cross_source_resolvable"
            " FROM external_identifiers WHERE namespace = 'lis' AND value = :v"
            " AND dataset_id = :d"
        ),
        {"v": LIS, "d": DATASET},
    ).all()
    assert len(rows) == 1
    assert rows[0].entity_id == found[0]
    assert rows[0].cross_source_resolvable is True
    assert rows[0].source_system_id == _urn(HOUSE_SLUG), (
        "the first publisher establishes the row. That `external_identifiers` can no longer "
        "say the Senate ALSO publishes this id is the documented gap in "
        "`_external_identifier_row`, not an accident."
    )

    # Re-ingest stability for the source that owns NO row of its own: the Senate's second
    # pull must still resolve to the same person, through the cross-source lookup rather
    # than through a row of its own. Without this, the fix would hold for exactly one pull.
    again = _apply(
        db,
        _batch(
            slug=SENATE_SLUG,
            digest="d" * 64,
            people=(
                _person(
                    source_key=f"{SENATE_SLUG}-roster",
                    key=EntityKey(EntityType.PERSON, "lis", LIS),
                    external_ids=(_lis_id(),),
                ),
            ),
        ),
    )
    assert again.result is not None
    assert again.result.entities_created == 0
    assert again.result.external_identifiers_created == 0
    assert _people(db, HOUSE_SLUG, SENATE_SLUG) == found


# ──────────────────────────────────────────────────────────────────────────────
# 2. Two sources, one cross-source key, DIFFERENT entities — the loud refusal
# ──────────────────────────────────────────────────────────────────────────────


def test_two_entities_claiming_one_cross_source_key_are_refused_by_the_database(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """THE POINT OF THE INDEX. Two different people cannot both own one LIS id.

    The second source resolves by its OWN bioguide, which no row carries, so it legitimately
    mints a second person — and then declares the LIS id the first person already owns. There
    is no honest way to choose between them: the database refuses the write and names the
    constraint, instead of letting the fallback lookup quietly prefer whoever wrote first.

    Asserted on the CONSTRAINT NAME, so the test cannot be satisfied by some other
    IntegrityError — a foreign key, the pre-existing source-scoped index, or the primary key.
    """
    first = _batch(
        slug=HOUSE_SLUG,
        digest="a" * 64,
        people=(
            _person(
                source_key=f"{HOUSE_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "bioguide", "A000001"),
                external_ids=(_bioguide_id("A000001"), _lis_id("S999")),
            ),
        ),
    )
    _apply(db, first)
    assert len(_people(db, HOUSE_SLUG)) == 1

    impostor = _batch(
        slug=SENATE_SLUG,
        digest="c" * 64,
        people=(
            _person(
                source_key=f"{SENATE_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "bioguide", "B000002"),
                external_ids=(_bioguide_id("B000002"), _lis_id("S999")),
            ),
        ),
    )
    with refuses("uq_external_identifiers_cross_source"):
        _apply(db, impostor)

    # The control: the refusal rolled back to the savepoint rather than leaving a partial
    # merge, so the first source's person is still exactly one row and still intact.
    assert len(_people(db, HOUSE_SLUG)) == 1


# ──────────────────────────────────────────────────────────────────────────────
# 3. A namespace NOT declared cross-source resolvable
# ──────────────────────────────────────────────────────────────────────────────


def test_a_namespace_that_is_not_cross_source_resolvable_keeps_the_per_source_behaviour(
    db: Connection,
) -> None:
    """The capability is GRANTED PER NAMESPACE, so withholding it must still withhold.

    `thomas` is declared identifying but NOT cross-source resolvable — the issuing system is
    retired and the namespace string is one suffix from this repo's committee code space. Two
    sources keyed on it therefore still mint two entities, which is SPEC §3.1's triple
    behaving exactly as before.

    This is the non-vacuity half of test 1. Without it, a fallback that ignored the
    declaration and resolved EVERY namespace across sources would pass test 1 just as well —
    and would merge on a key nobody vouched for.
    """
    first = _batch(
        slug=HOUSE_SLUG,
        digest="a" * 64,
        people=(
            _person(
                source_key=f"{HOUSE_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "thomas", "01692"),
                external_ids=(_thomas_id(),),
            ),
        ),
    )
    second = _batch(
        slug=THIRD_SLUG,
        digest="c" * 64,
        people=(
            _person(
                source_key=f"{THIRD_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "thomas", "01692"),
                external_ids=(_thomas_id(),),
            ),
        ),
    )

    _apply(db, first)
    run = _apply(db, second)

    assert run.result is not None
    assert run.result.entities_created == 2, "the second source system AND a second person"
    found = _people(db, HOUSE_SLUG, THIRD_SLUG)
    assert len(found) == 2, (
        "an undeclared namespace must NOT be resolved across sources. Two URNs here is the "
        "unfixed behaviour, deliberately preserved where no adapter declared otherwise."
    )

    # Both rows are stored and neither is covered by the narrower index, which is what makes
    # the two URNs a withheld judgement rather than a missing row.
    declared = db.execute(
        text(
            "SELECT DISTINCT cross_source_resolvable FROM external_identifiers"
            " WHERE namespace = 'thomas' AND source_system_id = ANY(:sources)"
        ),
        {"sources": [_urn(HOUSE_SLUG), _urn(THIRD_SLUG)]},
    ).scalars()
    assert set(declared) == {False}


# ──────────────────────────────────────────────────────────────────────────────
# 3b. The schema's own half of the declaration
# ──────────────────────────────────────────────────────────────────────────────


def test_a_record_level_key_cannot_claim_to_be_cross_source_resolvable(
    db: Connection, refuses: Callable[[str], Any]
) -> None:
    """`ProposedExternalId` refuses this combination before a connection is opened, which is
    exactly why the DATABASE half needs its own test: a guard no write can reach is a guard
    nobody notices is missing, and this repo has receipts for that.

    So the INSERT is written by hand, past the type. A key that identifies a RECORD in one
    source cannot identify the same ENTITY across sources (SPEC §3.1), and the row is refused
    rather than merely left out of the index — which would have made it a key no index
    protects while claiming to be the strongest kind of key.
    """
    _apply(
        db,
        _batch(
            slug=HOUSE_SLUG,
            digest="a" * 64,
            people=(
                _person(
                    source_key=f"{HOUSE_SLUG}-roster",
                    key=EntityKey(EntityType.PERSON, "bioguide", BIOGUIDE),
                    external_ids=(_bioguide_id(),),
                ),
            ),
        ),
    )
    person = _people(db, HOUSE_SLUG)[0]
    insert = text(
        "INSERT INTO external_identifiers (id, dataset_id, entity_id, source_system_id,"
        " namespace, value, identifies_entity, cross_source_resolvable)"
        " VALUES (:id, :d, :e, :s, 'rank', '1', :identifies, :cross)"
    )
    params = {
        "id": f"{person}#hand-written",
        "d": DATASET,
        "e": person,
        "s": _urn(HOUSE_SLUG),
    }
    with refuses("a_cross_source_key_identifies"):
        db.execute(insert, {**params, "identifies": False, "cross": True})

    # The control: both honest shapes of the same row store. A refusal test that never
    # demonstrates the permitted form is satisfied by a constraint that refuses everything.
    db.execute(insert, {**params, "identifies": False, "cross": False})
    db.execute(
        insert,
        {**params, "id": f"{person}#hand-written-2", "identifies": True, "cross": True},
    )


# ──────────────────────────────────────────────────────────────────────────────
# 4. The `external_identifiers.id` collision
# ──────────────────────────────────────────────────────────────────────────────


def test_one_entity_may_carry_one_namespace_value_from_two_source_systems(
    db: Connection,
) -> None:
    """The second bug, and test 1 is what makes it reachable.

    `external_identifiers.id` was `f"{entity_id}#{namespace}:{value}"`, while the existence
    check and `uq_external_identifiers_identifying` both key on `source_system_id` as well.
    So two source systems publishing one `(namespace, value)` for ONE entity passed the
    SELECT — their `source_system_id` differs — and then died on `pk_external_identifiers`,
    on a row each had every right to add. Nothing covered it, because nothing could resolve
    two sources onto one entity until the fallback lookup above.

    Both sources here declare the senator's bioguide (so they resolve to one entity) and the
    same `thomas` id (identifying, not cross-source resolvable, so the narrower index does
    not apply). The result must be TWO rows differing only in `source_system_id` — which is
    exactly the tuple the old id omitted.
    """
    house = _batch(
        slug=HOUSE_SLUG,
        digest="a" * 64,
        people=(
            _person(
                source_key=f"{HOUSE_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "bioguide", BIOGUIDE),
                external_ids=(_bioguide_id(), _thomas_id()),
            ),
        ),
    )
    senate = _batch(
        slug=SENATE_SLUG,
        digest="c" * 64,
        people=(
            _person(
                source_key=f"{SENATE_SLUG}-roster",
                key=EntityKey(EntityType.PERSON, "bioguide", BIOGUIDE),
                external_ids=(_bioguide_id(), _thomas_id()),
            ),
        ),
    )

    _apply(db, house)
    _apply(db, senate)

    found = _people(db, HOUSE_SLUG, SENATE_SLUG)
    assert len(found) == 1, "the control: both sources resolved to one person"

    rows = db.execute(
        text(
            "SELECT id, source_system_id FROM external_identifiers"
            " WHERE entity_id = :e AND namespace = 'thomas' AND value = '01692'"
            " ORDER BY source_system_id"
        ),
        {"e": found[0]},
    ).all()
    assert len(rows) == 2, (
        "one row per source system. Under the old id scheme the second INSERT violated "
        "pk_external_identifiers instead."
    )
    assert [row.source_system_id for row in rows] == sorted([_urn(HOUSE_SLUG), _urn(SENATE_SLUG)])
    assert rows[0].id != rows[1].id, (
        "the two ids differ ONLY by source_system_id, which the old construction omitted"
    )
