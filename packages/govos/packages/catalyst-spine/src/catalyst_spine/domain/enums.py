"""The closed vocabularies.

THIS MODULE IS THE SINGLE SOURCE OF TRUTH for every finite discriminator in the
system. SPEC §10.1 requires "finite discriminator checks" in PostgreSQL, and
POSTGRES_PROJECTION.md §2 lists them per table. Those CHECK constraints are
GENERATED from these enums (see `infrastructure.db.constraints`) rather than
retyped, because a hand-written CHECK that has drifted from its Python enum is
worse than no CHECK: the database accepts a value the application cannot read, or
rejects one it writes, and neither failure names the enum.

`StrEnum` throughout, so a member serialises as its own value in JSON, in SQL
parameters, and in a URN segment without a `.value` at every call site.

Every enum here is CLOSED. Adding a member is a migration (the CHECK constraint
changes) and, for `Predicate`, also a registry entry and a test — SPEC §4:
"Add a predicate only with domain/range rules, temporal behavior, evidence
requirements, display label, and tests."
"""

from __future__ import annotations

from enum import StrEnum


def values(enum: type[StrEnum]) -> tuple[str, ...]:
    """The member values in declaration order, for generating a CHECK constraint.

    Declaration order rather than sorted, so a migration diff reads as an append
    rather than a reshuffle.
    """
    return tuple(member.value for member in enum)


# ──────────────────────────────────────────────────────────────────────────────
# Identity — SPEC §3.2
# ──────────────────────────────────────────────────────────────────────────────


class EntityType(StrEnum):
    """SPEC §3.2, with ADR-0010's generalisation applied.

    `PROCEEDING` / `PROCEEDING_ITEM` replace the spec's `NominationCase` /
    `NominationItem`: ADR-0010 found that nominations, bills, treaties and
    impeachments are the same shape — a cross-institutional process with ordered
    items — and that naming the type after one instance of it would force a second
    parallel type per process family.

    `INSTITUTIONAL_SCOPE` is deliberately NOT an organisation. SPEC §3.2 is
    explicit: "a jurisdictional or branch-level scope; not a fabricated institution
    with a head." The judicial branch has no office that leads it.
    """

    ORGANIZATION = "organization"
    INSTITUTIONAL_SCOPE = "institutional_scope"
    SEAT = "seat"
    PERSON = "person"
    TAXON = "taxon"
    PROCEEDING = "proceeding"
    PROCEEDING_ITEM = "proceeding_item"
    INSTITUTIONAL_ACTION = "institutional_action"
    SOURCE_SYSTEM = "source_system"


class LifecycleStatus(StrEnum):
    """Whether the institution itself exists, independent of who occupies it.

    `UNRESOLVED` is load-bearing and not a synonym for "draft": ADR-0016 §2 leaves
    24 referenced Seats unresolved because the organic statute establishing each
    office was never retrieved. An unresolved entity is inspectable and is NOT
    published — SPEC §11.2 requires exactly that, and it is why a chart drawing a
    box is not sufficient to mint a Seat.
    """

    ACTIVE = "active"
    INACTIVE = "inactive"
    ABOLISHED = "abolished"
    SUPERSEDED = "superseded"
    PROPOSED = "proposed"
    UNRESOLVED = "unresolved"


class LeadershipKind(StrEnum):
    """SPEC §3.3's controlled leadership vocabulary.

    "These labels do not confer additional powers" — the label is descriptive, and
    nothing in derivation may read `CHAIR` as implying authority that was not
    separately asserted and evidenced.
    """

    EXECUTIVE_HEAD = "executive_head"
    CHAIR = "chair"
    PRESIDING_OFFICER = "presiding_officer"
    ADMINISTRATIVE_HEAD = "administrative_head"
    CHIEF_JUDICIAL_OFFICER = "chief_judicial_officer"


