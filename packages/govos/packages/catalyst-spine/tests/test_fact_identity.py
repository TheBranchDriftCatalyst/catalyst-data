"""Content-derived identifiers: four collision routes, closed and pinned.

These ids are IMMUTABLE AFTER PUBLICATION. `fact_versions` is append-only and
`published_facts` holds one pointer per `fact_id`, so a changed field list or a changed
serialisation re-identifies every proposition ever published while the old rows keep
their old ids forever. There is no migration that fixes it.

Two kinds of test therefore carry the weight, and they fail for different reasons:

1. **Per-field pairs** (`_FIELD_PAIRS`). For every field in the canonical payload, two
   inputs that differ in EXACTLY that field, asserted to produce different ids. A field
   dropped from the hash fails the pair for that field by name. The parametrisation is
   checked for COMPLETENESS against the payload's own key set, so a field added without a
   pair fails too — the alternative, a hand-maintained list of "fields we check", passes
   forever after someone edits the list.
2. **Golden vectors** with literal digests AND the literal canonical bytes they are the
   digest of. A golden digest whose only check is the code that produced it is a
   tautology; pinning the bytes beside it means a reader can verify the pair with
   `shasum -a 256` and nothing else, and a changed serialisation fails loudly with a
   readable diff rather than an opaque hex mismatch.

The database tripwire tests read their regexes OUT OF THE LIVE MODEL rather than from a
copy, for a recorded reason: `fact_versions`' constraint was once written
`fact_id !~ ':rev[0-9]+'`, SQLAlchemy ate `:rev` as a bind parameter, and the deployed
CHECK read `'NULL[0-9]+'` — so it accepted `urn:fact:x:rev42`, the one string it existed
to forbid. A test comparing against a copied pattern would have agreed with the broken
constraint. See `test_the_tripwire_patterns_are_the_live_ones`.
"""

from __future__ import annotations

import inspect
import json
import re
from datetime import date
from types import MappingProxyType
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from catalyst_spine.domain.commands import PayloadError
from catalyst_spine.domain.enums import (
    ConflictKind,
    EndOpenness,
    Predicate,
    PublicationMode,
    StartOpenness,
    TemporalKind,
)
from catalyst_spine.domain.fact_identity import (
    CONTENT_ID_SEGMENTS,
    DIGEST_ALGORITHM,
    DIGEST_LENGTH,
    FactIdentityError,
    canonical_bytes,
    canonical_conflict_payload,
    canonical_derivation_payload,
    canonical_fact_payload,
    canonical_publication_payload,
    conflict_id,
    derivation_id,
    fact_id,
    is_content_id,
    publication_id,
)
from catalyst_spine.domain.identifiers import PREFIX, IdentifierError, parse
from catalyst_spine.domain.predicates import ValueKind
from catalyst_spine.domain.temporal import DatedInterval, Observation, UnknownTime

# ──────────────────────────────────────────────────────────────────────────────
# Fixtures-as-constants. Real federal shapes, so a failure reads as a sentence.
# ──────────────────────────────────────────────────────────────────────────────

DATASET = "federal"
SEAT = "urn:catalyst:gov-os:seat:us-federal:attorney-general"
SEAT_B = "urn:catalyst:gov-os:seat:us-federal:deputy-attorney-general"
ORG = "urn:catalyst:gov-os:organization:us-federal:department-of-justice"
ORG_B = "urn:catalyst:gov-os:organization:us-federal:federal-bureau-of-investigation"
PERSON = "urn:catalyst:gov-os:person:us-federal:0d1f2e3a-4b5c-4d6e-8f90-a1b2c3d4e5f6"
PERSON_B = "urn:catalyst:gov-os:person:us-federal:1e2f3a4b-5c6d-4e7f-8091-b2c3d4e5f607"
TENURE = DatedInterval(date(2021, 3, 11), date(2025, 1, 20))


def _occupies(**overrides: Any) -> dict[str, Any]:
    """An OCCUPIES fact: entity-valued, fully dated, no via_seat. The ordinary case."""
    base: dict[str, Any] = {
        "dataset_id": DATASET,
        "subject_id": PERSON,
        "predicate": Predicate.OCCUPIES,
        "value_kind": ValueKind.ENTITY,
        "value": SEAT,
        "qualifiers": {"capacity": "substantive"},
        "temporal": TENURE,
    }
    return base | overrides


def _heads(**overrides: Any) -> dict[str, Any]:
    """A derived HEADS fact — the only predicate that may name a `via_seat_id`."""
    base: dict[str, Any] = {
        "dataset_id": DATASET,
        "subject_id": PERSON,
        "predicate": Predicate.HEADS,
        "value_kind": ValueKind.ENTITY,
        "value": ORG,
        "qualifiers": {"capacity": "substantive", "leadership_kind": "executive_head"},
        "temporal": TENURE,
        "via_seat_id": SEAT,
    }
    return base | overrides


_MISSING = object()


def _differing_keys(left: dict[str, Any], right: dict[str, Any]) -> set[str]:
    return {
        key
        for key in left.keys() | right.keys()
        if left.get(key, _MISSING) != right.get(key, _MISSING)
    }


# ──────────────────────────────────────────────────────────────────────────────
# The form, and the two patterns `fact_versions` refuses
# ──────────────────────────────────────────────────────────────────────────────

#: The constraint whose text these tests read. Named here so a rename fails with a
#: `StopIteration` pointing at this constant rather than at an unrelated assertion.
_TRIPWIRE_CONSTRAINT = "ck_fact_versions_fact_id_embeds_no_date_or_revision"


def _tripwire_patterns() -> tuple[str, ...]:
    """The regexes `fact_versions` actually refuses, read from the live model.

    Imported INSIDE the function, not at module scope. `infrastructure` is a different
    layer and a different author's territory; a syntax error over there should fail the
    three tests that depend on the schema, not every test in this file.

    PostgreSQL's POSIX regexes and Python's `re` diverge in general (POSIX prefers the
    longest match, `re` the leftmost-first), but not for these two: both are plain
    alternations of literals and bounded quantifiers, and `re.search` answers the same
    yes/no as `~` for them.
    """
    from sqlalchemy import CheckConstraint

    from catalyst_spine.infrastructure.db.models import Base

    table = Base.metadata.tables["fact_versions"]
    constraint = next(c for c in table.constraints if c.name == _TRIPWIRE_CONSTRAINT)
    assert isinstance(constraint, CheckConstraint)
    return tuple(re.findall(r"!~\s*'([^']*)'", str(constraint.sqltext)))


def test_the_tripwire_patterns_are_the_live_ones() -> None:
    """Guard the guard: the extracted patterns must still catch what they are for.

    Without this, every tripwire assertion below is vacuous in two different ways. If the
    extraction regex stopped matching, `_tripwire_patterns()` returns `()` and
    `any(...)` over an empty tuple is False — so "no pattern matches our id" would pass
    while checking nothing. And if the `:rev` BIND-PARAMETER ACCIDENT were reintroduced,
    the second pattern would read `NULL[0-9]+`, the `-rev42` control would stop matching,
    and this test fails — which makes this file an independent detector for the bug that
    shipped undetected through all of Milestone B.
    """
    patterns = _tripwire_patterns()
    assert len(patterns) == 2, (
        f"expected two quoted regexes in {_TRIPWIRE_CONSTRAINT}, extracted {patterns!r}. "
        f"Either the constraint changed shape or the extraction is broken — and a broken "
        f"extraction makes every assertion in this section vacuous."
    )
    assert any(re.search(p, "urn:catalyst:gov-os:fact:2026-10-07") for p in patterns), (
        f"the date pattern no longer catches an embedded date: {patterns!r}"
    )
    assert any(re.search(p, "urn:catalyst:gov-os:fact:x-rev42") for p in patterns), (
        f"the revision pattern no longer catches `-rev42`: {patterns!r}. If it reads "
        f"'NULL[0-9]+', SQLAlchemy has eaten `:rev` as a bind parameter again."
    )


@pytest.mark.parametrize("segment", CONTENT_ID_SEGMENTS)
def test_every_minted_form_renders_exactly(segment: str) -> None:
    """The shape, pinned. `urn:catalyst:gov-os:<kind>:sha256:<64 hex>`.

    Pinned against a LITERAL rather than against an f-string over the module's own
    constants, following `test_identifiers.py::test_one_nid_with_hierarchy_inside`: a
    re-derived expectation checks that an f-string is an f-string. The literal pins the
    separator, the ordering and the algorithm name at once — and these ids are immutable,
    so the literal is the thing that actually matters.
    """
    assert f"{PREFIX}{segment}:{DIGEST_ALGORITHM}:" == f"urn:catalyst:gov-os:{segment}:sha256:"


