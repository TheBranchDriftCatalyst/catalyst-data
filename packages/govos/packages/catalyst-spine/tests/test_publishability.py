"""The claim-kind publishability gate. SPEC §5.2, §5.4, §7.3; ADR-0012 §1; ADR-0014 G6/G9.

The defect this file exists to keep closed, stated as it was found: `claim_kind` was read
NOWHERE in the package, so an assertion with `claim_kind = forecast` plus an accept at
`publication_mode = institutional` or `exploratory` reduced to `accepted` and would have
published a `fact_versions` row with no issue time, no target event, no horizon and no
resolution — indistinguishable from a published observation, which is what SPEC §7.3
forbids in as many words.

# HOW THESE TESTS ARE BUILT TO FAIL

The policy surface is FINITE — five claim kinds by four publication modes — so
`test_the_gate_refuses_exactly_the_complement_of_the_table` ENUMERATES all twenty pairs
and asserts the exact refusal type for each. That is strictly stronger than sampling with
hypothesis, and it is the test that catches a widened row: adding `exploratory` to the
forecast row flips one cell and fails here, in the SPEC §7.3 regression, and in the
per-kind test, with three different messages.

The per-kind tests then assert the whole row by EQUALITY, not by membership. A membership
assertion ("institutional is in the row") passes forever after someone adds a fourth mode
to the row; set equality cannot.

Two tests are guard-the-guard tests, in this repo's standing discipline (SESSION_STATUS.md
gotcha 1 — three guards here have passed while checking nothing): the totality check is
fired with a deliberately incomplete table, and the forecast refusal is fired with the
bare string `"forecast"` because `PublicationMode` is a `StrEnum` and an identity check
would have let that form through.
"""

from __future__ import annotations

import itertools

import pytest

from catalyst_spine.domain.enums import ClaimKind, Predicate, PublicationMode, TemporalKind
from catalyst_spine.domain.predicates import PREDICATES
from catalyst_spine.domain.publishability import (
    ADMISSIBLE_MODES,
    FORECAST_DEFERRAL_BEAD,
    MODE_LADDER,
    PREDICATE_GATE_BEAD,
    PUBLISHING_MODES,
    ForecastPublicationDeferred,
    InadmissibleClaimKind,
    IncomparableMode,
    UngatedClaimKind,
    admissible_modes,
    admits,
    check_total_over_claim_kinds,
    is_stronger,
    mode_rank,
    publishes_a_fact_version,
    require_admissible,
    strongest_mode,
    strongest_publishable_mode,
)

INSTITUTIONAL = PublicationMode.INSTITUTIONAL
EXPLORATORY = PublicationMode.EXPLORATORY
FORECAST = PublicationMode.FORECAST
REVIEW_ONLY = PublicationMode.REVIEW_ONLY

#: The expected table, retyped independently of the module. A test that imported the
#: module's own table and compared it to itself would pass under every possible edit; this
#: is the second, disagreeable copy that makes a row change show up as a test failure
#: requiring a decision rather than as a silent re-baseline.
EXPECTED: dict[ClaimKind, frozenset[PublicationMode]] = {
    ClaimKind.REPORTED_OBSERVATION: frozenset({INSTITUTIONAL, EXPLORATORY, REVIEW_ONLY}),
    ClaimKind.INSTITUTIONAL_EVENT: frozenset({INSTITUTIONAL, EXPLORATORY, REVIEW_ONLY}),
    ClaimKind.INTERPRETATION: frozenset({EXPLORATORY, REVIEW_ONLY}),
    ClaimKind.HYPOTHESIS: frozenset({EXPLORATORY, REVIEW_ONLY}),
    ClaimKind.FORECAST: frozenset({FORECAST, REVIEW_ONLY}),
}


# ──────────────────────────────────────────────────────────────────────────────
# One test per ClaimKind member — the whole row, by equality
# ──────────────────────────────────────────────────────────────────────────────


