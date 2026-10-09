"""Source intake: the rules, the adapter, and the fixture. OFFLINE.

No database and no network. `snapshot.load()` reads a committed directory, so the "no
network in tests" property holds because there is nothing in the package that could reach
one — not because anything is patched.

THE NON-VACUITY BAR (tests/README.md). Each refusal test below has a CONTROL: the honest
form of the same input, asserted to succeed. Two refusal tests with no control are both
satisfied by an implementation that refuses everything, which would be a worse defect than
the one under test.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from catalyst_spine.application import intake as app_intake
from catalyst_spine.domain.enums import (
    ClaimKind,
    EntityType,
    LifecycleStatus,
    Predicate,
    ProductionMethod,
    SourceKind,
    TemporalKind,
)
from catalyst_spine.domain.fact_identity import (
    CONTENT_ID_SEGMENTS,
    assertion_id,
    canonical_bytes,
    evidence_id,
    is_content_id,
)
from catalyst_spine.domain.identifiers import IdentifierError, parse
from catalyst_spine.domain.intake import (
    INTAKE_CLAIM_KIND,
    INTAKE_PRODUCTION_METHOD,
    EntityKey,
    Finding,
    IntakeBatch,
    IntakeError,
    ProposedEntity,
    ProposedExternalId,
    ProposedObservation,
    SourceRecord,
    SourceSnapshot,
    admissible_predicates,
    slug,
)
from catalyst_spine.domain.predicates import PREDICATES, ValueKind
from catalyst_spine.domain.temporal import Observation
from catalyst_spine.infrastructure.intake import ADAPTERS, adapter, load
from catalyst_spine.infrastructure.intake import congress_legislators as cl
from catalyst_spine.infrastructure.intake.snapshot import MANIFEST_NAME, digest

pytestmark = pytest.mark.repo_tree

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "congress-legislators"
AUTHORITIES = Path(__file__).resolve().parents[3] / "docs" / "grounding" / "authorities"

DATASET = "test"
RETRIEVED = datetime(2026, 10, 5, 20, 48, 57, tzinfo=UTC)
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


# ──────────────────────────────────────────────────────────────────────────────
# Builders. Small, so a test can state the ONE thing it varies.
# ──────────────────────────────────────────────────────────────────────────────


def _snapshot(**overrides: Any) -> SourceSnapshot:
    fields: dict[str, Any] = {
        "source_key": "roster",
        "publisher": "a publisher",
        "name": "a roster",
        "url": "https://example.test/roster.yaml",
        "local_path": "roster.yaml",
        "source_kind": SourceKind.PUBLIC_DATASET,
        "content_sha256": DIGEST_A,
        "retrieved_at": RETRIEVED,
        "record_count": 1,
        "population_scope": "every row in the file",
        "window": "one snapshot",
        "as_of": None,
    }
    fields.update(overrides)
    return SourceSnapshot(**fields)


def _record(record_id: str = "row:1", version: str = DIGEST_B) -> SourceRecord:
    return SourceRecord(
        source_record_id=record_id,
        source_version=version,
        excerpt='{"a":1}',
        locator={"snapshot": "roster", "pointer": "/0"},
    )


def _person(value: str = "P000001") -> ProposedEntity:
    return ProposedEntity(
        key=EntityKey(EntityType.PERSON, "bioguide", value),
        canonical_name="A Person",
        lifecycle_status=LifecycleStatus.ACTIVE,
        external_ids=(ProposedExternalId("bioguide", value, True, True),),
        record=_record(f"legislator:{value}"),
    )


def _organisation(value: str = "XX00") -> ProposedEntity:
    return ProposedEntity(
        key=EntityKey(EntityType.ORGANIZATION, "thomas_id", value),
        canonical_name="A Committee",
        lifecycle_status=LifecycleStatus.UNRESOLVED,
        external_ids=(ProposedExternalId("thomas_id", value, True, False),),
        slug="a-committee",
        record=_record(f"committee:{value}"),
    )


def _source_system() -> ProposedEntity:
    return ProposedEntity(
        key=EntityKey(EntityType.SOURCE_SYSTEM, "repository", "example/source"),
        canonical_name="example/source",
        lifecycle_status=LifecycleStatus.ACTIVE,
        external_ids=(ProposedExternalId("repository", "example/source", True, False),),
        slug="example-source",
    )


def _batch(**overrides: Any) -> IntakeBatch:
    person, organisation = _person(), _organisation()
    fields: dict[str, Any] = {
        "source_system": _source_system(),
        "snapshots": (_snapshot(),),
        "entities": (person, organisation),
        "observations": (
            ProposedObservation(
                subject=person.key,
                predicate=Predicate.REPORTED_MEMBER_OF,
                object=organisation.key,
                record=_record("membership:XX00:P000001"),
            ),
        ),
    }
    fields.update(overrides)
    return IntakeBatch(**fields)


# ──────────────────────────────────────────────────────────────────────────────
# 1. The one rule: intake may only propose `observed_on` claims
# ──────────────────────────────────────────────────────────────────────────────


def test_admissible_predicates_are_exactly_the_observation_only_ones() -> None:
    """Derived from the registry, and the derivation is asserted against the registry.

    Not against a literal list. ADR-0016 §1's hand-written placement-predicate list "has now
    been wrong twice", which is the argument for computing this — so the test has to check
    the COMPUTATION, not re-state today's answer. The membership assertions below pin the
    answer as it stands so a registry edit that changes it is visible.
    """
    computed = admissible_predicates()
    for predicate, entry in PREDICATES.items():
        only_observed = entry.temporal_forms == frozenset({TemporalKind.OBSERVED_ON})
        expected = only_observed and not entry.derived_only
        assert (predicate in computed) is expected, predicate

    assert Predicate.REPORTED_MEMBER_OF in computed
    assert Predicate.REPORTED_OCCUPANT in computed
    # The structural half's observation form, and its institutional twin, which is the pair
    # gov_os-5tl asked for: the hierarchy enters as an observation and the intake gate was
    # NOT widened to let the containment fact in beside it.
    assert Predicate.REPORTED_COMPONENT_OF in computed
    assert Predicate.COMPONENT_OF not in computed
    # The control, and the half that matters: an interval-bearing predicate is OUT.
    assert Predicate.OCCUPIES not in computed
    assert Predicate.SERVES_ON not in computed
    assert Predicate.SEAT_OF not in computed


@pytest.mark.parametrize(
    "predicate",
    [
        Predicate.OCCUPIES,
        Predicate.SERVES_ON,
        Predicate.MEMBER_OF,
        Predicate.LEADS,
        # COMPONENT_OF is here because `REPORTED_COMPONENT_OF` was added NEXT TO it rather
        # than by widening it. If a later author made the containment fact itself
        # admissible, the subcommittee hierarchy would enter as an institutional claim on a
        # community dataset's authority, which is the whole thing the pair prevents.
        Predicate.COMPONENT_OF,
    ],
)
def test_an_interval_bearing_predicate_cannot_be_proposed(predicate: Predicate) -> None:
    """SPEC §6.1: a roster "cannot establish the legal appointment date".

    This is the test that makes the source's 2,787 dated terms unable to become tenures by
    any route through this module.
    """
    entry = PREDICATES[predicate]
    subject = next(iter(entry.subject_types))
    obj = next(iter(entry.object_types))
    with pytest.raises(IntakeError, match="is not admissible at intake"):
        ProposedObservation(
            subject=EntityKey(subject, "ns", "s"),
            predicate=predicate,
            object=EntityKey(obj, "ns", "o"),
            record=_record(),
            qualifiers=dict.fromkeys(entry.required_qualifiers, "x"),
        )


def test_an_observation_predicate_can_be_proposed() -> None:
    """The control. Without it every assertion above is satisfied by refusing everything."""
    person, organisation = _person(), _organisation()
    observation = ProposedObservation(
        subject=person.key,
        predicate=Predicate.REPORTED_MEMBER_OF,
        object=organisation.key,
        record=_record(),
    )
    assert observation.predicate is Predicate.REPORTED_MEMBER_OF
    assert observation.qualifiers == {}


def test_the_two_claim_dimensions_are_fixed_constants() -> None:
    """ADR-0014 G6, and the one `production_method` an automated pull may claim."""
    assert INTAKE_CLAIM_KIND is ClaimKind.REPORTED_OBSERVATION
    assert INTAKE_CLAIM_KIND is not ClaimKind.INSTITUTIONAL_EVENT
    assert INTAKE_PRODUCTION_METHOD is ProductionMethod.STRUCTURED_EXTRACTION
    assert INTAKE_PRODUCTION_METHOD is not ProductionMethod.HUMAN_ENTRY
    assert INTAKE_PRODUCTION_METHOD is not ProductionMethod.LLM_EXTRACTION


# ──────────────────────────────────────────────────────────────────────────────
# 2. Qualifiers, entity types, and the batch-level rules
# ──────────────────────────────────────────────────────────────────────────────


def test_an_unregistered_qualifier_is_refused() -> None:
    """Qualifiers are part of fact identity (SPEC §7.2), so an unregistered key would
    re-identify every fact derived from the claim.

    `title` is the concrete case: `committee-membership-current.yaml` carries it on 615 of
    3,895 rows and `REPORTED_MEMBER_OF` has no qualifier that fits.
    """
    with pytest.raises(IntakeError, match=r"does not allow qualifiers \['title'\]"):
        ProposedObservation(
            subject=_person().key,
            predicate=Predicate.REPORTED_MEMBER_OF,
            object=_organisation().key,
            record=_record(),
            qualifiers={"title": "Chairman"},
        )


def test_rank_is_refused_as_a_qualifier() -> None:
    """ADR-0014: "`rank` is a SOURCE LOCATOR, not a fact", and "never published"."""
    with pytest.raises(IntakeError, match=r"does not allow qualifiers \['rank'\]"):
        ProposedObservation(
            subject=_person().key,
            predicate=Predicate.REPORTED_MEMBER_OF,
            object=_organisation().key,
            record=_record(),
            qualifiers={"rank": "1"},
        )


def test_a_registered_qualifier_is_accepted() -> None:
    """The control for the two refusals above. `scope` IS in the registry's allowed set."""
    observation = ProposedObservation(
        subject=_person().key,
        predicate=Predicate.REPORTED_MEMBER_OF,
        object=_organisation().key,
        record=_record(),
        qualifiers={"scope": "us-federal"},
    )
    assert observation.qualifiers == {"scope": "us-federal"}