def test_the_minted_ids_cannot_match_the_schemas_own_tripwire() -> None:
    """`fact_id_embeds_no_date_or_revision`, proven rather than asserted in a comment.

    POSTGRES_PROJECTION.md §2: a `fact_id` "does not contain an officeholder's display
    name, a model-run timestamp, or a graph's current revision." The structural reason
    this form cannot match is that the digest alphabet is `[0-9a-f]`: no `-` for the date
    pattern's separators, and no `r` or `v` for `rev`. The only hyphen in the whole string
    is in the constant `gov-os`, nowhere near a digit.
    """
    patterns = _tripwire_patterns()
    minted = [
        fact_id(**_occupies()),
        fact_id(**_heads()),
        # An interval whose dates ARE the thing the pattern looks for, to show the dates
        # are hashed rather than embedded.
        fact_id(**_occupies(temporal=DatedInterval(date(2026, 10, 7), date(2026, 10, 8)))),
        # A dataset id that is itself a date — the case that would trip the pattern if the
        # dataset were spelled out in the clear instead of hashed.
        fact_id(**_occupies(dataset_id="2026-10-07")),
        publication_id(
            dataset_id=DATASET,
            fact_id=fact_id(**_occupies()),
            publication_mode=PublicationMode.INSTITUTIONAL,
            eligible_derivation_ids=[],
            rule_versions=[],
            decision_ids=["decision-1"],
        ),
    ]
    for identifier in minted:
        for pattern in patterns:
            assert not re.search(pattern, identifier), (
                f"{identifier} matches {pattern!r} — `fact_versions` would refuse it"
            )


@given(
    dataset=st.text(min_size=1, max_size=24).filter(lambda s: bool(s.strip())),
    subject=st.text(min_size=1, max_size=24).filter(lambda s: bool(s.strip())),
    value=st.text(min_size=1, max_size=24).filter(lambda s: bool(s.strip())),
    day=st.dates(min_value=date(1, 1, 1), max_value=date(2199, 12, 31)),
)
def test_no_input_can_put_a_date_or_revision_into_an_id(
    dataset: str, subject: str, value: str, day: date
) -> None:
    """The structural argument, over arbitrary inputs including date-shaped ones.

    `test_the_minted_ids_cannot_match_the_schemas_own_tripwire` checks chosen inputs; this
    checks that NO input can reach the id text, which is the actual property — the inputs
    are hashed, so the id's character set is fixed by the digest alphabet and the constant
    prefix regardless of what went in.
    """
    patterns = _tripwire_patterns()
    identifier = fact_id(
        **_occupies(dataset_id=dataset, subject_id=subject, value=value, temporal=Observation(day))
    )
    suffix = identifier.removeprefix(f"{PREFIX}fact:{DIGEST_ALGORITHM}:")
    assert len(suffix) == DIGEST_LENGTH
    assert set(suffix) <= set("0123456789abcdef")
    for pattern in patterns:
        assert not re.search(pattern, identifier)


@pytest.mark.parametrize("segment", CONTENT_ID_SEGMENTS)
def test_a_content_id_does_not_parse_as_an_entity(segment: str) -> None:
    """A fact is not an institutional entity and must not be resolvable as one.

    The same property `command_boundary.event_id` has, and for the same reason: an
    identifier the graph could resolve is an identifier something will try to draw.

    The MESSAGE is asserted, not just the refusal. `parse()` has four distinct rejection
    paths and three of them would be the wrong answer here — a segment-count complaint
    would say the id is malformed, which it is not. The honest refusal is that the type
    segment is closed and names no table.
    """
    digest = "0" * DIGEST_LENGTH
    with pytest.raises(IdentifierError, match="is not an entity type"):
        parse(f"{PREFIX}{segment}:{DIGEST_ALGORITHM}:{digest}")


def test_is_content_id_recognises_its_own_output_and_rejects_an_entity_urn() -> None:
    """A shape check for a boundary that must not accept an entity URN as a fact id."""
    minted = fact_id(**_occupies())
    assert is_content_id(minted)
    assert is_content_id(minted, segment="fact")
    assert not is_content_id(minted, segment="publication")
    assert not is_content_id(SEAT)
    # A truncated or uppercased digest is not this form. Uppercase matters: the DB
    # tripwire's `[^a-z0-9]` class treats an uppercase letter as a separator, so an
    # uppercase digest would widen what `rev` can match against.
    assert not is_content_id(minted[:-1])
    assert not is_content_id(minted.upper())


# ──────────────────────────────────────────────────────────────────────────────
# Every hashed field is load-bearing — the per-field pairs
# ──────────────────────────────────────────────────────────────────────────────

#: (payload field, inputs A, inputs B) where A and B differ in EXACTLY that payload
#: field. Each case therefore falsifies "this field is hashed" on its own: drop the field
#: from `canonical_fact_payload` and that row — and only that row — fails.
_FIELD_PAIRS: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
    ("dataset_id", _occupies(), _occupies(dataset_id="demo")),
    ("subject_id", _occupies(), _occupies(subject_id=PERSON_B)),
    # Two entity-valued, interval-capable predicates. SPEC §6.1: a REPORTED_OCCUPANT is
    # not an OCCUPIES — "A roster observation can establish 'reported occupant as of this
    # observation.' It cannot establish ... the beginning of the person's tenure."
    ("predicate", _occupies(), _occupies(predicate=Predicate.REPORTED_OCCUPANT)),
    # COLLISION ROUTE 1. Same value string, different kind.
    ("value_kind", _occupies(), _occupies(value_kind=ValueKind.LITERAL)),
    ("value", _occupies(), _occupies(value=SEAT_B)),
    ("qualifiers", _occupies(), _occupies(qualifiers={"capacity": "acting"})),
    # COLLISION ROUTE 3. Identical qualifiers; only the column differs.
    ("via_seat_id", _heads(), _heads(via_seat_id=SEAT_B)),
    (
        "valid_from",
        _occupies(),
        _occupies(temporal=DatedInterval(date(2021, 3, 12), date(2025, 1, 20))),
    ),
    (
        "valid_to",
        _occupies(),
        _occupies(temporal=DatedInterval(date(2021, 3, 11), date(2025, 1, 21))),
    ),
    # COLLISION ROUTE 2. "may still hold" versus "definitely ended".
    (
        "end_openness",
        _occupies(temporal=DatedInterval(date(2021, 3, 11), None, EndOpenness.END_UNKNOWN)),
        _occupies(
            temporal=DatedInterval(date(2021, 3, 11), None, EndOpenness.ENDED_DATE_UNRECORDED)
        ),
    ),
    # ADR-0009's third instance: a contingent start is DEFINED and not yet determined; an
    # unrecorded one was never observed. A derivation needing a start must tell them apart.
    (
        "start_openness",
        _occupies(
            temporal=DatedInterval(None, date(2025, 1, 20), None, StartOpenness.START_CONTINGENT)
        ),
        _occupies(
            temporal=DatedInterval(
                None, date(2025, 1, 20), None, StartOpenness.STARTED_DATE_UNRECORDED
            )
        ),
    ),
    (
        "observed_on",
        _occupies(temporal=Observation(date(2026, 10, 7))),
        _occupies(temporal=Observation(date(2026, 10, 8))),
    ),
]

#: Payload fields no pair can isolate, each with its own named test instead.
#:
#: `temporal_kind` is DERIVABLE from the other five under SPEC §6.1's three-form shape
#: rule, so no two constructible extents differ in it alone — see
#: `test_a_both_ends_open_interval_is_not_an_unknown_extent`, which asserts the pair that
#: matters and says why the field is hashed anyway.
#:
#: `id_kind` is a module CONSTANT, not an input, so no pair of inputs can differ in it.
#: Its value is pinned by the golden canonical bytes and its presence by this
#: completeness check; see `test_the_four_kinds_do_not_share_a_digest` for what it buys
#: and for the honest note that its removal would not fail that test.
_NOT_ISOLABLE = {"temporal_kind", "id_kind"}