def test_reported_observation_may_publish_institutionally_as_a_REPORTED_fact() -> None:
    """ADR-0014 G6 forces roster data to `reported_observation`, and G9 forbids an
    inference hop promoting it to a tenure — but neither forbids the institutional view
    from carrying the honest dated statement that a named source reported something.

    Two spec passages REQUIRE it to be publishable institutionally:

    - SPEC §6.2's `occupancy_status` includes `reported_occupied` as a value distinct from
      `occupied`. SPEC §5.2: "P0 defaults to the institutional view; the advanced overlays
      are deferred." Refuse this row and `reported_occupied` is dead vocabulary in the
      only view that ships.
    - SPEC §7.1 R2: "An observation produces **at most a reported leadership summary**" —
      at most a summary, not nothing.

    SPEC §5.4 gives the statement its standing: "A source can establish 'the organization
    reports X' without establishing every underlying claim as objectively true."

    The observation-versus-tenure isolation is carried by the PREDICATE and TEMPORAL FORM
    (`REPORTED_OCCUPANT`, `observed_on` only), not by the mode — pinned by
    `test_this_rows_justification_still_holds_in_the_predicate_registry` below.
    """
    assert admissible_modes(ClaimKind.REPORTED_OBSERVATION) == frozenset(
        {INSTITUTIONAL, EXPLORATORY, REVIEW_ONLY}
    )
    assert FORECAST not in admissible_modes(ClaimKind.REPORTED_OBSERVATION), (
        "An observation is not a prediction. SPEC §5.2's dimensions are independent: a "
        "claim that is a forecast carries claim_kind = forecast."
    )


def test_institutional_event_is_the_kind_built_for_institutional_publication() -> None:
    """ADR-0014's "① Source action" — "what a source *asserts happened*", with effective
    time and named evidence. The one kind whose purpose is institutional publication.

    `exploratory` is admissible too, and that is not laxity: SPEC §5.2 makes the four
    dimensions independent, and a weakly-supported event claim must have somewhere to sit
    other than `review_only`. This table is a CEILING on what a kind can reach, not a
    floor it must reach; which mode a given claim actually gets is policy's call —
    "determined by policy, not by the submitting agent" (SPEC §5.2).
    """
    assert admissible_modes(ClaimKind.INSTITUTIONAL_EVENT) == frozenset(
        {INSTITUTIONAL, EXPLORATORY, REVIEW_ONLY}
    )


def test_interpretation_stops_at_exploratory() -> None:
    """SPEC §5.4, verbatim: "Store evaluated extractor/policy versions and evidence, and
    leave unresolved interpretation in review/exploratory state."

    SPEC §7.3 does leave a promotion path open — "New institutional eligibility requires
    an explicit acceptance/promotion policy with adequate evidence—not extra inference
    hops" — but what it promotes is eligibility acquired WITH ADEQUATE EVIDENCE, which is a
    new assertion carrying that evidence at a publishable kind, not a mode upgrade stamped
    on the interpretation itself. The restrictive reading is deliberate: a wrong refusal
    is recoverable by appending an assertion, a wrong permission publishes an
    interpretation as institutional fact with nothing in `fact_versions` marking it as one
    (there is no `claim_kind` column there).
    """
    assert admissible_modes(ClaimKind.INTERPRETATION) == frozenset({EXPLORATORY, REVIEW_ONLY})
    assert not admits(ClaimKind.INTERPRETATION, INSTITUTIONAL)


def test_hypothesis_stops_at_exploratory() -> None:
    """SPEC §5.2, verbatim and unambiguous: "Accepting a hypothesis for exploratory
    display does not make it institutional fact."

    The clearest row in the table, and the one whose refusal message must be reachable —
    `_candidate_accept` in `assessment.py` will happily find a standing accept at
    `institutional` for a hypothesis, because the reducer does not read `claim_kind`.
    """
    assert admissible_modes(ClaimKind.HYPOTHESIS) == frozenset({EXPLORATORY, REVIEW_ONLY})
    with pytest.raises(InadmissibleClaimKind, match="claim_kind=hypothesis"):
        require_admissible(ClaimKind.HYPOTHESIS, INSTITUTIONAL)