class SelectionMethod(StrEnum):
    """How a seat is filled. DESCRIPTIVE METADATA, and sourced when it drives behaviour.

    SPEC §3.2: "Do not assume every seat uses presidential nomination and Senate
    consent." Most federal positions do not — the 18,051 PLUM positions are
    overwhelmingly career and Schedule C appointments, not PAS.

    `UNKNOWN` is a real value, not a default to avoid. A seat whose selection
    method has not been sourced must be able to say so rather than inheriting
    `PRESIDENTIAL_NOMINATION_SENATE_CONSENT` by convenience.
    """

    PRESIDENTIAL_NOMINATION_SENATE_CONSENT = "presidential_nomination_senate_consent"
    PRESIDENTIAL_APPOINTMENT = "presidential_appointment"
    AGENCY_HEAD_APPOINTMENT = "agency_head_appointment"
    POPULAR_ELECTION = "popular_election"
    CHAMBER_ELECTION = "chamber_election"
    CAREER_APPOINTMENT = "career_appointment"
    EX_OFFICIO = "ex_officio"
    DESIGNATION = "designation"
    UNKNOWN = "unknown"


# ──────────────────────────────────────────────────────────────────────────────
# Predicates — SPEC §4
# ──────────────────────────────────────────────────────────────────────────────


class Predicate(StrEnum):
    """The typed relationship registry's key set.

    SPEC §4 opens with the prohibition that shapes the whole set: "Every
    relationship must answer one specific question. Do not admit an unlabeled
    `RELATED_TO` relation into the core institutional structure." There is
    therefore no catch-all member here, and adding one would be a design change
    rather than a convenience.

    Each member MUST have a `PREDICATES` registry entry (see `predicates.py`);
    `test_predicates.py` fails if any member does not, which is how SPEC §4's
    "add a predicate only with ... and tests" is enforced rather than remembered.
    """

    # Structure
    COMPONENT_OF = "COMPONENT_OF"
    IN_SCOPE = "IN_SCOPE"
    SEAT_OF = "SEAT_OF"
    LEADS = "LEADS"
    MEMBER_OF = "MEMBER_OF"

    # Occupancy — the pair, never collapsed. See `REPORTED_OCCUPANT`.
    OCCUPIES = "OCCUPIES"
    REPORTED_OCCUPANT = "REPORTED_OCCUPANT"

    # Person activity — ADR-0014 decision 2, the same pair shape
    SERVES_ON = "SERVES_ON"
    REPORTED_MEMBER_OF = "REPORTED_MEMBER_OF"

    # Capabilities. SPEC §4: "Capabilities and occurrences are different. A Senate
    # consent capability can persist while an individual nomination is rejected."
    NOMINATES_FOR = "NOMINATES_FOR"
    CONSENTS_FOR = "CONSENTS_FOR"
    APPOINTS_TO = "APPOINTS_TO"
    REVIEWS_DECISIONS_OF = "REVIEWS_DECISIONS_OF"
    ADVISES = "ADVISES"

    # Scoped legal / administrative relations, each distinct
    REGULATES = "REGULATES"
    FUNDS = "FUNDS"
    OWNS = "OWNS"
    GOVERNS = "GOVERNS"

    # Taxonomy — deferred to phase 2 as DATA (ADR-0011), registered as VOCABULARY now
    CLASSIFIED_AS = "CLASSIFIED_AS"
    BROADER_THAN = "BROADER_THAN"

    # Derived only. Never accepted from a submitter; see `PREDICATES[HEADS].derived_only`.
    HEADS = "HEADS"

    # Typed literal assertions — SPEC §4 final paragraph. These produce status
    # FIELDS, not relationships to invented literal nodes.
    VACANCY_STATUS = "VACANCY_STATUS"
    LIFECYCLE_STATUS = "LIFECYCLE_STATUS"
    PROCEEDING_OUTCOME = "PROCEEDING_OUTCOME"

    # A named member's recorded position on a question put. APPENDED, not inserted:
    # `values()` is declaration order and the generated predicate CHECK is regenerated from
    # it, so a member landing mid-list would turn a one-line migration into a rewrite of
    # the whole value list. An ASSERTION and never an event — see
    # `application/publication.EVENT_TYPE_BY_PREDICATE`.
    RECORDED_POSITION = "RECORDED_POSITION"

    # The OBSERVATION half of structural containment — the first structural predicate that
    # can enter through intake. APPENDED for `RECORDED_POSITION`'s reason: `values()` is
    # declaration order and both generated predicate CHECKs are rebuilt from it.
    #
    # It exists because every one of the eight organisation→organisation predicates
    # (COMPONENT_OF, MEMBER_OF, REVIEWS_DECISIONS_OF, ADVISES, REGULATES, FUNDS, OWNS,
    # GOVERNS) carries interval forms and is therefore inadmissible at intake, so the spine
    # could ingest facts about PEOPLE and no fact whatsoever about how organisations relate
    # — while `committees-current.yaml` states the subcommittee hierarchy verbatim. The fix
    # is the pair shape the system already uses twice (REPORTED_OCCUPANT/OCCUPIES,
    # REPORTED_MEMBER_OF/SERVES_ON) rather than widening the intake gate: see
    # `predicates.REPORTED_COMPONENT_OF` for why this is ONE predicate and not a general
    # observation flavour over the structural half of the vocabulary.
    REPORTED_COMPONENT_OF = "REPORTED_COMPONENT_OF"