def test_the_field_pairs_cover_every_hashed_field() -> None:
    """COMPLETENESS. A field added to the payload without a pair fails here.

    This is the test that keeps the one above from rotting into a list of "fields we
    happen to check". A hand-maintained inventory passes forever after someone edits it;
    comparing against the payload's own keys cannot.
    """
    hashed = set(canonical_fact_payload(**_heads()))
    covered = {field for field, _, _ in _FIELD_PAIRS} | _NOT_ISOLABLE
    assert covered == hashed, (
        f"uncovered hashed fields: {sorted(hashed - covered)}; "
        f"pairs for fields that are no longer hashed: {sorted(covered - hashed)}"
    )


@pytest.mark.parametrize(
    ("field", "left", "right"), _FIELD_PAIRS, ids=[f for f, _, _ in _FIELD_PAIRS]
)
def test_each_hashed_field_alone_changes_the_fact_id(
    field: str, left: dict[str, Any], right: dict[str, Any]
) -> None:
    """Two propositions differing in exactly one field get exactly two ids.

    Both halves are asserted. That the PAYLOADS differ in only this field is what makes
    the id assertion attributable — otherwise a pair could pass because something else
    changed too, and the field under test could be unhashed without any test failing.
    """
    left_payload = canonical_fact_payload(**left)
    right_payload = canonical_fact_payload(**right)
    assert _differing_keys(left_payload, right_payload) == {field}, (
        "the pair must differ in exactly the field under test, or a passing assertion "
        "below proves nothing about it"
    )
    assert fact_id(**left) != fact_id(**right), (
        f"{field} is not in the digest: two different propositions share one fact_id, and "
        f"`published_facts`' one-pointer-per-fact makes one clobber the other"
    )


# ──────────────────────────────────────────────────────────────────────────────
# Route 1 — the value-kind tag
# ──────────────────────────────────────────────────────────────────────────────


def test_a_type_tag_is_the_only_thing_separating_a_reference_from_a_lookalike() -> None:
    """COLLISION ROUTE 1, and proof that `ValueKind` is not decoration here.

    `fact_versions` enforces `(object_id IS NULL) != (literal_value IS NULL)` but has NO
    constraint tying the choice to the predicate, so `SEAT_OF` with the organisation's URN
    in `object_id` and `SEAT_OF` with the same string in `literal_value` are BOTH
    storable. A digest over "whichever column is set" cannot tell them apart.

    The payload carries ONE `value` field plus the tag, deliberately. Two keys with one
    null each would separate the kinds without the tag — which would make the tag
    decoration, and decoration is what this repo's audits keep finding. Asserting that the
    two payloads differ in `value_kind` and nothing else pins the tag as the mechanism.
    """
    reference = _occupies(
        predicate=Predicate.SEAT_OF, subject_id=SEAT, value=ORG, value_kind=ValueKind.ENTITY
    )
    lookalike = reference | {"value_kind": ValueKind.LITERAL}

    assert _differing_keys(
        canonical_fact_payload(**reference), canonical_fact_payload(**lookalike)
    ) == {"value_kind"}
    assert fact_id(**reference) != fact_id(**lookalike)


def test_a_raw_column_string_mints_the_same_id_as_its_enum_member() -> None:
    """The publication layer reads these back out of PostgreSQL as text.

    A recomputed id must equal the stored one, so `'OCCUPIES'` and `Predicate.OCCUPIES`
    cannot disagree. They do not, because `_member` normalises to the enum's value — and
    `StrEnum` serialises as that value, so the digest is the same either way.
    """
    assert fact_id(**_occupies()) == fact_id(**_occupies(predicate="OCCUPIES", value_kind="entity"))


@pytest.mark.parametrize(
    ("field", "bad"),
    [("predicate", "RELATED_TO"), ("value_kind", "entity_reference")],
)
def test_a_vocabulary_that_names_no_member_is_refused(field: str, bad: str) -> None:
    """An id for a predicate the system has no registry entry for would be permanent.

    `RELATED_TO` is the specific one SPEC §4 opens by prohibiting: "Do not admit an
    unlabeled `RELATED_TO` relation into the core institutional structure."
    """
    with pytest.raises(FactIdentityError, match="is not a .* member"):
        fact_id(**_occupies(**{field: bad}))


# ──────────────────────────────────────────────────────────────────────────────
# Route 2 — temporal_kind and both openness discriminators
# ──────────────────────────────────────────────────────────────────────────────


def test_the_three_open_ends_are_three_propositions() -> None:
    """ADR-0009's whole point, as identity. All three pairwise distinct.

    "Only `CONTINUES` may support a current tenure. `END_UNKNOWN` supporting one is
    'unknown is not vacancy' inverted — it would publish a current officeholder on the
    strength of not having looked." Two of these sharing a `fact_id` means the publication
    pointer for one state resolves to a version asserting another.
    """
    ids = {
        openness: fact_id(**_occupies(temporal=DatedInterval(date(2021, 3, 11), None, openness)))
        for openness in EndOpenness
    }
    assert len(set(ids.values())) == len(EndOpenness), ids


def test_the_three_open_starts_are_three_propositions() -> None:
    """The same, for `start_openness`.

    A statute with a contingent effective date ("upon confirmation of the first
    Director") has a start that is defined and not yet determined; a roster observation
    has one that was never observed. ADR-0009 keeps them apart; so must the id.
    """
    ids = {
        openness: fact_id(
            **_occupies(temporal=DatedInterval(None, date(2025, 1, 20), None, openness))
        )
        for openness in StartOpenness
    }
    assert len(set(ids.values())) == len(StartOpenness), ids


def test_a_both_ends_open_interval_is_not_an_unknown_extent() -> None:
    """COLLISION ROUTE 2, second half — and the test that justifies hashing `temporal_kind`.

    A `dated_interval` with both ends open and a `temporal_kind = unknown` extent have ALL
    THREE DATE COLUMNS NULL. That is asserted here explicitly: a digest over the dates
    alone — the naive reading of "temporal extent" — would collapse "in effect over some
    interval we cannot bound" into "we have no dates at all", and SPEC §6.1 says the
    second is "retained for review; not automatically eligible for current-tenure
    inference" while the first is a real interval.

    `temporal_kind` is not independently falsifiable: under the three-form shape rule it
    is derivable from the other five (an `Observation` is the only form with `observed_on`
    set; a `DatedInterval` always has at least one openness or one date; `UnknownTime` has
    none of them), so no two CONSTRUCTIBLE extents differ in it alone. This test therefore
    asserts the pair rather than the field, and the field is hashed anyway because
    identity must not depend on that shape rule staying true — SPEC §6.1's three forms are
    closed today, and a fourth must mint new ids rather than inherit an existing digest.
    """
    open_both = _occupies(
        temporal=DatedInterval(None, None, EndOpenness.END_UNKNOWN, StartOpenness.START_UNKNOWN)
    )
    unknown = _occupies(temporal=UnknownTime())

    open_payload = canonical_fact_payload(**open_both)
    unknown_payload = canonical_fact_payload(**unknown)
    dates = ("valid_from", "valid_to", "observed_on")
    assert all(open_payload[f] is None and unknown_payload[f] is None for f in dates), (
        "the premise of this test is that the date columns are identical in both"
    )
    assert _differing_keys(open_payload, unknown_payload) == {
        "temporal_kind",
        "end_openness",
        "start_openness",
    }
    assert fact_id(**open_both) != fact_id(**unknown)
    assert open_payload["temporal_kind"] == TemporalKind.DATED_INTERVAL.value
    assert unknown_payload["temporal_kind"] == TemporalKind.UNKNOWN.value


def test_an_observation_is_not_an_interval_that_starts_that_day() -> None:
    """SPEC §6.1: a roster observation "cannot establish the legal appointment date or the
    beginning of the person's tenure."

    `Observation(d)` and an open interval starting on `d` are different claims about the
    world, and ADR-0014 found the concrete cost of conflating them: the Clerk's own feed
    was missing 11 subcommittee seats for three named representatives, so reading roster
    presence as arrival would have been wrong about real people.
    """
    observed = _occupies(temporal=Observation(date(2021, 3, 11)))
    interval = _occupies(temporal=DatedInterval(date(2021, 3, 11), None, EndOpenness.CONTINUES))
    assert fact_id(**observed) != fact_id(**interval)


# ──────────────────────────────────────────────────────────────────────────────
# Route 3 — via_seat_id
# ──────────────────────────────────────────────────────────────────────────────


