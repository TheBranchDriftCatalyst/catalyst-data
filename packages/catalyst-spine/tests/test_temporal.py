"""Temporal extents: the rules that stop absence reading as fact.

SPEC §17.3 wants the pure domain covered by property tests, and ADR-0009 names the
specific properties. The reason these are properties rather than examples: every
honesty invariant here is a statement about ALL dates, and the failures are at the
boundaries nobody picks by hand — the day a tenure ends, the day after an
observation, the far-future date a currency check accidentally asks about.

The headline property, worth stating before the code: **a derived interval can never
support a current tenure unless every interval it was derived from does.** Getting
that direction wrong is how a system invents a sitting officeholder.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from catalyst_spine.domain.enums import EndOpenness, StartOpenness, TemporalKind
from catalyst_spine.domain.temporal import (
    MAX_QUERYABLE_DATE,
    Containment,
    DatedInterval,
    Observation,
    TemporalError,
    UnknownTime,
    intersect,
)

# The republic's span, bounded below MAX_QUERYABLE_DATE so valid construction never
# trips the sentinel guard — that guard gets its own tests.
_DATES = st.dates(min_value=date(1789, 3, 4), max_value=date(2199, 12, 31))


#: Sentinel for "let hypothesis choose the end". Distinct from `None`, which means
#: "a fully dated interval" — an absent end is itself one of the cases.
_ANY = object()


@st.composite
def _intervals(
    draw: st.DrawFn,
    *,
    start_known: bool | None = None,
    end_openness: EndOpenness | None | object = _ANY,
) -> DatedInterval:
    """Intervals, with the shape PINNED rather than filtered.

    `end_openness` is a parameter and not an `assume()` on purpose. The first version
    drew freely and filtered, which tripped hypothesis's `filter_too_much` health
    check — about one draw in six survived, so a test advertising "100 END_UNKNOWN
    intervals" really covered ~16, and the health check's second warning applies too:
    that much filtering distorts the distribution. Suppressing it would have hidden
    both problems and left the test weaker than it reads.
    """
    known_start = draw(st.booleans()) if start_known is None else start_known
    valid_from = draw(_DATES) if known_start else None
    start_openness = None if known_start else draw(st.sampled_from(list(StartOpenness)))

    end = draw(st.sampled_from([None, *EndOpenness])) if end_openness is _ANY else end_openness
    if end is None and known_start:
        assert valid_from is not None
        span = draw(st.integers(min_value=0, max_value=100_000))
        valid_to = min(valid_from + timedelta(days=span), date(2199, 12, 31))
        return DatedInterval(valid_from, valid_to, None, start_openness)
    if end is None:
        # A dated end needs a known start; generating one would silently ignore the
        # caller's `start_known=False`. Draw an openness instead.
        end = draw(st.sampled_from(list(EndOpenness)))
    assert isinstance(end, EndOpenness)
    return DatedInterval(valid_from, None, end, start_openness)


# ──────────────────────────────────────────────────────────────────────────────
# Half-open semantics
# ──────────────────────────────────────────────────────────────────────────────


@given(_DATES, st.integers(min_value=1, max_value=20000))
def test_the_end_date_is_not_covered(start: date, span: int) -> None:
    """`[valid_from, valid_to)` — `valid_to` is the first day NOT covered.

    Not a pedantic detail. Two tenures where one ends the day the next begins must
    not both cover the transition date, or every ordinary succession shows two
    substantive occupants for one day and the ADR-0016 §3 exclusivity check fires on
    normal government.
    """
    end = min(start + timedelta(days=span), date(2199, 12, 31))
    assume(end > start)
    interval = DatedInterval(start, end)
    assert interval.contains(start) is Containment.YES
    assert interval.contains(end - timedelta(days=1)) is Containment.YES
    assert interval.contains(end) is Containment.NO, "valid_to must be exclusive"


@given(_DATES)
def test_a_zero_length_interval_covers_nothing(day: date) -> None:
    """`[d, d)` is empty, which is what makes same-day succession expressible."""
    assert DatedInterval(day, day).contains(day) is Containment.NO


# ──────────────────────────────────────────────────────────────────────────────
# ADR-0009's reason for existing: unknown is not current
# ──────────────────────────────────────────────────────────────────────────────


@given(_intervals(start_known=True, end_openness=EndOpenness.END_UNKNOWN), _DATES)
def test_end_unknown_never_supports_a_current_tenure(interval: DatedInterval, as_of: date) -> None:
    """THE property. For ANY date, `END_UNKNOWN` cannot support a current tenure.

    With a bare nullable `valid_to`, the convenient reading of "no end date" is
    "still serving" — which publishes a current officeholder on the strength of
    nobody having looked. SPEC §6.2: "Expiration of the last known term does not
    prove nobody subsequently filled the seat. Stale data does not prove removal."
    The same logic inverted is this test.
    """
    assert interval.end_openness is EndOpenness.END_UNKNOWN  # guaranteed by the strategy
    assert interval.supports_current_tenure(as_of) is False


@given(
    _intervals(start_known=True, end_openness=EndOpenness.ENDED_DATE_UNRECORDED),
    _DATES,
)
def test_ended_date_unrecorded_never_supports_a_current_tenure(
    interval: DatedInterval, as_of: date
) -> None:
    assert interval.supports_current_tenure(as_of) is False


@given(_intervals(start_known=False), _DATES)
def test_an_unestablished_start_never_supports_a_current_tenure(
    interval: DatedInterval, as_of: date
) -> None:
    """There is no beginning to be serving from.

    ADR-0009's third openness instance covers why the start needs its own
    discriminator: a statute with a contingent effective date and a roster whose
    start was never observed are different claims. Neither is a tenure.
    """
    assert interval.supports_current_tenure(as_of) is False


@given(_DATES, _DATES)
def test_continues_supports_a_current_tenure_from_its_start(start: date, as_of: date) -> None:
    """The positive case, so the three negatives above are not vacuous.

    If nothing could ever support a current tenure the tests above would all pass and
    the module would be useless.
    """
    interval = DatedInterval(start, None, EndOpenness.CONTINUES)
    assert interval.supports_current_tenure(as_of) is (as_of >= start)


def test_containment_distinguishes_no_from_unknown() -> None:
    """The three-valued answer, on one worked comparison.

    A boolean `contains()` was the first version of this module and it was wrong in
    precisely the way ADR-0009 warns about: for an `END_UNKNOWN` interval, a day after
    the start is neither covered nor uncovered, and a boolean has to pick. `True`
    publishes a tenure nobody established; `False` erases one that may be real.
    """
    day = date(2020, 6, 1)
    start = date(2017, 1, 20)
    assert DatedInterval(start, None, EndOpenness.CONTINUES).contains(day) is Containment.YES
    assert DatedInterval(start, None, EndOpenness.END_UNKNOWN).contains(day) is Containment.UNKNOWN
    assert (
        DatedInterval(start, None, EndOpenness.ENDED_DATE_UNRECORDED).contains(day)
        is Containment.UNKNOWN
    )
    assert DatedInterval(start, date(2019, 1, 1)).contains(day) is Containment.NO
    # A known end still produces a DEFINITE no even when the start is unestablished.
    assert (
        DatedInterval(None, date(2019, 1, 1), None, StartOpenness.START_UNKNOWN).contains(day)
        is Containment.NO
    )


# ──────────────────────────────────────────────────────────────────────────────
# The open-interval trap — ADR-0009 asks for this guard by name
# ──────────────────────────────────────────────────────────────────────────────


@given(_intervals())
def test_containment_refuses_a_sentinel_date(interval: DatedInterval) -> None:
    """ADR-0009: "a guard test on `@> DATE '9999-12-31'` so the open-interval trap
    cannot silently return."

    PostgreSQL's `daterange(x, NULL) @> DATE '9999-12-31'` is TRUE, so a currency
    check written as containment against a far-future date says yes for every open
    interval — including every `END_UNKNOWN` one. Asking the question is the bug, so
    it fails loudly rather than answering.
    """
    with pytest.raises(TemporalError, match="MAX_QUERYABLE_DATE"):
        interval.contains(date(9999, 12, 31))


@pytest.mark.parametrize(
    "sentinel", [date(9999, 12, 31), MAX_QUERYABLE_DATE], ids=["9999", "bound"]
)
def test_a_sentinel_cannot_be_stored_as_a_bound(sentinel: date) -> None:
    """The other half: the trap cannot be set in the first place.

    An open end is `valid_to=None` plus an `end_openness`, never a far-future date.
    Blocking the sentinel at construction means no row in the database can make a
    correct containment query return the wrong answer.
    """
    with pytest.raises(TemporalError, match="sentinel"):
        DatedInterval(date(2020, 1, 1), sentinel)


# ──────────────────────────────────────────────────────────────────────────────
# Construction invariants — the openness biconditional
# ──────────────────────────────────────────────────────────────────────────────


def test_an_absent_end_requires_a_reason() -> None:
    """The collapsed nullable field, refused. This is ADR-0009's CHECK in Python."""
    with pytest.raises(TemporalError, match="exactly when valid_to is absent"):
        DatedInterval(date(2020, 1, 1), None, None)