# ──────────────────────────────────────────────────────────────────────────────
# Claims — SPEC §5.2's four INDEPENDENT dimensions
# ──────────────────────────────────────────────────────────────────────────────
#
# SPEC §5.2: "Use separate dimensions, not `verified: true/false`." The four are
# independent because the interesting cases are the off-diagonal ones — "An
# LLM-extracted explicit statement can be institutionally publishable. A
# human-entered unsupported claim may remain review-only." A single trust score
# cannot express either.


class ProductionMethod(StrEnum):
    """HOW the claim was produced. A fact about process, carrying no trust implication."""

    STRUCTURED_EXTRACTION = "structured_extraction"
    LLM_EXTRACTION = "llm_extraction"
    HUMAN_ENTRY = "human_entry"
    RULE_DERIVATION = "rule_derivation"
    MODEL_INFERENCE = "model_inference"


class ClaimKind(StrEnum):
    """WHAT KIND of statement it is.

    `REPORTED_OBSERVATION` versus `INSTITUTIONAL_EVENT` is the distinction that
    keeps a roster snapshot from becoming a tenure: SPEC §6.1, "A roster
    observation can establish 'reported occupant as of this observation.' It
    cannot establish the legal appointment date or the beginning of the person's
    tenure."
    """

    REPORTED_OBSERVATION = "reported_observation"
    INSTITUTIONAL_EVENT = "institutional_event"
    INTERPRETATION = "interpretation"
    HYPOTHESIS = "hypothesis"
    FORECAST = "forecast"


class Assessment(StrEnum):
    """WHERE the claim stands. DERIVED, never written directly.

    SPEC §5.4: "Assessment is derived from append-only decisions plus explicit
    conflict handling." There is deliberately no setter: the only way to move a
    claim's assessment is to append a `ReviewDecision`, which carries an actor, a
    policy and its version. A writable `assessment` column would let a submitter
    accept its own claim, which §5.4 forbids outright ("A submitter cannot assign
    itself privileged acceptance by adding a field to its payload").
    """

    PENDING = "pending"
    ACCEPTED = "accepted"
    DISPUTED = "disputed"
    REJECTED = "rejected"
    RETRACTED = "retracted"
    SUPERSEDED = "superseded"


class PublicationMode(StrEnum):
    """WHERE it may be shown. Determined by POLICY, not by the submitting agent.

    SPEC §5.2: "Accepting a hypothesis for exploratory display does not make it
    institutional fact." P0 ships only the institutional view; the other three
    exist now so the isolation rule is designed before there is anything to
    isolate — adding the field later would mean backfilling a mode onto facts
    published without one.
    """

    INSTITUTIONAL = "institutional"
    EXPLORATORY = "exploratory"
    FORECAST = "forecast"
    REVIEW_ONLY = "review_only"


class DecisionKind(StrEnum):
    """SPEC §5.4's allowed decisions. Append-only; a decision is never edited."""

    ACCEPT = "accept"
    REJECT = "reject"
    RETRACT = "retract"
    SUPERSEDE = "supersede"
    DEFER = "defer"


class ActorKind(StrEnum):
    """Who decided. SPEC §5.4: machine acceptance requires a registered policy-service
    identity, a policy version, and recorded checks; human acceptance identifies the
    human principal. The two are not interchangeable and the column keeps them apart.
    """

    HUMAN = "human"
    POLICY_SERVICE = "policy_service"
    SEED_IMPORT = "seed_import"


