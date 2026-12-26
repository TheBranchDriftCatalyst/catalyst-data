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

import itertools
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
        # min_value=1: a zero-length interval is now refused at construction, matching
        # SQL:2011's strict inequality. Generating one would make every property test fail
        # on an input the domain cannot represent.
        span = draw(st.integers(min_value=1, max_value=100_000))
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
def test_a_zero_length_interval_is_refused(day: date) -> None:
    """`[d, d)` is refused at construction, matching SQL:2011's strict inequality.

    The standard's editors: "the period end time must be greater than its period start
    time; in fact, declaring a period definition in a table implies a table constraint that
    enforces this property" (Kulkarni & Michels, SIGMOD Record 41(3)).

    An earlier version of this test ASSERTED the empty interval was constructible and merely
    covered nothing, on the reasoning that it made same-day succession expressible. That was
    wrong: succession is `[2017, 2021-01-20)` then `[2021-01-20, …)` — neither interval is
    empty, and the half-open bound already does the work. An empty interval is not "served
    for zero days", it is "nothing happened", and a fact that held at no moment has no
    business in an institutional record.
    """
    with pytest.raises(TemporalError, match="is empty"):
        DatedInterval(day, day)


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


def test_an_unestablished_start_is_undetermined_not_a_definite_no() -> None:
    """The three-valued answer applies to the START bound too, and only here.

    `NO` from `contains()` is a CLAIM: the fact provably did not hold that day. An
    interval whose beginning was never established cannot support that claim about a
    day before its end — "absence of a record is never evidence of absence"
    (SESSION_STATUS.md gotcha 7) binds the start bound exactly as it binds the end.

    FOUND BY MUTATION: flipping this branch to `Containment.NO` broke no test. Every
    `UNKNOWN` assertion in this file was about an open END; the open-START half of
    `Containment.UNKNOWN`'s reason for existing was unguarded. The consequence is
    quiet and in the wrong direction — a definite `NO` lets an effective-date query
    DROP rows it should be holding for review, so the failure looks like a clean
    result set rather than like missing data.
    """
    open_start = DatedInterval(None, date(2020, 1, 1), None, StartOpenness.START_CONTINGENT)

    # Before the known end: undetermined. There is no beginning to be outside of.
    assert open_start.contains(date(2019, 6, 1)) is Containment.UNKNOWN
    # At and after the known end: a DEFINITE no, because that bound IS established.
    assert open_start.contains(date(2020, 1, 1)) is Containment.NO
    assert open_start.contains(date(2021, 1, 1)) is Containment.NO

    # With neither bound dated, nothing is ever definite — and nothing is current.
    wholly_open = DatedInterval(None, None, EndOpenness.CONTINUES, StartOpenness.START_UNKNOWN)
    assert wholly_open.contains(date(2019, 6, 1)) is Containment.UNKNOWN
    assert wholly_open.supports_current_tenure(date(2019, 6, 1)) is False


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


def test_the_queryable_bound_is_pinned_to_a_literal_date() -> None:
    """Where the sentinel boundary actually sits, asserted against something that
    does not move with it.

    FOUND BY MUTATION: the parametrised test above feeds `MAX_QUERYABLE_DATE` to
    itself, so it travels with the constant. Pushing the bound out to 2300 broke no
    test — and that is not a cosmetic change: every date from 2200 to 2300 silently
    stops being a refused sentinel and becomes a storable claim about the world,
    which is the exact shape of the open-interval trap ADR-0009 asks for a guard on.

    So the bound is pinned to a literal, and the days either side of it are checked:
    a real date just below must remain storable, or the guard has eaten the republic's
    actual future.
    """
    assert date(2200, 1, 1) == MAX_QUERYABLE_DATE

    just_inside = DatedInterval(date(2020, 1, 1), date(2199, 12, 31))
    assert just_inside.valid_to == date(2199, 12, 31)

    with pytest.raises(TemporalError, match="sentinel"):
        DatedInterval(date(2020, 1, 1), MAX_QUERYABLE_DATE)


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