def test_forecast_admits_only_the_forecast_mode_and_review_only() -> None:
    """SPEC §7.3's four required fields decide this row: "include issue time, target
    event, horizon, and eventual resolution."

    `institutional` is out for the reason §7.3 states outright. `exploratory` is out for
    the same reason: an exploratory `fact_versions` row carries none of the four either,
    so it would be indistinguishable from an exploratory row for a hypothesis — the
    distinction §7.3 demands is forecast-versus-observation, and `publication_mode` does
    not carry it.

    The `forecast` mode stays in the TABLE because it is where a forecast would go, and is
    then refused as deferred by the gate. Listing it rather than deleting it keeps "a
    forecast has nowhere to be published yet" distinguishable from "a forecast may never
    be published" — two different claims that an absence would collapse.
    """
    assert admissible_modes(ClaimKind.FORECAST) == frozenset({FORECAST, REVIEW_ONLY})
    assert admits(ClaimKind.FORECAST, REVIEW_ONLY), (
        "A forecast must still be storable under review, or `reject` is the only "
        "disposition and the claim is destroyed rather than shelved."
    )
    assert not admits(ClaimKind.FORECAST, FORECAST), (
        "The table lists it; the gate refuses it as deferred. `admits` reports what may "
        "be WRITTEN today, which is the question a caller about to write is asking."
    )


# ──────────────────────────────────────────────────────────────────────────────
# The SPEC §7.3 regression, and the complete truth table
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", [INSTITUTIONAL, EXPLORATORY])
def test_no_forecast_claim_reaches_a_published_fact_SPEC_7_3(mode: PublicationMode) -> None:
    """SPEC §7.3: "Keep forecasts distinct from observations: include issue time, target
    event, horizon, and eventual resolution... Do not persist provisional or forecast
    occupancy as a normal institutional `OCCUPIES` edge."

    THE REGRESSION FOR gov_os-m2y.6.4. `PUBLISHING_MODES` is exactly the set of modes that
    write a `fact_versions` row, and no forecast claim may be admitted at any of them.
    Asserted three ways, because each would catch a different mistake:

    1. the table does not list the mode — catches a widened row;
    2. the gate raises — catches a gate that reads the table but inverts the test;
    3. `strongest_publishable_mode` raises rather than returning the mode — catches R1's
       entry point bypassing the gate.
    """
    assert mode in PUBLISHING_MODES, "this test is only meaningful for a publishing mode"
    assert mode not in ADMISSIBLE_MODES[ClaimKind.FORECAST]
    with pytest.raises(InadmissibleClaimKind, match=r"claim_kind=forecast may not be accepted"):
        require_admissible(ClaimKind.FORECAST, mode)
    with pytest.raises(InadmissibleClaimKind):
        strongest_publishable_mode(ClaimKind.FORECAST, [mode])


def test_the_gate_refuses_exactly_the_complement_of_the_table() -> None:
    """All twenty (claim_kind, mode) pairs, with the exact refusal type for each.

    Enumeration rather than sampling: the space is finite, so this is complete where a
    property test would be probabilistic. It is the test that notices ANY single cell
    flipping in either direction — a widened row (the defect) or a narrowed one (a silent
    functional outage, which is the other failure this module must not cause).

    The refusal TYPE is asserted, not just that something raised. `(hypothesis, forecast)`
    must be an inadmissible KIND, not a deferral: reporting a design error as
    "waiting on gov_os-3m1" would park it in a queue it will never leave.
    """
    seen: dict[tuple[ClaimKind, PublicationMode], str] = {}
    for kind, mode in itertools.product(ClaimKind, PublicationMode):
        if mode not in EXPECTED[kind]:
            with pytest.raises(InadmissibleClaimKind):
                require_admissible(kind, mode)
            seen[(kind, mode)] = "inadmissible"
        elif mode == FORECAST:
            with pytest.raises(ForecastPublicationDeferred):
                require_admissible(kind, mode)
            seen[(kind, mode)] = "deferred"
        else:
            require_admissible(kind, mode)  # must not raise
            seen[(kind, mode)] = "admitted"

    assert len(seen) == len(ClaimKind) * len(PublicationMode) == 20
    # The counts are pinned so the loop above cannot go blind. If `EXPECTED` were edited
    # to match a widened module table, these three numbers would have to be edited too —
    # which is the point at which a reviewer is forced to read SPEC §7.3.
    tally = {
        outcome: sum(1 for v in seen.values() if v == outcome) for outcome in set(seen.values())
    }
    assert tally == {"admitted": 11, "inadmissible": 8, "deferred": 1}, (
        f"Expected 11 admitted / 8 inadmissible / 1 deferred, got {tally}. A change here "
        f"is a policy change: justify the row from SPEC §5.2, §5.4 or §7.3 in "
        f"publishability.py's docstring before updating this number."
    )