def test_two_heads_facts_through_different_seats_do_not_share_a_fact_id() -> None:
    """COLLISION ROUTE 3, with the qualifiers held IDENTICAL.

    `via_seat_id` was moved out of `qualifiers` into its own foreign-key column, which
    silently removed it from any qualifiers digest. Holding `qualifiers` fixed is what
    makes this test about the column rather than about the JSONB: if the digest covered
    qualifiers alone, these two would collide, their rows would disagree on
    `via_seat_id`, and `published_facts`' one-pointer-per-fact would let one seat's
    publication clobber the other's — defeating the column's own stated rationale.
    """
    through_ag = _heads(via_seat_id=SEAT)
    through_dag = _heads(via_seat_id=SEAT_B)
    assert through_ag["qualifiers"] == through_dag["qualifiers"]
    assert _differing_keys(
        canonical_fact_payload(**through_ag), canonical_fact_payload(**through_dag)
    ) == {"via_seat_id"}
    assert fact_id(**through_ag) != fact_id(**through_dag)


def test_a_heads_fact_must_name_its_seat() -> None:
    """`only_heads_names_a_via_seat`, mirrored so it fails at mint rather than at INSERT.

    By then the id has been logged, returned in a receipt, or compared against a pointer.
    And `fact_versions` is append-only: the table's own comment says a HEADS row published
    without the seat "could never be corrected, only superseded, and every later fact_id
    for the same proposition would differ from it."
    """
    with pytest.raises(FactIdentityError, match="only_heads_names_a_via_seat"):
        fact_id(**_heads(via_seat_id=None))


def test_no_other_predicate_may_name_a_seat() -> None:
    """The other half of the biconditional. Neither half may drift."""
    with pytest.raises(FactIdentityError, match="BICONDITIONAL"):
        fact_id(**_occupies(via_seat_id=SEAT))


def test_a_seat_recorded_twice_may_not_disagree_with_itself() -> None:
    """`PREDICATES[HEADS].required_qualifiers` still holds `via_seat` while the column
    exists, so the seat can be written twice and nothing in the schema ties the copies.

    The house pattern for one value recorded twice is `published_tenures`'
    `exclusivity_follows_cardinality` — "the flag cannot lie about the number it came
    from". Agreement mints; disagreement is refused; and a layer that chooses not to
    duplicate is unaffected, which the third assertion pins.
    """
    agreeing = _heads(qualifiers={"capacity": "substantive", "via_seat": SEAT})
    assert fact_id(**agreeing)

    with pytest.raises(FactIdentityError, match="different seats"):
        fact_id(**_heads(qualifiers={"capacity": "substantive", "via_seat": SEAT_B}))

    # No `via_seat` qualifier at all is fine — the guard only fires on a real conflict.
    assert fact_id(**_heads(qualifiers={"capacity": "substantive"}))


# ──────────────────────────────────────────────────────────────────────────────
# Route 4 — JSONB reorders keys
# ──────────────────────────────────────────────────────────────────────────────


def test_a_key_reordered_twin_is_the_same_proposition() -> None:
    """COLLISION ROUTE 4. PostgreSQL's own words, on `jsonb` versus `json`:

        "jsonb does not preserve white space, does not preserve the order of object keys,
        and does not keep duplicate object keys."

    So a Python dict's insertion order at first publication and the JSONB-normalised form
    at recomputation must hash the same, or one proposition acquires two ids. Nested, too
    — `sort_keys=True` sorts at every level, and a top-level-only sort would pass a
    flat-dict test and fail on `{"authority": {"section": ..., "title": ...}}`.
    """
    nested_a = {
        "capacity": "substantive",
        "authority_ref": {"title": "28", "section": "503"},
    }
    nested_b = {
        "authority_ref": {"section": "503", "title": "28"},
        "capacity": "substantive",
    }
    assert list(nested_a) != list(nested_b), "the twins must actually be in a different order"

    # THE PREMISE, asserted rather than assumed: these two payloads WOULD hash
    # differently under a serialisation that did not sort. If `json.dumps` happened to be
    # order-insensitive on its own, the equality below would pass for a reason that has
    # nothing to do with route 4 and the test would be decoration.
    unsorted = [
        json.dumps(
            canonical_fact_payload(**_occupies(qualifiers=q)),
            separators=(",", ":"),
            ensure_ascii=False,
        )
        for q in (nested_a, nested_b)
    ]
    assert unsorted[0] != unsorted[1]

    assert fact_id(**_occupies(qualifiers=nested_a)) == fact_id(**_occupies(qualifiers=nested_b))


@given(
    keys=st.lists(st.text(min_size=1, max_size=8), min_size=2, max_size=6, unique=True),
    values=st.lists(st.text(max_size=8), min_size=6, max_size=6),
)
def test_no_qualifier_key_order_changes_a_fact_id(keys: list[str], values: list[str]) -> None:
    """The same property over arbitrary keys, including non-ASCII.

    `min_size=2` on the key list rather than an `assume(len(keys) >= 2)`: this repo has a
    recorded property test that held VACUOUSLY because its `assume()` discarded every
    input that would have falsified it. A strategy that cannot generate the trivial case
    cannot discard its way to a pass.

    Non-ASCII keys exercise `ensure_ascii=False`, which emits raw UTF-8 — the path where a
    sort order over code points versus escaped code units would show up.
    """
    forward = dict(zip(keys, values, strict=False))
    backward = dict(reversed(list(forward.items())))
    assert list(forward) != list(backward)
    assert fact_id(**_occupies(qualifiers=forward)) == fact_id(**_occupies(qualifiers=backward))


def test_an_explicit_null_qualifier_is_not_an_absent_one() -> None:
    """POSTGRES_PROJECTION.md §2: "An explicit JSON null literal is not confused with SQL
    NULL or an omitted object field."

    `{"condition": null}` says the condition was considered and left empty; `{}` says
    nothing was recorded. In this domain that is a recorded unknown versus an omission,
    and both survive a JSONB round trip unchanged — so they must hash differently or the
    round trip would be the thing that merged them.
    """
    assert fact_id(**_occupies(qualifiers={"condition": None})) != fact_id(
        **_occupies(qualifiers={})
    )


def test_a_tuple_and_a_list_qualifier_are_the_same_value() -> None:
    """Both serialise as a JSON array and both read back from JSONB as a list.

    Without `_plain`, whether they hashed the same would depend on the json encoder
    happening to treat a tuple as an array — true today, and not a property of this
    module. A recomputed id must equal the stored one, and what comes back out of JSONB is
    always a list.
    """
    # NESTED, so the conversion has to recurse. A top-level-only `dict(qualifiers)`
    # would pass a flat version of this test and fail here.
    assert fact_id(**_occupies(qualifiers={"authority": {"refs": ("a", "b")}})) == fact_id(
        **_occupies(qualifiers={"authority": {"refs": ["a", "b"]}})
    )


def test_a_read_only_mapping_qualifier_is_accepted() -> None:
    """`json.dumps` raises `TypeError` on any `Mapping` that is not a `dict`.

    `MappingProxyType` is what this package's own registries are, so a caller passing one
    through is likely. The validator inside `canonical_payload` admits any `Mapping`, so
    without `_plain` this is a bare `TypeError` from the encoder rather than a domain
    error — and it would have to be an identical digest anyway, because the proxy and the
    dict are the same value.
    """
    # NESTED on purpose. `dict(qualifiers)` converts the outer mapping and leaves the
    # inner one a proxy, so a top-level-only conversion passes a flat test and raises
    # `TypeError` from the json encoder on this one.
    proxy = MappingProxyType(
        {"capacity": "substantive", "authority": MappingProxyType({"title": "28"})}
    )
    assert fact_id(**_occupies(qualifiers=proxy)) == fact_id(
        **_occupies(qualifiers={"capacity": "substantive", "authority": {"title": "28"}})
    )


def test_a_float_qualifier_is_refused_rather_than_serialised() -> None:
    """`canonical_payload`'s refusal, reached through this module.

    Not merely a style rule here: `jsonb` prints numbers "according to the behavior of the
    underlying numeric type", so `1.230e-5` reads back as `0.00001230`. A float written
    into a qualifier would not survive its own round trip, and the recomputed id would
    differ from the stored one.
    """
    with pytest.raises(PayloadError, match="float"):
        fact_id(**_occupies(qualifiers={"confidence": 0.95}))