def test_intersection_refuses_provably_disjoint_intervals() -> None:
    """**A SOUNDNESS REGRESSION.** `intersect` used to INVENT an overlap here.

    `C = [2010-01-01, 2015-01-01)` and `D = [2020-01-01, END_UNKNOWN)` are provably
    disjoint: `C.contains(2020-06-01)` is a definite NO and `D.contains(2012-01-01)` is a
    definite NO. The old implementation returned
    `[2020-01-01, None, ENDED_DATE_UNRECORDED)` — claiming coverage from 2020 onward,
    inside which C certainly did not hold.

    THE CAUSE, which is the general lesson: the emptiness guard sat BELOW the openness
    ladder, and the ladder had already replaced C's known `2015` end with None. The
    guard requires both bounds known, so it could not fire. **The conservative
    degradation destroyed the exact information the emptiness test depended on.**

    THE REASON NO TEST CAUGHT IT: both soundness properties `assume(overlap is not
    None)` and then check only `if overlap.contains(day) is YES`. The degraded result
    answers UNKNOWN for every day, so the implication held VACUOUSLY — a fabricated
    interval passed a test named "never invents coverage". Found by an adversarial
    review, not by the property tests.
    """
    c = DatedInterval(date(2010, 1, 1), date(2015, 1, 1))
    d = DatedInterval(date(2020, 1, 1), None, EndOpenness.END_UNKNOWN)

    assert c.contains(date(2020, 6, 1)) is Containment.NO
    assert d.contains(date(2012, 1, 1)) is Containment.NO
    assert intersect(c, d) is None, (
        "The known 2015 end proves disjointness with a 2020 start, whatever the other "
        "side's openness says. An open end can only make an interval LONGER and an open "
        "start only makes it begin later-or-unknown — neither can rescue an overlap the "
        "known bounds already exclude."
    )
    assert intersect(d, c) is None, "and it must hold in both argument orders"


def test_abutting_at_the_known_bound_is_disjoint_even_with_an_open_end() -> None:
    """The BOUNDARY of the disjointness guard: known start == known end, open end in play.

    FOUND BY MUTATION: weakening the guard's `>=` to `>` passed the entire suite.
    `test_intersection_refuses_provably_disjoint_intervals` uses a five-year gap, so the
    strict comparison still caught it; `test_abutting_intervals_do_not_overlap` uses two
    fully dated intervals, which the second (start >= end) guard downstream rescues. The
    one shape only the FIRST guard's `>=` can refuse is abutment where one side's end is
    open: the openness ladder nulls the known end before the second guard runs, so a
    one-character change fabricated `[2015-01-01, None, ENDED_DATE_UNRECORDED)` out of
    two intervals that provably share no day — and both soundness properties held
    vacuously, because the fabricated interval answers UNKNOWN everywhere.

    Half-open `[)` is what makes this abutment DISJOINT rather than undetermined: the
    dated side's last covered day is 2014-12-31, and the open side cannot begin earlier
    than its established start. Every ordinary succession produces exactly this pair, so
    getting it wrong would manufacture a phantom "possible overlap" review item per
    handover.
    """
    dated = DatedInterval(date(2010, 1, 1), date(2015, 1, 1))
    for openness in EndOpenness:
        open_ended = DatedInterval(date(2015, 1, 1), None, openness)
        assert intersect(dated, open_ended) is None, (
            f"[2010,2015) abutting [2015, {openness}) fabricated an overlap"
        )
        assert intersect(open_ended, dated) is None, "and in the other argument order"


def test_an_unknown_start_cannot_rescue_a_disjoint_overlap_either() -> None:
    """The mirror case. The guard reads KNOWN bounds, so it covers both sides."""
    early = DatedInterval(None, date(2015, 1, 1), None, StartOpenness.START_UNKNOWN)
    late = DatedInterval(date(2020, 1, 1), None, EndOpenness.CONTINUES)
    assert intersect(early, late) is None
    assert intersect(late, early) is None


def test_an_unrecorded_end_does_not_make_an_overlap_disjoint() -> None:
    """The boundary of the fix, and it is NOT a bug — it is honest uncertainty.

    `A = [2010-01-01, ENDED_DATE_UNRECORDED)` ended, but the date is unrecorded, so it
    might have ended in 2011 or in 2050. Disjointness with `[2020-01-01, 2021-01-01)` is
    therefore NOT provable, and the overlap must be reported as possible-but-undetermined
    rather than refused.

    This test exists because the fix above could easily be over-applied into "any
    openness means refuse", which would silently drop every genuinely possible overlap
    involving an unrecorded end — and those are common: almost every historical tenure
    the sources describe without a departure date.
    """
    a = DatedInterval(date(2010, 1, 1), None, EndOpenness.ENDED_DATE_UNRECORDED)
    b = DatedInterval(date(2020, 1, 1), date(2021, 1, 1))
    overlap = intersect(a, b)

    assert overlap is not None, "a possible overlap must not be refused"
    assert overlap.valid_from == date(2020, 1, 1)
    assert overlap.contains(date(2020, 6, 1)) is Containment.UNKNOWN, (
        "undetermined, not YES — the soundness property still holds"
    )
    assert overlap.supports_current_tenure(date(2020, 6, 1)) is False