def test_a_wrong_subject_type_is_refused() -> None:
    """`REPORTED_MEMBER_OF` is Person -> Organization. An Organization subject is refused."""
    with pytest.raises(IntakeError, match="does not accept a organization subject"):
        ProposedObservation(
            subject=EntityKey(EntityType.ORGANIZATION, "thomas_id", "XX00"),
            predicate=Predicate.REPORTED_MEMBER_OF,
            object=_organisation().key,
            record=_record(),
        )


def test_a_wrong_object_type_is_refused() -> None:
    with pytest.raises(IntakeError, match="does not accept a person object"):
        ProposedObservation(
            subject=_person().key,
            predicate=Predicate.REPORTED_MEMBER_OF,
            object=EntityKey(EntityType.PERSON, "bioguide", "P000002"),
            record=_record(),
        )


def test_a_person_may_not_carry_a_readable_slug() -> None:
    """SPEC §3.1 excludes names from identity keys; `identifiers.mint` enforces the other
    half. `catalyst-data` merged two "John Smith"s on `exact_name` with no threshold.
    """
    with pytest.raises(IntakeError, match="is a PERSON with slug"):
        ProposedEntity(
            key=EntityKey(EntityType.PERSON, "bioguide", "P000001"),
            canonical_name="A Person",
            lifecycle_status=LifecycleStatus.ACTIVE,
            external_ids=(ProposedExternalId("bioguide", "P000001", True, True),),
            slug="a-person",
        )


def test_a_non_person_must_carry_a_slug() -> None:
    """The inverse. Only a Person gets an opaque identifier."""
    with pytest.raises(IntakeError, match="with no slug"):
        ProposedEntity(
            key=EntityKey(EntityType.ORGANIZATION, "thomas_id", "XX00"),
            canonical_name="A Committee",
            lifecycle_status=LifecycleStatus.UNRESOLVED,
            external_ids=(ProposedExternalId("thomas_id", "XX00", True, False),),
        )


def test_an_entity_must_store_the_key_it_is_resolved_by() -> None:
    """Otherwise the next pull cannot find the row and mints a second identifier."""
    with pytest.raises(IntakeError, match="is not among its identifying external ids"):
        ProposedEntity(
            key=EntityKey(EntityType.PERSON, "bioguide", "P000001"),
            canonical_name="A Person",
            lifecycle_status=LifecycleStatus.ACTIVE,
            # The bioguide is stored, but flagged as NOT identifying the entity, so the
            # partial unique index would not cover it and the lookup would miss.
            external_ids=(ProposedExternalId("bioguide", "P000001", False, False),),
        )


def test_a_cross_source_resolvable_key_must_also_identify_its_entity() -> None:
    """The two declarations are not independent in one direction.

    A key that identifies a RECORD in one source cannot identify the same ENTITY across
    sources — SPEC §3.1's "source locators and process ordinals may identify records rather
    than people". The combination is also a row no index protects, since
    `uq_external_identifiers_cross_source` covers `identifies_entity AND
    cross_source_resolvable`, so it would claim to be the strongest kind of key while being
    the weakest. `ck_external_identifiers_a_cross_source_key_identifies` says the same in
    the database; this is the half that fails before a connection is opened.
    """
    with pytest.raises(IntakeError, match="cross_source_resolvable but"):
        ProposedExternalId("rank", "1", False, True)


def test_the_resolution_keys_own_declaration_is_what_resolution_reads() -> None:
    """`key_is_cross_source_resolvable` reads the declaration for the `(namespace, value)`
    pair the entity resolves BY — not for the namespace in general, and never a default.

    `infrastructure` asks this question to decide whether a missed source-scoped lookup gets
    a second, cross-source attempt. A property rather than a stored flag so the row written
    and the resolution decision cannot drift apart.
    """
    assert _person().key_is_cross_source_resolvable is True

    withheld = ProposedEntity(
        key=EntityKey(EntityType.PERSON, "govtrack", "300027"),
        canonical_name="A Legislator",
        lifecycle_status=LifecycleStatus.ACTIVE,
        external_ids=(
            # The same entity carries a cross-source resolvable bioguide. The key it is
            # RESOLVED BY is the govtrack id, which is not — so the answer is False, and a
            # per-namespace lookup that scanned for "any cross-source id" would get this
            # wrong.
            ProposedExternalId("govtrack", "300027", True, False),
            ProposedExternalId("bioguide", "C001056", True, True),
        ),
    )
    assert withheld.key_is_cross_source_resolvable is False


def test_an_entity_must_store_the_exact_pair_it_is_resolved_by() -> None:
    """The namespace alone is not enough, and the old check's own error message said so.

    An entity resolved by `bioguide=C001056` that stores only `bioguide=X000000` is exactly
    the row a later pull cannot find — the namespace matches, the value does not, and the
    pull mints a second identifier. The pair is also what makes
    `key_is_cross_source_resolvable` total.
    """
    with pytest.raises(IntakeError, match="is not among its identifying external ids"):
        ProposedEntity(
            key=EntityKey(EntityType.PERSON, "bioguide", "C001056"),
            canonical_name="A Person",
            lifecycle_status=LifecycleStatus.ACTIVE,
            external_ids=(ProposedExternalId("bioguide", "X000000", True, True),),
        )


def test_a_dangling_observation_endpoint_is_refused() -> None:
    """`assertions` has real foreign keys, so this would be a refused write, not a partial
    import."""
    person, organisation = _person(), _organisation()
    with pytest.raises(IntakeError, match="name entities this batch does not supply"):
        _batch(
            entities=(person,),
            observations=(
                ProposedObservation(
                    subject=person.key,
                    predicate=Predicate.REPORTED_MEMBER_OF,
                    object=organisation.key,
                    record=_record("membership:XX00:P000001"),
                ),
            ),
        )


def test_a_batch_with_no_snapshot_is_refused() -> None:
    """Every assertion must trace to a fetched source record."""
    with pytest.raises(IntakeError, match="no provenance"):
        _batch(snapshots=())


def test_a_source_system_in_entities_is_refused() -> None:
    with pytest.raises(IntakeError, match="appears in `entities`"):
        _batch(entities=(_person(), _organisation(), _source_system()))