def test_no_claim_kind_is_publishable_at_every_mode() -> None:
    """The literal statement of the bug's title, as an invariant.

    gov_os-m2y.6.4: "claim_kind is ungated: a forecast reaches publication at any mode."
    An ungated kind is one whose row is the full `PublicationMode` set — so no row may be.
    """
    full = frozenset(PublicationMode)
    offenders = {k.value for k, modes in ADMISSIBLE_MODES.items() if modes == full}
    assert not offenders, f"{sorted(offenders)} is admissible at every mode — ungated."


def test_forecast_mode_is_admissible_for_exactly_one_claim_kind() -> None:
    """`publication_mode = forecast` belongs to `claim_kind = forecast` and nothing else.

    Asserted as a set equality over the whole enum rather than as five separate
    membership checks, so a new claim kind that quietly claimed the forecast mode would
    fail here even though every per-kind test above still passed.
    """
    kinds = {k for k in ClaimKind if FORECAST in ADMISSIBLE_MODES[k]}
    assert kinds == {ClaimKind.FORECAST}


def test_review_only_is_admissible_everywhere_and_publishes_nothing() -> None:
    """The universal row, and why its universality is safe.

    `review_only` "publishes nothing by name" (gov_os-3m1), so admitting it for every kind
    cannot be the source of a fabricated fact — and refusing it for some kind would leave
    `reject` as the only disposition for that kind, destroying the claim instead of
    shelving it.

    The second assertion is the load-bearing half: universality is only safe BECAUSE the
    mode writes no fact version. If `review_only` ever joined `PUBLISHING_MODES`, the
    universal row would become the hole this module closes, and this test fails.
    """
    assert all(admits(kind, REVIEW_ONLY) for kind in ClaimKind)
    assert REVIEW_ONLY not in PUBLISHING_MODES
    assert publishes_a_fact_version(REVIEW_ONLY) is False


# ──────────────────────────────────────────────────────────────────────────────
# The deferral is a refusal, not an omission
# ──────────────────────────────────────────────────────────────────────────────


def test_forecast_mode_refuses_as_deferred_and_names_its_bead() -> None:
    """gov_os-3m1's acceptance criterion: "An explicit refusal when a forecast-mode
    publication is requested, naming this bead - never a silent omission."

    The bead id is asserted in the message, not merely that something raised: a caller who
    hits this wall needs the ticket, because the fix is schema work (SPEC §7.3's four
    fields have no columns in `fact_versions`) and not a policy argument.
    """
    assert FORECAST_DEFERRAL_BEAD == "gov_os-3m1"
    with pytest.raises(ForecastPublicationDeferred) as excinfo:
        require_admissible(ClaimKind.FORECAST, FORECAST)
    message = str(excinfo.value)
    assert FORECAST_DEFERRAL_BEAD in message
    assert "§7.3" in message


def test_a_non_forecast_kind_at_forecast_mode_is_an_inadmissible_kind_not_a_deferral() -> None:
    """Branch ORDER inside `require_admissible`, pinned.

    The table check must run before the deferral check. A hypothesis accepted at
    `publication_mode = forecast` is not a claim waiting on gov_os-3m1's schema — it is a
    policy that mislabelled a hypothesis as a prediction, and `ForecastPublicationDeferred`
    would route a live design error into a deferred-work queue.

    `ForecastPublicationDeferred` is NOT a subclass of `InadmissibleClaimKind` (both
    descend from `PublishabilityRefused`), so this `raises` cannot be satisfied by the
    wrong one.
    """
    assert not issubclass(ForecastPublicationDeferred, InadmissibleClaimKind)
    with pytest.raises(InadmissibleClaimKind, match="claim_kind=hypothesis"):
        require_admissible(ClaimKind.HYPOTHESIS, FORECAST)