class SourceKind(StrEnum):
    """What sort of thing the evidence is.

    This drives acceptance policy, which SPEC §5.4 says is "predicate- and
    context-specific": a statute can establish that an office exists; an agency
    web page can establish that the agency reports a name. Collapsing them would
    make a leadership page as good as the U.S. Code.
    """

    CONSTITUTION = "constitution"
    STATUTE = "statute"
    REGULATION = "regulation"
    EXECUTIVE_ORDER = "executive_order"
    CONGRESSIONAL_RECORD = "congressional_record"
    OFFICIAL_PUBLICATION = "official_publication"
    OFFICIAL_API = "official_api"
    OFFICIAL_WEB_PAGE = "official_web_page"
    PUBLIC_DATASET = "public_dataset"
    MANUAL_ENTRY = "manual_entry"


class Capacity(StrEnum):
    """In what capacity a person occupies a seat.

    SPEC §3.3: "Acting service, substantive service, and delegated performance are
    not silently collapsed." This enum is why they cannot be. An acting official is
    not the officeholder, and `DELEGATED_PERFORMANCE` — someone performing the
    duties without holding the office at all — is a third thing again, common in
    the executive branch and routinely rendered as the second.

    Occupancy exclusivity (ADR-0016 §3) applies to `SUBSTANTIVE` occupancy. A
    substantive occupant and an acting one overlapping is not a conflict; two
    substantive occupants of a cardinality-1 seat is.
    """

    SUBSTANTIVE = "substantive"
    ACTING = "acting"
    DELEGATED_PERFORMANCE = "delegated_performance"
    UNKNOWN = "unknown"


class ConflictKind(StrEnum):
    """What KIND of incompatibility a `conflicts` row records. SPEC §5.5.

    This was the only finite discriminator in the claims schema declared as bare text, which
    the coverage test could not notice because the test only looks for the column names it
    already knows. A free-text kind would make the review queue unfilterable and let two
    detectors spell the same condition differently.

    Deliberately narrow: exactly the four conditions the implemented rules can actually
    detect. Inventing kinds for conditions nothing produces would create a vocabulary whose
    unused members look like gaps in detection rather than absences of definition.
    """

    #: Two substantive occupants of a seat whose cardinality is 1. ADR-0016 §3 — the
    #: database refuses this at publication; the application records it instead of raising.
    OCCUPANCY_EXCLUSIVITY = "occupancy_exclusivity"

    #: More substantive occupants than the seat's `cardinality` permits. The N>1 case the
    #: partial EXCLUDE deliberately does not cover, so only the application can find it.
    CARDINALITY_EXCEEDED = "cardinality_exceeded"

    #: Two literal-valued assertions asserting different values of the same status over
    #: overlapping time — e.g. one source saying a seat is vacant while another names an
    #: occupant.
    CONTRADICTORY_LITERAL = "contradictory_literal"

    #: A cycle in a predicate the registry marks acyclic (SPEC §4). Two sources disagreeing
    #: about which body contains which, rather than one source being wrong.
    PREDICATE_CYCLE = "predicate_cycle"


# ──────────────────────────────────────────────────────────────────────────────
# Recorded positions — the per-member half of congressional voting
# ──────────────────────────────────────────────────────────────────────────────