def test_a_non_mapping_qualifiers_argument_is_refused() -> None:
    with pytest.raises(FactIdentityError, match="must be a mapping"):
        fact_id(**_occupies(qualifiers=[("capacity", "substantive")]))


# ──────────────────────────────────────────────────────────────────────────────
# What must NOT be hashed — structural guards
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("function", "expected"),
    [
        (
            fact_id,
            {
                "dataset_id",
                "subject_id",
                "predicate",
                "value_kind",
                "value",
                "qualifiers",
                "temporal",
                "via_seat_id",
            },
        ),
        (
            publication_id,
            {
                "dataset_id",
                "fact_id",
                "publication_mode",
                "eligible_derivation_ids",
                "rule_versions",
                "decision_ids",
                "disputing_conflict_ids",
                "withdrawal_reason",
            },
        ),
        (
            derivation_id,
            {"dataset_id", "fact_id", "rule_id", "rule_version", "premise_assertion_ids"},
        ),
        (conflict_id, {"dataset_id", "conflict_kind", "member_assertion_ids"}),
    ],
    ids=["fact_id", "publication_id", "derivation_id", "conflict_id"],
)
def test_the_accepted_parameters_are_exactly_these(function: Any, expected: set[str]) -> None:
    """A value that is not a parameter cannot be hashed. This is that guarantee.

    POSTGRES_PROJECTION.md §2 forbids three things by name in a `fact_id` — "an
    officeholder's display name, a model-run timestamp, or a graph's current revision" —
    and SPEC §7.2 adds "Run timestamps are provenance, not semantic identity." None of
    them can be asserted by a value test, because there is no value to pass. The only
    mechanical guard is that the parameter does not exist: a `revision=`, `name=` or
    `created_at=` added to any of these four fails here.

    It matters most for `conflict_id` (gov_os-8im): `detected_at_revision` in the digest
    would mint a new id on every re-detection, which IS the oscillation the content-derived
    id exists to stop. And for `publication_id`, where a revision would make every
    republication of an unchanged explanation a new row.
    """
    assert set(inspect.signature(function).parameters) == expected


@pytest.mark.parametrize(
    ("id_function", "payload_function"),
    [
        (fact_id, canonical_fact_payload),
        (publication_id, canonical_publication_payload),
        (derivation_id, canonical_derivation_payload),
        (conflict_id, canonical_conflict_payload),
    ],
    ids=["fact", "publication", "derivation", "conflict"],
)
def test_the_payload_builder_and_the_id_take_the_same_parameters(
    id_function: Any, payload_function: Any
) -> None:
    """The signatures are written out twice; this makes the duplication a tested invariant.

    A parameter added to the payload builder and forgotten on the id function would mean
    the audited canonical bytes and the minted id were computed over different inputs —
    which is the one way a golden-vector suite can be made to lie.
    """
    assert set(inspect.signature(id_function).parameters) == set(
        inspect.signature(payload_function).parameters
    )


def test_the_four_kinds_do_not_share_a_digest() -> None:
    """Domain separation at the DIGEST, not just at the URN segment.

    Two kinds whose payloads coincided would produce the same 64 hex characters under two
    prefixes, and anything comparing digests rather than whole ids would read them as one
    record.

    HONESTLY: `id_kind` is not independently falsifiable here. The four payloads' KEY SETS
    are disjoint today — a conflict payload has no `subject_id`, a fact payload has no
    `member_assertion_ids` — so removing the tag would not make this test fail. Its removal
    is caught by `test_the_field_pairs_cover_every_hashed_field` and by the golden bytes.
    The tag is defence in depth against a future field list that overlaps, and against
    relying on "the field names happen to differ", which is not a guarantee.
    """
    digests = {
        fact_id(**_occupies()).rsplit(":", 1)[-1],
        publication_id(
            dataset_id=DATASET,
            fact_id=fact_id(**_occupies()),
            publication_mode=PublicationMode.INSTITUTIONAL,
            eligible_derivation_ids=[],
            rule_versions=[],
            decision_ids=["d1"],
        ).rsplit(":", 1)[-1],
        derivation_id(
            dataset_id=DATASET,
            fact_id=fact_id(**_occupies()),
            rule_id="R2",
            rule_version="1.0.0",
            premise_assertion_ids=["a1"],
        ).rsplit(":", 1)[-1],
        conflict_id(
            dataset_id=DATASET,
            conflict_kind=ConflictKind.OCCUPANCY_EXCLUSIVITY,
            member_assertion_ids=["a1", "a2"],
        ).rsplit(":", 1)[-1],
    }
    assert len(digests) == 4


@pytest.mark.parametrize("seed", ["0", "1", "987654321"])
def test_no_identifier_depends_on_the_interpreters_hash_seed(seed: str) -> None:
    """THE FAILURE MODE NO IN-PROCESS TEST CAN SEE, so it gets a subprocess.

    Every set here is reduced to a SORTED list before hashing. Drop the `sorted` and
    nothing in this file fails on the ordering tests — `set` iteration order is stable
    for a given set of strings WITHIN one interpreter, so a same-process "order does not
    matter" assertion passes. Verified by mutation: replacing `sorted(seen)` with
    `list(seen)` left every ordering test green.

    Across processes it is not stable at all: `str.__hash__` is randomised per
    interpreter (PEP 456), so `list(set)` yields a different order under a different
    `PYTHONHASHSEED` and the same conflict would be re-detected under a NEW id on every
    restart — gov_os-8im's oscillation, back by a different door, and invisible to a test
    suite that runs in one process.

    Three seeds, because one could agree with sorted order by luck.
    """
    import os
    import subprocess
    import sys
    import textwrap

    script = textwrap.dedent(
        """
        from catalyst_spine.domain.enums import ConflictKind
        from catalyst_spine.domain.fact_identity import conflict_id, derivation_id

        # Deliberately passed in REVERSE and with a repeat, so the canonical form has
        # work to do.
        print(conflict_id(
            dataset_id="federal",
            conflict_kind=ConflictKind.OCCUPANCY_EXCLUSIVITY,
            member_assertion_ids=["assertion-occupies-b", "assertion-occupies-a",
                                  "assertion-occupies-b"],
        ))
        print(derivation_id(
            dataset_id="federal",
            fact_id="%(fact)s",
            rule_id="R2",
            rule_version="1.0.0",
            premise_assertion_ids=["assertion-leads-1", "assertion-occupies-1"],
        ))
        """
    ) % {"fact": _GOLDEN_HEADS_FACT}

    result = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "PYTHONHASHSEED": seed},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [_GOLDEN_CONFLICT, _GOLDEN_DERIVATION], (
        f"under PYTHONHASHSEED={seed} the ids changed. A set or dict iteration order has "
        f"reached the digest, so every id this process mints disagrees with every id "
        f"minted by a process started with a different seed."
    )


@pytest.mark.parametrize("field", ["dataset_id", "subject_id", "value"])
def test_a_blank_component_is_refused(field: str) -> None:
    """An id minted over a blank component looks valid and identifies nothing.

    Whitespace-only as well as empty: `"  "` is not a subject. These ids cannot be
    corrected after publication, only superseded.
    """
    for blank in ("", "   "):
        with pytest.raises(FactIdentityError, match="non-blank"):
            fact_id(**_occupies(**{field: blank}))


# ──────────────────────────────────────────────────────────────────────────────
# derivation_id — one support path
# ──────────────────────────────────────────────────────────────────────────────


def _derivation(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "dataset_id": DATASET,
        "fact_id": fact_id(**_heads()),
        "rule_id": "R2",
        "rule_version": "1.0.0",
        "premise_assertion_ids": ["assertion-occupies-1", "assertion-leads-1"],
    }
    return base | overrides


def test_premise_order_and_repetition_do_not_change_a_derivation_id() -> None:
    """A support path is a SET of premises, and the caller's order is a query artefact.

    `derivation_premises` has a composite primary key `(derivation_id, assertion_id)`, so
    a repeated premise is unrepresentable in storage — a digest over a multiset would mint
    a different id for an input the database stores identically. Re-running a rule over an
    unchanged premise set must recompute the same id, or SPEC §5.5's "repetition of one
    source by multiple agents is not independent corroboration" is violated by the
    bookkeeping.
    """
    canonical = derivation_id(**_derivation())
    assert canonical == derivation_id(
        **_derivation(premise_assertion_ids=["assertion-leads-1", "assertion-occupies-1"])
    )
    assert canonical == derivation_id(
        **_derivation(
            premise_assertion_ids=[
                "assertion-leads-1",
                "assertion-occupies-1",
                "assertion-leads-1",
            ]
        )
    )