def test_the_forecast_guard_is_not_defeated_by_the_bare_string_form() -> None:
    """GUARD THE GUARD. The first version of `require_admissible` compared the mode with
    `is`, and that version let a forecast publish.

    `PublicationMode` is a `StrEnum`, so `"forecast"` is equal to and hashes with
    `PublicationMode.FORECAST`: it satisfies the table membership test, then an identity
    check `mode is _FORECAST` is `False`, and the function RETURNS — admitting the exact
    publication SPEC §7.3 forbids. The two assertions below are the first and second
    halves of that failure, so the `==` cannot quietly become `is` again.
    """
    #: A plain `str` carrying the mode's value — what arrives from JSON, a database row,
    #: or a `.value` round-trip. Built with `str()` rather than written as the literal
    #: `"forecast"`, because ruff's F632/SIM300 rewrite a literal `is not` comparison into
    #: `!=`, which is the opposite of the distinction this test exists to make.
    string_form = str(FORECAST)

    assert string_form == FORECAST, "equal, so it satisfies the table membership test"
    assert string_form in ADMISSIBLE_MODES[ClaimKind.FORECAST], "and hashes alike"
    assert not any(string_form is mode for mode in PublicationMode), (
        "but IDENTICAL to no member, so `mode is _FORECAST` is False for it and the "
        "function would have returned — admitting the publication SPEC §7.3 forbids."
    )

    with pytest.raises(ForecastPublicationDeferred):
        require_admissible(ClaimKind.FORECAST, string_form)  # type: ignore[arg-type]
    with pytest.raises(ForecastPublicationDeferred):
        publishes_a_fact_version(string_form)  # type: ignore[arg-type]


def test_publishes_a_fact_version_refuses_forecast_rather_than_answering_false() -> None:
    """A deferral reported as a decided `False` is the silent omission this project calls
    its worst failure mode: the caller sees "this mode writes no fact", writes nothing,
    and reports success — indistinguishable from a clean result.

    `review_only` genuinely answers `False`, which is what makes the contrast meaningful:
    the function can say no, so its raising for `forecast` is a statement about `forecast`
    and not a blanket refusal.
    """
    assert publishes_a_fact_version(INSTITUTIONAL) is True
    assert publishes_a_fact_version(EXPLORATORY) is True
    assert publishes_a_fact_version(REVIEW_ONLY) is False
    with pytest.raises(ForecastPublicationDeferred, match=FORECAST_DEFERRAL_BEAD):
        publishes_a_fact_version(FORECAST)


def test_admits_can_never_disagree_with_the_gate() -> None:
    """`admits` is `require_admissible` as a boolean, over all twenty pairs.

    An earlier draft read the table directly, which made
    `admits(ClaimKind.FORECAST, PublicationMode.FORECAST)` `True` while the gate refused
    the same pair — so `if admits(k, m): write_fact(...)` published the forecast. This is
    the test that keeps the two views welded together.
    """
    for kind, mode in itertools.product(ClaimKind, PublicationMode):
        try:
            require_admissible(kind, mode)
        except (InadmissibleClaimKind, ForecastPublicationDeferred):
            assert admits(kind, mode) is False, (kind, mode)
        else:
            assert admits(kind, mode) is True, (kind, mode)


def test_an_unknown_claim_kind_is_refused_by_admits_rather_than_reported_as_not_admitted() -> None:
    """`UngatedClaimKind` must PROPAGATE through `admits`, not become `False`.

    A kind with no row is a definition error (ADR-0012 §1: "a missing layer is a
    definition-time hard error, never a default"). Returning `False` would hide it inside
    an ordinary-looking refusal, and the caller would log "not admissible at this mode"
    for a vocabulary the system cannot reason about at all.
    """

    class Fake:
        value = "FABRICATED"

    with pytest.raises(UngatedClaimKind):
        admits(Fake(), INSTITUTIONAL)  # type: ignore[arg-type]
    with pytest.raises(UngatedClaimKind, match="ADR-0012"):
        admissible_modes(Fake())  # type: ignore[arg-type]
    with pytest.raises(UngatedClaimKind):
        require_admissible(Fake(), REVIEW_ONLY)  # type: ignore[arg-type]


# ──────────────────────────────────────────────────────────────────────────────
# The mode ladder — a PARTIAL order, and it must refuse rather than answer
# ──────────────────────────────────────────────────────────────────────────────


