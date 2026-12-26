"""The typed relationship registry — SPEC §4.

SPEC §4 sets the bar for adding anything here:

    "Add a predicate only with domain/range rules, temporal behavior, evidence
    requirements, display label, and tests."

So `PredicateSpec` has no defaults for any of those five. A new member of
`Predicate` without a complete entry here is a `TypeError` at import, and
`test_predicates.py` separately asserts the two sets are equal in both
directions — because the failure mode worth preventing is not a missing entry
(that one is loud) but an entry whose fields were filled in with whatever made the
constructor stop complaining.

Three prohibitions from §4 are load-bearing and are implemented rather than noted:

1. **No `RELATED_TO`.** There is no catch-all member, and `subject_types` /
   `object_types` are never `ALL_ENTITIES` for a structural predicate.
2. **No general transitive closure of authority.** "A regulates B" plus "B owns C"
   does not yield "A commands C". This registry offers no transitivity flag, so
   closure cannot be switched on by data — it would have to be written as code in
   the derivation layer, where review would see it.
3. **Acyclicity is per-predicate, not global.** `acyclic=True` on exactly two
   members. Cross-institutional powers legitimately form cycles: the President
   nominates to seats in a Senate that consents for them.

ADR-0005's vocabulary alignments live here too, as declarative mappings rather
than inheritance — including the two cases where the correct alignment is *none*,
recorded explicitly so a later author cannot mistake absence for an oversight.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from catalyst_spine.domain.enums import (
    Capacity,
    EntityType,
    LeadershipKind,
    LifecycleStatus,
    OccupancyStatus,
    PositionKind,
    Predicate,
    SourceKind,
    TemporalKind,
)

# ──────────────────────────────────────────────────────────────────────────────
# Shorthands
# ──────────────────────────────────────────────────────────────────────────────

_ORG = frozenset({EntityType.ORGANIZATION})
_SEAT = frozenset({EntityType.SEAT})
_PERSON = frozenset({EntityType.PERSON})
_TAXON = frozenset({EntityType.TAXON})
_SCOPE = frozenset({EntityType.INSTITUTIONAL_SCOPE})
_ORG_OR_SEAT = frozenset({EntityType.ORGANIZATION, EntityType.SEAT})
_PROCEEDING_ITEM = frozenset({EntityType.PROCEEDING_ITEM})
_ANY_ENTITY = frozenset(EntityType)

#: The three temporal forms, for predicates that accept all of them.
_ANY_TEMPORAL = frozenset(TemporalKind)
_INTERVAL_ONLY = frozenset({TemporalKind.DATED_INTERVAL, TemporalKind.UNKNOWN})
_OBSERVATION_ONLY = frozenset({TemporalKind.OBSERVED_ON})

#: Qualifier keys SPEC §4 names generally: "scope, capacity, condition, and
#: relevant authority references."
_SCOPE_AND_AUTHORITY = frozenset({"scope", "authority_ref", "condition"})

#: The establishing-instrument kinds. ADR-0016 §2: a Seat "does not get minted on
#: the strength of a chart drawing" it, so `SEAT_OF` cannot be supported by a
#: leadership page or an org chart. `CONSTITUTION` is in the set because Article II
#: and Article III establish offices that no statute does.
_ESTABLISHING_INSTRUMENT = frozenset(
    {
        SourceKind.CONSTITUTION,
        SourceKind.STATUTE,
        SourceKind.EXECUTIVE_ORDER,
        SourceKind.REGULATION,
    }
)

#: The only things that establish how a NAMED MEMBER was recorded on a question: the
#: chamber's own roll-call publication, or the official API that serves it.
#: `OFFICIAL_WEB_PAGE` and `PUBLIC_DATASET` are deliberately absent — a scraped tally page
#: and a third-party vote dataset are both aggregates ABOUT a roll call, and an aggregate
#: cannot establish an individual position. `MANUAL_ENTRY` is absent for SPEC §5.1's
#: reason: a hand-typed vote "pretending to be an official record" is the one shape a
#: manual claim may not take.
_RECORDED_VOTE_SOURCE = frozenset(
    {
        SourceKind.CONGRESSIONAL_RECORD,
        SourceKind.OFFICIAL_PUBLICATION,
        SourceKind.OFFICIAL_API,
    }
)


class ValueKind(StrEnum):
    """Whether a predicate's object is an entity reference or a typed literal.

    SPEC §5.2 requires "a discriminated typed union for entity-valued versus
    literal-valued claims", and POSTGRES_PROJECTION.md §2 makes it a database
    check: "exactly one of object_id / typed_literal_value". This is the
    discriminator both of those refer to.
    """

    ENTITY = "entity"
    LITERAL = "literal"


class MappingKind(StrEnum):
    """How tightly a spine predicate corresponds to a standard property.

    `PATTERN` is separate from `EXACT` because some correspondences are to a
    multi-node shape rather than to a property — qualified tenure maps to ORG's
    n-ary `org:Membership`, which is a class plus three properties, not an edge.
    Exporting it as a single triple would lose the interval.

    `NONE` is a decision, not a gap. ADR-0005 requires every predicate to carry an
    alignment decision so that "a predicate added later without an alignment
    decision fails CI rather than drifting" — and for several predicates here the
    honest decision is that no standard property means this.
    """

    EXACT = "exact"
    CLOSE = "close"
    NARROW = "narrow"
    PATTERN = "pattern"
    NONE = "none"


#: ADR-0005: "`org:holds` / `org:heldBy` are prohibited outright — an acknowledged
#: erratum, and neither can carry an interval." Asserted by a test over the whole
#: registry, so the prohibition survives someone adding a predicate that looks like
#: it wants them.
PROHIBITED_ALIGNMENT_TARGETS = frozenset({"org:holds", "org:heldBy"})


@dataclass(frozen=True, slots=True)
class Alignment:
    """A declarative vocabulary mapping. Not inheritance, and not an imported axiom.

    ADR-0005's whole design rests on this being declarative: the spine records that
    `Seat` corresponds to `org:Post` without becoming an `rdfs:subClassOf` it,
    because a subclass assertion drags in the superclass's axioms — and ORG's
    axioms on occupancy would entail conclusions the spine is built to refuse.
    """

    kind: MappingKind
    target: str | None
    note: str

    def __post_init__(self) -> None:
        if self.kind is MappingKind.NONE:
            if self.target is not None:
                raise ValueError("MappingKind.NONE must have no target")
        elif not self.target:
            raise ValueError(f"{self.kind} requires a target")
        if self.target in PROHIBITED_ALIGNMENT_TARGETS:
            raise ValueError(
                f"{self.target} is prohibited by ADR-0005 — it cannot carry an "
                f"interval and is an acknowledged ORG erratum."
            )
        if not self.note.strip():
            raise ValueError("every alignment decision carries its reason")


@dataclass(frozen=True, slots=True)
class PredicateSpec:
    """One registry entry. Every field is required; SPEC §4 lists five of them.

    `admissible` is the sixth and is this project's addition: a predicate can be
    *registered as vocabulary* while *rejecting assertions* that use it. ADR-0011
    defers taxonomy and proceedings as DATA but keeps their predicates in the
    vocabulary, and ADR-0012's handling of the iron layer established the pattern —
    reject at construction, which is a stronger guard than a convention that
    nobody populates a table.
    """

    label: str
    value_kind: ValueKind
    subject_types: frozenset[EntityType]
    object_types: frozenset[EntityType]
    literal_enum: type[StrEnum] | None
    temporal_forms: frozenset[TemporalKind]
    required_source_kinds: frozenset[SourceKind] | None
    evidence_note: str
    allowed_qualifiers: frozenset[str]
    required_qualifiers: frozenset[str]
    alignment: Alignment
    acyclic: bool
    derived_only: bool
    admissible: bool
    note: str

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("SPEC §4 requires a display label")
        if not self.evidence_note.strip():
            raise ValueError("SPEC §4 requires a stated evidence requirement")
        if not self.temporal_forms:
            raise ValueError("SPEC §4 requires stated temporal behaviour")
        if not self.subject_types:
            raise ValueError("SPEC §4 requires a domain")
        if not self.required_qualifiers <= self.allowed_qualifiers:
            raise ValueError("a required qualifier must also be allowed")

        if self.value_kind is ValueKind.ENTITY:
            if not self.object_types:
                raise ValueError("an entity-valued predicate requires a range")
            if self.literal_enum is not None:
                raise ValueError("an entity-valued predicate has no literal enum")
        else:
            if self.object_types:
                raise ValueError("a literal-valued predicate has no entity range")
            if self.literal_enum is None and self.admissible:
                raise ValueError(
                    "an ADMISSIBLE literal-valued predicate must name its value "
                    "vocabulary — an unconstrained literal column is how a free-text "
                    "status field gets in"
                )

        if self.acyclic and self.value_kind is not ValueKind.ENTITY:
            raise ValueError("acyclicity is a property of an entity graph")


# ──────────────────────────────────────────────────────────────────────────────
# The registry
# ──────────────────────────────────────────────────────────────────────────────

_REGISTRY: dict[Predicate, PredicateSpec] = {
    # ── Structure ─────────────────────────────────────────────────────────────
    Predicate.COMPONENT_OF: PredicateSpec(
        label="is a component of",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note=(
            "Immediate containment within a stated scope. An organisation chart or "
            "official publication can establish it; a shared web-page navigation "
            "hierarchy cannot, because site structure is not organisational structure."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"scope"}),
        alignment=Alignment(
            MappingKind.EXACT,
            "org:subOrganizationOf",
            "ADR-0005. Both mean immediate containment, and neither is transitive.",
        ),
        acyclic=True,
        derived_only=False,
        admissible=True,
        note=(
            "IMMEDIATE containment only — SPEC §4. A grandparent relation is a path, "
            "not an assertion, and must never be stored as one."
        ),
    ),
    Predicate.REPORTED_COMPONENT_OF: PredicateSpec(
        label="was reported as a component of",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_OBSERVATION_ONLY,
        required_source_kinds=None,
        evidence_note=(
            "A retrieved listing that NESTS one body inside another, carrying its "
            "observation date — `committees-current.yaml` putting subcommittee `15` under "
            "`HSAG` is the worked case. The nesting is a source record and nothing more: "
            "it does not establish that the parent's rules constituted the body, which is "
            "what COMPONENT_OF needs. A shared web-page navigation hierarchy is still not "
            "evidence of either, for COMPONENT_OF's reason — site structure is not "
            "organisational structure, and a breadcrumb is not a listing."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        # NONE required, and `scope` in particular is NOT required even though
        # COMPONENT_OF requires it. A source that nests B under A states no scope, and
        # qualifiers are part of fact identity (SPEC §7.2) — so a scope supplied here
        # would be the adapter's invention re-identifying every fact derived from the
        # claim. The scope arrives with the authority that promotes this to COMPONENT_OF.
        required_qualifiers=frozenset(),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "Deliberately unmapped, exactly as REPORTED_OCCUPANT and REPORTED_MEMBER_OF "
            "are. `org:subOrganizationOf` is COMPONENT_OF's exact counterpart and means "
            "containment; exporting an observation as one would assert the containment "
            "the observation cannot support — the conflation this predicate exists to "
            "prevent.",
        ),
        # NOT acyclic, and this is the one field where the observation half must DIFFER
        # from its institutional twin rather than mirror it.
        #
        # `validation.predicate_cycles` partitions an acyclic predicate's graph by that
        # predicate's own `required_qualifiers` BEFORE walking it, and its docstring states
        # why that is "the correctness half and not an optimisation": SPEC §4 types
        # containment as immediate containment "within a stated scope", so walking the
        # union of every scope's edges "would report a cycle assembled from two sources
        # describing containment under different scopes — a false positive sending a
        # reviewer to investigate something that is not a contradiction at all."
        #
        # This predicate requires no `scope` (see above), so its partition key is EMPTY and
        # every source's reported nesting would land in one graph. Marking it acyclic would
        # therefore reintroduce precisely the false-positive class that function documents
        # as a defect. The acyclicity claim stays on COMPONENT_OF, where the derivation
        # supplies the scope that makes the walk sound.
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "`OBSERVED_ON` only, enforced — which is what makes it admissible at intake: "
            "`domain/intake.admissible_predicates()` is COMPUTED from this field, so no "
            "list had to be edited to admit it and no interval-bearing predicate was "
            "widened to let the hierarchy in. Before this, the complete set of "
            "intake-admissible predicates was RECORDED_POSITION, REPORTED_MEMBER_OF and "
            "REPORTED_OCCUPANT, every one of them person-subject (gov_os-5tl)."
            "\n\n"
            "ONE PREDICATE, NOT A GENERAL OBSERVATION FLAVOUR OVER THE STRUCTURAL HALF, "
            "and gov_os-5tl asks for that decision explicitly. Three reasons, in order of "
            "weight:"
            "\n\n"
            "1. A FLAVOUR WOULD MOVE THE TEMPORAL GUARANTEE OFF THE PREDICATE. Today "
            "'this claim cannot express an interval' is a property of the predicate, "
            "which is what lets `admissible_predicates()` be derived and what makes "
            "REPORTED_* → institutional promotion a separate, evidenced decision. A "
            "per-assertion flavour would mean the same predicate sometimes can and "
            "sometimes cannot carry an interval, demoting a type-level fact to a runtime "
            "check on a column."
            "\n\n"
            "2. FACT IDENTITY WOULD COLLIDE. SPEC §7.2 identifies a fact by subject, "
            "predicate, value, qualifiers and temporal extent. A flavour that is not part "
            "of the predicate gives the observation and the institutional fact the same "
            "`fact_id` — which is the separation REPORTED_MEMBER_OF/SERVES_ON exists to "
            "maintain, collapsed."
            "\n\n"
            "3. THE FLAVOUR WOULD NEED PER-PREDICATE OVERRIDES ANYWAY, so it would be "
            "this with extra indirection. COMPONENT_OF REQUIRES `scope` and the "
            "observation form must not; acyclicity holds for one and not the other (see "
            "`acyclic` above); and SPEC §4 demands a label, an evidence note and tests "
            "per predicate. The other seven organisation→organisation predicates get "
            "their twin when a retrieved source actually states one — minting seven now "
            "would be seven evidence notes written for sources nobody has read."
        ),
    ),
    Predicate.IN_SCOPE: PredicateSpec(
        label="is in scope",
        value_kind=ValueKind.ENTITY,
        # DEVIATION FROM SPEC §4, recorded deliberately. The spec's table types this
        # `Organization → InstitutionalScope`. A SEAT subject is admitted here because
        # the two most prominent offices in the federal government cannot be placed any
        # other way, and the authoritative publication models them exactly like this.
        #
        # The US Government Manual gives `<Entity EntityId="96" ParentId="0">` /
        # `<AgencyName>The President</AgencyName>` /
        # `<Category>Executive Branch: The President</Category>` — a BRANCH CATEGORY and
        # NO PARENT ORGANIZATION. The Federal Register's 473 agencies contain no record
        # for the President at all (and *Franklin v. Massachusetts*, 505 U.S. 788, holds
        # the President is not an "agency"). "The executive branch" is a scope, not an
        # Organization — SPEC §3.2 is explicit that an InstitutionalScope is "not a
        # fabricated institution with a head".
        #
        # EXTENDING THIS PREDICATE rather than minting `SEAT_IN_SCOPE`: the relation is
        # identical — "this thing sits in that scope" — and SPEC §4's own instruction is
        # that "every relationship must answer one specific question". A second predicate
        # differing only in subject type is the near-duplicate that makes a vocabulary
        # rot. Multi-valued by construction, since no cardinality constraint applies to
        # assertions; the Vice Presidency needs that on day one (see `validation.py`).
        subject_types=_ORG_OR_SEAT,
        object_types=_SCOPE,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="Membership in a named institutional or jurisdictional scope.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "No standard property means this. `org:subOrganizationOf` would be wrong: "
            "an InstitutionalScope is explicitly not an organisation (SPEC §3.2, 'not a "
            "fabricated institution with a head'), so a sub-organisation edge would "
            "assert the judicial branch is an organisation that could have a head.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="The object is a scope, never an organisation. Keeping them distinct is "
        "what stops 'independent agencies' becoming a fourth branch (SPEC §3.4).",
    ),
    Predicate.SEAT_OF: PredicateSpec(
        label="is an office of",
        value_kind=ValueKind.ENTITY,
        subject_types=_SEAT,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=_ESTABLISHING_INSTRUMENT,
        evidence_note=(
            "The instrument establishing the office. ADR-0016 §2: a Seat is not minted "
            "'on the strength of a chart drawing it'. This is the requirement that "
            "keeps 24 referenced Seats unresolved (gov_os-77f) rather than published "
            "on a diagram's authority."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"authority_ref"}),
        alignment=Alignment(
            MappingKind.EXACT, "org:postIn", "ADR-0005. `org:Post` is the Seat model's counterpart."
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "BELONGING, not role. ADR-0016 §1 refuses to derive this from LEADS: a seat "
            "can belong without leading — every Associate Justice, every ordinary "
            "commissioner — so deriving one from the other would fabricate belonging "
            "where only a role was asserted, and would put inference in the projector."
        ),
    ),
    Predicate.LEADS: PredicateSpec(
        label="supplies the leadership of",
        value_kind=ValueKind.ENTITY,
        subject_types=_SEAT,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note=(
            "A source stating the office's leadership role. The role, not the person: "
            "a vacant office still leads its organisation."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"leadership_kind"},
        required_qualifiers=frozenset({"leadership_kind"}),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "ADR-0005, stated as a PROHIBITION: LEADS must NOT map to `org:headOf`, "
            "because `org:headOf` is a sub-property of `org:memberOf` — exporting it "
            "would entail MEMBER_OF, which is a separate reviewed claim here. Only the "
            "DERIVED `HEADS` carries that mapping.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "`leadership_kind` is required because SPEC §3.3 makes leadership plural and "
            "role-specific: 'A commission's chair and its individual members are "
            "different seats.' An unlabelled LEADS would collapse them."
        ),
    ),
    Predicate.MEMBER_OF: PredicateSpec(
        label="is a member of",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG_OR_SEAT,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="A reviewed membership statement. Not inferable from subordination.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "`org:memberOf` has Person as its domain; this predicate's subject is an "
            "Organization or a Seat. Mapping it would assert a Seat is a person. The "
            "Person-side counterpart is SERVES_ON.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "Registered and admissible, with ZERO published instances at MVP: ADR-0011 "
            "drops the MEMBER_OF half of the 15 Cabinet relations because advisory "
            "membership confers no authority that LEADS does not already carry. That is "
            "a scope decision about data, not about this predicate."
        ),
    ),
    # ── Occupancy: the pair, never collapsed ──────────────────────────────────
    Predicate.OCCUPIES: PredicateSpec(
        label="occupies",
        value_kind=ValueKind.ENTITY,
        subject_types=_PERSON,
        object_types=_SEAT,
        literal_enum=None,
        temporal_forms=_INTERVAL_ONLY,
        required_source_kinds=None,
        evidence_note=(
            "A supported service interval. A roster observation is NOT sufficient — "
            "SPEC §6.1: a roster 'cannot establish the legal appointment date or the "
            "beginning of the person's tenure.' Those become REPORTED_OCCUPANT."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"capacity"},
        required_qualifiers=frozenset({"capacity"}),
        alignment=Alignment(
            MappingKind.PATTERN,
            "org:Membership",
            "ADR-0005: the n-ary pattern, not a single property, because the interval "
            "and capacity have to survive export. A direct triple would drop both.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "`capacity` is required so acting, substantive and delegated service cannot "
            "be collapsed (SPEC §3.3), and because occupancy exclusivity applies only to "
            "SUBSTANTIVE occupancy — an acting official overlapping the officeholder is "
            "normal, not a conflict."
        ),
    ),
    Predicate.REPORTED_OCCUPANT: PredicateSpec(
        label="was reported as occupant of",
        value_kind=ValueKind.ENTITY,
        subject_types=_PERSON,
        object_types=_SEAT,
        literal_enum=None,
        temporal_forms=_OBSERVATION_ONLY,
        required_source_kinds=None,
        evidence_note="A retrieved roster or leadership page carrying its observation date.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"capacity"},
        required_qualifiers=frozenset(),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "Deliberately unmapped. ORG has no observation-versus-tenure distinction, so "
            "any mapping would export an observation as a membership — the precise "
            "conflation this predicate exists to prevent.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "`OBSERVED_ON` only, enforced. This predicate cannot express an interval, "
            "which is what makes 'the page listed them on this date' unable to become "
            "'they served from this date'."
        ),
    ),
    # ── Person activity — ADR-0014 decision 2, the same pair shape ─────────────
    Predicate.SERVES_ON: PredicateSpec(
        label="serves on",
        value_kind=ValueKind.ENTITY,
        subject_types=_PERSON,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_INTERVAL_ONLY,
        required_source_kinds=frozenset(
            {SourceKind.CONGRESSIONAL_RECORD, SourceKind.OFFICIAL_PUBLICATION}
        ),
        evidence_note=(
            "ADR-0014: 'an adopted resolution or equivalent dated authority.' A roster "
            "diff is not one — ADR-0014 found the Clerk's own feed missing 11 "
            "subcommittee seats for three named representatives, so a "
            "roster-diff-as-departure rule would have been wrong about real people."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"capacity"},
        required_qualifiers=frozenset(),
        alignment=Alignment(
            MappingKind.PATTERN,
            "org:Membership",
            "Same n-ary pattern as OCCUPIES, for the same reason: the interval must "
            "survive export.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Person → Organization directly, because committee service is not seat "
        "occupancy: ADR-0016 §3 leaves ordinary committee membership as cardinality on "
        "the body rather than minting a Seat per member.",
    ),
    Predicate.REPORTED_MEMBER_OF: PredicateSpec(
        label="was reported as a member of",
        value_kind=ValueKind.ENTITY,
        subject_types=_PERSON,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_OBSERVATION_ONLY,
        required_source_kinds=None,
        evidence_note="ADR-0014: 'a retrieved roster with its observation date.'",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "Unmapped for the same reason as REPORTED_OCCUPANT: exporting an observation "
            "as an org:Membership would assert the tenure the observation cannot support.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "ADR-0014 §'Why the REPORTED_* variant is not optional': committee rosters "
            "are published as current state with no dated history anywhere, so almost "
            "everything congress-wtf can observe lands here and not in SERVES_ON. "
            "`rank` is a SOURCE LOCATOR, not a fact, and is therefore not a qualifier."
        ),
    ),
    # ── Capabilities. Distinct from occurrences — SPEC §4. ────────────────────
    Predicate.NOMINATES_FOR: PredicateSpec(
        label="may nominate for",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG_OR_SEAT,
        object_types=_SEAT,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=_ESTABLISHING_INSTRUMENT,
        evidence_note="The instrument conferring the capability. A capability is a legal "
        "power, so its evidence is the law conferring it, not an instance of its use.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"authority_ref"}),
        alignment=Alignment(
            MappingKind.NONE, None, "ORG models structure, not constitutional capability."
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="A CAPABILITY, not a nomination. SPEC §4: 'Rejection must not delete the "
        "institution's constitutional capability.'",
    ),
    Predicate.CONSENTS_FOR: PredicateSpec(
        label="may consent for",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG_OR_SEAT,
        object_types=_SEAT,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=_ESTABLISHING_INSTRUMENT,
        evidence_note="The instrument conferring the consent power.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"authority_ref"}),
        alignment=Alignment(
            MappingKind.NONE, None, "ORG models structure, not constitutional capability."
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Persists across any individual rejection — SPEC §4's worked example.",
    ),
    Predicate.APPOINTS_TO: PredicateSpec(
        label="may appoint to",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG_OR_SEAT,
        object_types=_SEAT,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=_ESTABLISHING_INSTRUMENT,
        evidence_note="The instrument conferring the appointment power.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"authority_ref"}),
        alignment=Alignment(
            MappingKind.NONE, None, "ORG models structure, not constitutional capability."
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Distinct from NOMINATES_FOR: many offices are appointed without nomination, "
        "and SPEC §3.2 warns against assuming the PAS path everywhere.",
    ),
    Predicate.REVIEWS_DECISIONS_OF: PredicateSpec(
        label="reviews decisions of",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=_ESTABLISHING_INSTRUMENT,
        evidence_note="The instrument conferring review authority, with its jurisdiction.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"jurisdiction"},
        required_qualifiers=frozenset({"jurisdiction"}),
        alignment=Alignment(
            MappingKind.NONE, None, "No standard vocabulary models appellate jurisdiction."
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="`jurisdiction` required — SPEC §4 says 'with explicit jurisdiction/scope', "
        "and appellate review without it reads as general supervisory authority.",
    ),
    Predicate.ADVISES: PredicateSpec(
        label="advises",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG_OR_SEAT,
        object_types=_ORG_OR_SEAT,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="A source stating the advisory relationship.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(MappingKind.NONE, None, "No standard counterpart."),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Advisory relationships confer no authority and must not be read as control.",
    ),
    # ── Scoped legal / administrative relations ───────────────────────────────
    Predicate.REGULATES: PredicateSpec(
        label="regulates",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=_ESTABLISHING_INSTRUMENT,
        evidence_note="The instrument conferring regulatory authority over the subject matter.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"scope"}),
        alignment=Alignment(MappingKind.NONE, None, "No standard counterpart."),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="SPEC §4's own counterexample to transitive closure: 'A regulates B' plus "
        "'B owns C' does not produce 'A commands C'.",
    ),
    Predicate.FUNDS: PredicateSpec(
        label="funds",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="An appropriation or equivalent funding instrument.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(MappingKind.NONE, None, "No standard counterpart."),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Funding is not control and not containment.",
    ),
    Predicate.OWNS: PredicateSpec(
        label="owns",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="A charter, statute or filing establishing the ownership interest.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(MappingKind.NONE, None, "No standard counterpart."),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Relevant mainly to chart 06's corporations and GSEs, deferred to phase 2 "
        "as data (ADR-0011) — several of which are not federal agencies at all.",
    ),
    Predicate.GOVERNS: PredicateSpec(
        label="governs",
        value_kind=ValueKind.ENTITY,
        subject_types=_ORG,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=_ESTABLISHING_INSTRUMENT,
        evidence_note="The instrument establishing the governance relationship.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"scope"}),
        alignment=Alignment(MappingKind.NONE, None, "No standard counterpart."),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Distinct from COMPONENT_OF: a governing board is not a parent organisation.",
    ),
    # ── Taxonomy: vocabulary registered now, data deferred (ADR-0011) ─────────
    Predicate.CLASSIFIED_AS: PredicateSpec(
        label="is classified as",
        value_kind=ValueKind.ENTITY,
        subject_types=_ANY_ENTITY,
        object_types=_TAXON,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="The classification scheme and the source placing the entity in it. "
        "Multiple parallel classifications may apply and are not alternatives.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"scheme"},
        required_qualifiers=frozenset({"scheme"}),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "SKOS maps the Taxon TYPE (→ `skos:Concept`), not this predicate. There is no "
            "SKOS property for 'this non-concept is classified under that concept' — "
            "`skos:semanticRelation` is concept-to-concept only.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=False,
        note="NOT ADMISSIBLE at P0. ADR-0011 defers the taxonomy layer, and its absence is "
        "'resolved by scope, not by work'. The 8 Taxon entities still exist — three are "
        "court-type classifications inside the judicial machinery — but no classification "
        "edge is accepted until the scheme decision is made.",
    ),
    Predicate.BROADER_THAN: PredicateSpec(
        label="is broader than",
        value_kind=ValueKind.ENTITY,
        subject_types=_TAXON,
        object_types=_TAXON,
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="The scheme defining the hierarchy.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"scheme"},
        required_qualifiers=frozenset({"scheme"}),
        alignment=Alignment(
            MappingKind.EXACT,
            "skos:narrower",
            "ADR-0005, and the DIRECTION matters: in the spine's subject order "
            "`BROADER_THAN` exports as `skos:narrower`, or as `skos:broader` with subject "
            "and object swapped. The two are inverses and getting it backwards silently "
            "inverts the hierarchy.",
        ),
        acyclic=True,
        derived_only=False,
        admissible=False,
        note="NOT ADMISSIBLE at P0 — ADR-0011 defers taxonomy structure. Acyclic when it "
        "is enabled: SPEC §4 names the taxonomy as a place cycles are prohibited.",
    ),
    # ── Derived only ──────────────────────────────────────────────────────────
    Predicate.HEADS: PredicateSpec(
        label="heads",
        value_kind=ValueKind.ENTITY,
        subject_types=_PERSON,
        object_types=_ORG,
        literal_enum=None,
        temporal_forms=_INTERVAL_ONLY,
        required_source_kinds=None,
        evidence_note=(
            "None directly. Its support is the derivation's premises: an accepted "
            "OCCUPIES of a seat that LEADS the organisation, with intersecting "
            "intervals. The evidence requirement is discharged by the premises."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"capacity", "leadership_kind", "via_seat"},
        # `via_seat` is REQUIRED, and its absence was a real defect. SPEC §7.1 R2's own
        # output signature names it —
        #   => HEADS(person, organization, intersection(...), via_seat=seat, ...)
        # — and it appeared nowhere in this package. HEADS was the only one of R2's three
        # predicates not forced to carry its discriminator (OCCUPIES requires `capacity`,
        # LEADS requires `leadership_kind`), so two derivations through DIFFERENT seats
        # collapsed into one fact_id and the question R2 exists to answer — through which
        # office, under what authority — had nowhere to live.
        #
        # It had to be fixed BEFORE the first HEADS fact is published: `fact_versions` is
        # append-only and fact_id canonicalisation covers qualifiers, so adding it later
        # re-identifies every fact for the same proposition. And no Milestone-B test could
        # have caught it, because HEADS is `derived_only` and therefore excluded from
        # `admissible_predicates()` — nothing can produce one yet.
        required_qualifiers=frozenset({"via_seat"}),
        alignment=Alignment(
            MappingKind.EXACT,
            "org:headOf",
            "ADR-0005: the DERIVED predicate carries this mapping and LEADS must not, "
            "because `org:headOf` is a sub-property of `org:memberOf` and would entail a "
            "membership claim. A derived fact already has its premises recorded, so the "
            "entailment is at least traceable.",
        ),
        acyclic=False,
        derived_only=True,
        admissible=True,
        note=(
            "DERIVED ONLY — never accepted from a submitter. SPEC §7.1 R2 produces it from "
            "OCCUPIES ∘ LEADS. Accepting it directly would let a caller assert a head "
            "without an occupied leadership seat, which is the shortcut the whole "
            "evidence chain exists to prevent."
        ),
    ),
    # ── Typed literal assertions — SPEC §4, final paragraph ───────────────────
    Predicate.VACANCY_STATUS: PredicateSpec(
        label="has occupancy status",
        value_kind=ValueKind.LITERAL,
        subject_types=_SEAT,
        object_types=frozenset(),
        literal_enum=OccupancyStatus,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note=(
            "SPEC §4: 'vacancy assertions still require evidence and temporal scope.' "
            "An EXPLICITLY_VACANT assertion needs a supported vacancy statement — SPEC "
            "§6.2: 'Known departure of the last recorded occupant alone does not "
            "establish an indefinitely vacant current office.'"
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(MappingKind.NONE, None, "A status field, not a relationship."),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "A status FIELD, not an edge to an invented literal node — SPEC §4. The "
            "subtlety: this predicate is how a source's EXPLICIT vacancy statement is "
            "recorded. The seat's computed occupancy, where no such statement exists, is "
            "derived and defaults to UNKNOWN, never to EXPLICITLY_VACANT."
        ),
    ),
    Predicate.LIFECYCLE_STATUS: PredicateSpec(
        label="has lifecycle status",
        value_kind=ValueKind.LITERAL,
        subject_types=_ANY_ENTITY,
        object_types=frozenset(),
        literal_enum=LifecycleStatus,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="A source establishing establishment, abolition or succession. SPEC "
        "§3.1: 'A legal abolition and successor organization do not automatically "
        "constitute a rename.'",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset(),
        alignment=Alignment(MappingKind.NONE, None, "A status field, not a relationship."),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note="Applies to every entity type, which is why `_ANY_ENTITY` is correct here and "
        "is not the §4 catch-all it resembles: the PREDICATE is specific, only its "
        "subject is general.",
    ),
    Predicate.PROCEEDING_OUTCOME: PredicateSpec(
        label="has outcome",
        value_kind=ValueKind.LITERAL,
        subject_types=_PROCEEDING_ITEM,
        object_types=frozenset(),
        literal_enum=None,
        temporal_forms=_ANY_TEMPORAL,
        required_source_kinds=None,
        evidence_note="The source action record establishing the outcome. ADR-0010's "
        "presentment loop has outcomes established by the ABSENCE of an action (a pocket "
        "veto), which must be sourced as such rather than derived from silence.",
        allowed_qualifiers=_SCOPE_AND_AUTHORITY,
        required_qualifiers=frozenset({"scope"}),
        alignment=Alignment(MappingKind.NONE, None, "A status field, not a relationship."),
        acyclic=False,
        derived_only=False,
        admissible=False,
        note=(
            "NOT ADMISSIBLE at P0, and deliberately has NO literal vocabulary yet. "
            "ADR-0010 generalises proceedings across nominations, bills, treaties and "
            "impeachments, whose outcome vocabularies differ; ADR-0011 defers all of it. "
            "Shipping an unconstrained literal column in the meantime is how a free-text "
            "status field gets in, so `PredicateSpec` refuses the combination of "
            "admissible and no literal enum."
            "\n\n"
            "WHAT DID CHANGE: this predicate now maps to `spine.proceeding.resolved.v1` in "
            "`application/publication.EVENT_TYPE_BY_PREDICATE` instead of to `None`. A "
            "chamber resolving a measure IS a change in institutional state, and the event "
            "decision is independent of admissibility — `admissible` gates what a SUBMITTER "
            "may assert, while the event map is consulted when a PUBLISHED fact changes. "
            "Deciding the event type now is the cheap half and it is the half that is "
            "expensive to retrofit: `domain_events` is append-only and ordered, so a "
            "disposition published under `None` could never be announced retroactively. "
            "The outcome vocabulary stays deferred, so nothing can publish one yet — a "
            "declared emptiness, not a silent one."
        ),
    ),
    Predicate.RECORDED_POSITION: PredicateSpec(
        label="had the recorded position",
        value_kind=ValueKind.LITERAL,
        # LITERAL, so `object_types` is EMPTY — `PredicateSpec` refuses a literal-valued
        # predicate with an entity range, and the schema agrees:
        # `(object_id IS NULL) != (literal_value IS NULL)` means a literal-valued fact has
        # no `object_id` to put the question in. The question therefore travels as the
        # REQUIRED `proceeding_item` qualifier below, which is the shape `HEADS` already
        # uses for `via_seat` — a second entity the fact is about, named in the registry as
        # a qualifier rather than as the range.
        #
        # WHY THE POSITION IS THE VALUE AND THE QUESTION IS THE QUALIFIER, and not the
        # reverse: the position is what the two sources of a disputed roll call would
        # DISAGREE about, and `ConflictKind.CONTRADICTORY_LITERAL` is defined as "two
        # literal-valued assertions asserting different values of the same status over
        # overlapping time". With the question in the value and the position in a
        # qualifier, two sources disagreeing about how a member voted would carry the SAME
        # literal value, agree by construction, and both publish side by side with nothing
        # to reconcile them.
        subject_types=_PERSON,
        object_types=frozenset(),
        literal_enum=PositionKind,
        # OBSERVED_ON ONLY, enforced. A vote is an act at a point in time and never an
        # interval, so there is no `dated_interval` reading of it to get wrong — and the
        # consequence is deliberate: `domain/intake.admissible_predicates()` admits exactly
        # the predicates whose only form is `observed_on`, so a clerk's roll-call row is
        # admissible at intake as a `reported_observation` (ADR-0014 G6) rather than having
        # to be promoted by hand.
        temporal_forms=_OBSERVATION_ONLY,
        required_source_kinds=_RECORDED_VOTE_SOURCE,
        evidence_note=(
            "The chamber's own roll-call record for the question put. The clerk's spelling "
            "— `Yea`, `Aye`, `Not Voting`, or a candidate surname on a Speaker election — "
            "stays in the evidence excerpt; `PositionKind` carries the position and the "
            "excerpt carries the words. A tally, a news report or a whip count is NOT "
            "evidence of how a named member was recorded: an aggregate cannot establish an "
            "individual position, and SPEC §5.1 refuses a manual claim that pretends to be "
            "an official record."
        ),
        allowed_qualifiers=_SCOPE_AND_AUTHORITY | {"proceeding_item"},
        # `proceeding_item` is REQUIRED, and it has to be, for a reason that is about
        # IDENTITY rather than completeness. A chamber routinely puts several questions on
        # one measure on one day — a procedural motion and final passage both on H.R. 3944
        # — and SPEC §7.2's fact identity covers subject, predicate, value, qualifiers and
        # temporal extent. Without the question, two of that day's roll calls that a member
        # voted the same way on collapse into ONE `fact_id`, and `published_facts`'
        # one-pointer-per-fact lets the second clobber the first. The qualifier names the
        # separately-resolvable ProceedingItem (ADR-0010: "a bill's divided questions"),
        # which is what makes the two distinct propositions distinct.
        required_qualifiers=frozenset({"proceeding_item"}),
        alignment=Alignment(
            MappingKind.NONE,
            None,
            "No standard property means this. `org:memberOf` and the ORG vocabulary model "
            "membership and posts, not positions taken on a question; and nothing in SKOS "
            "or ORG has a place for an unresolved candidate name. Exporting this as any "
            "membership-shaped property would assert a relation to the question rather "
            "than a position on it.",
        ),
        acyclic=False,
        derived_only=False,
        admissible=True,
        note=(
            "AN ASSERTION, NEVER AN EVENT. `EVENT_TYPE_BY_PREDICATE` maps this to `None` "
            "deliberately and the mapping is load-bearing: one member's Yea changes no "
            "published institutional state — what changes state is the chamber's "
            "disposition, which is `PROCEEDING_OUTCOME` — and the volume is roughly "
            "220k–300k House rows a year plus ~66k Senate. ADR-0014 Decision 5 already "
            "refused the generic event type that would carry them, because it 'would emit "
            "events for actions whose permitted effect is explicitly nil, putting "
            "non-changes into the domain-change feed'. "
            "\n\n"
            "The literal value is TWO-LEVEL (`enums.format_position`): a closed "
            "`PositionKind` plus, for `CANDIDATE_SELECTION` only, the clerk's UNRESOLVED "
            "display string. It cannot be a flat enum over the source field, because on a "
            "Speaker election the House `<vote>` field's range is open — it holds candidate "
            "surnames, and roll 2 of the 119th carries `vote-type = YEA-AND-NAY` with "
            "candidate names in it, so a parser switching on `vote-type` mishandles every "
            "Speaker election. The display string lives in `literal_value` rather than in "
            "a qualifier because the schema GUARANTEES a literal-valued fact has a "
            "non-null `literal_value`, and guarantees nothing about qualifier contents: "
            "`required_qualifiers` is enforced on the intake and validation paths only, "
            "never on the assertion write path (the same gap `HEADS`/`via_seat` records). "
            "A candidate selection whose candidate went missing would assert that a member "
            "chose someone."
        ),
    ),
}

#: The registry. A read-only mapping, because a module-level dict is writable and
#: "the ontology was mutated at runtime" is not a failure anyone debugs quickly.
PREDICATES: Mapping[Predicate, PredicateSpec] = MappingProxyType(_REGISTRY)


#: Controlled vocabularies for qualifier VALUES.
#:
#: Declaring which qualifier KEYS are allowed is only half of it: a `capacity` of
#: "acting-ish" would pass a key check and then be read by a derivation that tests
#: `capacity == "substantive"`, silently excluding the row. SPEC §3.3 requires acting,
#: substantive and delegated service not to be "silently collapsed", which needs the
#: values closed, not just the key.
#:
#: A qualifier absent from this map is free-form — `authority_ref` is a citation and
#: `condition` is prose, and inventing an enum for either would be fabricating a
#: vocabulary the sources do not have. `via_seat` is deliberately absent too: it holds a
#: Seat IDENTIFIER, which is validated as a URN and as a foreign key rather than against
#: a closed list.
QUALIFIER_VOCABULARIES: Mapping[str, type[StrEnum]] = MappingProxyType(
    {
        "capacity": Capacity,
        "leadership_kind": LeadershipKind,
    }
)


# ──────────────────────────────────────────────────────────────────────────────
# Derived views over the registry
# ──────────────────────────────────────────────────────────────────────────────


def spec(predicate: Predicate) -> PredicateSpec:
    """The registry entry. Raises rather than returning a permissive default."""
    try:
        return PREDICATES[predicate]
    except KeyError:  # pragma: no cover - the registry test makes this unreachable
        raise KeyError(
            f"{predicate} has no registry entry. SPEC §4 requires domain/range rules, "
            f"temporal behaviour, evidence requirements, a display label and tests "
            f"before a predicate may be used."
        ) from None


def admissible_predicates() -> frozenset[Predicate]:
    """Predicates an assertion may currently use.

    Excludes the deferred vocabulary (taxonomy, proceeding outcomes) and `HEADS`,
    which only the derivation layer may produce.
    """
    return frozenset(p for p, s in PREDICATES.items() if s.admissible and not s.derived_only)


def acyclic_predicates() -> frozenset[Predicate]:
    """The predicates whose graphs must be checked for cycles.

    Exactly two. SPEC §4: "Validate cycles where the specific predicate requires
    acyclicity... Do not prohibit all cycles in the overall graph; cross-institutional
    powers need not form a tree."
    """
    return frozenset(p for p, s in PREDICATES.items() if s.acyclic)


#: Predicates in which a Seat appears, and in which position. ADR-0016 §1 requires
#: every referenced Seat to have at least one SEAT_OF, so this is the lookup the
#: validation rule walks.
#:
#: NOTE — ADR-0016 §1's list is slightly wrong and this is the corrected form.
#: It reads "the subject of LEADS, or the object of SEAT_OF, CONSENTS_FOR,
#: NOMINATES_FOR, or APPOINTS_TO". A Seat cannot be the OBJECT of SEAT_OF: SPEC §4
#: types SEAT_OF as Seat → Organization, so the Seat is its SUBJECT, where the rule
#: would be a tautology. §2 of the same ADR states the broader intent plainly —
#: "Every Seat ID referenced by any assertion must have its own node proposal" — so
#: this is computed from the registry over ALL predicates rather than from a
#: hand-copied list, which also means a predicate added later is covered without
#: anyone remembering to extend it.
def seat_reference_positions() -> dict[Predicate, frozenset[str]]:
    """Every (predicate, position) where a Seat can appear, excluding SEAT_OF itself."""
    found: dict[Predicate, frozenset[str]] = {}
    for predicate, entry in PREDICATES.items():
        if predicate is Predicate.SEAT_OF:
            continue
        positions = set()
        if EntityType.SEAT in entry.subject_types:
            positions.add("subject")
        if EntityType.SEAT in entry.object_types:
            positions.add("object")
        if positions:
            found[predicate] = frozenset(positions)
    return found