def test_a_rule_version_bump_is_a_new_support_path() -> None:
    """SPEC §7.2: "A changed ontology, policy, reducer, or graph mapping version is
    activated explicitly and produces a new authoritative revision when its published
    effect changes."

    `derivations` records which version concluded the fact and the row is immutable, so a
    bump cannot re-stamp the old path; it appends a new one.
    """
    assert derivation_id(**_derivation()) != derivation_id(**_derivation(rule_version="1.0.1"))
    assert derivation_id(**_derivation()) != derivation_id(**_derivation(rule_id="R2b"))


@pytest.mark.parametrize("field", ["dataset_id", "fact_id", "premise_assertion_ids"])
def test_a_derivation_is_scoped_to_its_dataset_and_its_fact(field: str) -> None:
    """`derivations.id` is a GLOBAL primary key, so the narrow reading is not enough.

    Identity over (rule, version, premises) alone assumes a rule is a function — true of
    R2, guaranteed by nothing — and would collide across datasets the moment two share an
    assertion id space. `command_boundary.event_id` lost its `dataset_id` exactly this
    way: "an id derived from `(epoch, revision, index)` alone therefore collides the
    moment two datasets in one database share an epoch", found by an integration test.
    """
    changed = {
        "dataset_id": "demo",
        "fact_id": fact_id(**_occupies()),
        "premise_assertion_ids": ["assertion-occupies-2", "assertion-leads-1"],
    }[field]
    assert derivation_id(**_derivation()) != derivation_id(**_derivation(**{field: changed}))


def test_a_derivation_needs_at_least_one_premise() -> None:
    """A support path with no premises is a fact supported by nothing.

    SPEC §7.3: "A system-generated claim cannot be recycled as independent external
    evidence for itself." `derivation_premises` enforces no minimum, so this is the only
    place the invariant holds — and refusing loudly beats minting a permanent id for a
    record that asserts support it does not have.
    """
    with pytest.raises(FactIdentityError, match="at least 1 distinct member"):
        derivation_id(**_derivation(premise_assertion_ids=[]))


# ──────────────────────────────────────────────────────────────────────────────
# conflict_id — gov_os-8im
# ──────────────────────────────────────────────────────────────────────────────


def _conflict(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "dataset_id": DATASET,
        "conflict_kind": ConflictKind.OCCUPANCY_EXCLUSIVITY,
        "member_assertion_ids": ["assertion-occupies-a", "assertion-occupies-b"],
    }
    return base | overrides


def test_re_detecting_a_conflict_mints_the_id_it_already_had() -> None:
    """gov_os-8im's fix, stated as the property that makes resolution converge.

    The bug: `ConflictRecord.resolved` is conflict-level while the reducer demotes only on
    `unresolved_conflicts`, so after a resolution picks A over B both reduce to accepted
    again, the next publication run re-detects the same violation, writes a NEW conflict
    row with a fresh id, and both are demoted again — one authoritative revision burned
    per cycle, forever.

    Content-derived, the re-detection collides on `conflicts.id` and is an idempotent
    no-op, so the resolution survives. Member order must not matter, because a second
    detection run's scan order is a heap artefact.
    """
    assert conflict_id(**_conflict()) == conflict_id(
        **_conflict(member_assertion_ids=["assertion-occupies-b", "assertion-occupies-a"])
    )


def test_a_different_incompatibility_over_the_same_pair_is_a_different_conflict() -> None:
    """SPEC §5.5's kinds are different review tasks, not labels on one row.

    A cardinality excess and a contradictory literal over the same two assertions need two
    rows with two resolution paths. Sharing an id would make the stored kind depend on
    which detector ran first.
    """
    ids = {kind: conflict_id(**_conflict(conflict_kind=kind)) for kind in ConflictKind}
    assert len(set(ids.values())) == len(ConflictKind), ids


def test_a_conflict_in_another_dataset_is_another_conflict() -> None:
    """`conflicts.id` is a global primary key; SPEC §17.3 requires that "Demo/federal PG
    and graph data cannot mix"."""
    assert conflict_id(**_conflict()) != conflict_id(**_conflict(dataset_id="demo"))


def test_a_conflict_needs_two_distinct_members() -> None:
    """`ConflictMember`: "Which assertions are in conflict. Two or more rows per conflict."

    One claim is not incompatible with anything, and every `ConflictKind` member is
    inherently plural. The table enforces no minimum, so this is the only place the
    documented invariant holds. The duplicate case is the one worth having: a list of the
    same assertion twice LOOKS like two members and deduplicates to one.
    """
    with pytest.raises(FactIdentityError, match="at least 2 distinct member"):
        conflict_id(**_conflict(member_assertion_ids=["assertion-occupies-a"]))
    with pytest.raises(FactIdentityError, match="at least 2 distinct member"):
        conflict_id(
            **_conflict(member_assertion_ids=["assertion-occupies-a", "assertion-occupies-a"])
        )


# ──────────────────────────────────────────────────────────────────────────────
# publication_id — the explanation snapshot
# ──────────────────────────────────────────────────────────────────────────────


def _publication(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "dataset_id": DATASET,
        "fact_id": fact_id(**_heads()),
        "publication_mode": PublicationMode.INSTITUTIONAL,
        "eligible_derivation_ids": [derivation_id(**_derivation())],
        "rule_versions": [("R2", "1.0.0")],
        "decision_ids": ["decision-accept-1"],
    }
    return base | overrides


@pytest.mark.parametrize(
    ("field", "changed"),
    [
        ("dataset_id", "demo"),
        ("publication_mode", PublicationMode.EXPLORATORY),
        ("eligible_derivation_ids", []),
        ("rule_versions", [("R2", "1.0.1")]),
        ("decision_ids", ["decision-accept-2"]),
        ("disputing_conflict_ids", ["conflict-1", "conflict-2"]),
    ],
)
def test_every_part_of_the_explanation_changes_the_publication_id(field: str, changed: Any) -> None:
    """POSTGRES_PROJECTION.md §2: the snapshot is "semantic fact, eligibility/mode,
    eligible derivations/support, rule versions, and relevant decisions."

    `rule_versions` is the interesting row. It looks redundant — `derivation_id` hashes
    the rule version too — but nothing requires a derivation id passed in here to be one
    of ours: a fixture, a legacy row or a hand-written explanation carries no such
    guarantee, and this case holds the derivation ids FIXED while the versions change.

    `disputing_conflict_ids` carries `AssessmentResult.disputing_conflicts`, whose own
    docstring states the dependency: the sorted unresolved-conflict ids land "in
    `AssessmentResult.disputing_conflicts`, which the publication explanation carries into
    a content-derived `publication_id`."
    """
    assert publication_id(**_publication()) != publication_id(**_publication(**{field: changed}))


def test_a_different_fact_is_a_different_publication() -> None:
    assert publication_id(**_publication()) != publication_id(
        **_publication(fact_id=fact_id(**_occupies()))
    )


def test_an_unchanged_explanation_recomputes_the_same_publication_id() -> None:
    """POSTGRES_PROJECTION.md §3's idempotence requirement, as identity.

    "An identical seed imported with a fresh command key may write a new receipt but must
    not create duplicate domain facts/events or an unnecessary authoritative revision."
    Because the id is content-derived, republishing an unchanged explanation collides on
    the primary key — a no-op — instead of appending a near-duplicate `fact_versions`
    row. Set order and repetition must not break that.
    """
    assert publication_id(**_publication()) == publication_id(
        **_publication(
            decision_ids=["decision-accept-1", "decision-accept-1"],
            disputing_conflict_ids=(),
        )
    )
    multi = _publication(decision_ids=["d-b", "d-a"])
    assert publication_id(**multi) == publication_id(**_publication(decision_ids=["d-a", "d-b"]))


def test_a_rule_id_containing_a_separator_cannot_be_read_as_a_different_split() -> None:
    """Pairs are serialised as two-element ARRAYS, not as `"rule@version"`.

    A string join is the obvious shortcut and it is ambiguous: `("R2-1", "0")` and
    `("R2", "1-0")` would both render `R2-1-0`, so a rule id containing the separator
    would silently share a publication id with a different rule at a different version.
    """
    assert publication_id(**_publication(rule_versions=[("R2-1", "0")])) != publication_id(
        **_publication(rule_versions=[("R2", "1-0")])
    )