def test_the_ladder_orders_only_the_two_r1_modes() -> None:
    """`institutional` is stronger than `exploratory`, and that is the whole order."""
    assert MODE_LADDER == (EXPLORATORY, INSTITUTIONAL)
    assert set(MODE_LADDER) == PUBLISHING_MODES
    assert is_stronger(INSTITUTIONAL, than=EXPLORATORY)
    assert not is_stronger(EXPLORATORY, than=INSTITUTIONAL)
    assert not is_stronger(INSTITUTIONAL, than=INSTITUTIONAL), "strict, not >="


@pytest.mark.parametrize("unranked", [FORECAST, REVIEW_ONLY])
def test_the_ladder_raises_on_an_unranked_mode_rather_than_answering(
    unranked: PublicationMode,
) -> None:
    """gov_os-3m1: "'strongest mode wins' presumes a total order: institutional >
    exploratory holds, and neither forecast nor review_only fits it."

    A total order over all four would invent a comparison that means nothing — "is a
    forecast stronger than an institutional fact?" has no answer — and the invented answer
    is how a forecast would WIN a strongest-standing-accept comparison it should never
    have entered. So every entry point refuses.

    All three entry points are exercised, because a rank that refuses while `strongest_mode`
    sorts by something else would still answer.
    """
    with pytest.raises(IncomparableMode, match="MODE_LADDER"):
        mode_rank(unranked)
    with pytest.raises(IncomparableMode):
        is_stronger(unranked, than=INSTITUTIONAL)
    with pytest.raises(IncomparableMode):
        is_stronger(INSTITUTIONAL, than=unranked)
    with pytest.raises(IncomparableMode):
        strongest_mode([INSTITUTIONAL, unranked])


def test_the_ladder_is_not_the_enums_declaration_order() -> None:
    """The shortcut that would silently invert the ladder, pinned shut.

    `PublicationMode` declares `institutional` FIRST, so a rank computed as
    `list(PublicationMode).index(mode)` makes `exploratory` the stronger of the two and
    publishes an exploratory accept over an institutional one. The two orders must
    therefore DISAGREE, and this asserts the disagreement rather than the ladder's
    contents alone.

    This is `test_values_preserves_declaration_order`'s lesson applied (test_predicates.py):
    that test first pinned an example that was sort-INVARIANT, so the one property it
    existed to defend was the one it could not see. If `PublicationMode` is ever reordered
    so the two orders agree, the first assertion fails — re-pin it against a different
    witness rather than deleting it, or the ladder goes blind.
    """
    declared = list(PublicationMode)
    assert declared.index(EXPLORATORY) > declared.index(INSTITUTIONAL), (
        "PublicationMode no longer declares institutional before exploratory, so "
        "enum order and ladder order may now AGREE and this test can no longer see a "
        "regression to `list(PublicationMode).index`. Re-pin, do not delete."
    )
    assert mode_rank(INSTITUTIONAL) > mode_rank(EXPLORATORY)


def test_strongest_mode_withholds_on_empty_input() -> None:
    """No standing accept, no mode. `None` rather than an exception, matching
    `assessment.reduce`, which already returns `publication_mode=None` for exactly this
    situation — and R1 refuses to publish on `None` there.
    """
    assert strongest_mode([]) is None
    assert strongest_mode([EXPLORATORY]) is EXPLORATORY
    assert strongest_mode([EXPLORATORY, INSTITUTIONAL]) is INSTITUTIONAL
    assert strongest_mode([INSTITUTIONAL, EXPLORATORY]) is INSTITUTIONAL, "order-independent"


# ──────────────────────────────────────────────────────────────────────────────
# R1's entry point
# ──────────────────────────────────────────────────────────────────────────────


def test_strongest_publishable_mode_prefers_institutional_over_exploratory() -> None:
    """SPEC §5.2 lets one assertion stand accepted at several modes; §7.1 R1 publishes "a
    fact in its permitted publication mode". When both stand, the institutional one wins.
    """
    kind = ClaimKind.INSTITUTIONAL_EVENT
    assert strongest_publishable_mode(kind, [EXPLORATORY, INSTITUTIONAL]) is INSTITUTIONAL
    assert strongest_publishable_mode(kind, [EXPLORATORY]) is EXPLORATORY
    assert strongest_publishable_mode(kind, []) is None