def test_one_record_id_with_two_contents_is_refused() -> None:
    """`evidence_records` is unique on the (record, version) pair, so one of the two would
    be silently dropped — ADR-0008 §2's rejected first-seen-wins dedupe."""
    person = _person()
    organisation = _organisation()
    clash = ProposedObservation(
        subject=person.key,
        predicate=Predicate.REPORTED_MEMBER_OF,
        object=organisation.key,
        # Same id as the person's own record, different version.
        record=_record("legislator:P000001", version="c" * 64),
    )
    with pytest.raises(IntakeError, match="cited twice with DIFFERENT content"):
        _batch(entities=(person, organisation), observations=(clash,))


def test_one_record_cited_twice_with_the_same_content_is_one_evidence_row() -> None:
    """The control, and the real case: a roster row backs both the Person it mints and the
    membership claim it supports."""
    person = _person()
    organisation = _organisation()
    shared = _record("membership:XX00:P000001")
    person_sharing = ProposedEntity(
        key=person.key,
        canonical_name=person.canonical_name,
        lifecycle_status=person.lifecycle_status,
        external_ids=person.external_ids,
        record=shared,
    )
    batch = _batch(
        entities=(person_sharing, organisation),
        observations=(
            ProposedObservation(
                subject=person.key,
                predicate=Predicate.REPORTED_MEMBER_OF,
                object=organisation.key,
                record=shared,
            ),
        ),
    )
    records = batch.records()
    assert sorted(records) == ["committee:XX00", "membership:XX00:P000001"]


# ──────────────────────────────────────────────────────────────────────────────
# 3. The observation date — the one date that is not the source's
# ──────────────────────────────────────────────────────────────────────────────


def test_a_naive_retrieved_at_is_refused() -> None:
    """The day derived from it lands in `assertions.observed_on`; naive is ambiguous by a
    whole day at the boundary."""
    with pytest.raises(IntakeError, match="retrieved_at is naive"):
        # noqa justified: a NAIVE datetime is the input under test.
        _snapshot(retrieved_at=datetime(2026, 10, 5, 20, 48, 57))  # noqa: DTZ001


def test_observed_on_falls_back_to_the_retrieval_date() -> None:
    """All three `congress-legislators` files record `as_of: null`, so this is the live path.

    It asserts our OWN observation date, which is a recorded fact about the fetch, not a
    claim about the roster's accuracy.
    """
    assert _snapshot(as_of=None).observed_on == Observation(observed_on=date(2026, 10, 5))


def test_the_sources_own_as_of_wins_when_it_states_one() -> None:
    """The control. `source_published_at` and `retrieved_at` stay separate columns either
    way (SPEC §5.1), so a reader can tell which an observation rests on."""
    assert _snapshot(as_of=date(2025, 12, 31)).observed_on == Observation(
        observed_on=date(2025, 12, 31)
    )


def test_a_blank_completeness_statement_is_refused() -> None:
    """ADR-0008 §6: "A batch that cannot state its completeness is rejected at intake, not
    accepted as complete.\""""
    with pytest.raises(IntakeError, match="population_scope cannot be blank"):
        _snapshot(population_scope="   ")
    with pytest.raises(IntakeError, match="window cannot be blank"):
        _snapshot(window="")


def test_a_malformed_digest_is_refused() -> None:
    with pytest.raises(IntakeError, match="not 64 lowercase hex"):
        _snapshot(content_sha256="A" * 64)
    with pytest.raises(IntakeError, match="not 64 lowercase hex"):
        _record(version="abc")


# ──────────────────────────────────────────────────────────────────────────────
# 4. Content-derived identity, and that it is actually content-derived
# ──────────────────────────────────────────────────────────────────────────────


def _evidence_args(**overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "dataset_id": DATASET,
        "source_system_id": "urn:catalyst:gov-os:source_system:us-federal:example-source",
        "source_record_id": "membership:XX00:P000001",
        "source_version": DIGEST_B,
    }
    args.update(overrides)
    return args


def _assertion_args(**overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "dataset_id": DATASET,
        "subject_id": "urn:catalyst:gov-os:person:us-federal:3f2a0c1e-0000-4000-8000-000000000001",
        "predicate": Predicate.REPORTED_MEMBER_OF,
        "value_kind": ValueKind.ENTITY,
        "value": "urn:catalyst:gov-os:organization:us-federal:a-committee",
        "qualifiers": {},
        "temporal": Observation(observed_on=date(2026, 10, 5)),
        "production_method": ProductionMethod.STRUCTURED_EXTRACTION.value,
        "claim_kind": ClaimKind.REPORTED_OBSERVATION.value,
    }
    args.update(overrides)
    return args


def test_an_evidence_id_is_stable_and_shaped() -> None:
    first = evidence_id(**_evidence_args())
    assert first == evidence_id(**_evidence_args())
    assert is_content_id(first, segment="evidence")
    assert first.startswith("urn:catalyst:gov-os:evidence:sha256:")


@pytest.mark.parametrize(
    "field",
    ["dataset_id", "source_system_id", "source_record_id", "source_version"],
)
def test_every_evidence_field_changes_the_id(field: str) -> None:
    """A field in the payload that does not move the digest is decoration.

    FOUND BY THIS SHAPE OF TEST ELSEWHERE in this repo: `fact_identity`'s four collision
    routes were each a field that was in the row and not in the digest.
    """
    changed = "z" * 64 if field == "source_version" else "different"
    assert evidence_id(**_evidence_args()) != evidence_id(**_evidence_args(**{field: changed}))


def test_an_assertion_id_is_stable_and_shaped() -> None:
    first = assertion_id(**_assertion_args())
    assert first == assertion_id(**_assertion_args())
    assert is_content_id(first, segment="assertion")


def test_the_two_claim_dimensions_are_in_the_assertion_digest() -> None:
    """A `reported_observation` and an `institutional_event` over the same proposition are
    two claims. Sharing an id would make ADR-0014's gate G6 unenforceable at the storage
    layer.
    """
    observation = assertion_id(**_assertion_args())
    assert observation != assertion_id(
        **_assertion_args(claim_kind=ClaimKind.INSTITUTIONAL_EVENT.value)
    )
    assert observation != assertion_id(
        **_assertion_args(production_method=ProductionMethod.HUMAN_ENTRY.value)
    )


def test_the_observation_date_is_in_the_assertion_digest() -> None:
    """Two observations on different dates are two claims; one date is one claim."""
    assert assertion_id(**_assertion_args()) != assertion_id(
        **_assertion_args(temporal=Observation(observed_on=date(2026, 11, 5)))
    )


def test_an_assertion_payload_is_not_a_fact_payload() -> None:
    """`canonical_assertion_payload` spreads `canonical_fact_payload` and then sets its own
    `id_kind`. Written the other way round the spread would overwrite it, and the two id
    spaces would share a domain separator — which `_FACT_SCHEMA`'s own comment calls out.
    """
    from catalyst_spine.domain.fact_identity import canonical_assertion_payload

    payload = canonical_assertion_payload(**_assertion_args())
    assert payload["id_kind"] == "assertion_id/1"
    assert b'"id_kind":"assertion_id/1"' in canonical_bytes(payload)
    assert b"fact_id/1" not in canonical_bytes(payload)


@pytest.mark.parametrize("segment", ["evidence", "assertion"])
def test_the_new_segments_do_not_parse_as_entities(segment: str) -> None:
    """An evidence row and an assertion are not institutional entities.

    `test_fact_identity.py` already parametrises this over `CONTENT_ID_SEGMENTS`, which now
    includes both; this states it for the two added here so the property is visible at the
    point of addition rather than only in aggregate.
    """
    assert segment in CONTENT_ID_SEGMENTS
    with pytest.raises(IdentifierError, match="is not an entity type"):
        parse(f"urn:catalyst:gov-os:{segment}:sha256:{'0' * 64}")