class PositionKind(StrEnum):
    """What a named member's recorded position on a question WAS. The value of a
    `RECORDED_POSITION` assertion.

    **NOT THE CHAMBER'S SPELLING.** `Aye` / `No` / `Yea` / `Nay` / `Present` /
    `Not Voting` are the words the House and Senate clerks print, and they differ by
    chamber and by the kind of question put — `Aye`/`No` on a question decided in the
    Committee of the Whole, `Yea`/`Nay` on a recorded vote of the House. An enum over the
    clerk's spellings would make a chamber's house style part of the published vocabulary,
    and a reader comparing a House position with a Senate one would be comparing two
    different alphabets. The spellings stay in the evidence record's excerpt, which is
    where a source's own words belong.

    **THE SOURCE FIELD'S RANGE IS OPEN, AND THAT IS WHY THIS CANNOT BE A FLAT ENUM.**
    On a Speaker election the House `<vote>` field does not hold a position at all — it
    holds a CANDIDATE SURNAME (`Johnson (LA)`, `Jeffries`, `Emmer`). Verified: roll 2 of
    the 119th Congress carries `vote-type = YEA-AND-NAY` and candidate names in the same
    `<vote>` elements, so a parser that switches on `vote-type` silently mishandles every
    Speaker election ever held. A closed enum over the field would therefore be false the
    first time the House elects a Speaker; an OPEN vocabulary over the field would put
    free text into the published vocabulary. `CANDIDATE_SELECTION` is the third answer:
    the KIND is closed, and the open part is carried as data rather than as a member.

    TWO LEVELS, and `format_position` / `parse_position` are the only encoding. For the
    four closed kinds the stored `literal_value` is the member's own value; for
    `CANDIDATE_SELECTION` it is `candidate_selection:<display>`, where `<display>` is the
    clerk's string VERBATIM and UNRESOLVED.

    **`CANDIDATE_SELECTION` never carries a spine entity reference.** SPEC §3.1 forbids
    resolving a person by name, and this repo already refuses a row for exactly that
    reason (`infrastructure/intake/congress_legislators.py`). `Johnson (LA)` is a surname
    plus a state hint, not an identifier: it does not say which Johnson, and two members
    can share a surname in one chamber. So the string is kept as the unresolved display
    text it is, and resolving it is a separate, evidenced decision that has not been made.
    """

    #: Yea / Aye / Yes — in favour of the question as put.
    AFFIRMATIVE = "affirmative"

    #: Nay / No — against the question as put.
    NEGATIVE = "negative"

    #: Answered `Present`. NOT an absence and NOT an abstention: the member was recorded
    #: as present and declined to take a side, which counts for a quorum. Collapsing it
    #: into `NOT_VOTING` would delete the quorum fact.
    PRESENT = "present"

    #: `Not Voting`. The member is recorded in the roll and no position was recorded for
    #: them. Distinct from `PRESENT` above and distinct from a member simply being absent
    #: from the roll — the clerk asserted this, so it is a recorded state rather than an
    #: inference from a missing row. **Absence may only ever withhold**, so a member who
    #: does not appear in the roll at all gets no assertion of any kind.
    NOT_VOTING = "not_voting"

    #: The question was a CHOICE AMONG CANDIDATES rather than a yes/no — a Speaker
    #: election. Carries the clerk's unresolved display string; see the class docstring.
    CANDIDATE_SELECTION = "candidate_selection"


#: Separates `CANDIDATE_SELECTION` from its unresolved display string in `literal_value`.
#:
#: A colon, and the choice is checkable rather than aesthetic: no member value of
#: `PositionKind` contains one, so `parse_position` can decide which level it is looking at
#: from the presence of the separator alone, and `split(sep, 1)` leaves every later colon
#: inside the display string untouched.
POSITION_SEPARATOR = ":"

#: The literal prefix a candidate selection is stored under. Derived, never retyped.
CANDIDATE_SELECTION_PREFIX = PositionKind.CANDIDATE_SELECTION.value + POSITION_SEPARATOR

#: The kinds whose stored value is exactly the member value — every kind but the one that
#: carries a display string. Derived from the enum so a sixth closed kind is covered the
#: day it is added.
CLOSED_POSITION_VALUES = tuple(
    value for value in values(PositionKind) if value != PositionKind.CANDIDATE_SELECTION.value
)


class PositionValueError(ValueError):
    """A string that is not a well-formed `RECORDED_POSITION` literal value.

    RAISED rather than defaulted. The alternative — returning `NOT_VOTING` for an
    unparseable value — would publish "the member did not vote" from a parse failure,
    which is the manufactured-absence failure this project exists to refuse.
    """


def format_position(kind: PositionKind, display: str | None = None) -> str:
    """The `literal_value` for a recorded position. The ONLY place the encoding is written.

    `display` is REQUIRED for `CANDIDATE_SELECTION` and REFUSED for every other kind — a
    biconditional, for the reason `only_heads_names_a_via_seat` is one: a candidate
    selection with no candidate asserts that a member chose someone, which is unfalsifiable
    and useless, and a display string on an `AFFIRMATIVE` would be a second, unvalidated
    place for a name to live.

    Blank is refused as well as absent. `"  "` is not a candidate, and a fact published
    over it would look well-formed forever — `fact_versions` is append-only, so it could
    only be superseded, never corrected.
    """
    if kind is PositionKind.CANDIDATE_SELECTION:
        if display is None or not display.strip():
            raise PositionValueError(
                "a candidate selection must carry the clerk's display string. The House "
                "`<vote>` field holds a candidate surname on a Speaker election, and a "
                "selection without it asserts only that the member chose someone."
            )
        return f"{CANDIDATE_SELECTION_PREFIX}{display}"
    if display is not None:
        raise PositionValueError(
            f"{kind.value} carries no display string; only "
            f"{PositionKind.CANDIDATE_SELECTION.value} does. A name here would be a second "
            f"place for an unresolved person to live, outside the one that is validated."
        )
    return kind.value