@pytest.mark.parametrize(
    "bad",
    [["R2-occupies-leads"], [("R2",)], [("R2", "1.0.0", "extra")], ["R2"], [None]],
    ids=["long-string", "one-tuple", "three-tuple", "two-char-string", "none"],
)
def test_a_rule_version_that_is_not_a_pair_is_refused(bad: Any) -> None:
    """The `two-char-string` case is the one that was silently wrong.

    `rule, version = "R2"` SUCCEEDS in Python, yielding rule="R" and version="2" — both
    non-blank, so every downstream check passes and the caller gets a plausible permanent
    `publication_id` for a rule that does not exist at a version nobody wrote. The first
    version of this function unpacked inside a `try/except (TypeError, ValueError)` and
    therefore accepted it.
    """
    with pytest.raises(FactIdentityError, match="PAIRS"):
        publication_id(**_publication(rule_versions=bad))


def test_a_withdrawal_is_a_different_publication_than_the_version_it_withdraws() -> None:
    """SPEC §7.4. `fact_versions` is append-only, so a withdrawal appends a TERMINAL
    version restating the proposition under the SAME `fact_id` with a NEW `publication_id`.

    Both halves are asserted, and the second is the one that would silently fail: two
    different withdrawals of one fact with the same decisions would collide on the primary
    key if the reason were not hashed, and the second append would be rejected — a
    withdrawal that did not happen, reported as a database error about a key.
    """
    live = _publication()
    withdrawn = _publication(
        publication_mode=None,
        eligible_derivation_ids=[],
        rule_versions=[],
        decision_ids=["decision-retract-1"],
        withdrawal_reason="no eligible support remains",
    )
    assert publication_id(**live) != publication_id(**withdrawn)
    assert publication_id(**withdrawn) != publication_id(
        **(withdrawn | {"withdrawal_reason": "superseded by a later statute"})
    )


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        (PublicationMode.INSTITUTIONAL, "no eligible support remains"),
        (None, None),
        (None, "   "),
    ],
    ids=["both", "neither", "blank-reason"],
)
def test_a_publication_has_a_mode_or_a_withdrawal_reason_never_both(
    mode: PublicationMode | None, reason: str | None
) -> None:
    """`only_a_live_version_has_a_publication_mode` composed with
    `a_withdrawal_states_its_reason`, mirrored.

    `(publication_mode IS NULL) = withdrawn` and `withdrawn = (withdrawal_reason IS NOT
    NULL)` together make mode-absence and reason-presence the same condition. The
    `blank-reason` case is the hole `a_withdrawal_reason_is_not_empty` was added to close:
    "withdrawn with the reason not recorded" must not be representable, or a withdrawal is
    indistinguishable from a silent drop.
    """
    expected = "non-blank" if reason is not None and not reason.strip() else "never neither"
    with pytest.raises(FactIdentityError, match=expected):
        publication_id(**_publication(publication_mode=mode, withdrawal_reason=reason))


# ──────────────────────────────────────────────────────────────────────────────
# GOLDEN VECTORS — these are forever
# ──────────────────────────────────────────────────────────────────────────────
#
# If one of these fails, the field list or the serialisation changed and EVERY PUBLISHED
# FACT has silently acquired a new identity. That is not a test to update; it is a
# migration that does not exist. `fact_versions` is append-only and the old rows keep
# their old ids, so the only honest responses are to revert the change or to bump the
# `id_kind` version and accept that the two id spaces are disjoint forever.
#
# The canonical BYTES are pinned beside two of the digests on purpose. A golden digest
# whose only check is the code that produced it proves nothing; with the bytes pinned a
# reader can verify the pair offline:
#
#     printf '%s' '<the pinned json>' | shasum -a 256
#
# `test_the_pinned_bytes_hash_to_the_pinned_digest` does exactly that in-process, so the
# pair cannot be half-updated.

_GOLDEN_FACTS: dict[str, tuple[dict[str, Any], str]] = {
    # The ordinary entity-valued, fully-dated case.
    "seat_of_entity": (
        {
            "dataset_id": "federal",
            "subject_id": SEAT,
            "predicate": Predicate.SEAT_OF,
            "value_kind": ValueKind.ENTITY,
            "value": ORG,
            "qualifiers": {"scope": "statutory", "authority_ref": "28 U.S.C. 503"},
            "temporal": TENURE,
        },
        "urn:catalyst:gov-os:fact:sha256:"
        "fc2ab75cffc35c786b08787c15e7e2635dcc2644be51fed9843b15b7d86393c4",
    ),
    # ROUTE 1: byte-identical value, declared a literal.
    "seat_of_literal_lookalike": (
        {
            "dataset_id": "federal",
            "subject_id": SEAT,
            "predicate": Predicate.SEAT_OF,
            "value_kind": ValueKind.LITERAL,
            "value": ORG,
            "qualifiers": {"scope": "statutory", "authority_ref": "28 U.S.C. 503"},
            "temporal": TENURE,
        },
        "urn:catalyst:gov-os:fact:sha256:"
        "d5cd1335a024e35cccaacb2f59dd9fadffd744ea22e7f7c0e0cc1e5cb4595c99",
    ),
    # ROUTE 4: the key-reordered twin of `seat_of_entity`. MUST carry the same digest —
    # this is the one golden vector whose value is shared, deliberately.
    "seat_of_reordered_qualifiers": (
        {
            "dataset_id": "federal",
            "subject_id": SEAT,
            "predicate": Predicate.SEAT_OF,
            "value_kind": ValueKind.ENTITY,
            "value": ORG,
            "qualifiers": {"authority_ref": "28 U.S.C. 503", "scope": "statutory"},
            "temporal": TENURE,
        },
        "urn:catalyst:gov-os:fact:sha256:"
        "fc2ab75cffc35c786b08787c15e7e2635dcc2644be51fed9843b15b7d86393c4",
    ),
    # ROUTE 2: "may still hold" ...
    "occupies_end_unknown": (
        _occupies(temporal=DatedInterval(date(2021, 3, 11), None, EndOpenness.END_UNKNOWN)),
        "urn:catalyst:gov-os:fact:sha256:"
        "b0c8c178c6b3488418f239adc29d85147fc34ebe0d63f001c272791350f6a668",
    ),
    # ... versus "definitely ended, date unrecorded" ...
    "occupies_ended_date_unrecorded": (
        _occupies(
            temporal=DatedInterval(date(2021, 3, 11), None, EndOpenness.ENDED_DATE_UNRECORDED)
        ),
        "urn:catalyst:gov-os:fact:sha256:"
        "be5d770a331d65282da47891b0820cb111916d76e6d50341446cbb7dabd11326",
    ),
    # ... versus "still in effect", the only one that may support a current tenure.
    "occupies_continues": (
        _occupies(temporal=DatedInterval(date(2021, 3, 11), None, EndOpenness.CONTINUES)),
        "urn:catalyst:gov-os:fact:sha256:"
        "36e76591b02e2d728fe529acbdb06aed711347ac523158d5eb3ba0ddf495183b",
    ),
    # ROUTE 2, second half: both ends open ...
    "occupies_both_ends_open": (
        _occupies(
            temporal=DatedInterval(None, None, EndOpenness.END_UNKNOWN, StartOpenness.START_UNKNOWN)
        ),
        "urn:catalyst:gov-os:fact:sha256:"
        "e558c916fb2da995d022283a9cfb669bf9204f9f432e9ae51de9d3e4db1d6382",
    ),
    # ... versus no dates at all. Identical date columns; different propositions.
    "occupies_temporal_unknown": (
        _occupies(temporal=UnknownTime()),
        "urn:catalyst:gov-os:fact:sha256:"
        "03a56e27bd2754de3c3e9b241ccd24abbc301def0102c4b163572d639ade6901",
    ),
    "reported_occupant_observed": (
        {
            "dataset_id": "federal",
            "subject_id": PERSON,
            "predicate": Predicate.REPORTED_OCCUPANT,
            "value_kind": ValueKind.ENTITY,
            "value": SEAT,
            "qualifiers": {},
            "temporal": Observation(date(2026, 10, 7)),
        },
        "urn:catalyst:gov-os:fact:sha256:"
        "6a1ac21e97d77e31f70aaf1262f48332d1823f26845d2c1539e2feb4b7df533d",
    ),
    # ROUTE 3: one person, one organisation, one interval — two seats.
    "heads_via_attorney_general": (
        _heads(via_seat_id=SEAT),
        "urn:catalyst:gov-os:fact:sha256:"
        "e23e7dddc344a9c072dd3bf3d1ec32262e4982bf88f85a93c2dafc9ca5d70dd1",
    ),
    "heads_via_deputy_attorney_general": (
        _heads(via_seat_id=SEAT_B),
        "urn:catalyst:gov-os:fact:sha256:"
        "4aa17994cae3a6cc1f172ce5216b1e2c8949f5f4c33179d26e128060a518c6b2",
    ),
    "vacancy_status_literal": (
        {
            "dataset_id": "federal",
            "subject_id": SEAT,
            "predicate": Predicate.VACANCY_STATUS,
            "value_kind": ValueKind.LITERAL,
            "value": "explicitly_vacant",
            "qualifiers": {},
            "temporal": DatedInterval(date(2025, 1, 20), None, EndOpenness.CONTINUES),
        },
        "urn:catalyst:gov-os:fact:sha256:"
        "4e8b1044357bcb2804d0f0435fb5536c7c89fc76d2e637500ff784050e106e47",
    ),
}