def test_an_external_identifier_id_separates_every_column_it_is_keyed_on() -> None:
    """`pk_external_identifiers` is `id` ALONE, so the id must distinguish every row the
    existence check distinguishes — and it did not.

    It was `f"{entity_id}#{namespace}:{value}"`, while both the SELECT and
    `uq_external_identifiers_identifying` key on `source_system_id` too. Two source systems
    publishing one `(namespace, value)` for ONE entity therefore passed the SELECT and
    collided on the primary key. `dataset_id` was missing for the same reason one layer out:
    `entities` is keyed `(dataset_id, id)`, so one entity id legitimately exists in the
    `federal` and `demo` volumes at once.

    Asserted by varying ONE column at a time, which is the only way to catch a column that
    was dropped from the digest — a single "two ids differ" case passes while four of the
    five columns are ignored.
    """
    base = {
        "dataset_id": "federal",
        "entity_id": "urn:catalyst:gov-os:person:us-federal:" + ("a" * 8),
        "source_system_id": "urn:catalyst:gov-os:source_system:us-federal:clerk",
        "namespace": "bioguide",
        "value": "C001056",
    }
    minted = app_intake._external_identifier_id(**base)
    assert minted == app_intake._external_identifier_id(**base), "it must be deterministic"

    for column in base:
        other = app_intake._external_identifier_id(**{**base, column: base[column] + "-x"})
        assert other != minted, f"{column} is not in the id"

    # And no choice of separator can be forged from inside a value: these two rows differ
    # only in where the namespace ends, which a `#`/`:`-joined string could not tell apart.
    forged = app_intake._external_identifier_id(**{**base, "namespace": "bioguide:C001056"})
    smuggled = app_intake._external_identifier_id(**{**base, "value": ""})
    assert forged != minted
    assert forged != smuggled


# ──────────────────────────────────────────────────────────────────────────────
# 5. Slugs
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("House Committee on Agriculture", "house-committee-on-agriculture"),
        (
            "Committee on Banking, Housing, and Urban Affairs",
            "committee-on-banking-housing-and-urban-affairs",
        ),
        ("Joint Committee on Taxation", "joint-committee-on-taxation"),
        ("  Trailing and leading  ", "trailing-and-leading"),
        ("Already-Hyphenated", "already-hyphenated"),
    ],
)
def test_a_name_becomes_a_valid_urn_segment(name: str, expected: str) -> None:
    """And the result round-trips through `mint`, which applies the real charset rule."""
    from catalyst_spine.domain.identifiers import mint

    assert slug(name) == expected
    assert mint(EntityType.ORGANIZATION, "us-federal", slug(name)).slug == expected


def test_a_name_with_no_alphanumerics_raises_rather_than_inventing_a_slug() -> None:
    """An identifier that is immutable by design and meaningless by construction is worse
    than a finding about the source record."""
    with pytest.raises(IntakeError, match="yields no slug"):
        slug("—  ---  —")


# ──────────────────────────────────────────────────────────────────────────────
# 6. Snapshot loading and digest verification
# ──────────────────────────────────────────────────────────────────────────────


def test_the_committed_fixture_loads_and_verifies() -> None:
    loaded = load(FIXTURE)
    assert sorted(loaded) == [
        "congress-committee-membership-current",
        "congress-committees-current",
        "congress-legislators-current",
    ]
    for one in loaded.values():
        assert digest(one.content) == one.snapshot.content_sha256
        assert one.snapshot.as_of is None
        assert one.snapshot.retrieved_at == RETRIEVED
        assert one.snapshot.source_kind is SourceKind.PUBLIC_DATASET


def test_the_real_authority_snapshot_loads_and_verifies() -> None:
    """The sidecar for `docs/grounding/authorities/congress-legislators/`.

    This is the test that would catch the sidecar drifting from `MANIFEST.json` or from the
    bytes. It reads 1.4 MB of YAML digests and nothing else — no parsing, no database.
    """
    loaded = load(AUTHORITIES / "congress-legislators")
    assert sorted(loaded) == [
        "congress-committee-membership-current",
        "congress-committees-current",
        "congress-legislators-current",
    ]
    manifest = json.loads((AUTHORITIES / "MANIFEST.json").read_text())
    by_key = {a["key"]: a for a in manifest["authorities"]}
    for key, one in loaded.items():
        assert one.snapshot.content_sha256 == by_key[key]["sha256"], key
        assert one.snapshot.record_count == by_key[key]["record_count"], key
        assert one.snapshot.as_of is None, key


@pytest.fixture
def tampered(tmp_path: Path) -> Iterator[Path]:
    """A copy of the fixture with one byte of one file changed, manifest untouched."""
    import shutil

    target = tmp_path / "snapshot"
    shutil.copytree(FIXTURE, target)
    path = target / "committees-current.yaml"
    path.write_bytes(path.read_bytes() + b"\n# tampered\n")
    yield target


def test_tampered_bytes_are_refused_with_a_hard_failure(tampered: Path) -> None:
    """ADR-0008: "hash-verify-on-read with hard failure".

    Not a warning and not a fall-back to the computed digest: bytes that are not the bytes
    someone recorded have unknown provenance, and an evidence row citing unknown provenance
    is worse than no evidence row.
    """
    with pytest.raises(IntakeError, match="but the manifest declares"):
        load(tampered)


def test_an_absent_manifest_is_refused(tmp_path: Path) -> None:
    with pytest.raises(IntakeError, match=f"no {MANIFEST_NAME}"):
        load(tmp_path)


@pytest.mark.parametrize(
    "key",
    ["retrieved_at", "population_scope", "window", "content_sha256", "source_kind"],
)
def test_a_missing_required_manifest_key_is_refused(tmp_path: Path, key: str) -> None:
    """No defaults. An omitted `retrieved_at` would otherwise become "now" and an omitted
    `population_scope` would become "complete" — the two defaults this project refuses."""
    import shutil

    target = tmp_path / "snapshot"
    shutil.copytree(FIXTURE, target)
    manifest = json.loads((target / MANIFEST_NAME).read_text())
    del manifest["snapshots"][0][key]
    (target / MANIFEST_NAME).write_text(json.dumps(manifest))
    with pytest.raises(IntakeError, match=f"is missing \\['{key}'\\]"):
        load(target)


def test_an_omitted_as_of_is_refused_but_a_null_one_is_not(tmp_path: Path) -> None:
    """POSTGRES_PROJECTION.md §2's null-versus-absent rule, where it matters most: `null`
    says the author looked and the source publishes no currency date; an absent key says
    only that nobody asked."""
    import shutil

    target = tmp_path / "snapshot"
    shutil.copytree(FIXTURE, target)
    manifest = json.loads((target / MANIFEST_NAME).read_text())
    del manifest["snapshots"][0]["as_of"]
    (target / MANIFEST_NAME).write_text(json.dumps(manifest))
    with pytest.raises(IntakeError, match=r"omits \['as_of'\]"):
        load(target)

    # The control: `null` loads, and that is the live state of all three real files.
    manifest["snapshots"][0]["as_of"] = None
    (target / MANIFEST_NAME).write_text(json.dumps(manifest))
    assert load(target)["congress-committees-current"].snapshot.as_of is None


def test_an_unknown_manifest_key_is_refused(tmp_path: Path) -> None:
    """A closed vocabulary, so a typo is an error rather than a silently ignored field."""
    import shutil

    target = tmp_path / "snapshot"
    shutil.copytree(FIXTURE, target)
    manifest = json.loads((target / MANIFEST_NAME).read_text())
    manifest["snapshots"][0]["retreived_at"] = "2026-01-01T00:00:00Z"
    (target / MANIFEST_NAME).write_text(json.dumps(manifest))
    with pytest.raises(IntakeError, match="unknown keys"):
        load(target)


def test_a_local_path_cannot_escape_the_snapshot_directory(tmp_path: Path) -> None:
    import shutil

    target = tmp_path / "snapshot"
    shutil.copytree(FIXTURE, target)
    manifest = json.loads((target / MANIFEST_NAME).read_text())
    manifest["snapshots"][0]["local_path"] = "../../../etc/hosts"
    (target / MANIFEST_NAME).write_text(json.dumps(manifest))
    with pytest.raises(IntakeError, match="must not escape"):
        load(target)


# ──────────────────────────────────────────────────────────────────────────────
# 7. The congress-legislators adapter, over the committed fixture
# ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def batch() -> IntakeBatch:
    return cl.build(load(FIXTURE))


def test_the_adapter_is_registered_under_its_own_source_id() -> None:
    assert ADAPTERS[cl.SOURCE_ID] is cl.build
    assert adapter(cl.SOURCE_ID) is cl.build
    with pytest.raises(IntakeError, match="no intake adapter named"):
        adapter("not-a-source")


def test_the_adapter_refuses_an_incomplete_snapshot_directory() -> None:
    """A partial read would propose a roster smaller than the one published."""
    loaded = load(FIXTURE)
    del loaded[cl.MEMBERSHIP_KEY]
    with pytest.raises(IntakeError, match="does not declare"):
        cl.build(loaded)