def test_a_known_end_cannot_also_carry_a_reason() -> None:
    """The contradiction in the other direction, equally refused."""
    with pytest.raises(TemporalError, match="exactly when valid_to is absent"):
        DatedInterval(date(2020, 1, 1), date(2021, 1, 1), EndOpenness.CONTINUES)


def test_an_absent_start_requires_a_reason() -> None:
    with pytest.raises(TemporalError, match="start_openness"):
        DatedInterval(None, date(2021, 1, 1))


def test_an_end_cannot_precede_its_start() -> None:
    with pytest.raises(TemporalError, match="precedes"):
        DatedInterval(date(2021, 1, 1), date(2020, 1, 1))


# ──────────────────────────────────────────────────────────────────────────────
# Observations are not tenures — SPEC §6.1, ADR-0014
# ──────────────────────────────────────────────────────────────────────────────


@given(_DATES, _DATES)
def test_an_observation_never_supports_a_current_tenure(observed: date, as_of: date) -> None:
    """Not even on its own date.

    "The page listed them today" does not establish that they hold the office, only
    that the page said so. SPEC §6.1: a roster observation "cannot establish the legal
    appointment date or the beginning of the person's tenure."
    """
    assert Observation(observed).supports_current_tenure(as_of) is False


def test_an_observation_cannot_be_widened_into_an_interval() -> None:
    """Enforced by ABSENCE: there is no end field and no conversion.

    ADR-0014 priced this: the Clerk's own feed was missing 11 subcommittee seats for
    three named representatives, so reading roster presence and absence as arrival and
    departure would have been wrong about real people. Turning an observation into a
    tenure therefore requires writing a new `DatedInterval` with dates from somewhere,
    which is reviewable.
    """
    observation = Observation(date(2020, 6, 1))
    for forbidden in ("to_interval", "as_interval", "valid_to", "end_openness", "extend"):
        assert not hasattr(observation, forbidden), (
            f"Observation grew `{forbidden}` — a path from a roster snapshot to a tenure."
        )