def test_strongest_publishable_mode_drops_review_only_without_raising() -> None:
    """`review_only` is admissible for every kind and publishes nothing by name, so a
    standing review-only accept is a legitimate state that yields no publication — NOT a
    defect, and therefore not a refusal.

    The pairing matters: `review_only` alone yields `None` (nothing published, nothing
    wrong), while `review_only` alongside an institutional accept does not suppress it.
    """
    kind = ClaimKind.HYPOTHESIS
    assert strongest_publishable_mode(kind, [REVIEW_ONLY]) is None
    assert strongest_publishable_mode(kind, [REVIEW_ONLY, EXPLORATORY]) is EXPLORATORY


def test_strongest_publishable_mode_raises_on_a_stored_accept_it_may_not_publish() -> None:
    """An inadmissible mode in the standing set RAISES; it is never filtered out.

    This is the module's most consequential ordering choice. A stored accept at a mode the
    claim kind may not reach is a defect upstream — intake should have refused it, or the
    row predates this gate — and filtering it would publish the remaining weaker mode as
    though nothing were wrong. SPEC §7.3's forecast would vanish from the output and the
    exploratory sibling would publish, with no finding reported anywhere. That is the
    failure mode this project ranks worst: indistinguishable from a clean result.

    Both halves are asserted: the forecast-at-exploratory pair raises, and the
    *otherwise publishable* institutional accept sitting next to it does NOT get published
    as a consolation.
    """
    with pytest.raises(InadmissibleClaimKind, match="claim_kind=hypothesis"):
        strongest_publishable_mode(ClaimKind.HYPOTHESIS, [INSTITUTIONAL, EXPLORATORY])
    with pytest.raises(InadmissibleClaimKind, match="claim_kind=forecast"):
        strongest_publishable_mode(ClaimKind.FORECAST, [EXPLORATORY, REVIEW_ONLY])
    with pytest.raises(ForecastPublicationDeferred):
        strongest_publishable_mode(ClaimKind.FORECAST, [FORECAST, REVIEW_ONLY])


# ──────────────────────────────────────────────────────────────────────────────
# Exhaustiveness, and the guard that enforces it
# ──────────────────────────────────────────────────────────────────────────────


def test_every_claim_kind_has_a_row_and_no_row_is_a_ghost() -> None:
    """Exhaustive over `ClaimKind.__members__`, in BOTH directions.

    `__members__` rather than iteration, and here the difference is load-bearing rather
    than ceremonial. `set(ClaimKind) == set(ADMISSIBLE_MODES)` is ALIAS-BLIND: enum
    iteration skips aliases, so adding `OUTLOOK = "forecast"` to `ClaimKind` leaves that
    equality true while the vocabulary now has two names for one admissibility row, and
    `ClaimKind.OUTLOOK == ClaimKind.FORECAST` compares equal. The LENGTH comparison against
    `__members__` is what catches it — six names, five rows.

    (This is the recorded lesson from `test_no_enum_has_duplicate_values` in
    test_predicates.py, where a duplicate-value check was structurally incapable of
    failing because it compared an iteration against a set of the same iteration.)
    """
    members = set(ClaimKind.__members__.values())
    assert set(ADMISSIBLE_MODES) == members
    assert len(ADMISSIBLE_MODES) == len(ClaimKind.__members__), (
        f"{len(ClaimKind.__members__)} names in ClaimKind.__members__ but "
        f"{len(ADMISSIBLE_MODES)} rows. An ALIASED member is the likely cause: it adds a "
        f"name without adding a row, and set equality above cannot see it."
    )
    assert set(ClaimKind.__members__) == {
        "REPORTED_OBSERVATION",
        "INSTITUTIONAL_EVENT",
        "INTERPRETATION",
        "HYPOTHESIS",
        "FORECAST",
    }, "a new or renamed ClaimKind needs a row decided from SPEC §5.2/§5.4/§7.3 first"


def test_the_table_matches_the_independently_retyped_expectation() -> None:
    """The module's table against `EXPECTED` at the top of this file.

    Retyped rather than imported, so this is a real comparison. It exists so a row change
    cannot be made in one place: whoever widens a row must also edit a test whose
    docstrings quote the spec passage that forbids widening it.
    """
    assert dict(ADMISSIBLE_MODES) == EXPECTED