def test_the_fixture_yields_the_counts_its_manifest_declares(batch: IntakeBatch) -> None:
    """Three parent committees with 11 nested subcommittees, 23 roster rows, 18 distinct
    members — one of whom has no legislator record.

    3 + 11 + 18 = 32 entities. 23 `REPORTED_MEMBER_OF` + 11 `REPORTED_COMPONENT_OF` = 34
    observations. 3 committee + 11 subcommittee + 17 legislator + 23 membership = 54 source
    records; the 11 subcommittee records are each cited TWICE — once by the entity whose name
    they state and once by the parentage observation whose nesting they state — and collapse
    to one evidence row apiece, which is what `records()` being keyed on
    `source_record_id` means.
    """
    organisations = [e for e in batch.entities if e.key.entity_type is EntityType.ORGANIZATION]
    people = [e for e in batch.entities if e.key.entity_type is EntityType.PERSON]
    parents = [e for e in organisations if e.key.namespace == cl.COMMITTEE_NAMESPACE]
    subcommittees = [e for e in organisations if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE]
    assert len(parents) == 3
    assert len(subcommittees) == 11
    assert len(organisations) == len(parents) + len(subcommittees)
    assert len(people) == 18
    assert len(batch.observations) == 34
    assert len(batch.records()) == 54


def test_every_committee_is_unresolved_and_named_verbatim(batch: IntakeBatch) -> None:
    """The load-bearing choice: a community dataset is not the instrument that establishes a
    congressional committee, so nothing here is publishable (SPEC §11.2)."""
    organisations = {
        e.key.value: e for e in batch.entities if e.key.entity_type is EntityType.ORGANIZATION
    }
    parents = sorted(
        e.key.value
        for e in batch.entities
        if e.key.entity_type is EntityType.ORGANIZATION
        and e.key.namespace == cl.COMMITTEE_NAMESPACE
    )
    assert parents == ["HSAG", "JSTX", "SSAF"]
    for entity in organisations.values():
        assert entity.lifecycle_status is LifecycleStatus.UNRESOLVED
        assert entity.lifecycle_status is not LifecycleStatus.ACTIVE
    # Verbatim from the source, not title-cased or normalised.
    assert organisations["HSAG"].canonical_name == "House Committee on Agriculture"
    assert organisations["HSAG"].slug == "house-committee-on-agriculture"


def test_every_person_carries_an_opaque_identifier_and_its_bioguide(batch: IntakeBatch) -> None:
    for entity in batch.entities:
        if entity.key.entity_type is not EntityType.PERSON:
            continue
        assert entity.slug is None, entity.key
        assert entity.key.namespace == "bioguide"
        identifying = {e.namespace for e in entity.external_ids if e.identifies_entity}
        assert "bioguide" in identifying


def test_fec_identifiers_are_stored_as_not_identifying_the_person(batch: IntakeBatch) -> None:
    """An FEC committee id identifies a CAMPAIGN COMMITTEE. It is the only list-valued
    namespace in the file, which is the shape a one-to-one person key cannot have."""
    fec = [
        external
        for entity in batch.entities
        for external in entity.external_ids
        if external.namespace == "fec"
    ]
    assert fec, "the fixture should contain at least one fec identifier"
    assert all(not external.identifies_entity for external in fec)
    # The control: every other namespace in the declaration says True.
    assert cl.IDENTIFIES_ENTITY["bioguide"] is True
    assert cl.IDENTIFIES_ENTITY["fec"] is False


def test_both_namespace_declarations_cover_exactly_the_same_namespaces(
    batch: IntakeBatch,
) -> None:
    """A namespace declared in one map and forgotten in the other is a guess waiting to be
    made, so `_external_ids` treats it as unclassified — and this pins that the two maps
    actually agree today rather than relying on the finding to catch it later.

    `batch` is a parameter so the fixture is built: a map that drifted would also have to
    produce an `unclassified_identifier_namespace` finding, and the fixture's only finding is
    the withheld legislator record.
    """
    assert set(cl.IDENTIFIES_ENTITY) == set(cl.CROSS_SOURCE_RESOLVABLE)
    assert [f.kind for f in batch.findings] == ["member_absent_from_legislator_roster"]


def test_only_bioguide_and_lis_are_declared_cross_source_resolvable() -> None:
    """THE JUDGEMENT, pinned so widening it is a deliberate edit with a reason attached.

    Both are assigned by Congress itself — the Biographical Directory and the Senate's own
    Legislative Information System — are permanent, and are one-to-one with a PERSON. `lis`
    is the namespace the duplicate-URN bug was reported against: a Senate adapter keyed on
    it could not see the `congress-legislators` row for the same senator.

    Everything else is withheld, and the module's declaration gives a per-namespace reason.
    The two worth restating here are the ones whose VALUES ARE NAMES: `wikipedia` and
    `ballotpedia` both hold `John Cornyn` in the committed fixture, and cross-source
    resolution on those would be name matching with extra steps — `catalyst-data` merged two
    "John Smith"s that way.
    """
    resolvable = {ns for ns, declared in cl.CROSS_SOURCE_RESOLVABLE.items() if declared}
    assert resolvable == {"bioguide", "lis"}
    for namespace in ("wikipedia", "ballotpedia", "wikidata", "thomas", "govtrack", "icpsr"):
        assert cl.CROSS_SOURCE_RESOLVABLE[namespace] is False, namespace

    # Nothing may be cross-source resolvable without identifying its entity — `fec` is the
    # one `identifies_entity=False`, and the declaration must not contradict it.
    assert cl.CROSS_SOURCE_RESOLVABLE["fec"] is False
    assert not {ns for ns in resolvable if not cl.IDENTIFIES_ENTITY[ns]}


def test_the_organisation_and_repository_keys_are_not_cross_source_resolvable(
    batch: IntakeBatch,
) -> None:
    """The three namespaces declared inline rather than through the maps.

    `thomas_id` is a Library of Congress code space whose issuing system was retired, so a
    second publisher using it would be copying this one rather than speaking as an
    independent authority — the same argument that makes the legislators file's `thomas`
    namespace `False`. `thomas_subcommittee_id` holds a composite THIS ADAPTER builds out of
    two fields, and nothing establishes that another publisher using the namespace string
    would mean the same construction. A `repository` value is a GitHub `owner/name` path,
    which a transfer reassigns.

    All three are asserted together because `cross_source_resolvable=True` on any of them
    narrows the identity triple to `(namespace, value)` for every source at once, which is
    the edit that turns a duplicate URN into two merged organisations.
    """
    inline = {"thomas_id", cl.SUBCOMMITTEE_NAMESPACE, "repository"}
    declared = {
        (external.namespace, external.cross_source_resolvable)
        for entity in (*batch.entities, batch.source_system)
        for external in entity.external_ids
        if external.namespace in inline
    }
    assert declared == {(namespace, False) for namespace in inline}


def test_an_unclassified_identifier_namespace_is_not_stored(batch: IntakeBatch) -> None:
    """SPEC §3.1 makes "entity or record?" a declared answer. Nothing defaults."""
    stored = {external.namespace for entity in batch.entities for external in entity.external_ids}
    assert stored <= set(cl.IDENTIFIES_ENTITY) | {
        "repository",
        "thomas_id",
        cl.SUBCOMMITTEE_NAMESPACE,
    }


def test_every_observation_is_an_observation_with_no_qualifiers(batch: IntakeBatch) -> None:
    """Two claim shapes, both `observed_on`-only, neither carrying a qualifier.

    The qualifier assertion is the load-bearing one for `REPORTED_COMPONENT_OF` in
    particular: its institutional twin `COMPONENT_OF` REQUIRES `scope`, and a `scope` the
    source never stated would re-identify every fact derived from the claim (SPEC §7.2). So
    the observation form supplies none and the derivation has to obtain one.
    """
    shapes = {
        Predicate.REPORTED_MEMBER_OF: (EntityType.PERSON, EntityType.ORGANIZATION),
        Predicate.REPORTED_COMPONENT_OF: (EntityType.ORGANIZATION, EntityType.ORGANIZATION),
    }
    assert {o.predicate for o in batch.observations} == set(shapes)
    for observation in batch.observations:
        subject_type, object_type = shapes[observation.predicate]
        assert observation.subject.entity_type is subject_type
        assert observation.object.entity_type is object_type
        # The source states no scope, no authority reference and no condition.
        assert observation.qualifiers == {}


