"""The predicate registry must stay complete, closed, and honestly aligned.

SPEC §4: "Add a predicate only with domain/range rules, temporal behavior, evidence
requirements, display label, and tests." This file is the "and tests" half, and it
is written to fail on DRIFT rather than on absence — a missing registry entry is
loud, but an entry whose fields were filled in to make the constructor stop
complaining is silent, and that is the failure worth catching.

Several tests here deliberately construct INVALID specs and assert the constructor
refuses. That is this repo's standing discipline (SESSION_STATUS.md gotcha 1): three
separate guards here have passed while checking nothing, so a validation rule is not
trusted until a real violation has been seen to fail.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

from catalyst_spine.domain import enums
from catalyst_spine.domain.enums import (
    CANDIDATE_SELECTION_PREFIX,
    CLOSED_POSITION_VALUES,
    Capacity,
    CardinalityOpenness,
    EndOpenness,
    EntityType,
    LeadershipKind,
    LifecycleStatus,
    OccupancyStatus,
    PositionKind,
    PositionValueError,
    Predicate,
    SourceKind,
    StartOpenness,
    TemporalKind,
    format_position,
    parse_position,
)
from catalyst_spine.domain.predicates import (
    PREDICATES,
    PROHIBITED_ALIGNMENT_TARGETS,
    QUALIFIER_VOCABULARIES,
    Alignment,
    MappingKind,
    PredicateSpec,
    ValueKind,
    acyclic_predicates,
    admissible_predicates,
    seat_reference_positions,
    spec,
)

#: Read as TEXT on purpose: an independent view of the module, so a bug in the
#: runtime discovery below cannot also hide itself from the cross-check.
_ENUMS_SOURCE = (Path(enums.__file__)).read_text()

# ──────────────────────────────────────────────────────────────────────────────
# Completeness, in both directions
# ──────────────────────────────────────────────────────────────────────────────


def test_every_predicate_has_a_registry_entry() -> None:
    missing = set(Predicate) - set(PREDICATES)
    assert not missing, (
        f"No registry entry for {sorted(m.value for m in missing)}. SPEC §4 requires "
        f"domain/range rules, temporal behaviour, evidence requirements, a display "
        f"label and tests BEFORE a predicate exists."
    )


def test_the_registry_has_no_entries_for_unknown_predicates() -> None:
    """The other direction. A stale entry for a deleted predicate is dead vocabulary
    that still validates, and the registry is what the database CHECK is generated
    from — so a ghost entry means a CHECK admitting a value nothing can produce.
    """
    extra = set(PREDICATES) - set(Predicate)
    assert not extra, f"Registry entries for non-predicates: {sorted(map(str, extra))}"


def test_spec_raises_rather_than_defaulting() -> None:
    """`spec()` must not return a permissive default for an unregistered predicate."""

    class Fake:
        value = "FABRICATED"

    with pytest.raises(KeyError, match="SPEC §4"):
        spec(Fake())  # type: ignore[arg-type]


# ──────────────────────────────────────────────────────────────────────────────
# SPEC §4's three prohibitions
# ──────────────────────────────────────────────────────────────────────────────


def test_there_is_no_catch_all_predicate() -> None:
    """SPEC §4: "Do not admit an unlabeled `RELATED_TO` relation into the core
    institutional structure."

    Checked structurally rather than by name, because the thing to prevent is a
    predicate that accepts anything on both ends — which is a `RELATED_TO` whatever
    it is called. `LIFECYCLE_STATUS` and `CLASSIFIED_AS` take any SUBJECT, which is
    fine: the predicate itself is specific and their object side is closed.
    """
    every_type = frozenset(EntityType)
    for predicate, entry in PREDICATES.items():
        both_open = entry.subject_types == every_type and entry.object_types == every_type
        assert not both_open, (
            f"{predicate} accepts any entity on both ends. That is `RELATED_TO` under "
            f"another name, which SPEC §4 forbids outright."
        )


def test_the_registry_cannot_express_transitive_closure() -> None:
    """SPEC §4: "No general transitive closure of authority is permitted."

    Enforced by ABSENCE: there is no transitivity field, so closure cannot be turned
    on by editing data. If someone adds one, this test tells them why it was missing.
    """
    fields = {f.name for f in dataclasses.fields(PredicateSpec)}
    forbidden = {"transitive", "transitive_closure", "supports_closure", "inferred_closure"}
    assert not (fields & forbidden), (
        f"PredicateSpec grew {sorted(fields & forbidden)}. SPEC §4 forbids general "
        f"transitive closure of authority — 'A regulates B' plus 'B owns C' does not "
        f"produce 'A commands C'. If a specific predicate genuinely needs closure it "
        f"belongs in a reviewed derivation rule, not a boolean on the ontology."
    )


def test_acyclicity_is_per_predicate_and_narrow() -> None:
    """SPEC §4: validate cycles only "where the specific predicate requires acyclicity
    — such as immediate administrative containment or the taxonomy", and explicitly
    "do not prohibit all cycles in the overall graph".

    The President nominates to Senate-confirmed seats and the Senate consents for
    them; that cycle is the government working as designed.
    """
    assert acyclic_predicates() == {Predicate.COMPONENT_OF, Predicate.BROADER_THAN}


@pytest.mark.parametrize(
    "predicate",
    [Predicate.NOMINATES_FOR, Predicate.CONSENTS_FOR, Predicate.APPOINTS_TO],
    ids=lambda p: p.value,
)
def test_cross_institutional_capabilities_are_not_acyclic(predicate: Predicate) -> None:
    assert not spec(predicate).acyclic, (
        f"{predicate} must permit cycles. Appointment powers legitimately form them, "
        f"and SPEC §4 says cross-institutional powers 'need not form a tree'."
    )


# ──────────────────────────────────────────────────────────────────────────────
# ADR-0005 vocabulary alignment
# ──────────────────────────────────────────────────────────────────────────────


def test_no_predicate_uses_a_prohibited_alignment_target() -> None:
    """ADR-0005: "`org:holds` / `org:heldBy` are prohibited outright — an acknowledged
    erratum, and neither can carry an interval."

    KEPT, BUT IT CANNOT FAIL ON ITS OWN, and that should be said rather than
    discovered. `Alignment.__post_init__` refuses a prohibited target at
    construction, so `PREDICATES` can never contain one: a registry entry that tried
    would raise at IMPORT and this module would not collect at all. Mutating the
    constructor guard away is caught by
    `test_a_prohibited_alignment_target_is_refused_at_construction`, not here.

    It stays because it states the invariant at the level a reader looks for it —
    "no predicate in this registry aligns to the prohibited targets" — and because
    it is the test that would fail first if the enforcement ever moves out of the
    type. It is not evidence that the prohibition works; that evidence is the fire
    test below.
    """
    for predicate, entry in PREDICATES.items():
        assert entry.alignment.target not in PROHIBITED_ALIGNMENT_TARGETS, (
            f"{predicate} aligns to {entry.alignment.target}, prohibited by ADR-0005."
        )


def test_every_predicate_carries_an_explicit_alignment_decision() -> None:
    """ADR-0005 wants "a predicate added later without an alignment decision" to fail
    CI. `MappingKind.NONE` IS a decision — but only with a reason, which is what
    separates "no standard property means this" from "nobody looked".

    Same standing as the test above: `Alignment.__post_init__` enforces both halves,
    so no single-line change to the registry can make this fail — it would raise at
    import instead. The enforcement is proved by
    `test_an_alignment_without_a_reason_is_refused` and
    `test_a_none_alignment_cannot_carry_a_target`.
    """
    for predicate, entry in PREDICATES.items():
        assert entry.alignment.note.strip(), f"{predicate}'s alignment has no reason"
        if entry.alignment.kind is MappingKind.NONE:
            assert entry.alignment.target is None
        else:
            assert entry.alignment.target, f"{predicate} claims {entry.alignment.kind} of nothing"


def test_leads_does_not_map_to_org_head_of_but_heads_does() -> None:
    """The single highest-consequence alignment decision in ADR-0005.

    `org:headOf` is a sub-property of `org:memberOf`. Mapping `LEADS` to it would
    make every leadership export silently entail a MEMBER_OF — which here is a
    separate claim requiring its own review (SPEC §4: "Reviewed institutional
    membership; not general subordination"). ADR-0011 then deliberately publishes
    ZERO MEMBER_OF edges, so the entailment would manufacture exactly the 15 Cabinet
    membership claims that were descoped.
    """
    assert spec(Predicate.LEADS).alignment.target != "org:headOf"
    assert spec(Predicate.LEADS).alignment.kind is MappingKind.NONE
    assert spec(Predicate.HEADS).alignment.target == "org:headOf"
    assert spec(Predicate.HEADS).derived_only


def test_interval_bearing_predicates_use_the_n_ary_pattern_not_a_property() -> None:
    """A single triple cannot carry an interval, so occupancy aligns to a PATTERN.

    ADR-0005's reason for rejecting `org:holds` applies to any direct property: the
    tenure's dates and capacity have nowhere to go, and an export that drops them
    turns "served 2017–2021" into "serves".
    """
    for predicate in (Predicate.OCCUPIES, Predicate.SERVES_ON):
        entry = spec(predicate)
        assert entry.alignment.kind is MappingKind.PATTERN
        assert entry.alignment.target == "org:Membership"


def test_broader_than_records_its_export_direction() -> None:
    """ADR-0005 maps `BROADER_THAN` to `skos:narrower` in the spine's subject order.

    The two SKOS properties are inverses, so picking the wrong one does not fail —
    it silently inverts the whole hierarchy, and a taxonomy upside-down still
    validates. The note has to state the direction for the export to be checkable.
    """
    entry = spec(Predicate.BROADER_THAN)
    assert entry.alignment.target == "skos:narrower"
    assert "swapped" in entry.alignment.note or "inverse" in entry.alignment.note


# ──────────────────────────────────────────────────────────────────────────────
# The observation / tenure separation
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "predicate",
    [
        Predicate.REPORTED_OCCUPANT,
        Predicate.REPORTED_MEMBER_OF,
        Predicate.REPORTED_COMPONENT_OF,
    ],
    ids=lambda p: p.value,
)
def test_reported_predicates_cannot_express_an_interval(predicate: Predicate) -> None:
    """SPEC §6.1: a roster observation "cannot establish the legal appointment date or
    the beginning of the person's tenure."

    Enforced by the TYPE rather than by review: these predicates admit `OBSERVED_ON`
    and nothing else, so "the page listed them on this date" has no representation in
    which it could become "they served from this date".
    """
    entry = spec(predicate)
    assert entry.temporal_forms == {TemporalKind.OBSERVED_ON}
    assert TemporalKind.DATED_INTERVAL not in entry.temporal_forms


@pytest.mark.parametrize(
    "predicate",
    [Predicate.OCCUPIES, Predicate.SERVES_ON, Predicate.HEADS],
    ids=lambda p: p.value,
)
def test_tenure_predicates_never_accept_a_bare_observation(predicate: Predicate) -> None:
    """The other half. If `OCCUPIES` accepted `OBSERVED_ON`, the `REPORTED_*` pair
    would be decorative — a caller could post the observation straight into the
    tenure predicate and the distinction would exist only in documentation.
    """
    assert TemporalKind.OBSERVED_ON not in spec(predicate).temporal_forms


def test_the_structural_half_has_exactly_one_observation_form() -> None:
    """gov_os-5tl's decision, pinned: ONE `REPORTED_COMPONENT_OF`, not a general flavour.

    The measurement that prompted it: there are eight organisation→organisation predicates
    and, before this one, NONE was admissible at intake — so the spine could ingest facts
    about people and no fact whatsoever about how organisations relate. The fix is the pair
    shape used twice already, added once.

    This test fails in BOTH directions and both failures are the point. Deleting the
    predicate takes the structural half's only intake route with it. Adding a second
    REPORTED_* twin for `OWNS` or `FUNDS` fails too — not because a second is wrong forever,
    but because SPEC §4 requires an evidence note and tests per predicate, and a twin minted
    before any retrieved source states that relation has an evidence note nobody could have
    written honestly.
    """
    org_to_org = {
        predicate
        for predicate, entry in PREDICATES.items()
        if entry.subject_types == {EntityType.ORGANIZATION}
        and entry.object_types == {EntityType.ORGANIZATION}
    }
    assert Predicate.COMPONENT_OF in org_to_org
    assert Predicate.REPORTED_COMPONENT_OF in org_to_org

    observation_forms = {
        p for p in org_to_org if spec(p).temporal_forms == {TemporalKind.OBSERVED_ON}
    }
    assert observation_forms == {Predicate.REPORTED_COMPONENT_OF}

    # Everything else org→org still carries intervals and is therefore still out of intake.
    for predicate in org_to_org - observation_forms:
        assert TemporalKind.DATED_INTERVAL in spec(predicate).temporal_forms, predicate


def test_the_containment_pair_differs_only_where_it_must() -> None:
    """The observation twin mirrors `COMPONENT_OF`'s domain and range, and differs in three
    places — each one because mirroring it there would assert something the source cannot.

    1. TEMPORAL FORM. `observed_on` only, which is what makes it admissible at intake while
       its twin stays out.
    2. REQUIRED QUALIFIERS. `COMPONENT_OF` REQUIRES `scope`; the observation form requires
       nothing, because a file that nests one body under another states no scope and a
       qualifier the source did not state re-identifies every derived fact (SPEC §7.2).
    3. ACYCLICITY. `COMPONENT_OF` is acyclic; the observation form is NOT — and this is the
       subtle one. `validation.predicate_cycles` partitions an acyclic predicate's graph by
       that predicate's own `required_qualifiers` before walking it, precisely so a path
       assembled from two sources describing containment under DIFFERENT scopes is not
       reported as a contradiction. A predicate that requires no scope has an empty
       partition key, so marking it acyclic would reintroduce exactly that false positive.
       The acyclicity claim belongs to the predicate that has a scope to partition by.
    """
    institutional, observed = spec(Predicate.COMPONENT_OF), spec(Predicate.REPORTED_COMPONENT_OF)

    assert observed.subject_types == institutional.subject_types
    assert observed.object_types == institutional.object_types
    assert observed.value_kind == institutional.value_kind
    assert observed.allowed_qualifiers == institutional.allowed_qualifiers

    assert observed.temporal_forms == {TemporalKind.OBSERVED_ON}
    assert "scope" in institutional.required_qualifiers
    assert observed.required_qualifiers == frozenset()
    assert institutional.acyclic
    assert not observed.acyclic
    assert Predicate.REPORTED_COMPONENT_OF not in acyclic_predicates()

    # Unmapped, for the reason both other REPORTED_* predicates are: exporting an
    # observation as `org:subOrganizationOf` would assert the containment it cannot support.
    assert institutional.alignment.target == "org:subOrganizationOf"
    assert observed.alignment.kind is MappingKind.NONE
    assert observed.alignment.target is None


def test_serves_on_requires_a_dated_authority_not_a_roster() -> None:
    """ADR-0014: SERVES_ON needs "an adopted resolution or equivalent dated authority."

    The ADR's evidence for the requirement is concrete: the Clerk's own feed was
    missing 11 subcommittee seats for three named representatives, so a
    roster-diff-as-departure rule would have recorded departures that did not happen.
    """
    required = spec(Predicate.SERVES_ON).required_source_kinds
    assert required is not None
    assert SourceKind.OFFICIAL_WEB_PAGE not in required
    assert SourceKind.OFFICIAL_API not in required


# ──────────────────────────────────────────────────────────────────────────────
# Evidence requirements
# ──────────────────────────────────────────────────────────────────────────────


def test_seat_of_requires_an_establishing_instrument() -> None:
    """ADR-0016 §2: a Seat is not minted "on the strength of a chart drawing it."

    This is the constraint that keeps 24 referenced Seats unresolved (gov_os-77f)
    rather than published on a diagram's authority, so weakening it would silently
    publish two dozen offices whose establishing statute nobody retrieved.
    """
    required = spec(Predicate.SEAT_OF).required_source_kinds
    assert required is not None
    assert SourceKind.CONSTITUTION in required, (
        "Article II and Article III establish offices no statute does — the President, "
        "the Vice President, the Chief Justice."
    )
    assert SourceKind.STATUTE in required
    for insufficient in (
        SourceKind.OFFICIAL_WEB_PAGE,
        SourceKind.OFFICIAL_PUBLICATION,
        SourceKind.MANUAL_ENTRY,
    ):
        assert insufficient not in required, (
            f"{insufficient} cannot establish that an office exists in law."
        )


@pytest.mark.parametrize(
    "predicate",
    [Predicate.NOMINATES_FOR, Predicate.CONSENTS_FOR, Predicate.APPOINTS_TO],
    ids=lambda p: p.value,
)
def test_capabilities_require_the_conferring_instrument(predicate: Predicate) -> None:
    """A capability is a legal power, so its evidence is the law conferring it.

    SPEC §4: "A Senate consent capability can persist while an individual nomination
    is rejected." That only holds if the capability was never evidenced by an
    instance of its use in the first place.
    """
    entry = spec(predicate)
    assert entry.required_source_kinds is not None
    assert "authority_ref" in entry.required_qualifiers


def test_every_predicate_states_its_evidence_requirement() -> None:
    for predicate, entry in PREDICATES.items():
        assert len(entry.evidence_note.strip()) > 20, (
            f"{predicate}'s evidence requirement is a placeholder. SPEC §4 requires a "
            f"real one, and 'any evidence' is a policy decision that should be written."
        )


# ──────────────────────────────────────────────────────────────────────────────
# Qualifiers
# ──────────────────────────────────────────────────────────────────────────────


def test_leads_requires_a_leadership_kind() -> None:
    """SPEC §3.3 makes leadership plural and role-specific: "A commission's chair and
    its individual members are different seats." An unqualified LEADS collapses them.
    """
    assert "leadership_kind" in spec(Predicate.LEADS).required_qualifiers


def test_occupies_requires_a_capacity() -> None:
    """SPEC §3.3: "Acting service, substantive service, and delegated performance are
    not silently collapsed."

    Required rather than optional because the default would have to be
    `SUBSTANTIVE`, and defaulting an acting official into the officeholder is the
    exact collapse the spec names. It also gates exclusivity: ADR-0016 §3 applies
    occupancy exclusivity to substantive occupancy only.
    """
    assert "capacity" in spec(Predicate.OCCUPIES).required_qualifiers


def test_required_qualifiers_are_always_allowed() -> None:
    """Also enforced in `PredicateSpec.__post_init__`, so this scan cannot fail on its
    own either — the fire test `required-but-not-allowed-qualifier` is what proves the
    rule bites. Kept as the statement of the invariant over the real registry.
    """
    for predicate, entry in PREDICATES.items():
        assert entry.required_qualifiers <= entry.allowed_qualifiers, (
            f"{predicate} requires a qualifier it does not allow."
        )


def test_controlled_qualifier_values_are_closed() -> None:
    """A key check alone is not enough: `capacity="acting-ish"` passes one and then
    fails to match `Capacity.ACTING` in every derivation that reads it, silently
    dropping the row rather than rejecting the write.
    """
    assert QUALIFIER_VOCABULARIES["capacity"] is Capacity
    assert QUALIFIER_VOCABULARIES["leadership_kind"] is LeadershipKind
    for key in QUALIFIER_VOCABULARIES:
        assert any(key in e.allowed_qualifiers for e in PREDICATES.values()), (
            f"`{key}` has a vocabulary but no predicate allows it — dead configuration."
        )


# ──────────────────────────────────────────────────────────────────────────────
# Admissibility
# ──────────────────────────────────────────────────────────────────────────────


def test_derived_predicates_are_not_admissible_from_a_submitter() -> None:
    """SPEC §7.1 R2 derives HEADS from OCCUPIES ∘ LEADS.

    Accepting it directly would let a caller assert a department head without an
    occupied leadership seat — the shortcut past the entire evidence chain.
    """
    assert Predicate.HEADS not in admissible_predicates()
    assert spec(Predicate.HEADS).derived_only


def test_heads_requires_its_via_seat_in_the_registry() -> None:
    """SPEC §7.1 R2's own output names the seat —
    `HEADS(person, organization, intersection(...), via_seat=seat, ...)` — and its
    absence from this package was a real defect (gov_os-bz6): HEADS was the only one of
    R2's three outputs with nowhere to record which seat the headship ran through.

    FOUND BY MUTATION: dropping `via_seat` from the registry's `required_qualifiers`
    passed the entire offline suite. The STORAGE half is guarded —
    `test_only_heads_names_a_via_seat` proves the `fact_versions` CHECK bites — but
    that test is integration-marked and constrains a different artifact: the database
    column. This registry entry is what intake and derivation validation read, and with
    the requirement dropped there, the derivation layer could mint a HEADS fact with no
    seat and discover it only at the INSERT — after the command body has run, with an
    error naming a CHECK constraint instead of the rule that forgot the qualifier.
    `fact_versions` is append-only, so a HEADS row published without its seat could
    never be corrected, only superseded.
    """
    entry = spec(Predicate.HEADS)
    assert "via_seat" in entry.required_qualifiers
    assert "via_seat" in entry.allowed_qualifiers


def test_deferred_vocabulary_is_registered_but_not_admissible() -> None:
    """ADR-0011 defers taxonomy and proceeding outcomes as DATA while keeping the
    vocabulary. Registered-but-inadmissible is how that is expressed: the predicate
    exists to be referenced and mapped, and an assertion using it is refused at
    intake rather than stored in a table nobody reads.
    """
    for predicate in (
        Predicate.CLASSIFIED_AS,
        Predicate.BROADER_THAN,
        Predicate.PROCEEDING_OUTCOME,
    ):
        assert predicate in PREDICATES
        assert not spec(predicate).admissible
        assert predicate not in admissible_predicates()


def test_member_of_is_admissible_even_though_mvp_publishes_none() -> None:
    """ADR-0011 drops the MEMBER_OF half of the 15 Cabinet relations. That is a
    decision about DATA, not about the predicate — conflating the two would make the
    descope irreversible, when ADR-0011 explicitly says "re-scoping is cheap by
    construction."
    """
    assert Predicate.MEMBER_OF in admissible_predicates()


# ──────────────────────────────────────────────────────────────────────────────
# ADR-0016 §1 — the SEAT_OF reference rule's inputs
# ──────────────────────────────────────────────────────────────────────────────


def test_seat_reference_positions_excludes_seat_of_itself() -> None:
    """ADR-0016 §1 lists "the object of SEAT_OF", which cannot occur: SPEC §4 types
    SEAT_OF as Seat → Organization, so a Seat is its SUBJECT, where the rule would be
    a tautology. §2 of the same ADR states the real intent — "Every Seat ID
    referenced by any assertion must have its own node proposal" — so the positions
    are computed from the registry over all OTHER predicates.
    """
    assert Predicate.SEAT_OF not in seat_reference_positions()


def test_seat_reference_positions_covers_every_seat_touching_predicate() -> None:
    """Computed, not hand-listed, so a predicate added later is covered without
    anyone remembering to extend a list. ADR-0016 §1's hand-written list already
    drifted once; this is why.
    """
    positions = seat_reference_positions()
    for predicate in (
        Predicate.LEADS,
        Predicate.OCCUPIES,
        Predicate.REPORTED_OCCUPANT,
        Predicate.CONSENTS_FOR,
        Predicate.NOMINATES_FOR,
        Predicate.APPOINTS_TO,
        Predicate.VACANCY_STATUS,
    ):
        assert predicate in positions, f"{predicate} references a Seat and is not covered"

    assert positions[Predicate.LEADS] == {"subject"}
    assert positions[Predicate.OCCUPIES] == {"object"}


# ──────────────────────────────────────────────────────────────────────────────
# Fire tests — the validation rules are only trusted once seen to fail
# ──────────────────────────────────────────────────────────────────────────────

_VALID = {
    "label": "test predicate",
    "value_kind": ValueKind.ENTITY,
    "subject_types": frozenset({EntityType.ORGANIZATION}),
    "object_types": frozenset({EntityType.ORGANIZATION}),
    "literal_enum": None,
    "temporal_forms": frozenset({TemporalKind.DATED_INTERVAL}),
    "required_source_kinds": None,
    "evidence_note": "a long enough evidence requirement to pass the length check",
    "allowed_qualifiers": frozenset({"scope"}),
    "required_qualifiers": frozenset(),
    "alignment": Alignment(MappingKind.NONE, None, "no standard counterpart"),
    "acyclic": False,
    "derived_only": False,
    "admissible": True,
    "note": "",
}


def test_the_control_case_constructs() -> None:
    """Guard the fire tests: if the baseline is itself invalid, every one below
    passes for the wrong reason.
    """
    assert PredicateSpec(**_VALID).label == "test predicate"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"label": "   "}, "display label"),
        ({"evidence_note": ""}, "evidence requirement"),
        ({"temporal_forms": frozenset()}, "temporal behaviour"),
        ({"subject_types": frozenset()}, "domain"),
        ({"object_types": frozenset()}, "range"),
        ({"required_qualifiers": frozenset({"capacity"})}, "must also be allowed"),
        ({"literal_enum": Capacity}, "no literal enum"),
    ],
    ids=[
        "blank-label",
        "no-evidence-requirement",
        "no-temporal-behaviour",
        "no-domain",
        "no-range",
        "required-but-not-allowed-qualifier",
        "entity-valued-with-a-literal-enum",
    ],
)
def test_an_incomplete_spec_is_refused(override: dict[str, object], match: str) -> None:
    """SPEC §4's five requirements, each proven to actually block construction."""
    with pytest.raises(ValueError, match=match):
        PredicateSpec(**{**_VALID, **override})  # type: ignore[arg-type]


def test_an_admissible_literal_predicate_must_name_its_vocabulary() -> None:
    """The specific hole this closes: a literal-valued predicate with no enum is an
    unconstrained text column, which is how a free-text status field gets in and then
    cannot be removed. `PROCEEDING_OUTCOME` is in exactly this position and is
    therefore inadmissible rather than open.
    """
    literal_no_enum = {
        **_VALID,
        "value_kind": ValueKind.LITERAL,
        "object_types": frozenset(),
        "literal_enum": None,
        "admissible": True,
    }
    with pytest.raises(ValueError, match="must name its value vocabulary"):
        PredicateSpec(**literal_no_enum)  # type: ignore[arg-type]

    # ...and the same spec IS legal while inadmissible, which is the ADR-0012 pattern:
    # register the vocabulary, refuse the data.
    assert PredicateSpec(**{**literal_no_enum, "admissible": False}).admissible is False  # type: ignore[arg-type]


def test_a_prohibited_alignment_target_is_refused_at_construction() -> None:
    """ADR-0005's prohibition, enforced in the type rather than in review."""
    with pytest.raises(ValueError, match="prohibited by ADR-0005"):
        Alignment(MappingKind.EXACT, "org:holds", "tempting, and wrong")


def test_an_alignment_without_a_reason_is_refused() -> None:
    with pytest.raises(ValueError, match="reason"):
        Alignment(MappingKind.NONE, None, "   ")


def test_a_none_alignment_cannot_carry_a_target() -> None:
    with pytest.raises(ValueError, match="no target"):
        Alignment(MappingKind.NONE, "org:postIn", "contradictory")


def test_the_registry_is_not_writable() -> None:
    """A module-level dict is mutable, and "the ontology was changed at runtime" is
    not a failure anyone diagnoses quickly. SPEC §3.4 requires the active definition
    version to be part of each run contract, which a mutable registry undermines.
    """
    with pytest.raises(TypeError):
        PREDICATES[Predicate.LEADS] = spec(Predicate.SEAT_OF)  # type: ignore[index]


# ──────────────────────────────────────────────────────────────────────────────
# The enum helper the CHECK constraints are generated from
# ──────────────────────────────────────────────────────────────────────────────


def test_values_preserves_declaration_order() -> None:
    """Declaration order, not sorted: a migration diff should read as an append.

    Sorting would reshuffle the CHECK's value list whenever a member lands
    alphabetically early, turning a one-line addition into an unreviewable rewrite.

    THIS TEST WAS WRITTEN WRONG FIRST and the mutation that exposed it belongs in
    the record. `values()` was changed to `tuple(sorted(...))` and this test still
    passed, because `TemporalKind`'s three values are already in alphabetical order
    (`dated_interval` < `observed_on` < `unknown`). The one example it pinned was
    sort-INVARIANT, so the single property the test exists to defend was the one
    property it could not see — the same shape of failure as
    `test_no_enum_has_duplicate_values` below, and SESSION_STATUS.md gotcha 1 for
    the third time in this file's history.

    So the load-bearing assertion is on a vocabulary whose declaration order is NOT
    its sorted order. `LifecycleStatus` opens with `active` and keeps `abolished`
    fourth; under `sorted()`, `abolished` would lead and the CHECK's value list
    would be rewritten rather than appended to.
    """
    assert enums.values(TemporalKind) == ("dated_interval", "observed_on", "unknown")

    declared = enums.values(LifecycleStatus)
    assert declared == (
        "active",
        "inactive",
        "abolished",
        "superseded",
        "proposed",
        "unresolved",
    )
    assert declared != tuple(sorted(declared)), (
        "This example must stay order-SENSITIVE or the assertion above goes blind to "
        "a sorted() creeping back into values(). If LifecycleStatus is ever reordered "
        "into alphabetical order, pin a different vocabulary here instead of deleting "
        "this line."
    )


def test_no_enum_has_duplicate_values() -> None:
    """StrEnum silently ALIASES a duplicate value instead of raising.

    This test was WRITTEN WRONG first, and the mutation that exposed it is worth
    recording: setting `Freshness.STALE = "fresh"` passed, because the original
    version compared `values(enum)` against `set(values(enum))`. Enum ITERATION
    SKIPS ALIASES, so a duplicate can never appear in that list — the check was
    structurally incapable of failing. (SESSION_STATUS.md gotcha 1, found in a guard
    written during the very session that recorded it.)

    `__members__` is the only view that includes aliases, so the real check is that
    the member map and the iterated values have the same length. The consequence of
    missing it: the generated CHECK constraint would admit two states while the
    application can only ever read one of them back, and `Freshness.STALE` would
    compare equal to `Freshness.FRESH`.
    """
    checked = 0
    for name in dir(enums):
        candidate = getattr(enums, name)
        if not (isinstance(candidate, type) and issubclass(candidate, enums.StrEnum)):
            continue
        if candidate is enums.StrEnum:
            continue
        checked += 1
        canonical = enums.values(candidate)
        aliases = {
            member_name: member.value
            for member_name, member in candidate.__members__.items()
            if member_name != member.name
        }
        assert not aliases, (
            f"{name} has aliased members {aliases} — two names sharing one value. "
            f"They compare EQUAL, and a CHECK generated from {canonical} would admit "
            f"fewer states than the enum appears to declare."
        )
        assert len(candidate.__members__) == len(canonical)

    # Cross-check discovery against the SOURCE rather than against a guessed floor.
    # A floor ("at least 15") does not notice one vocabulary dropping out of
    # discovery, which is the realistic failure: an enum whose base is changed away
    # from StrEnum stops being checked here AND stops working with `values()`, so the
    # CHECK constraint generated from it would be silently empty.
    declared = len(re.findall(r"^class \w+\(StrEnum\):", _ENUMS_SOURCE, re.MULTILINE))
    assert checked == declared, (
        f"Discovered {checked} enums but enums.py declares {declared}. Either discovery "
        f"is broken (every assertion above then passes while examining nothing) or a "
        f"vocabulary's base is no longer StrEnum, in which case `values()` cannot "
        f"generate its CHECK constraint."
    )


# ──────────────────────────────────────────────────────────────────────────────
# The honesty invariants that live in the VOCABULARIES rather than in code
#
# These enums are themselves the enforcement, and nothing reads them yet — the
# derivation layer and the schema are Milestone B. So a deleted member breaks no
# import, fails no test, and surfaces for the first time as a seat rendering as
# vacant on a published page. Pinning the member sets is the only guard available
# before there is code to guard. All three were found UNGUARDED by mutation.
# ──────────────────────────────────────────────────────────────────────────────


def test_unknown_occupancy_is_not_vacancy() -> None:
    """SPEC §6.2: "No occupant record means `unknown`, not `explicitly_vacant`."

    These two members ARE the mechanism. Absence of evidence gets its own value so
    it cannot render as evidence of vacancy, and `EXPLICITLY_VACANT` requires a
    supported vacancy statement rather than the expiry of the last known term.
    Drop `UNKNOWN` and a caller with no occupant record has nothing honest to write:
    the 24 Seats whose establishing instrument nobody has retrieved (ADR-0016 §2,
    gov_os-77f) would publish as vacant offices of the United States.

    FOUND BY MUTATION: deleting `OccupancyStatus.UNKNOWN` broke no test in this
    suite. `VACANCY_STATUS` names this enum as its `literal_enum`, so the generated
    CHECK constraint would have quietly stopped admitting the honest value while
    every other test stayed green.
    """
    assert OccupancyStatus.UNKNOWN.value == "unknown"
    assert OccupancyStatus.EXPLICITLY_VACANT.value == "explicitly_vacant"
    assert OccupancyStatus.UNKNOWN is not OccupancyStatus.EXPLICITLY_VACANT

    # The full set, because the other distinctions are the same kind of claim:
    # REPORTED_OCCUPIED is a roster's word rather than a confirmed tenure (SPEC
    # §6.1), and DISPUTED is not a quiet pick between two conflicting occupants.
    assert set(enums.values(OccupancyStatus)) == {
        "occupied",
        "reported_occupied",
        "explicitly_vacant",
        "unknown",
        "disputed",
        "inactive",
    }
    assert spec(Predicate.VACANCY_STATUS).literal_enum is OccupancyStatus


def test_the_three_service_capacities_stay_distinct() -> None:
    """SPEC §3.3: "Acting service, substantive service, and delegated performance are
    not silently collapsed."

    Three different things, and the third is routinely rendered as the second:
    `DELEGATED_PERFORMANCE` is someone performing the duties without holding the
    office at all, which is common in the executive branch. ADR-0016 §3 also hangs
    occupancy exclusivity off this distinction — two SUBSTANTIVE occupants of a
    cardinality-1 seat is a conflict, a substantive and an acting one overlapping is
    ordinary government — so collapsing `ACTING` into `SUBSTANTIVE` would fire the
    exclusivity check on every acting appointment.

    FOUND BY MUTATION: deleting `Capacity.ACTING` broke no test. Nothing consumes
    this enum yet; `QUALIFIER_VOCABULARIES["capacity"]` only names it, and naming an
    enum does not pin its members.
    """
    assert set(enums.values(Capacity)) == {
        "substantive",
        "acting",
        "delegated_performance",
        "unknown",
    }
    assert QUALIFIER_VOCABULARIES["capacity"] is Capacity
    assert "capacity" in spec(Predicate.OCCUPIES).required_qualifiers


def test_the_openness_discriminators_keep_their_distinct_reasons() -> None:
    """ADR-0009, and SESSION_STATUS.md gotcha 3 as a test: "when a value can be
    absent, the absence needs its own discriminator saying WHY."

    Each enum here exists because a nullable column collapsed states a rule has to
    treat differently, and each has a worked counterexample behind it:

    - `EndOpenness` — only `CONTINUES` may support a current tenure. `END_UNKNOWN`
      doing so would publish a sitting officeholder on the strength of nobody having
      looked. (`temporal.py` references all three members by name, so this set is
      the one the import would already protect — asserted anyway, because the next
      two are not so lucky.)
    - `StartOpenness` — a statute with a contingent effective date ("upon
      confirmation of the first Director") has a start that is *defined and not yet
      determined*; a roster observation has one that was *never observed*. A
      derivation must be able to refuse the second without refusing the first.
      `STARTED_DATE_UNRECORDED` is referenced by no production code, so nothing
      else in the suite notices if it disappears.
    - `CardinalityOpenness` — the MIDDLE value is the whole point. "Eight, per a
      statute we have not retrieved" (the Associate Justice seat) supports eight
      published occupants with a recorded citation gap; "we have no idea how many"
      must surface rather than defaulting to 1 and throwing a conflict on a
      commission's second member (ADR-0016 §3). No code reads this enum yet at all.
    """
    assert set(enums.values(EndOpenness)) == {
        "continues",
        "end_unknown",
        "ended_date_unrecorded",
    }
    assert set(enums.values(StartOpenness)) == {
        "started_date_unrecorded",
        "start_contingent",
        "start_unknown",
    }
    assert set(enums.values(CardinalityOpenness)) == {
        "fixed",
        "fixed_basis_unretrieved",
        "unknown",
    }


# ──────────────────────────────────────────────────────────────────────────────
# The recorded-position vocabulary — ADR-0018 §0 brings current voting in scope
#
# `PositionKind` is CLOSED, two-level, and reaches the database through
# `assertions.literal_value` / `fact_versions.literal_value`. The lesson above applies
# to it in full — `OccupancyStatus.UNKNOWN` and `Capacity.ACTING` were both deletable
# with zero test failures, and "naming an enum does not pin its members". These tests
# pin them, and the generated CHECK (`constraints.recorded_position_check`) is what
# makes the pin reach the schema rather than stopping at the Python.
# ──────────────────────────────────────────────────────────────────────────────


def test_the_position_vocabulary_is_closed_and_its_members_are_pinned() -> None:
    """Every member, by value, and each distinction is a claim someone could collapse.

    - `PRESENT` versus `NOT_VOTING`. Answering `Present` counts for a QUORUM; `Not Voting`
      does not. Folding either into the other deletes a fact about whether the House was
      able to do business, and both are states the clerk ASSERTED — distinct again from a
      member who does not appear in the roll at all, who gets no assertion, because
      absence may only ever withhold.
    - `AFFIRMATIVE` / `NEGATIVE` rather than `YEA` / `NAY`. The clerk's spelling varies by
      chamber and by the question put (`Aye`/`No` in the Committee of the Whole,
      `Yea`/`Nay` on a recorded vote), so an enum over the spellings would make a chamber's
      house style part of the published vocabulary and put two alphabets into one column.
    - `CANDIDATE_SELECTION`. Deleting it does not produce a missing value — it produces a
      SILENT MISREADING. On a Speaker election the House `<vote>` field holds a candidate
      surname, and roll 2 of the 119th Congress carries `vote-type = YEA-AND-NAY` with
      candidate names in those elements, so a parser switching on `vote-type` mishandles
      every Speaker election ever held. Without this member the only representable answers
      are the four yes/no ones, and `Johnson (LA)` would have to be forced into one.
    """
    assert set(enums.values(PositionKind)) == {
        "affirmative",
        "negative",
        "present",
        "not_voting",
        "candidate_selection",
    }
    # Declaration order, because the generated CHECK lists the closed members in it and a
    # reshuffle turns a one-line migration diff into a rewrite of the whole value list.
    assert enums.values(PositionKind) == (
        "affirmative",
        "negative",
        "present",
        "not_voting",
        "candidate_selection",
    )
    assert PositionKind.PRESENT is not PositionKind.NOT_VOTING
    assert spec(Predicate.RECORDED_POSITION).literal_enum is PositionKind


def test_the_closed_positions_are_the_vocabulary_minus_the_open_one() -> None:
    """`CLOSED_POSITION_VALUES` is DERIVED, so a sixth closed kind is covered on arrival.

    It is the list the database CHECK's `IN (...)` arm is generated from. Written out as a
    literal it would silently stop admitting a new member, and the failure would surface as
    an INSERT rejected with a message naming a constraint rather than the vocabulary.
    """
    assert CLOSED_POSITION_VALUES == ("affirmative", "negative", "present", "not_voting")
    assert PositionKind.CANDIDATE_SELECTION.value not in CLOSED_POSITION_VALUES
    assert set(CLOSED_POSITION_VALUES) | {PositionKind.CANDIDATE_SELECTION.value} == set(
        enums.values(PositionKind)
    )


def test_a_candidate_selection_round_trips_its_display_string_verbatim() -> None:
    """The unresolved string comes back byte-identical — not stripped, folded or normalised.

    `Johnson (LA)` is a surname plus a state hint, and SPEC §3.1 forbids resolving a person
    by name; `infrastructure/intake/congress_legislators.py` already refuses a row for
    exactly that reason. So the string stays as the source wrote it. Folding spellings here
    would merge two facts the source kept apart, which is the same refusal
    `identifiers.parse()` makes when it declines to case-fold.
    """
    for display in ("Johnson (LA)", "Jeffries", "Emmer", "  Leading space", "O'Brien: III"):
        stored = format_position(PositionKind.CANDIDATE_SELECTION, display)
        assert stored.startswith(CANDIDATE_SELECTION_PREFIX)
        assert parse_position(stored) == (PositionKind.CANDIDATE_SELECTION, display)


def test_every_closed_position_round_trips_with_no_display_string() -> None:
    for kind in PositionKind:
        if kind is PositionKind.CANDIDATE_SELECTION:
            continue
        assert format_position(kind) == kind.value
        assert parse_position(kind.value) == (kind, None)


@pytest.mark.parametrize(
    ("literal_value", "because"),
    [
        ("candidate_selection", "names no candidate"),
        ("candidate_selection:", "non-blank"),
        ("candidate_selection:   ", "non-blank"),
        ("affirmative:Johnson", "carries a display string"),
        ("Yea", "not a PositionKind"),
        ("Not Voting", "not a PositionKind"),
        ("", "not a PositionKind"),
    ],
)
def test_a_malformed_position_value_is_refused_rather_than_guessed(
    literal_value: str, because: str
) -> None:
    """RAISED, never defaulted. A parse failure resolving to `NOT_VOTING` would publish
    "the member did not vote" from a bug — the manufactured absence this project refuses.

    The chamber spellings are in here deliberately: `Yea` and `Not Voting` are the words a
    naive adapter would store, and they must fail loudly at the boundary rather than land in
    `literal_value` as a fifth and sixth vocabulary nobody declared.
    """
    with pytest.raises(PositionValueError):
        parse_position(literal_value)


def test_a_closed_position_cannot_smuggle_a_display_string() -> None:
    """The biconditional's other half, asserted because a one-sided guard is half a guard.

    A name on an `AFFIRMATIVE` would be a second place for an unresolved person to live,
    outside the one the database constrains.
    """
    with pytest.raises(PositionValueError, match="carries no display string"):
        format_position(PositionKind.AFFIRMATIVE, "Johnson (LA)")
    with pytest.raises(PositionValueError, match="display string"):
        format_position(PositionKind.CANDIDATE_SELECTION, "   ")


def test_a_recorded_position_names_the_question_it_was_recorded_on() -> None:
    """`proceeding_item` is REQUIRED, and the reason is IDENTITY rather than completeness.

    A chamber routinely puts several questions on one measure on one day — a procedural
    motion and final passage both on H.R. 3944. SPEC §7.2's fact identity covers subject,
    predicate, value, qualifiers and temporal extent, and the temporal form here is
    `observed_on`, so without the question two of that day's roll calls a member voted the
    same way on collapse into ONE `fact_id` — and `published_facts`' one-pointer-per-fact
    then lets the second clobber the first.

    FOUND BY REASONING, NOT BY A FAILURE: nothing else in the suite constrains this
    predicate's qualifiers, so dropping the requirement breaks no other test — the same
    shape of hole `test_heads_requires_its_via_seat_in_the_registry` records for `HEADS`.
    """
    entry = spec(Predicate.RECORDED_POSITION)
    assert "proceeding_item" in entry.required_qualifiers
    assert "proceeding_item" in entry.allowed_qualifiers
    # The qualifier holds a ProceedingItem URN, validated as an identifier rather than
    # against a closed list — `via_seat`'s precedent, and why it is absent from the
    # qualifier-vocabulary map.
    assert "proceeding_item" not in QUALIFIER_VOCABULARIES


def test_a_recorded_position_is_an_observation_and_can_never_be_an_interval() -> None:
    """A vote is an act at a point in time. There is no interval reading of it.

    The consequence is load-bearing in both directions: `OBSERVED_ON`-only is exactly what
    `domain/intake.admissible_predicates()` keys on, so a clerk's roll-call row is
    admissible at intake as a `reported_observation` (ADR-0014 G6) — and `DATED_INTERVAL`
    being absent is what stops "recorded on this date" ever becoming "held this position
    from this date", the same promotion SPEC §6.1 refuses for rosters.
    """
    entry = spec(Predicate.RECORDED_POSITION)
    assert entry.temporal_forms == frozenset({TemporalKind.OBSERVED_ON})
    assert TemporalKind.DATED_INTERVAL not in entry.temporal_forms
    assert Predicate.RECORDED_POSITION in admissible_predicates()
    assert not entry.derived_only


def test_a_recorded_position_needs_the_chambers_own_record() -> None:
    """An aggregate cannot establish an individual position.

    A scraped tally page and a third-party vote dataset are both facts ABOUT a roll call;
    neither says how a NAMED member was recorded. `MANUAL_ENTRY` is excluded for SPEC §5.1's
    reason — a manual claim must not pretend to be an official record.
    """
    required = spec(Predicate.RECORDED_POSITION).required_source_kinds
    assert required == frozenset(
        {
            SourceKind.CONGRESSIONAL_RECORD,
            SourceKind.OFFICIAL_PUBLICATION,
            SourceKind.OFFICIAL_API,
        }
    )
    assert SourceKind.MANUAL_ENTRY not in required
    assert SourceKind.PUBLIC_DATASET not in required