@given(_intervals(), _intervals(), _DATES)
def test_a_definite_no_on_either_side_is_never_a_definite_yes_in_the_overlap(
    left: DatedInterval, right: DatedInterval, day: date
) -> None:
    """The soundness property restated so it is NOT vacuous on degraded results.

    The two original properties guard the YES direction and are satisfied trivially by a
    result that answers UNKNOWN everywhere — which is how the disjointness bug survived.
    This states the contrapositive over the inputs instead: if EITHER input definitely
    excludes a day, the overlap must not definitely include it.

    It deliberately does NOT assert the overlap says NO. That stronger property does not
    hold, and the gap is tracked as gov_os-1qq: when one side's end is unknown, the
    result loses the other side's known upper bound and answers UNKNOWN where a definite
    NO was available. That is a loss of DEFINITENESS, not of soundness.
    """
    overlap = intersect(left, right)
    assume(overlap is not None)
    assert overlap is not None
    if left.contains(day) is Containment.NO or right.contains(day) is Containment.NO:
        assert overlap.contains(day) is not Containment.YES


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


def test_two_continuing_intervals_still_continue() -> None:
    """The row of `intersect`'s table that lets a derived fact be CURRENT at all.

    `CONTINUES` ∩ `CONTINUES` → `CONTINUES`. Every other row in that table degrades
    to an end state that cannot support a current tenure, so this is the only path by
    which SPEC §7.1 R2 can ever publish a sitting department head.

    FOUND BY MUTATION: changing this branch to `END_UNKNOWN` broke no test. The two
    soundness properties above only constrain the direction that FABRICATES currency —
    "if the overlap is current, both inputs were" — and a derivation that can never be
    current satisfies that trivially. A guard against over-claiming is half a guard;
    without this one, `HEADS` would quietly never be publishable and the "who runs this
    department today" screen (ADR-0007) would read as missing data rather than as a bug.
    """
    overlap = intersect(
        DatedInterval(date(2017, 1, 20), None, EndOpenness.CONTINUES),
        DatedInterval(date(2021, 1, 20), None, EndOpenness.CONTINUES),
    )
    assert overlap == DatedInterval(date(2021, 1, 20), None, EndOpenness.CONTINUES)
    assert overlap is not None
    assert overlap.contains(date(2026, 1, 1)) is Containment.YES
    assert overlap.supports_current_tenure(date(2026, 1, 1)) is True


def test_an_already_ended_side_stays_ended_rather_than_unknown() -> None:
    """`ENDED_DATE_UNRECORDED` ∩ anything → `ENDED_DATE_UNRECORDED`, never `END_UNKNOWN`.

    Both refuse a current tenure, so the two are interchangeable as far as the currency
    property can see — which is why nothing noticed when this branch was mutated to
    `END_UNKNOWN`. They are not interchangeable. "It ended; we cannot date it" is a
    fact about the world; "we never established whether it ended" is a fact about our
    records. ADR-0009's whole premise is that collapsing those forces the next rule to
    guess, and they do not even route to the same place: an `END_UNKNOWN` row is work
    for whoever goes looking for an end date, an ended one is not.
    """
    against_continuing = intersect(
        DatedInterval(date(2017, 1, 20), None, EndOpenness.ENDED_DATE_UNRECORDED),
        DatedInterval(date(2015, 1, 1), None, EndOpenness.CONTINUES),
    )
    assert against_continuing is not None
    assert against_continuing.end_openness is EndOpenness.ENDED_DATE_UNRECORDED

    # It also wins against the other side's UNKNOWN end: not having looked cannot
    # resurrect a fact one side says is over.
    against_unknown = intersect(
        DatedInterval(date(2017, 1, 20), None, EndOpenness.ENDED_DATE_UNRECORDED),
        DatedInterval(date(2015, 1, 1), None, EndOpenness.END_UNKNOWN),
    )
    assert against_unknown is not None
    assert against_unknown.end_openness is EndOpenness.ENDED_DATE_UNRECORDED