def test_no_observation_carries_a_term_interval(batch: IntakeBatch) -> None:
    """The fixture's 17 legislator records hold dated terms. None becomes an interval.

    Asserted against the registry rather than against the predicate name, so a registry
    edit that gave `REPORTED_MEMBER_OF` an interval form would fail here.
    """
    for observation in batch.observations:
        entry = PREDICATES[observation.predicate]
        assert entry.temporal_forms == frozenset({TemporalKind.OBSERVED_ON})


def test_the_term_dates_are_nevertheless_retained_in_the_excerpt(batch: IntakeBatch) -> None:
    """SPEC §5.1 requires the source's own text and its explicitly extracted dates to be
    kept, so a reviewer can promote one to an `OCCUPIES` later with its own decision.

    Withholding a claim is not the same as discarding the data.
    """
    legislator_records = [
        record
        for record_id, record in batch.records().items()
        if record_id.startswith("legislator:")
    ]
    assert legislator_records
    assert any(
        '"start"' in record.excerpt and '"end"' in record.excerpt for record in legislator_records
    )


def test_rank_is_in_the_locator_and_not_in_the_version(batch: IntakeBatch) -> None:
    """ADR-0014: 20 of 41 differences over a 49-day window were rank shifts caused by other
    people's movements. Digesting `rank` would mint an evidence row for each.

    Both halves are asserted: it IS recorded (as a locator), and it does NOT move the
    digest. Checking only the second would pass on an adapter that dropped it entirely.
    """
    membership = {
        record_id: record
        for record_id, record in batch.records().items()
        if record_id.startswith("committee-membership:")
    }
    assert membership
    assert all("source_rank" in record.locator for record in membership.values())

    sample = next(iter(membership.values()))
    row = json.loads(sample.excerpt)["member"]
    assert "rank" in row, "the excerpt keeps the whole row, rank included"

    # What the adapter actually digested: the row WITHOUT rank.
    without_rank = {k: v for k, v in row.items() if k != "rank"}
    assert sample.source_version == cl._version(without_rank, key=sample.source_record_id)

    # And the exclusion is load-bearing: feeding rank back IN moves the digest, so a
    # version that included it would churn on every rank shift. Checking only the equality
    # above would pass on a `_version` that ignored its argument entirely.
    assert cl._version(row, key=sample.source_record_id) != sample.source_version
    shifted = {**row, "rank": row["rank"] + 1}
    assert cl._version(shifted, key=sample.source_record_id) != cl._version(
        row, key=sample.source_record_id
    )
    assert (
        cl._version({k: v for k, v in shifted.items() if k != "rank"}, key=sample.source_record_id)
        == sample.source_version
    )


def test_the_withheld_legislator_record_produces_a_finding(batch: IntakeBatch) -> None:
    """The fixture deliberately omits bioguide M000355's legislator record while keeping its
    roster row — a strict subset of the real snapshot that exercises a real path.

    The Person is still created, from the roster row's own `name`, with only its bioguide.
    Dropping the member would be the "missing means absent" error; composing a name from
    `first` + `last` would be the adapter inventing a string.
    """
    kinds = {f.kind for f in batch.findings}
    assert "member_absent_from_legislator_roster" in kinds
    finding = next(f for f in batch.findings if f.kind == "member_absent_from_legislator_roster")
    assert "M000355" in finding.detail
    assert finding.locator.startswith("membership:")

    person = next(e for e in batch.entities if e.key.value == "M000355")
    assert person.canonical_name == "Mitch McConnell"  # the roster row's own string
    assert [e.namespace for e in person.external_ids] == ["bioguide"]


def test_the_structural_checks_run_and_find_nothing_here(batch: IntakeBatch) -> None:
    """ADR-0016 §1's two intake checks. Neither CAN fire for a batch of Person->Organization
    observations, and they are wired in anyway — see the fire test below."""
    assert batch.structural_findings() == ()
    assert [f.kind for f in batch.findings] == ["member_absent_from_legislator_roster"]


def test_the_structural_checks_actually_fire() -> None:
    """The non-vacuity half. A batch of `REPORTED_OCCUPANT` claims introduces Seats, and an
    unplaced Seat must be reported — ADR-0016 §1, report-not-raise.

    Without this, `test_the_structural_checks_run_and_find_nothing_here` is satisfied by a
    `structural_findings()` that returns `()` unconditionally, which is the exact vacuity
    `tests/README.md` records being found in this suite before.
    """
    person = _person()
    seat = ProposedEntity(
        key=EntityKey(EntityType.SEAT, "plum", "SEAT-1"),
        canonical_name="An Office",
        lifecycle_status=LifecycleStatus.UNRESOLVED,
        external_ids=(ProposedExternalId("plum", "SEAT-1", True, False),),
        slug="an-office",
        record=_record("seat:SEAT-1"),
    )
    batch = _batch(
        entities=(person, seat),
        observations=(
            ProposedObservation(
                subject=person.key,
                predicate=Predicate.REPORTED_OCCUPANT,
                object=seat.key,
                record=_record("occupancy:SEAT-1:P000001"),
            ),
        ),
    )
    findings = batch.structural_findings()
    assert [f.kind for f in findings] == ["unplaced_seat"]
    assert "REPORTED_OCCUPANT" in findings[0].detail


def test_the_batch_digest_changes_with_the_bytes_and_not_otherwise() -> None:
    """The command id is derived from this, so it is the whole of idempotence layer 1."""
    first = _batch()
    assert first.batch_digest == _batch().batch_digest
    assert (
        first.batch_digest != _batch(snapshots=(_snapshot(content_sha256=DIGEST_B),)).batch_digest
    )
    # A different observation COUNT does not change the digest — the digest is over the
    # INPUTS, and a parser change over the same bytes must still replay. SPEC §12.3 keys
    # batch idempotency on "snapshot ... identity and canonical payload"; the payload
    # carries the counts, so the command is still a 409 rather than a silent replay.
    assert first.batch_digest == _batch(observations=()).batch_digest


def test_a_finding_cannot_be_blank() -> None:
    with pytest.raises(IntakeError, match="cannot be blank"):
        Finding(kind="", detail="d", locator="l")


# ──────────────────────────────────────────────────────────────────────────────
# 8. Subcommittees — the composite key, the parentage observation, and the two
#    silent merges that a weaker key would have caused
# ──────────────────────────────────────────────────────────────────────────────


def _edited_snapshot(tmp_path: Path, filename: str, mutate: Any) -> Path:
    """A copy of the fixture with one YAML file rewritten and its digest re-declared.

    The digest IS updated, unlike the `tampered` fixture above: this helper exists to vary
    the DATA, and a load that refused on the digest would never reach the adapter. The
    manifest's `population_scope` is left alone — it is free text about completeness and
    these edits do not change what population the file covers.
    """
    import shutil

    target = tmp_path / "snapshot"
    shutil.copytree(FIXTURE, target)
    path = target / filename
    document = yaml.safe_load(path.read_text())
    path.write_text(yaml.safe_dump(mutate(document), sort_keys=False, allow_unicode=True))
    manifest = json.loads((target / MANIFEST_NAME).read_text())
    for entry in manifest["snapshots"]:
        if entry["local_path"] == filename:
            entry["content_sha256"] = digest(path.read_bytes())
    (target / MANIFEST_NAME).write_text(json.dumps(manifest))
    return target


def test_the_composite_key_is_the_publishers_own_roster_key(batch: IntakeBatch) -> None:
    """`HSAG` + `15` = `HSAG15`, which is the string the membership file uses as a key.

    This is the whole join, and it is asserted in both directions over the fixture: every
    subcommittee entity's key value is a composite, and the two subcommittee rosters the
    fixture keeps resolve to the entities those composites name.
    """
    assert cl.composite_code("HSAG", {"thomas_id": "15"}) == "HSAG15"

    subcommittees = {
        e.key.value: e for e in batch.entities if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE
    }
    assert sorted(subcommittees) == [
        "HSAG03",
        "HSAG14",
        "HSAG15",
        "HSAG16",
        "HSAG22",
        "HSAG29",
        "SSAF13",
        "SSAF14",
        "SSAF15",
        "SSAF16",
        "SSAF17",
    ]
    # The rosters the fixture keeps are keyed by two of those composites, and the membership
    # observations land on the entities they name rather than on their parents.
    objects = {
        o.object.value
        for o in batch.observations
        if o.predicate is Predicate.REPORTED_MEMBER_OF
        and o.object.namespace == cl.SUBCOMMITTEE_NAMESPACE
    }
    assert objects == {"HSAG15", "SSAF15"}