def test_the_totality_guard_fires_on_an_incomplete_table() -> None:
    """GUARD THE GUARD. The import-time exhaustiveness check, fired with four rows of five.

    Without this, `check_total_over_claim_kinds` is a function that has only ever been
    called with a complete table — and a version whose body was `return` would pass every
    other test in this file while letting a new `ClaimKind` default to whatever the gate
    does with a missing row.

    ADR-0012 §1 is quoted in the message because the DIRECTION is the point: a missing row
    must be a hard error, never a default in either direction.
    """
    incomplete: dict[ClaimKind, frozenset[PublicationMode]] = {
        k: v for k, v in EXPECTED.items() if k is not ClaimKind.FORECAST
    }
    with pytest.raises(ImportError) as excinfo:
        check_total_over_claim_kinds(incomplete)
    assert "forecast" in str(excinfo.value)
    assert "ADR-0012" in str(excinfo.value)


def test_the_totality_guard_rejects_a_ghost_row() -> None:
    """The other direction: a row for something that is not a `ClaimKind`.

    A ghost row is dead policy that still answers `admits()` — the same failure shape as
    `test_the_registry_has_no_entries_for_unknown_predicates` in test_predicates.py.
    """
    with pytest.raises(ImportError, match="non-ClaimKind"):
        check_total_over_claim_kinds({**EXPECTED, "institutional_fact": frozenset()})  # type: ignore[dict-item]


def test_the_table_is_not_writable() -> None:
    """A policy table a request handler can edit is not a policy table.

    Both levels: the mapping is a `MappingProxyType`, and each row is a `frozenset`, so
    neither a new kind nor a new mode on an existing kind can be added at runtime.
    """
    with pytest.raises(TypeError):
        ADMISSIBLE_MODES[ClaimKind.FORECAST] = frozenset(PublicationMode)  # type: ignore[index]
    with pytest.raises(AttributeError):
        ADMISSIBLE_MODES[ClaimKind.FORECAST].add(INSTITUTIONAL)  # type: ignore[attr-defined]
    assert ADMISSIBLE_MODES[ClaimKind.FORECAST] == frozenset({FORECAST, REVIEW_ONLY})


# ──────────────────────────────────────────────────────────────────────────────
# The dependency the reported_observation row rests on
# ──────────────────────────────────────────────────────────────────────────────


def test_this_rows_justification_still_holds_in_the_predicate_registry() -> None:
    """`reported_observation → institutional` is safe only because the PREDICATE keeps an
    observation off a tenure. This pins that premise, so it cannot quietly stop being true.

    Not a duplicate of test_predicates.py's coverage: that file tests the registry on its
    own terms, this one tests the fact that `publishability.py`'s most permissive row
    DEPENDS ON. If `REPORTED_OCCUPANT` ever gained `dated_interval`, or `OCCUPIES` ever
    gained `observed_on`, this module's justification would be false and the row would
    have to change — and ADR-0014 G9's "no inference hop promotes an observation to a
    tenure" would be reachable through the mode this row admits.

    STILL OPEN, and deliberately not asserted here: nothing enforces the other arrow,
    `claim_kind → admissible predicate`, so an assertion with
    `claim_kind = reported_observation` and `predicate = OCCUPIES` is constructible today.
    That is a separate hole, filed as `PREDICATE_GATE_BEAD`, and closing it needs a second
    table at the same two call sites rather than a narrower row here.
    """
    assert PREDICATE_GATE_BEAD == "gov_os-7w2"
    reported = PREDICATES[Predicate.REPORTED_OCCUPANT]
    assert reported.temporal_forms == frozenset({TemporalKind.OBSERVED_ON}), (
        "REPORTED_OCCUPANT must stay observation-only. It is what makes 'the page listed "
        "them on this date' unable to become 'they served from this date', and it is the "
        "reason publishability.py admits reported_observation at institutional mode."
    )
    assert TemporalKind.OBSERVED_ON not in PREDICATES[Predicate.OCCUPIES].temporal_forms, (
        "OCCUPIES must not accept a bare observation — SPEC §6.1: a roster 'cannot "
        "establish the legal appointment date or the beginning of the person's tenure.'"
    )
