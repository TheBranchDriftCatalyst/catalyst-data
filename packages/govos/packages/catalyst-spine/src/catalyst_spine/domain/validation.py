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
from dataclasses import dataclass, field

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

    Deliberately not the ORM row: these rules run at seed `validate` and at command intake
    inside the locked transaction. One value type keeps both callers honest and keeps this
    module free of I/O.
    """

    subject_id: str
    predicate: Predicate
    object_id: str | None = None

    #: The assertion's qualifiers. Needed because containment is SCOPED — see
    #: `predicate_cycles`, which partitions the graph by each predicate's required
    #: qualifiers before walking it.
    qualifiers: Mapping[str, str] = field(default_factory=dict)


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
    #: The partition this cycle was found in — the predicate's required qualifiers and their
    #: values, e.g. `(("scope", "us-federal-administrative"),)`. Empty when the assertions
    #: carried none, which is itself reportable (see `predicate_cycles`).
    partition: tuple[tuple[str, str], ...]
    #: ONE representative cycle, starting and ending at the same id. Rotated to begin at its
    #: lexicographically smallest member so the same cycle reports identically whichever node
    #: the walk happened to enter it from.
    path: tuple[str, ...]
    #: EVERY node in the strongly connected component this cycle belongs to, sorted.
    #:
    #: Reported alongside the path because one SCC can contain many overlapping cycles, and
    #: showing a single path without saying what else is entangled would hide nodes a reviewer
    #: needs. The path is a example; this is the full extent of the problem.
    members: tuple[str, ...] = ()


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
    """Cycles in the predicates the registry marks acyclic, **partitioned by scope**.

    SPEC §4: "Validate cycles where the specific predicate requires acyclicity—such as
    immediate administrative containment or the taxonomy. **Do not prohibit all cycles in the
    overall graph**; cross-institutional powers need not form a tree."

    That second clause is why this is per-predicate: the President nominates to seats in a
    Senate that consents for them, and that cycle is the government working as designed. A
    global check would report the Appointments Clause as a data defect.

    # PARTITIONING, which is the correctness half and not an optimisation

    §4 types `COMPONENT_OF` as "immediate organizational containment, **within a stated
    scope**", and the registry makes `scope` a REQUIRED qualifier on it (`scheme` on
    `BROADER_THAN`). So a cycle is a contradiction only **inside one scope**. Walking the union
    of every scope's edges would report a cycle assembled from two sources describing
    containment under different scopes — a false positive sending a reviewer to investigate
    something that is not a contradiction at all.

    §3.4 makes the taxonomy case explicit: "multiple classifications can apply in parallel and
    **be scoped to different legal purposes**." Two hierarchies under different schemes are
    independent, and a path crossing between them means nothing.

    The partition key is read FROM THE REGISTRY — each predicate's own `required_qualifiers` —
    so a predicate marked acyclic later partitions correctly without anyone editing this
    function.

    This also makes each walk small: the boundary that makes the check CORRECT is the same
    boundary that makes it CHEAP, which is a better reason to stop walking than a depth limit.

    Reports rather than refuses, like `unplaced_seats`. A containment cycle is a CONFLICT —
    two sources disagreeing about which body contains which — and SPEC §5.5 requires
    incompatible claims to be kept with their evidence rather than resolved by rejecting a
    write.
    """
    acyclic = acyclic_predicates()
    # (predicate, partition) -> adjacency
    graphs: dict[tuple[Predicate, tuple[tuple[str, str], ...]], dict[str, set[str]]] = {}

    for ref in assertions:
        if ref.predicate not in acyclic or ref.object_id is None:
            continue
        entry = PREDICATES[ref.predicate]
        # An assertion MISSING a required qualifier cannot belong to any scope. It is grouped
        # under the empty partition rather than dropped: silently excluding it would be the
        # same defect class as the depth limit this function used to carry — an input that
        # cannot be answered returning an answer indistinguishable from "clean". The separate
        # qualifier-validation rule reports the missing qualifier itself.
        partition = tuple(
            sorted(
                (name, ref.qualifiers[name])
                for name in entry.required_qualifiers
                if name in ref.qualifiers
            )
        )
        if len(partition) != len(entry.required_qualifiers):
            partition = ()
        graphs.setdefault((ref.predicate, partition), {}).setdefault(ref.subject_id, set()).add(
            ref.object_id
        )

    found: list[PredicateCycle] = []
    for (predicate, partition), graph in sorted(
        graphs.items(), key=lambda kv: (kv[0][0].value, kv[0][1])
    ):
        for path, members in _find_cycles(graph):
            found.append(
                PredicateCycle(predicate=predicate, partition=partition, path=path, members=members)
            )
    return tuple(found)


def _find_cycles(graph: Mapping[str, set[str]]) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Cycles as (representative path, SCC members), via Tarjan's algorithm.

    **THIS REPLACES AN ALL-SIMPLE-PATHS WALK THAT SILENTLY DROPPED FINDINGS.** The previous
    version explored every simple path and carried a `len(path) > 512` guard to stop the
    unbounded growth that implies. Verified consequence: a 600-node `COMPONENT_OF` ring
    reported **zero cycles** — a finding silently not reported, indistinguishable from "no
    cycle", which is precisely the failure this project exists to refuse. The guard carried a
    `pragma: no cover` comment, so it was hidden from coverage as well.

    The depth limit was papering over the wrong algorithm rather than protecting against a
    real input. A cycle exists in a directed graph iff some strongly connected component has
    more than one node, or a node has a self-loop — decidable in O(V+E) with no depth limit
    and no exponential path enumeration.

    Iterative, not recursive: a containment chain imported from real data can be arbitrarily
    deep, and a recursive Tarjan would hit Python's limit and RAISE on exactly the input the
    rule exists to report.

    Reports ONE representative cycle per component plus the component's full membership. That
    is a deliberate trade: enumerating every cycle in an SCC is exponential in general, and a
    reviewer needs to know the extent of the entanglement, not a list of its rotations.
    """
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    counter = 0
    components: list[list[str]] = []

    nodes = sorted(set(graph) | {succ for succs in graph.values() for succ in succs})
    for root in nodes:
        if root in index:
            continue
        # (node, iterator over successors) — an explicit frame stack standing in for recursion.
        work: list[tuple[str, list[str]]] = [(root, sorted(graph.get(root, ())))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)

        while work:
            node, pending = work[-1]
            if pending:
                successor = pending.pop(0)
                if successor not in index:
                    index[successor] = low[successor] = counter
                    counter += 1
                    stack.append(successor)
                    on_stack.add(successor)
                    work.append((successor, sorted(graph.get(successor, ()))))
                elif successor in on_stack:
                    low[node] = min(low[node], index[successor])
                continue

            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(component)

    found: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    for component in components:
        members = frozenset(component)
        self_loop = len(component) == 1 and component[0] in graph.get(component[0], ())
        if len(component) == 1 and not self_loop:
            continue
        path = _representative_cycle(graph, members)
        if path:
            found.append((path, tuple(sorted(members))))
    return sorted(found)


def _representative_cycle(
    graph: Mapping[str, set[str]], members: frozenset[str]
) -> tuple[str, ...]:
    """One concrete cycle inside a component, rooted at its smallest member.

    Breadth-first from the smallest node back to itself, staying inside the component, so the
    reported cycle is the SHORTEST one through that node — the most readable witness rather
    than whichever path a depth-first walk happened to take. Rooting at the smallest member is
    what makes the same component report identically however it was entered.
    """
    start = min(members)
    if start in graph.get(start, ()):
        return (start, start)

    previous: dict[str, str] = {}
    queue = [start]
    while queue:
        node = queue.pop(0)
        for successor in sorted(graph.get(node, ())):
            if successor not in members:
                continue
            if successor == start:
                path = [node]
                while path[-1] != start:
                    path.append(previous[path[-1]])
                return (*reversed(path), start)
            if successor not in previous:
                previous[successor] = node
                queue.append(successor)
    return ()  # pragma: no cover - a multi-node SCC always contains a cycle
