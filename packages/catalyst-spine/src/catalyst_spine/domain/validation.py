"""Structural validation over a set of assertions. Pure, and it REPORTS rather than refuses.

Two rules live here: every referenced Seat must be PLACED, and the predicates the registry
marks acyclic must actually be acyclic.

**NOTHING HERE RAISES.** Both functions return findings, and the caller dispositions them.
That is a decision, not an omission:

    SPEC §11.2 keeps unresolved and deferred items "inspectable" and requires that they
    "not become published edges by default", and ADR-0016 §2 leaves 24 referenced Seats
    `unresolved` because the organic statute establishing each office was never retrieved.

So a violation stores, with the Seat marked `UNRESOLVED` and a ledger disposition. Refusing
the command instead would make the seed unimportable until all 24 statutes are retrieved —
trading 24 honest gaps for zero data, which is the opposite of what the ledger is for.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from catalyst_spine.domain.enums import EntityType, Predicate
from catalyst_spine.domain.predicates import PREDICATES, acyclic_predicates

#: The predicates that PLACE a Seat — that answer "where in the government is this office?"
#:
#: `SEAT_OF` places it inside an Organization. `IN_SCOPE` places it inside an
#: InstitutionalScope. Either satisfies the rule, and that disjunction is the whole
#: correction — see `unplaced_seats` for the Vice President, who has the second and
#: cannot have the first.
PLACEMENT_PREDICATES: frozenset[Predicate] = frozenset({Predicate.SEAT_OF, Predicate.IN_SCOPE})


@dataclass(frozen=True, slots=True)
class AssertionRef:
    """The minimum an assertion contributes to structural validation.

    Deliberately not the ORM row: these rules run at seed `validate` with no database, and
    at command intake inside the locked transaction. One value type keeps both callers
    honest and keeps this module free of I/O.
    """

    subject_id: str
    predicate: Predicate
    object_id: str | None = None


@dataclass(frozen=True, slots=True)
class UnplacedSeat:
    """A Seat that assertions reference but that nothing locates in the government."""

    seat_id: str
    #: Which predicates referenced it, for a ledger row a human can act on. Sorted, so a
    #: finding is reproducible across runs and diffable between them.
    referenced_by: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PredicateCycle:
    """A cycle in a predicate the registry marks acyclic."""

    predicate: Predicate
    #: The cycle, starting and ending at the same id. Rotated to begin at its
    #: lexicographically smallest member so the same cycle reports identically whichever
    #: node the walk happened to enter it from.
    path: tuple[str, ...]


def unplaced_seats(
    assertions: Iterable[AssertionRef],
    entity_types: Mapping[str, EntityType],
) -> tuple[UnplacedSeat, ...]:
    """Every referenced Seat that has neither a `SEAT_OF` nor an `IN_SCOPE`.

    ADR-0016 §2 states the intent: "Every Seat ID referenced by any assertion must have its
    own node proposal, carrying its own evidence and its own ledger row."

    **THIS IS THE CORRECTED FORM OF ADR-0016 §1, WHICH WAS WRONG TWICE.**

    First, §1 requires "the object of `SEAT_OF`", which cannot occur — SPEC §4 types
    `SEAT_OF` as `Seat → Organization`, so a Seat is its SUBJECT, where the rule would be a
    tautology.

    Second and worse, §1 requires a `SEAT_OF` of every Seat that is the subject of `LEADS`.
    **That rejects the Vice President.** Art. I §3 cl. 4 — "The Vice President of the United
    States shall be President of the Senate" — makes the VP's seat the subject of
    `LEADS(→ Senate, presiding_officer)`, while the US Government Manual gives that office
    `ParentId="0"`: no parent organization. A rule whose entire purpose is catching dangling
    seats would have failed seed import on the second-most-prominent office in the federal
    government, and the President is likely worse — "administrative head of the executive
    branch" is not a `LEADS` at all, because a branch is a scope, so the Presidency may have
    neither `SEAT_OF` nor `LEADS`.

    So the rule is PLACEMENT, not ownership: an office must be locatable in the government,
    and "locatable" does not have to mean "inside an organization". That is precisely the
    Government Manual's own data model — a `Category` plus `ParentId="0"`.

    Computed from the registry rather than from a hand-written predicate list, because
    ADR-0016 §1's hand-written list has now been wrong twice, and a list cannot notice a
    predicate added after it was written.
    """
    referenced: dict[str, set[str]] = {}
    placed: set[str] = set()

    for ref in assertions:
        entry = PREDICATES.get(ref.predicate)
        if entry is None:  # pragma: no cover - the registry test makes this unreachable
            continue

        if ref.predicate in PLACEMENT_PREDICATES and _is_seat(
            ref.subject_id, entry.subject_types, entry_types=entity_types
        ):
            placed.add(ref.subject_id)

        for identifier, allowed in (
            (ref.subject_id, entry.subject_types),
            (ref.object_id, entry.object_types),
        ):
            if identifier is None:
                continue
            if _is_seat(identifier, allowed, entry_types=entity_types):
                referenced.setdefault(identifier, set()).add(ref.predicate.value)

    return tuple(
        UnplacedSeat(seat_id=seat_id, referenced_by=tuple(sorted(predicates)))
        for seat_id, predicates in sorted(referenced.items())
        if seat_id not in placed
    )


def _is_seat(
    identifier: str,
    position_types: frozenset[EntityType],
    *,
    entry_types: Mapping[str, EntityType],
) -> bool:
    """Whether this identifier occupies a Seat-capable position AND is in fact a Seat.

    Both halves are needed. The position check alone would treat an Organization appearing
    in `MEMBER_OF`'s `Seat | Organization` subject slot as a Seat; the entity-type check
    alone would miss nothing but would cost a lookup per reference on predicates that can
    never carry one.

    An identifier absent from `entity_types` is NOT treated as a Seat. Absence means the
    entity was not supplied, which is a different finding (a dangling reference) belonging
    to a different rule — inferring "probably a Seat" from a missing row is exactly the
    guess this module exists to avoid.
    """
    if EntityType.SEAT not in position_types:
        return False
    return entry_types.get(identifier) is EntityType.SEAT


def predicate_cycles(assertions: Iterable[AssertionRef]) -> tuple[PredicateCycle, ...]:
    """Cycles in the predicates the registry marks acyclic.

    SPEC §4: "Validate cycles where the specific predicate requires acyclicity—such as
    immediate administrative containment or the taxonomy. **Do not prohibit all cycles in
    the overall graph**; cross-institutional powers need not form a tree."

    That second clause is why this is per-predicate and reads `acyclic_predicates()` rather
    than walking everything: the President nominates to seats in a Senate that consents for
    them, and that cycle is the government working as designed.

    Reports rather than refuses, for the same reason as `unplaced_seats`. A containment
    cycle in source data is a CONFLICT — two sources disagreeing about which body contains
    which — and SPEC §5.5 requires incompatible claims to be kept with their evidence
    rather than resolved by rejecting a write.
    """
    acyclic = acyclic_predicates()
    edges: dict[Predicate, dict[str, set[str]]] = {}
    for ref in assertions:
        if ref.predicate in acyclic and ref.object_id is not None:
            edges.setdefault(ref.predicate, {}).setdefault(ref.subject_id, set()).add(ref.object_id)

    found: list[PredicateCycle] = []
    for predicate, graph in sorted(edges.items()):
        for cycle in _find_cycles(graph):
            found.append(PredicateCycle(predicate=predicate, path=cycle))
    return tuple(found)


def _find_cycles(graph: Mapping[str, set[str]]) -> list[tuple[str, ...]]:
    """Every distinct cycle in a directed graph, as canonically rotated paths.

    Iterative DFS with an explicit stack rather than recursion: a containment chain is
    shallow in practice, but a cyclic one is unbounded, and a recursive walk would hit
    Python's limit and raise rather than report — turning a data finding into a crash.
    """
    seen: set[tuple[str, ...]] = set()
    visited: set[str] = set()

    for start in sorted(graph):
        if start in visited:
            continue
        stack: list[tuple[str, tuple[str, ...]]] = [(start, (start,))]
        while stack:
            node, path = stack.pop()
            visited.add(node)
            for successor in sorted(graph.get(node, ())):
                if successor in path:
                    cycle = path[path.index(successor) :]
                    pivot = cycle.index(min(cycle))
                    canonical = cycle[pivot:] + cycle[:pivot]
                    seen.add((*canonical, canonical[0]))
                    continue
                if len(path) > 512:  # pragma: no cover - a guard, not a path we expect
                    continue
                stack.append((successor, (*path, successor)))
    return sorted(seen)