@given(_DATES, _DATES)
def test_an_observation_covers_only_its_own_date(observed: date, other: date) -> None:
    expected = Containment.YES if other == observed else Containment.NO
    assert Observation(observed).contains(other) is expected


# ──────────────────────────────────────────────────────────────────────────────
# Unknown time
# ──────────────────────────────────────────────────────────────────────────────


@given(_DATES)
def test_unknown_time_is_never_a_definite_no(day: date) -> None:
    """`NO` would claim the fact definitely did not hold, which unresolved dates
    cannot establish. "Absence of a record is never evidence of absence" as a type.
    """
    assert UnknownTime().contains(day) is Containment.UNKNOWN


@given(_DATES)
def test_unknown_time_never_supports_a_current_tenure(day: date) -> None:
    """SPEC §6.1: "not automatically eligible for current-tenure inference"."""
    assert UnknownTime().supports_current_tenure(day) is False


def test_the_union_is_closed_at_three_forms() -> None:
    """SPEC §6.1 admits exactly three. A fourth would need a spec change, and the
    `kind` discriminators are what the database CHECK is generated from.
    """
    assert {DatedInterval.kind, Observation.kind, UnknownTime.kind} == set(TemporalKind)


# ──────────────────────────────────────────────────────────────────────────────
# Intersection — the shared precondition for every tenure-dependent derivation
# ──────────────────────────────────────────────────────────────────────────────


@given(_intervals(), _intervals(), _DATES)
def test_intersection_never_invents_coverage(
    left: DatedInterval, right: DatedInterval, day: date
) -> None:
    """**THE soundness property.** If the overlap definitely covers a day, both inputs do.

    This is what stops a derivation inventing a fact. Without it, the `HEADS` rule
    could conclude someone headed a department on a day neither their occupancy nor
    the seat's leadership covered — and because the conclusion carries its premises,
    the explanation would look sound.
    """
    overlap = intersect(left, right)
    assume(overlap is not None)
    assert overlap is not None
    if overlap.contains(day) is Containment.YES:
        assert left.contains(day) is Containment.YES
        assert right.contains(day) is Containment.YES


@given(_intervals(), _intervals(), _DATES)
def test_intersection_never_invents_currency(
    left: DatedInterval, right: DatedInterval, as_of: date
) -> None:
    """The same property for currency, which is the one that reaches a published page.

    A derived interval may support a current tenure only if every interval it came
    from does. The conservative degradations in `intersect` exist to keep this true in
    the awkward cases rather than in the easy ones.
    """
    overlap = intersect(left, right)
    assume(overlap is not None)
    assert overlap is not None
    if overlap.supports_current_tenure(as_of):
        assert left.supports_current_tenure(as_of)
        assert right.supports_current_tenure(as_of)


@given(_intervals(), _intervals())
def test_intersection_is_commutative(left: DatedInterval, right: DatedInterval) -> None:
    """Order must not matter. A rule that reads premises in registry order would
    otherwise produce a different fact than one reading them in insertion order, and
    the difference would only show up as an irreproducible rebuild.
    """
    assert intersect(left, right) == intersect(right, left)