def test_the_bare_local_suffix_merges_eight_real_committees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """THE MUTATION, run rather than described: key a subcommittee on its bare `thomas_id`.

    The fixture carries the collision on purpose — HSAG and SSAF each have a subcommittee
    `14`, `15` and `16` — so a key built on the suffix alone proposes three entity keys
    twice, and `IntakeBatch` refuses the batch NAMING them. Without this test the composite
    key is an assertion about a string in a docstring; with it, the collision is a failure
    an author sees.

    Over the full snapshot the same mutation merges far more: 31 of 36 suffixes are reused,
    and suffix `15` alone belongs to HSAG, HSAP, HSII, HSSY, SSAF, SSAS, SSEV and SSFR.
    """

    def bare_suffix(parent_code: str, record: Any) -> str:
        """THE MUTATION. Everything else about the adapter is unchanged."""
        return str(record[cl.COMMITTEE_NAMESPACE])

    monkeypatch.setattr(cl, "composite_code", bare_suffix)
    with pytest.raises(IntakeError, match="two proposals share one entity key") as raised:
        cl.build(load(FIXTURE))
    message = str(raised.value)
    for suffix in ("14", "15", "16"):
        assert f"{cl.SUBCOMMITTEE_NAMESPACE}:{suffix}" in message, message
    # The control: the real key does not collide, so the refusal above is about the mutation
    # and not about something the batch always does.
    monkeypatch.undo()
    assert cl.build(load(FIXTURE))


def test_the_name_alone_merges_five_real_subcommittees() -> None:
    """THE SECOND MUTATION, one level up from the key: mint the slug from the name alone.

    A non-person URN comes from the slug, and `entities` inserts `ON CONFLICT (id) DO
    NOTHING` — so two subcommittees minting one slug resolve to ONE row with both
    identifiers attached and nothing raised. This is therefore the one collision a key test
    cannot catch, and it is checked over the REAL snapshot because the fixture's 11 names
    happen not to collide.

    Measured: 12 name groups cover 29 of the 181 subcommittees, and "Oversight and
    Investigations" is the name of five different bodies.
    """
    real = cl.build(load(AUTHORITIES / "congress-legislators"))
    subcommittees = [e for e in real.entities if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE]
    assert len(subcommittees) == 181

    # As built: every slug distinct, so every URN is distinct.
    slugs = [e.slug for e in subcommittees]
    assert len(set(slugs)) == len(slugs)

    # The mutation: name-only slugs, which is what `_organisation` does for a PARENT.
    naive = [slug(e.canonical_name) for e in subcommittees]
    collisions = {s for s in naive if naive.count(s) > 1}
    assert len(naive) - len(set(naive)) == 29 - len(collisions), (
        "the name collisions measured in the snapshot have changed; re-measure before "
        "relaxing anything here"
    )
    assert "oversight-and-investigations" in collisions
    assert naive.count("oversight-and-investigations") == 5
    # And the parents are the control: their names ARE unique, which is why their slugs
    # carry no code.
    parents = [e.canonical_name for e in real.entities if e.key.namespace == "thomas_id"]
    assert len(set(parents)) == len(parents) == 49


def test_every_subcommittee_is_reported_inside_exactly_one_parent(batch: IntakeBatch) -> None:
    """One `REPORTED_COMPONENT_OF` per subcommittee, pointing at the parent's own key.

    The object is resolved by the four-character `thomas_id`, never by the composite's first
    four characters as a string: the parent is an entity this batch proposed, and a
    subcommittee whose parent could not be mapped is reported and skipped rather than minted
    with a parent reference nothing supplies.
    """
    parentage = [o for o in batch.observations if o.predicate is Predicate.REPORTED_COMPONENT_OF]
    subcommittees = [e for e in batch.entities if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE]
    assert len(parentage) == len(subcommittees) == 11

    by_subject = {o.subject.value: o for o in parentage}
    assert set(by_subject) == {e.key.value for e in subcommittees}
    for value, observation in by_subject.items():
        assert observation.object.namespace == cl.COMMITTEE_NAMESPACE
        assert observation.object.value == value[: len(observation.object.value)]
        assert observation.object.entity_type is EntityType.ORGANIZATION
    assert {o.object.value for o in parentage} == {"HSAG", "SSAF"}


def test_the_nesting_is_the_evidence_for_both_the_name_and_the_parentage(
    batch: IntakeBatch,
) -> None:
    """ONE source record, cited by the entity and by the parentage observation.

    They are the same statement — the subtree that names the body is the subtree that places
    it — so two evidence rows would be two versions of one record, which
    `evidence_records`' uniqueness on `(record, version)` cannot store. The excerpt carries
    the PARENT CODE, which is what makes the record evidence for the containment rather than
    only for the name.
    """
    observation = next(
        o
        for o in batch.observations
        if o.predicate is Predicate.REPORTED_COMPONENT_OF and o.subject.value == "HSAG15"
    )
    entity = next(e for e in batch.entities if e.key.value == "HSAG15")
    assert entity.record == observation.record
    assert observation.record.source_record_id == "subcommittee:HSAG15"
    assert '"committee":"HSAG"' in observation.record.excerpt.replace(" ", "")
    assert '"Forestry and Horticulture"' in observation.record.excerpt
    assert observation.record.locator["pointer"] == "/0/subcommittees/0"
    assert observation.record.locator["snapshot"] == cl.COMMITTEES_KEY
    # And it is a DIFFERENT record from the parent committee's, whose digest excludes the
    # subcommittees subtree precisely so a subcommittee edit does not churn it.
    parent = next(e for e in batch.entities if e.key.value == "HSAG")
    assert parent.record is not None
    assert parent.record.source_record_id == "committee:HSAG"
    assert parent.record.source_version != observation.record.source_version


def test_a_subcommittee_identity_survives_a_reordering_of_its_parents_list(
    tmp_path: Path,
) -> None:
    """Identity and record version are LOGICAL; only the RFC 6901 locator is positional.

    The publisher keeps each committee's `subcommittees` list in no documented order, so a
    reordering must cost nothing: same entity keys, same URNs, same record versions, and no
    new evidence rows. A positional `source_record_id` would have made every reorder a fresh
    record for every subcommittee in that committee.
    """

    def reverse_hsag(document: Any) -> Any:
        for committee in document:
            if committee["thomas_id"] == "HSAG":
                committee["subcommittees"] = list(reversed(committee["subcommittees"]))
        return document

    reordered = cl.build(load(_edited_snapshot(tmp_path, "committees-current.yaml", reverse_hsag)))
    original = cl.build(load(FIXTURE))

    def by_key(b: IntakeBatch) -> dict[str, Any]:
        return {
            e.key.value: (e.canonical_name, e.slug, e.record.source_version if e.record else None)
            for e in b.entities
            if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE
        }

    assert by_key(reordered) == by_key(original)
    assert sorted(reordered.records()) == sorted(original.records())

    # The control: the POINTER did move, so the comparison above is not over a file that
    # failed to change.
    def pointer(b: IntakeBatch, record_id: str) -> Any:
        return b.records()[record_id].locator["pointer"]

    assert pointer(reordered, "subcommittee:HSAG15") != pointer(original, "subcommittee:HSAG15")
    assert pointer(reordered, "subcommittee:SSAF15") == pointer(original, "subcommittee:SSAF15")


def test_a_subcommittee_is_unresolved_and_asserts_no_lifecycle(batch: IntakeBatch) -> None:
    """Minted like its parents and for a stronger reason: a subcommittee is constituted by
    the parent committee's rules at the start of a Congress, and no rule has been retrieved.

    NO `LIFECYCLE_STATUS` observation is proposed in either direction. Presence in this
    snapshot does not establish the body, and absence from a later one would not abolish it —
    a subcommittee can be renamed, merged or restructured, and ADR-0014's roster-diff finding
    is the standing evidence that absence in this publisher's data is not departure.
    """
    for entity in batch.entities:
        if entity.key.namespace != cl.SUBCOMMITTEE_NAMESPACE:
            continue
        assert entity.lifecycle_status is LifecycleStatus.UNRESOLVED
        assert entity.lifecycle_status is not LifecycleStatus.ACTIVE
        assert entity.lifecycle_status is not LifecycleStatus.ABOLISHED
    assert not [o for o in batch.observations if o.predicate is Predicate.LIFECYCLE_STATUS]


