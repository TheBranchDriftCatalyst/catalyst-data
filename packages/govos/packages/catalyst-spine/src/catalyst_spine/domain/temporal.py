"""Temporal extents — SPEC §6, and ADR-0009's openness discriminators.

SPEC §6.1 admits exactly three forms and this module admits exactly three types.
The point of making them separate TYPES rather than one struct with nullable fields
is that the conflations the spec warns about then have no representation:

    "A roster observation can establish 'reported occupant as of this observation.'
    It cannot establish the legal appointment date or the beginning of the person's
    tenure."  — SPEC §6.1

`Observation` has no end, no `to_interval()`, and no path to one. Turning a roster
snapshot into a tenure therefore requires writing a new `DatedInterval` by hand with
dates from somewhere, which is a reviewable act rather than an accident.

THE OPENNESS PRINCIPLE, from ADR-0009, stated once and applied twice here:

    When a value can be absent, the absence carries its own discriminator saying
    WHY. A nullable field collapses distinct epistemic states into one, and a rule
    reading it then has to either guess or fabricate.

So `valid_to IS NULL` is never the whole story. The four end states are:

| `valid_to` | `end_openness`            | Means                              | Current? |
|------------|---------------------------|------------------------------------|----------|
| a date     | `None`                    | ended, on a known date             | if future |
| `None`     | `CONTINUES`               | still in effect                    | **yes**  |
| `None`     | `END_UNKNOWN`             | we have not established whether it ended | **no** |
| `None`     | `ENDED_DATE_UNRECORDED`   | it ended; the date is unrecorded    | **no**   |

`END_UNKNOWN` not supporting a current tenure is "unknown is not vacancy" inverted,
and it is the single most consequential line in this module: with a bare nullable
`valid_to`, the convenient reading of "no end date" is "still serving", which
publishes a current officeholder on the strength of nobody having looked.

Everything here is `datetime.date`, never `datetime`. SPEC §6.1: "A date must not be
fabricated into an exact midnight timestamp." There is no timezone in this module
because there is no instant in this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from catalyst_spine.domain.enums import EndOpenness, StartOpenness, TemporalKind

#: Beyond this, a date is a sentinel rather than a claim about the world.
#:
#: ADR-0009 asks for "a guard test on `@> DATE '9999-12-31'` so the open-interval
#: trap cannot silently return." The trap: PostgreSQL's `daterange(x, NULL)` is
#: unbounded above, so `@> DATE '9999-12-31'` is TRUE — which means a "is this
#: current?" check written as a containment test against a far-future date silently
#: answers yes for every open interval, including the `END_UNKNOWN` ones that must
#: never support a current tenure.
#:
#: `contains()` RAISES past this bound rather than answering, so the trap becomes a
#: loud failure at the one call site that would have been wrong. Use
#: `supports_current_tenure()` to ask whether something is current; it reads
#: `end_openness` and cannot be fooled by unboundedness.
MAX_QUERYABLE_DATE = date(2200, 1, 1)


class Containment(StrEnum):
    """Whether an extent covers a day: THREE-valued, and that is the whole point.

    A boolean `contains()` was the first version of this and it was wrong in exactly
    the way ADR-0009 warns about. For an interval whose end is `END_UNKNOWN`, a day
    after the start is not covered and not uncovered — it is UNDETERMINED, and a
    boolean has to pick one. Picking `True` publishes a tenure nobody established;
    picking `False` erases one that may be real.

    So the collapse the openness discriminators prevent in STORAGE was being
    reintroduced by the query. Found while writing the intersection property test:
    `intersect` can produce an `ENDED_DATE_UNRECORDED` result that a boolean
    `contains()` reported as covering days NEITHER input covered.

    Only `YES` may support a published fact. `UNKNOWN` belongs in a review queue.
    """

    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class TemporalError(ValueError):
    """An invalid temporal extent. Raised at construction, never deferred."""


@dataclass(frozen=True, slots=True)
class DatedInterval:
    """SPEC §6.1 form 1: half-open `[valid_from, valid_to)` with civil dates.

    HALF-OPEN is not a detail. Two tenures where one ends the day the next begins
    must not both contain the transition date, or a cardinality-1 seat shows two
    substantive occupants for one day and the exclusivity check (ADR-0016 §3) fires
    on every ordinary succession. `valid_to` is the first day NOT covered.

    "An unknown end is open, not proven perpetual" — SPEC §6.1.
    """

    valid_from: date | None
    valid_to: date | None = None
    end_openness: EndOpenness | None = None
    start_openness: StartOpenness | None = None

    kind = TemporalKind.DATED_INTERVAL

    def __post_init__(self) -> None:
        # ADR-0009: "a CHECK tying it to `valid_to` nullability". The biconditional is
        # the whole content of the pattern — an openness value alongside a known date
        # is a contradiction, and a missing date with no openness is the collapsed
        # nullable field this exists to prevent.
        if (self.valid_to is None) != (self.end_openness is not None):
            raise TemporalError(
                "end_openness must be set exactly when valid_to is absent. "
                f"Got valid_to={self.valid_to!r}, end_openness={self.end_openness!r}. "
                "An absent end without a reason is the collapsed nullable field "
                "ADR-0009 exists to prevent; a reason alongside a known date is a "
                "contradiction."
            )
        if (self.valid_from is None) != (self.start_openness is not None):
            raise TemporalError(
                "start_openness must be set exactly when valid_from is absent. "
                f"Got valid_from={self.valid_from!r}, start_openness={self.start_openness!r}."
            )
        # ADR-0009: CHECK (valid_to IS NULL OR valid_to >= valid_from)
        # STRICTLY greater, matching SQL:2011. The standard's own editors: "For a given row,
        # the period end time must be greater than its period start time; in fact, declaring
        # a period definition in a table implies a table constraint that enforces this
        # property" (Kulkarni & Michels, SIGMOD Record 41(3)).
        #
        # An empty interval `[d, d)` is a fact that was never in effect at any moment, which
        # is not a representable institutional state — not "served for zero days" but
        # "nothing happened". The honest encoding of "served only on day d" is `[d, d+1)`.
        # The database CHECK previously admitted it (`>=`), so this closes both halves.
        if self.valid_from is not None and self.valid_to is not None:
            # TWO distinct messages for two distinct mistakes. An inverted interval is a
            # transposition; an empty one is a misunderstanding of the half-open bound. One
            # shared message made the second read like the first and cost a reader the hint
            # that actually helps.
            if self.valid_to < self.valid_from:
                raise TemporalError(
                    f"valid_to {self.valid_to} precedes valid_from {self.valid_from}"
                )
            if self.valid_to == self.valid_from:
                raise TemporalError(
                    f"[{self.valid_from}, {self.valid_to}) is empty — a fact that held at no "
                    f"moment. To record a single day, end it on the FOLLOWING day: the upper "
                    f"bound is exclusive."
                )
        for bound in (self.valid_from, self.valid_to):
            if bound is not None and bound >= MAX_QUERYABLE_DATE:
                raise TemporalError(
                    f"{bound} is a sentinel, not a date. An open end is expressed by "
                    f"valid_to=None plus an end_openness, never by a far-future date — "
                    f"a sentinel makes every containment test silently say 'current'."
                )

    # ── Queries ───────────────────────────────────────────────────────────────

    def contains(self, day: date) -> Containment:
        """Whether `day` falls in `[valid_from, valid_to)` — three-valued.

        `NO` is returned only where the answer is DEFINITE: before a known start, or
        at/after a known end. Everything else an open bound leaves undetermined comes
        back `UNKNOWN`, because `END_UNKNOWN` and `ENDED_DATE_UNRECORDED` both mean
        "we cannot say", and saying `YES` for them is how an unestablished tenure gets
        published.

        Raises past `MAX_QUERYABLE_DATE`: ADR-0009's open-interval trap. PostgreSQL's
        `daterange(x, NULL) @> DATE '9999-12-31'` is TRUE, so a currency check written
        as containment against a far-future date silently says yes for every open
        interval. Asking the question at all is the bug, so it fails loudly here.
        """
        if day >= MAX_QUERYABLE_DATE:
            raise TemporalError(
                f"{day} is past MAX_QUERYABLE_DATE. Containment against a far-future "
                f"date is how the open-interval trap reads as 'current' (ADR-0009). "
                f"Ask supports_current_tenure() with a real effective date instead."
            )
        # Definite NOs first, so a known end still rules out a day even when the start
        # is unestablished.
        if self.valid_to is not None and day >= self.valid_to:
            return Containment.NO
        if self.valid_from is not None and day < self.valid_from:
            return Containment.NO
        if self.valid_from is None:
            return Containment.UNKNOWN  # no established beginning to be inside of
        if self.valid_to is not None:
            return Containment.YES  # inside a fully dated interval
        if self.end_openness is EndOpenness.CONTINUES:
            return Containment.YES
        return Containment.UNKNOWN  # END_UNKNOWN or ENDED_DATE_UNRECORDED

    def supports_current_tenure(self, as_of: date) -> bool:
        """Whether this interval can support a CURRENT published tenure at `as_of`.

        The ADR-0009 rule, and the reason `end_openness` exists at all:

        - a known `valid_to` in the future, and `as_of` inside → yes
        - `CONTINUES` and `as_of` at or after the start → yes
        - `END_UNKNOWN` → **NO**, whatever the dates say
        - `ENDED_DATE_UNRECORDED` → NO; it ended
        - an unknown START → NO; there is no established beginning to serve from

        SPEC §6.3 requires `as_of` to be a server-captured effective date rather than
        a stored `is_current` bit, "which becomes wrong when a date boundary passes".
        This module is pure, so the caller supplies it; nothing here reads a clock.
        """
        # ── THREE MUTUALLY-PROPPING GUARDS. DELETE NONE OF THEM. ────────────────
        #
        # (1) `valid_from is None`                  (2) the end_openness check below
        # (3) `is Containment.YES`, NOT `is not Containment.NO`
        #
        # Each is INDIVIDUALLY redundant, because `contains()` already returns UNKNOWN
        # for the shapes they exclude — so removing any ONE changes no behaviour at all,
        # and a reviewer tidying up will find it passes every test. That is the trap.
        #
        # Removing any TWO reintroduces the failure this module exists to prevent.
        # Enumerated over all 25 representable interval shapes × 16 dates:
        #
        #   (1) alone        no divergence       (2) alone        no divergence
        #   (3) alone        no divergence       (1)+(2)          no divergence
        #   (2)+(3)         44 cases diverge  →  END_UNKNOWN BECOMES CURRENT
        #   (1)+(3)        114 cases diverge  →  an unestablished start becomes current
        #   (1)+(2)+(3)    254 cases diverge
        #
        # The composite behaviour IS pinned: (2)+(3) fails
        # test_end_unknown_never_supports_a_current_tenure and (1)+(3) fails
        # test_an_unestablished_start_never_supports_a_current_tenure. So the tests will
        # stop you — but only after you have deleted the second line, and the comment
        # that previously sat here named only one of the three redundancies, which would
        # have read as permission to remove the other two.
        if self.valid_from is None:
            return False
        if self.end_openness in (EndOpenness.END_UNKNOWN, EndOpenness.ENDED_DATE_UNRECORDED):
            return False
        return self.contains(as_of) is Containment.YES

    @property
    def is_open_ended(self) -> bool:
        """Whether the end is absent for any reason. Deliberately NOT "is current"."""
        return self.valid_to is None


@dataclass(frozen=True, slots=True)
class Observation:
    """SPEC §6.1 form 2: a dated snapshot. "A leadership page observed on a date."

    There is no end field, no duration, and no conversion to `DatedInterval`. That
    absence is the design: SPEC §6.1 says a roster observation "cannot establish the
    legal appointment date or the beginning of the person's tenure", and ADR-0014
    found the concrete cost of ignoring that — the Clerk's own feed was missing 11
    subcommittee seats for three named representatives, so treating roster presence
    and absence as arrival and departure would have been wrong about real people.
    """

    observed_on: date

    kind = TemporalKind.OBSERVED_ON

    def __post_init__(self) -> None:
        if self.observed_on >= MAX_QUERYABLE_DATE:
            raise TemporalError(f"{self.observed_on} is a sentinel, not an observation date")

    def contains(self, day: date) -> Containment:
        """`YES` on the observation date, `NO` on every other — never `UNKNOWN`.

        The extent IS one day, so this is definite rather than undetermined. The
        temptation is `UNKNOWN` off-date, on the reasoning that the fact might have
        held then too — but that would make every observation a maybe-forever claim
        and put the whole roster corpus into every effective-date query as a "maybe".
        What the observation asserts is bounded to its date; what happened on other
        days is a question for a different assertion, not a weaker answer from this one.
        """
        return Containment.YES if day == self.observed_on else Containment.NO

    def supports_current_tenure(self, as_of: date) -> bool:
        """Always False. An observation is not a tenure, on its own date or any other.

        This is the method that would be tempting to make `as_of == observed_on`.
        It is not: "the page listed them today" does not establish that they hold the
        office, only that the page said so. Currency comes from an accepted interval.
        """
        return False


@dataclass(frozen=True, slots=True)
class UnknownTime:
    """SPEC §6.1 form 3: unresolved dates, retained for review.

    "Not automatically eligible for current-tenure inference." Storable and
    inspectable; it can never feed a derivation that needs an interval.
    """

    kind = TemporalKind.UNKNOWN

    def contains(self, day: date) -> Containment:  # noqa: ARG002 - the union's signature
        """Always `UNKNOWN`, never `NO`.

        `NO` would claim the fact definitely did not hold, which unresolved dates
        cannot establish. This is "absence of a record is never evidence of absence"
        at the type level.
        """
        return Containment.UNKNOWN

    def supports_current_tenure(self, as_of: date) -> bool:  # noqa: ARG002
        return False


#: The discriminated union SPEC §5.2 asks for. Closed: three forms, no fourth.
TemporalExtent = DatedInterval | Observation | UnknownTime


# ──────────────────────────────────────────────────────────────────────────────
# Intersection — the shared precondition for every tenure-dependent derivation
# ──────────────────────────────────────────────────────────────────────────────


def intersect(left: DatedInterval, right: DatedInterval) -> DatedInterval | None:
    """The overlap of two intervals, or None if they do not overlap.

    ADR-0009 found this to be the shared precondition rather than one rule's
    awkwardness: both the `HEADS` rule (an occupied seat that leads an organisation)
    and seat succession need it, and "expect more of them". Pushing the arithmetic
    here is what lets the rule layer stay purely relational.

    **The openness result is deliberately conservative.** Where precision would
    require a claim we cannot support, the result degrades to a weaker end state —
    which can only ever make a derived fact LESS able to support a current tenure,
    never more. Getting that direction wrong is how a derivation fabricates a sitting
    officeholder, so the table below errs one way on purpose:

    | left end        | right end        | result end                        |
    |-----------------|------------------|-----------------------------------|
    | known           | known            | `min`, exact                      |
    | known           | `CONTINUES`      | the known date, exact             |
    | `CONTINUES`     | `CONTINUES`      | `CONTINUES`                       |
    | `END_UNKNOWN`   | `CONTINUES`      | `END_UNKNOWN`                     |
    | `END_UNKNOWN`   | known            | `ENDED_DATE_UNRECORDED`           |
    | `ENDED_*`       | anything         | `ENDED_DATE_UNRECORDED`           |

    The two rows worth reading twice:

    `END_UNKNOWN` ∩ known — the result *did* end, because one side provably did, but
    we cannot name the date, because the other side may have ended first. "Ended,
    date unrecorded" is exactly that state, and it is MORE informative than
    `END_UNKNOWN` while still refusing to support a current tenure. Keeping the known
    date would assert the fact ran until then, which the unknown side cannot support.

    An unknown START on either side makes the result's start unknown. There is no
    "conservative" option there: without a beginning, nothing can be published as
    current, which `supports_current_tenure` already enforces.
    """
    # Start: the later beginning. An unknown start on either side propagates, because
    # the overlap cannot begin before a beginning we have not established.
    start: date | None
    start_openness: StartOpenness | None
    if left.valid_from is None or right.valid_from is None:
        start = None
        reasons = {o for o in (left.start_openness, right.start_openness) if o is not None}
        # ONE reason survives only if it is the only one. Two DIFFERENT reasons for an
        # absent start do not compose into either of them: a contingent statutory date
        # and an unobserved roster start are different constraints, and we do not know
        # which binds. `START_UNKNOWN` is the honest join — and it is order-independent,
        # which an `or`-chain is not. (Found by hypothesis: the first version returned
        # whichever reason was passed first, so `intersect(a, b) != intersect(b, a)`.)
        start_openness = reasons.pop() if len(reasons) == 1 else StartOpenness.START_UNKNOWN
    else:
        start = max(left.valid_from, right.valid_from)
        start_openness = None

    ends = [e for e in (left.valid_to, right.valid_to) if e is not None]
    opennesses = [o for o in (left.end_openness, right.end_openness) if o is not None]

    # ── DISJOINTNESS IS DECIDED BEFORE THE OPENNESS LADDER, AND MUST BE ──────────
    #
    # This guard was originally at the BOTTOM, after the ladder below had already
    # replaced a known end with None. That ordering made `intersect` UNSOUND, not
    # merely imprecise:
    #
    #   C = [2010-01-01, 2015-01-01)                      definitely over by 2015
    #   D = [2020-01-01, None, END_UNKNOWN)                definitely begins 2020
    #   intersect(C, D) -> [2020-01-01, None, ENDED_DATE_UNRECORDED)   WRONG
    #
    # Those two are provably disjoint — `C.contains(2020-06-01)` is a definite NO and
    # `D.contains(2012-01-01)` is a definite NO — yet the result claimed coverage from
    # 2020 onward, inside which C certainly did not hold. The bottom guard could not
    # fire because it requires both bounds known, and the ladder had just nulled the
    # end it needed. The conservative degradation destroyed the very information the
    # emptiness test depends on.
    #
    # Neither soundness property test could catch it: both `assume(overlap is not
    # None)` and then check only `if overlap.contains(day) is YES`, and the degraded
    # result answers UNKNOWN for every day — so the implication held vacuously. A
    # fabricated interval passed a test named "never invents coverage".
    #
    # Deciding emptiness from the KNOWN bounds first is correct in general: if the
    # latest established start is at or after the earliest established end, the
    # overlap is empty whatever either side's openness says, because an open end can
    # only make an interval LONGER and an open start only makes it start LATER-or-
    # unknown — neither can rescue an overlap the known bounds already exclude.
    known_starts = [s for s in (left.valid_from, right.valid_from) if s is not None]
    if known_starts and ends and max(known_starts) >= min(ends):
        return None

    end: date | None
    end_openness: EndOpenness | None

    if EndOpenness.ENDED_DATE_UNRECORDED in opennesses:
        # One side provably ended at an unknown date, so the overlap did too and no
        # date can be named — even if the other side has one, since the unrecorded
        # end may precede it.
        end, end_openness = None, EndOpenness.ENDED_DATE_UNRECORDED
    elif EndOpenness.END_UNKNOWN in opennesses and ends:
        # One side provably ended; the other may have ended earlier. Ended, undatable.
        end, end_openness = None, EndOpenness.ENDED_DATE_UNRECORDED
    elif EndOpenness.END_UNKNOWN in opennesses:
        end, end_openness = None, EndOpenness.END_UNKNOWN
    elif ends:
        end, end_openness = min(ends), None
    else:
        end, end_openness = None, EndOpenness.CONTINUES

    # Empty overlap. Half-open, so `start == end` is empty rather than one day.
    if start is not None and end is not None and start >= end:
        return None

    return DatedInterval(
        valid_from=start,
        valid_to=end,
        end_openness=end_openness,
        start_openness=start_openness,
    )
