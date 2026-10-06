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
    Capacity,
    EntityType,
    LeadershipKind,
    Predicate,
    SourceKind,
    TemporalKind,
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
    """
    for predicate, entry in PREDICATES.items():
        assert entry.alignment.target not in PROHIBITED_ALIGNMENT_TARGETS, (
            f"{predicate} aligns to {entry.alignment.target}, prohibited by ADR-0005."
        )


def test_every_predicate_carries_an_explicit_alignment_decision() -> None:
    """ADR-0005 wants "a predicate added later without an alignment decision" to fail
    CI. `MappingKind.NONE` IS a decision — but only with a reason, which is what
    separates "no standard property means this" from "nobody looked".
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
    [Predicate.REPORTED_OCCUPANT, Predicate.REPORTED_MEMBER_OF],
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
    """
    assert enums.values(TemporalKind) == ("dated_interval", "observed_on", "unknown")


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