_GOLDEN_HEADS_FACT = (
    "urn:catalyst:gov-os:fact:sha256:"
    "e23e7dddc344a9c072dd3bf3d1ec32262e4982bf88f85a93c2dafc9ca5d70dd1"
)
_GOLDEN_DERIVATION = (
    "urn:catalyst:gov-os:derivation:sha256:"
    "c988835ecea25238465ed87cae7057c0877f0fd546eb8bcd5e8b30d581f133ea"
)
_GOLDEN_PUBLICATION = (
    "urn:catalyst:gov-os:publication:sha256:"
    "987d6d59a7795b9958d1439e5809a941d4ada58e3c0e3da2c220558a4281be24"
)
_GOLDEN_WITHDRAWAL = (
    "urn:catalyst:gov-os:publication:sha256:"
    "464e27c9fbf14126fb731fc07d00f2b6e144defc3cf5e0eb37ed1382ca8992ad"
)
_GOLDEN_CONFLICT = (
    "urn:catalyst:gov-os:conflict:sha256:"
    "2380f745520fbbc245d23c976d03f2076399bc076cd00143cbb0e20b27359ac5"
)

#: The exact bytes two of the golden digests are the sha256 of. Verifiable offline with
#: `printf '%s' '<this>' | shasum -a 256`. Pinned for the two vectors whose serialisation
#: is most load-bearing: the ordinary case (sorted nested qualifiers, ISO dates, explicit
#: nulls) and the `temporal_kind = unknown` case (every optional field null at once,
#: which is the shape a payload that dropped its nulls would reduce to `{}`).
_GOLDEN_BYTES: dict[str, str] = {
    "seat_of_entity": (
        '{"dataset_id":"federal","end_openness":null,"id_kind":"fact_id/1",'
        '"observed_on":null,"predicate":"SEAT_OF","qualifiers":'
        '{"authority_ref":"28 U.S.C. 503","scope":"statutory"},"start_openness":null,'
        '"subject_id":"urn:catalyst:gov-os:seat:us-federal:attorney-general",'
        '"temporal_kind":"dated_interval","valid_from":"2021-03-11","valid_to":"2025-01-20",'
        '"value":"urn:catalyst:gov-os:organization:us-federal:department-of-justice",'
        '"value_kind":"entity","via_seat_id":null}'
    ),
    "occupies_temporal_unknown": (
        '{"dataset_id":"federal","end_openness":null,"id_kind":"fact_id/1",'
        '"observed_on":null,"predicate":"OCCUPIES","qualifiers":{"capacity":"substantive"},'
        '"start_openness":null,'
        '"subject_id":"urn:catalyst:gov-os:person:us-federal:'
        '0d1f2e3a-4b5c-4d6e-8f90-a1b2c3d4e5f6","temporal_kind":"unknown","valid_from":null,'
        '"valid_to":null,"value":"urn:catalyst:gov-os:seat:us-federal:attorney-general",'
        '"value_kind":"entity","via_seat_id":null}'
    ),
}


@pytest.mark.parametrize(("name", "case"), _GOLDEN_FACTS.items(), ids=list(_GOLDEN_FACTS))
def test_golden_fact_vectors(name: str, case: tuple[dict[str, Any], str]) -> None:
    """Committed digests. See the section header for why these are not updatable."""
    inputs, expected = case
    assert fact_id(**inputs) == expected, (
        f"golden vector {name!r} changed. Every published fact_id for this shape of "
        f"proposition has silently acquired a new identity, and `fact_versions` is "
        f"append-only — the old rows keep the old id forever."
    )


def test_the_golden_vectors_are_distinct_except_for_the_reordered_twin() -> None:
    """The vectors exist to prove separation, so a collision among them is the whole bug.

    `seat_of_reordered_qualifiers` MUST equal `seat_of_entity` (route 4) and nothing else
    may collide. Without this, a serialisation change that collapsed, say, the three open
    ends into one digest would update twelve golden strings and pass.
    """
    digests: dict[str, list[str]] = {}
    for name, (_, expected) in _GOLDEN_FACTS.items():
        digests.setdefault(expected, []).append(name)
    shared = {tuple(sorted(names)) for names in digests.values() if len(names) > 1}
    assert shared == {("seat_of_entity", "seat_of_reordered_qualifiers")}, shared


@pytest.mark.parametrize("name", list(_GOLDEN_BYTES))
def test_the_pinned_bytes_hash_to_the_pinned_digest(name: str) -> None:
    """The pair cannot be half-updated, and the digest is auditable by hand.

    Three assertions, in the order that localises a failure: the canonical bytes are what
    is pinned (so a serialisation change shows as a readable diff rather than a hex
    mismatch), those bytes hash to the pinned digest (so the pair agrees), and the id
    function returns it (so the minting path and the audited bytes are the same path).
    """
    import hashlib

    inputs, expected_id = _GOLDEN_FACTS[name]
    produced = canonical_bytes(canonical_fact_payload(**inputs)).decode("utf-8")
    assert produced == _GOLDEN_BYTES[name]
    assert (
        hashlib.sha256(_GOLDEN_BYTES[name].encode("utf-8")).hexdigest()
        == (expected_id.rsplit(":", 1)[-1])
    )
    assert fact_id(**inputs) == expected_id


def test_golden_derivation_publication_and_conflict_vectors() -> None:
    """The other three identifiers, pinned over the same HEADS fact.

    They chain: the derivation names the fact, the publication names the derivation. A
    change anywhere upstream fails the downstream vector too, which is the point — a
    `fact_id` change must not be absorbed silently by a publication that still looks
    stable.
    """
    assert fact_id(**_heads()) == _GOLDEN_HEADS_FACT

    assert (
        derivation_id(
            dataset_id="federal",
            fact_id=_GOLDEN_HEADS_FACT,
            rule_id="R2",
            rule_version="1.0.0",
            premise_assertion_ids=["assertion-occupies-1", "assertion-leads-1"],
        )
        == _GOLDEN_DERIVATION
    )

    assert (
        publication_id(
            dataset_id="federal",
            fact_id=_GOLDEN_HEADS_FACT,
            publication_mode=PublicationMode.INSTITUTIONAL,
            eligible_derivation_ids=[_GOLDEN_DERIVATION],
            rule_versions=[("R2", "1.0.0")],
            decision_ids=["decision-accept-1"],
        )
        == _GOLDEN_PUBLICATION
    )

    assert (
        publication_id(
            dataset_id="federal",
            fact_id=_GOLDEN_HEADS_FACT,
            publication_mode=None,
            eligible_derivation_ids=[],
            rule_versions=[],
            decision_ids=["decision-retract-1"],
            withdrawal_reason="no eligible support remains",
        )
        == _GOLDEN_WITHDRAWAL
    )

    assert (
        conflict_id(
            dataset_id="federal",
            conflict_kind=ConflictKind.OCCUPANCY_EXCLUSIVITY,
            member_assertion_ids=["assertion-occupies-a", "assertion-occupies-b"],
        )
        == _GOLDEN_CONFLICT
    )