def parse_position(literal_value: str) -> tuple[PositionKind, str | None]:
    """The inverse of `format_position`. Total on its own output and on nothing else.

    The display string comes back VERBATIM — not stripped, not case-folded, not Unicode
    normalised. `identifiers.parse()` refuses to case-fold for the same reason and
    `fact_identity` normalises nothing: two spellings of one name are two strings, and
    silently folding them here would merge two facts that the source kept apart.
    """
    if POSITION_SEPARATOR in literal_value:
        head, display = literal_value.split(POSITION_SEPARATOR, 1)
        if head != PositionKind.CANDIDATE_SELECTION.value or not display.strip():
            raise PositionValueError(
                f"{literal_value!r} is not a well-formed recorded position. Only "
                f"{PositionKind.CANDIDATE_SELECTION.value} carries a display string, and "
                f"it must be non-blank."
            )
        return PositionKind.CANDIDATE_SELECTION, display
    try:
        kind = PositionKind(literal_value)
    except ValueError:
        raise PositionValueError(
            f"{literal_value!r} is not a PositionKind. The vocabulary is CLOSED: "
            f"{list(values(PositionKind))}. A chamber spelling (`Yea`, `Aye`, "
            f"`Not Voting`) is not a value here — it stays in the evidence excerpt."
        ) from None
    if kind is PositionKind.CANDIDATE_SELECTION:
        raise PositionValueError(
            f"a bare {PositionKind.CANDIDATE_SELECTION.value!r} names no candidate. Store "
            f"it as {CANDIDATE_SELECTION_PREFIX}<display>."
        )
    return kind, None


# ──────────────────────────────────────────────────────────────────────────────
# Temporal — SPEC §6
# ──────────────────────────────────────────────────────────────────────────────


class TemporalKind(StrEnum):
    """SPEC §6.1's three supported P0 forms, and only these three.

    `UNKNOWN` is "retained for review; not automatically eligible for
    current-tenure inference" — a claim with unresolvable dates is storable and
    inspectable but cannot feed a derivation that needs an interval.
    """

    DATED_INTERVAL = "dated_interval"
    OBSERVED_ON = "observed_on"
    UNKNOWN = "unknown"


class EndOpenness(StrEnum):
    """ADR-0009: why `valid_to` is null, when it is.

    The general principle, stated once in ADR-0009 and instantiated three times:
    **when a value can be absent, the absence carries its own discriminator saying
    why.** A bare nullable `valid_to` collapses three epistemic states that a rule
    must treat differently, so the rule would have to guess.

    Only `CONTINUES` may support a current tenure. `END_UNKNOWN` supporting one is
    "unknown is not vacancy" inverted — it would publish a current officeholder on
    the strength of not having looked.
    """

    CONTINUES = "continues"
    END_UNKNOWN = "end_unknown"
    ENDED_DATE_UNRECORDED = "ended_date_unrecorded"


class StartOpenness(StrEnum):
    """Why `valid_from` is null, when it is. ADR-0009's third instance.

    The two values are not the same claim. A statute with a contingent effective
    date ("upon confirmation of the first Director") has a start that is *defined
    and not yet determined*; a roster observation has a start that was simply
    *never observed*. A derivation that needs an interval start must be able to
    refuse the second without refusing the first.
    """

    STARTED_DATE_UNRECORDED = "started_date_unrecorded"
    START_CONTINGENT = "start_contingent"
    START_UNKNOWN = "start_unknown"


class CardinalityOpenness(StrEnum):
    """ADR-0016 §3: why a Seat's `cardinality` is what it is.

    THREE-valued, and the middle value is the entire point. "Eight, per a statute
    we have not retrieved" (the Associate Justice seat) and "we have no idea how
    many" are different states: the first supports eight published occupants with a
    recorded gap in the citation, the second supports none and must surface rather
    than silently defaulting to 1 and throwing a conflict on a commission's second
    member.
    """

    FIXED = "fixed"
    FIXED_BASIS_UNRETRIEVED = "fixed_basis_unretrieved"
    UNKNOWN = "unknown"