@given(_intervals(start_known=True), _intervals(start_known=True))
def test_intersection_starts_no_earlier_than_both(
    left: DatedInterval, right: DatedInterval
) -> None:
    overlap = intersect(left, right)
    assume(overlap is not None)
    assert overlap is not None
    assert overlap.valid_from == max(left.valid_from, right.valid_from)  # type: ignore[type-var]


def test_two_dated_intervals_intersect_exactly() -> None:
    """The easy case, pinned: no openness anywhere, so no degradation."""
    overlap = intersect(
        DatedInterval(date(2017, 1, 20), date(2021, 1, 20)),
        DatedInterval(date(2019, 1, 1), date(2025, 1, 1)),
    )
    assert overlap == DatedInterval(date(2019, 1, 1), date(2021, 1, 20))


def test_continues_intersected_with_a_known_end_takes_the_known_end() -> None:
    """A sitting occupant of a seat whose leadership role ended: the derived fact ends
    when the role did, exactly dated. Nothing degrades, because nothing is unknown.
    """
    overlap = intersect(
        DatedInterval(date(2017, 1, 20), None, EndOpenness.CONTINUES),
        DatedInterval(date(2015, 1, 1), date(2020, 1, 1)),
    )
    assert overlap == DatedInterval(date(2017, 1, 20), date(2020, 1, 1))


def test_an_unknown_end_against_a_known_one_becomes_ended_undatable() -> None:
    """The subtle row of `intersect`'s table, and the reason it is written down.

    One side provably ended, so the overlap did too — but the date cannot be named,
    because the unknown side may have ended first. `ENDED_DATE_UNRECORDED` is exactly
    that state: more informative than `END_UNKNOWN`, and still unable to support a
    current tenure. Keeping the known date would assert the fact ran until then, which
    the unknown side cannot support.
    """
    overlap = intersect(
        DatedInterval(date(2017, 1, 20), None, EndOpenness.END_UNKNOWN),
        DatedInterval(date(2015, 1, 1), date(2020, 1, 1)),
    )
    assert overlap == DatedInterval(date(2017, 1, 20), None, EndOpenness.ENDED_DATE_UNRECORDED)
    assert overlap.supports_current_tenure(date(2018, 1, 1)) is False


def test_the_known_imprecision_is_conservative_and_visible() -> None:
    """A DOCUMENTED LIMITATION, asserted so it cannot change direction unnoticed.

    In the case above we know the overlap ended **by 2020-01-01** — one side says so —
    but `ENDED_DATE_UNRECORDED` has no date field, so that upper bound is discarded.
    The result reports `UNKNOWN` for 2025 where the left input reports a definite `NO`.

    This loses information. It does NOT over-claim: the result is strictly less able
    to support a published fact than the truth warrants, which is the safe direction.
    Representing "ended no later than D" needs a fourth end state and a change to
    ADR-0009's three-valued enum — tracked, not smuggled in here.

    This test exists to fail if someone "fixes" the imprecision by keeping the date,
    because keeping it asserts the fact ran until then.
    """
    overlap = intersect(
        DatedInterval(date(2017, 1, 20), None, EndOpenness.END_UNKNOWN),
        DatedInterval(date(2015, 1, 1), date(2020, 1, 1)),
    )
    assert overlap is not None
    assert overlap.valid_to is None, (
        "The known upper bound is deliberately discarded. Restoring it as `valid_to` "
        "would assert the derived fact ran until that date, which the END_UNKNOWN side "
        "cannot support. See gov_os-m2y.2's note on the fourth end state."
    )
    assert overlap.contains(date(2025, 1, 1)) is Containment.UNKNOWN


def test_non_overlapping_intervals_produce_nothing() -> None:
    assert (
        intersect(
            DatedInterval(date(2017, 1, 1), date(2018, 1, 1)),
            DatedInterval(date(2019, 1, 1), date(2020, 1, 1)),
        )
        is None
    )


def test_abutting_intervals_do_not_overlap() -> None:
    """Half-open again: one ends where the next begins, and they share no day."""
    assert (
        intersect(
            DatedInterval(date(2017, 1, 1), date(2020, 1, 1)),
            DatedInterval(date(2020, 1, 1), date(2021, 1, 1)),
        )
        is None
    )


def test_an_unknown_start_propagates_through_intersection() -> None:
    """Without an established beginning there is nothing to be inside of, so the
    overlap cannot have one either — and the result cannot be current.
    """
    overlap = intersect(
        DatedInterval(None, date(2020, 1, 1), None, StartOpenness.START_CONTINGENT),
        DatedInterval(date(2015, 1, 1), None, EndOpenness.CONTINUES),
    )
    assert overlap is not None
    assert overlap.valid_from is None
    assert overlap.start_openness is StartOpenness.START_CONTINGENT
    assert overlap.supports_current_tenure(date(2018, 1, 1)) is False