def test_two_different_absent_start_reasons_join_to_start_unknown() -> None:
    """Two DIFFERENT reasons for an absent start do not compose into either of them.

    A statute with a contingent effective date and a roster whose start was never
    observed are different constraints and we do not know which binds, so
    `START_UNKNOWN` is the honest join.

    PINNED SEPARATELY BECAUSE COMMUTATIVITY DOES NOT CATCH IT. `reasons` is a set, and
    set iteration order is a function of the members' hashes rather than of insertion
    order — so `next(iter(reasons))` is perfectly commutative while being wrong, and
    `test_intersection_is_commutative` passes on it. Verified by mutation: that exact
    rewrite passed every other test in this file. The bug it hides is the one ADR-0009
    names — a rule reading the surviving reason would apply a constraint the other side
    contradicts.
    """
    contingent = DatedInterval(None, date(2020, 1, 1), None, StartOpenness.START_CONTINGENT)
    unobserved = DatedInterval(None, date(2021, 1, 1), None, StartOpenness.STARTED_DATE_UNRECORDED)

    for left, right in ((contingent, unobserved), (unobserved, contingent)):
        overlap = intersect(left, right)
        assert overlap is not None
        assert overlap.start_openness is StartOpenness.START_UNKNOWN, (
            "Keeping either input's reason asserts a constraint the other side does "
            "not support. START_UNKNOWN is the only join both sides agree on."
        )

    # ...and a reason shared by both sides SURVIVES. Without this half the join could
    # be a blanket downgrade, and every absent start would lose its reason on first use.
    same_reason = intersect(
        contingent,
        DatedInterval(None, None, EndOpenness.CONTINUES, StartOpenness.START_CONTINGENT),
    )
    assert same_reason is not None
    assert same_reason.start_openness is StartOpenness.START_CONTINGENT


#: Every end shape `DatedInterval` admits: two dated ends and the three opennesses.
_END_SHAPES: tuple[tuple[date | None, EndOpenness | None], ...] = (
    (date(2020, 1, 1), None),
    (date(2030, 1, 1), None),
    (None, EndOpenness.CONTINUES),
    (None, EndOpenness.END_UNKNOWN),
    (None, EndOpenness.ENDED_DATE_UNRECORDED),
)


def test_intersection_soundness_on_every_end_shape_pair() -> None:
    """The two soundness properties above, run DENSELY rather than by sampling.

    MEASURED, not assumed: with hypothesis's default 100 examples, the
    `if overlap.contains(day) is Containment.YES` body of
    `test_intersection_never_invents_coverage` executes a median of SIX times across
    30 seeded runs (range 2-13). The other ~94 draws build intervals and assert
    nothing. That is not vacuous — it never reached zero — but the headline property
    of this module is defended by about six random probes per run, and which six
    changes every time, so a regression in one corner of the openness table is a coin
    flip rather than a failure.

    So this pins the same two implications over the FULL 5x5 cross product of end
    shapes with deliberately overlapping starts, on days placed before, inside, and
    after every bound. The `exercised` counter is the anti-vacuity guard: if a future
    edit to the probe dates stops producing definitely-covered days, this test says so
    instead of passing while checking nothing.
    """
    earlier_start = date(2015, 1, 1)
    later_start = date(2018, 1, 1)
    probes = (
        date(2014, 1, 1),  # before both starts
        date(2016, 1, 1),  # inside the earlier only
        date(2019, 1, 1),  # inside both
        date(2025, 1, 1),  # past the nearer dated end
        date(2035, 1, 1),  # past both dated ends
    )

    exercised = 0
    for (left_to, left_open), (right_to, right_open) in itertools.product(_END_SHAPES, repeat=2):
        left = DatedInterval(earlier_start, left_to, left_open)
        right = DatedInterval(later_start, right_to, right_open)
        overlap = intersect(left, right)
        if overlap is None:
            continue
        for day in probes:
            if overlap.contains(day) is Containment.YES:
                exercised += 1
                assert left.contains(day) is Containment.YES, (
                    f"{left} ∩ {right} claims to cover {day}, which the left input "
                    f"does not — the derivation invented coverage."
                )
                assert right.contains(day) is Containment.YES
            if overlap.supports_current_tenure(day):
                assert left.supports_current_tenure(day)
                assert right.supports_current_tenure(day)

    assert exercised >= 10, (
        f"only {exercised} (shape pair, day) combinations produced a definitely-covered "
        f"day, so this test asserted almost nothing. Fix the probe dates rather than "
        f"lowering this floor."
    )