class OccupancyStatus(StrEnum):
    """SPEC §6.2, returned as a field separate from freshness.

    "No occupant record means `unknown`, not `explicitly_vacant`." The two values
    exist precisely so that absence of evidence cannot render as evidence of
    vacancy — and `EXPLICITLY_VACANT` requires a supported vacancy statement or
    interval, not the expiry of the last known term.
    """

    OCCUPIED = "occupied"
    REPORTED_OCCUPIED = "reported_occupied"
    EXPLICITLY_VACANT = "explicitly_vacant"
    UNKNOWN = "unknown"
    DISPUTED = "disputed"
    INACTIVE = "inactive"


class Freshness(StrEnum):
    """SPEC §6.2. "Stale data does not prove removal" — this is reported alongside
    occupancy and never folded into it.
    """

    FRESH = "fresh"
    STALE = "stale"
    NOT_CHECKED = "not_checked"


class ExclusivityState(StrEnum):
    """WHETHER occupancy exclusivity was actually checked for a published fact, and by what.

    THREE-VALUED FOR THE SAME REASON `Freshness` IS. "Published and silently unchecked" is
    byte-indistinguishable from "published and verified", so the absence of a conflict must be
    separable from the absence of a *check*. Without this, the one honest thing the system can say
    about an unverifiable exclusivity claim — "nobody looked" — has nowhere to live, and a reader
    would take silence for assurance.

    Two published-fact classes genuinely cannot be covered by the database, and both are
    deliberate rather than oversights:

    - **An unknown start.** `fact_versions` admits a `dated_interval` with no `valid_from` plus a
      `start_openness`, but `published_tenures` CHECKs `NOT lower_inf(tenure)` — so such a fact has
      no representable tenure row and the exclusion constraint never sees it. Admitting one would
      store an interval unbounded BELOW, and `&&` would make it overlap every predecessor of the
      seat: "we did not record when B started" becoming "B conflicts with every officeholder who
      ever held the seat". That is the `ended_date_unrecorded` bug pointing the other way.
    - **An unsourced cardinality.** Against an unknown N, a second occupant is neither permitted
      nor excessive, so there is no derivable conflict EITHER. ADR-0016 §3 is explicit that such a
      seat "must be able to say so rather than defaulting to 1 and silently throwing conflicts on
      its second occupant".

    Neither class is refused publication, and that is the point: the occupancy IS known in both,
    and withholding it would make a filled office read as unknown. **Unknown is not vacant cuts
    both ways** — suppressing a known occupant because one field is unknown manufactures a false
    vacancy, which is the failure this project exists to refuse.
    """

    #: A `published_tenures` row exists and the partial exclusion constraint covers it. The
    #: strongest state, and the only one PostgreSQL itself guarantees.
    ENFORCED_BY_DATABASE = "enforced_by_database"

    #: Checked by the application under the dataset lock, because the database cannot: no tenure
    #: row, or an overlap the constraint's narrowed WHERE no longer refuses. SPEC §10.1 authorises
    #: exactly this — "use application validation under the dataset lock; add temporal database
    #: constraints only where their scope actually matches the domain."
    ENFORCED_BY_APPLICATION = "enforced_by_application"

    #: NOBODY LOOKED, and the reason is recorded alongside. Not an error and not a conflict — an
    #: honest report that this particular claim carries no exclusivity assurance. A consumer that
    #: treats this as equivalent to `ENFORCED_BY_DATABASE` has made the mistake the enum exists to
    #: prevent.
    NOT_EVALUATED = "not_evaluated"


# ──────────────────────────────────────────────────────────────────────────────
# Commands and projection — SPEC §9, §10
# ──────────────────────────────────────────────────────────────────────────────


class CommitState(StrEnum):
    """A command receipt's terminal state. `COMMITTED` means PostgreSQL committed.

    SPEC §9.3: "Commit is not graph visibility." There is no `PROJECTED` member
    here on purpose — projection progress is a separate query against
    `dataset_state`, and folding it in would let graph lag retroactively change a
    committed receipt.
    """

    COMMITTED = "committed"
    NO_OP = "no_op"


class GraphVisibility(StrEnum):
    """What the receipt promises about Neo4j: nothing. SPEC §9.3's literal value."""

    NOT_GUARANTEED = "not_guaranteed"