def test_nothing_in_the_batch_asserts_institutional_containment(batch: IntakeBatch) -> None:
    """The derivation is NOT done here. `COMPONENT_OF` appears nowhere in the proposal.

    It could not, in fact — it is inadmissible at intake — and that is the point: the
    withholding is enforced by the type rather than left to this adapter's restraint. The
    assertion is kept anyway so that a future author who makes `COMPONENT_OF` admissible
    discovers that this adapter must still not produce one without an instrument stating the
    scope it requires.
    """
    assert Predicate.COMPONENT_OF not in {o.predicate for o in batch.observations}
    assert "scope" not in {key for o in batch.observations for key in o.qualifiers}


def test_an_empty_subcommittee_roster_is_a_finding_and_not_an_empty_body(
    tmp_path: Path,
) -> None:
    """A published EMPTY LIST is not an absent key, and neither is "this body has no members".

    The real snapshot publishes two of these (`SSCM39`, `SSJU27`). ADR-0014 requires they
    render `unknown` rather than as a membership-free body, so intake proposes no observation
    and reports the distinction rather than letting zero rows look like zero members.
    """

    def empty_hsag15(document: Any) -> Any:
        document["HSAG15"] = []
        return document

    target = _edited_snapshot(tmp_path, "committee-membership-current.yaml", empty_hsag15)
    built = cl.build(load(target))

    empty = [f for f in built.findings if f.kind == "empty_roster"]
    assert [f.locator for f in empty] == ["membership:HSAG15"]
    assert "EMPTY LIST" in empty[0].detail
    assert not [
        o
        for o in built.observations
        if o.predicate is Predicate.REPORTED_MEMBER_OF and o.object.value == "HSAG15"
    ]
    # The ENTITY is still minted and still reported inside its parent: the roster is empty,
    # the body is not absent.
    assert any(e.key.value == "HSAG15" for e in built.entities)
    assert any(
        o.subject.value == "HSAG15" and o.predicate is Predicate.REPORTED_COMPONENT_OF
        for o in built.observations
    )
    # The control: unedited, that roster yields its one observation and no such finding.
    assert not [f for f in cl.build(load(FIXTURE)).findings if f.kind == "empty_roster"]


def test_a_roster_for_an_undeclared_subcommittee_is_reported_not_minted(
    tmp_path: Path,
) -> None:
    """A six-character roster key the committees file does not nest.

    Minting a body from the key alone would give it no name the source stated, and splitting
    the composite to invent a parent would be worse: the four leading characters of a key
    this file never declared are not evidence of anything.
    """

    def add_unknown(document: Any) -> Any:
        document["HSAG99"] = [{"name": "A Member", "bioguide": "T000467", "rank": 1}]
        return document

    built = cl.build(
        load(_edited_snapshot(tmp_path, "committee-membership-current.yaml", add_unknown))
    )
    orphan = [f for f in built.findings if f.kind == "roster_without_committee"]
    assert [f.locator for f in orphan] == ["membership:HSAG99"]
    assert not any(e.key.value == "HSAG99" for e in built.entities)
    assert not any(o.object.value == "HSAG99" for o in built.observations)


def test_a_local_suffix_of_the_wrong_length_is_reported_not_padded(tmp_path: Path) -> None:
    """`composite_code` refuses rather than normalising, and the batch keeps its other 10.

    A one-character suffix padded to two would silently claim some other subcommittee's
    roster key; a three-character one would claim a key that matches nothing. Both are source
    changes this adapter has not been shown, so both are findings — and ADR-0016 §1's
    report-not-refuse contract means one malformed subtree does not cost the rest.
    """

    def break_one(document: Any) -> Any:
        for committee in document:
            if committee["thomas_id"] == "HSAG":
                committee["subcommittees"][0]["thomas_id"] = "5"
        return document

    built = cl.build(load(_edited_snapshot(tmp_path, "committees-current.yaml", break_one)))
    bad = [f for f in built.findings if f.kind == "unmappable_subcommittee"]
    assert [f.locator for f in bad] == ["committee:HSAG/subcommittees/0"]
    assert "'5'" in bad[0].detail
    assert len([e for e in built.entities if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE]) == 10
    assert not any(e.key.value in {"HSAG5", "HSAG05"} for e in built.entities)


def test_a_subcommittees_field_that_is_not_a_list_is_a_hard_failure(tmp_path: Path) -> None:
    """RAISED, not reported, and the line between the two is worth stating.

    A malformed local suffix (above) is a RECORD this adapter cannot map, so ADR-0016 §1's
    report-not-refuse contract applies and the other ten subcommittees are kept. A
    `subcommittees` field that is not a list is a SHAPE the publisher does not produce — the
    same class as `committees-current.yaml` not being a sequence — and reading it as empty
    would propose "this committee has no components" from a snapshot that says nothing of
    the kind. 18 of 49 committees genuinely have no `subcommittees` key, so absent and
    malformed must not resolve to the same answer.
    """

    def wreck(document: Any) -> Any:
        for committee in document:
            if committee["thomas_id"] == "HSAG":
                committee["subcommittees"] = "Forestry and Horticulture"
        return document

    with pytest.raises(IntakeError, match="is str, not a list"):
        cl.build(load(_edited_snapshot(tmp_path, "committees-current.yaml", wreck)))

    # The control: ABSENT is fine and means what it says. JSTX carries no `subcommittees`
    # key in the fixture and yields no subcommittee and no finding.
    def drop(document: Any) -> Any:
        for committee in document:
            committee.pop("subcommittees", None)
        return document

    bare = cl.build(load(_edited_snapshot(tmp_path / "bare", "committees-current.yaml", drop)))
    assert not [e for e in bare.entities if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE]
    assert not [f for f in bare.findings if "subcommittee" in f.kind]


def test_the_real_snapshot_subcommittee_keys_match_the_membership_files_own_keys() -> None:
    """The join asserted against the SOURCE, in both directions, over all 181.

    This is the measurement the composite key rests on: every six-character roster key in
    `committee-membership-current.yaml` names a subcommittee nested in
    `committees-current.yaml`, and every nested subcommittee has a roster. A one-directional
    check would pass on an adapter that read half of them.
    """
    loaded = load(AUTHORITIES / "congress-legislators")
    rosters = yaml.safe_load(loaded[cl.MEMBERSHIP_KEY].content.decode("utf-8"))
    composites = {code for code in rosters if len(code) == 6}
    built = cl.build(loaded)
    minted = {e.key.value for e in built.entities if e.key.namespace == cl.SUBCOMMITTEE_NAMESPACE}
    assert len(composites) == len(minted) == 181
    assert composites == minted
    assert {code for code in rosters if len(code) == 4} == {
        e.key.value for e in built.entities if e.key.namespace == cl.COMMITTEE_NAMESPACE
    }
    assert {len(code) for code in rosters} == {4, 6}


def test_the_real_snapshot_yields_the_counts_the_source_publishes() -> None:
    """49 + 181 organisations, 1,340 + 2,555 roster rows, 181 parentage observations.

    Counted off the source rather than off the adapter: the roster totals are the lengths of
    the published lists, so a parser that dropped rows would fail here rather than agree with
    itself.
    """
    loaded = load(AUTHORITIES / "congress-legislators")
    rosters = yaml.safe_load(loaded[cl.MEMBERSHIP_KEY].content.decode("utf-8"))
    parent_rows = sum(len(rows) for code, rows in rosters.items() if len(code) == 4)
    sub_rows = sum(len(rows) for code, rows in rosters.items() if len(code) == 6)
    assert (parent_rows, sub_rows) == (1340, 2555)

    built = cl.build(loaded)
    membership = [o for o in built.observations if o.predicate is Predicate.REPORTED_MEMBER_OF]
    parentage = [o for o in built.observations if o.predicate is Predicate.REPORTED_COMPONENT_OF]
    assert len(membership) == parent_rows + sub_rows
    assert len(parentage) == 181
    organisations = [e for e in built.entities if e.key.entity_type is EntityType.ORGANIZATION]
    assert len(organisations) == 49 + 181
    # The two empty rosters are the only findings, and they are findings rather than silence.
    assert sorted(f.locator for f in built.findings) == [
        "membership:SSCM39",
        "membership:SSJU27",
    ]
    assert {f.kind for f in built.findings} == {"empty_roster"}
