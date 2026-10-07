"""Structural validation: placement, and per-predicate acyclicity.

The headline test is `test_the_vice_president_is_placed_by_scope_not_by_ownership`. It is
the worked counterexample that forced ADR-0016 §1 to be rewritten, and it is the reason
this module reports findings instead of raising.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from catalyst_spine.domain.enums import EntityType, Predicate
from catalyst_spine.domain.identifiers import mint
from catalyst_spine.domain.validation import (
    PLACEMENT_PREDICATES,
    AssertionRef,
    predicate_cycles,
    unplaced_seats,
)

SENATE = str(mint(EntityType.ORGANIZATION, "us-federal", "senate"))
DOJ = str(mint(EntityType.ORGANIZATION, "us-federal", "department-of-justice"))
EXECUTIVE = str(mint(EntityType.INSTITUTIONAL_SCOPE, "us-federal", "executive-branch"))
LEGISLATIVE = str(mint(EntityType.INSTITUTIONAL_SCOPE, "us-federal", "legislative-branch"))

VP = str(mint(EntityType.SEAT, "us-federal", "vice-president"))
PRESIDENT = str(mint(EntityType.SEAT, "us-federal", "president"))
PRO_TEM = str(mint(EntityType.SEAT, "us-federal", "president-pro-tempore"))
AG = str(mint(EntityType.SEAT, "us-federal", "attorney-general"))

TYPES = {
    SENATE: EntityType.ORGANIZATION,
    DOJ: EntityType.ORGANIZATION,
    EXECUTIVE: EntityType.INSTITUTIONAL_SCOPE,
    LEGISLATIVE: EntityType.INSTITUTIONAL_SCOPE,
    VP: EntityType.SEAT,
    PRESIDENT: EntityType.SEAT,
    PRO_TEM: EntityType.SEAT,
    AG: EntityType.SEAT,
}


# ──────────────────────────────────────────────────────────────────────────────
# Placement
# ──────────────────────────────────────────────────────────────────────────────


def test_the_vice_president_is_placed_by_scope_not_by_ownership() -> None:
    """**THE WORKED COUNTEREXAMPLE that rewrote ADR-0016 §1.**

    Art. I §3 cl. 4: "The Vice President of the United States shall be President of the
    Senate." So the VP's seat is the subject of `LEADS(→ Senate)`. And the US Government
    Manual gives that office `<Entity EntityId="97" ParentId="0">` — **no parent
    organization**, filed under the category `Executive Branch: The President`.

    ADR-0016 §1 as written required a `SEAT_OF` of every Seat that is the subject of
    `LEADS`. That rule REJECTS the Vice President: a validation rule whose entire purpose
    is catching dangling seats, failing on the second-most-prominent office in the federal
    government, at seed import.

    The corrected rule is PLACEMENT — `SEAT_OF` *or* `IN_SCOPE` — which is exactly the
    Government Manual's own data model: a category plus `ParentId="0"`.
    """
    assertions = [
        AssertionRef(VP, Predicate.LEADS, SENATE),
        AssertionRef(VP, Predicate.IN_SCOPE, EXECUTIVE),
    ]
    assert unplaced_seats(assertions, TYPES) == ()


def test_the_vice_president_can_be_placed_in_two_scopes() -> None:
    """Multi-valued from day one, because the Vice Presidency is genuinely contested.

    GOVMAN files the office under the executive heading; **senate.gov files it under its
    own "Officers & Staff"**; CRS RL30842 records that it "soon came to be regarded as a
    legislative branch official"; and in 2007 the Office of the Vice President itself
    asserted it is "not an entity within the executive branch."

    An office formally denying its own branch membership is about as direct as contestation
    evidence gets. A single-scope model would force us to pick a side that four authorities
    dispute — so the honest record is both placements, each with its own evidence, and the
    disagreement surfaced rather than resolved.
    """
    assertions = [
        AssertionRef(VP, Predicate.LEADS, SENATE),
        AssertionRef(VP, Predicate.IN_SCOPE, EXECUTIVE),
        AssertionRef(VP, Predicate.IN_SCOPE, LEGISLATIVE),
    ]
    assert unplaced_seats(assertions, TYPES) == ()


def test_the_presidency_needs_no_leads_at_all() -> None:
    """The President may be the subject of NO structural predicate but `IN_SCOPE`.

    GOVMAN 2008: "The President is the administrative head of the executive branch of the
    Government." But a branch is an `InstitutionalScope`, and `LEADS` is typed
    `Seat → Organization` — so that sentence is not a `LEADS`, and the Presidency may have
    neither `SEAT_OF` nor `LEADS`. Placement by scope is the only thing that locates it.
    """
    assert unplaced_seats([AssertionRef(PRESIDENT, Predicate.IN_SCOPE, EXECUTIVE)], TYPES) == ()


def test_an_ordinary_office_is_placed_by_its_organization() -> None:
    """The common case still works. If placement only accepted scopes, every departmental
    office would lose its organizational home and the containment graph would empty out.
    """
    assert unplaced_seats([AssertionRef(AG, Predicate.SEAT_OF, DOJ)], TYPES) == ()


def test_a_referenced_but_unplaced_seat_is_reported() -> None:
    """ADR-0016 §2's 24 dangling seats (gov_os-77f), as a finding rather than a refusal.

    The report names which predicates referenced it, so the ledger row is actionable: a
    human can see the seat is needed by a `CONSENTS_FOR` and go find its establishing
    instrument.
    """
    findings = unplaced_seats(
        [
            AssertionRef(SENATE, Predicate.CONSENTS_FOR, AG),
            AssertionRef(AG, Predicate.LEADS, DOJ),
        ],
        TYPES,
    )
    assert len(findings) == 1
    assert findings[0].seat_id == AG
    assert findings[0].referenced_by == ("CONSENTS_FOR", "LEADS")


def test_nothing_raises_on_a_violation() -> None:
    """SPEC §11.2 keeps unresolved items inspectable and unpublished; ADR-0016 §2 leaves 24
    seats `unresolved` rather than unminted.

    Refusing the command would make the seed unimportable until all 24 organic statutes are
    retrieved — trading 24 honest gaps for zero data. This asserts the function's contract
    is "report", because a future author adding a `raise` here would break seed import and
    the failure would look like bad data rather than a changed policy.
    """
    findings = unplaced_seats([AssertionRef(AG, Predicate.LEADS, DOJ)], TYPES)
    assert findings  # a finding, not an exception


def test_an_unknown_identifier_is_not_assumed_to_be_a_seat() -> None:
    """Absence from `entity_types` means the entity was not supplied — a DANGLING REFERENCE,
    which is a different finding owned by a different rule.

    Inferring "probably a Seat" from a missing row is exactly the guess this module exists
    to avoid, and it would produce a placement finding naming an id whose type nobody knows.
    """
    ghost = str(mint(EntityType.SEAT, "us-federal", "not-supplied"))
    assert unplaced_seats([AssertionRef(SENATE, Predicate.CONSENTS_FOR, ghost)], {}) == ()


def test_an_organization_in_a_seat_or_org_slot_is_not_a_seat() -> None:
    """`MEMBER_OF` accepts `Seat | Organization` as subject. Position alone would treat an
    Organization there as a Seat and demand it be placed — a rule firing on the wrong
    entity type, which would be indistinguishable from real findings in the ledger.
    """
    assert unplaced_seats([AssertionRef(DOJ, Predicate.MEMBER_OF, SENATE)], TYPES) == ()


def test_placement_predicates_are_exactly_the_two() -> None:
    """Pinned, because widening this set silently weakens every placement finding: any
    predicate added here would start counting as "locating" an office.
    """
    assert {Predicate.SEAT_OF, Predicate.IN_SCOPE} == PLACEMENT_PREDICATES


@given(st.lists(st.sampled_from([VP, PRESIDENT, PRO_TEM, AG]), max_size=6))
def test_a_placed_seat_is_never_reported_however_often_it_is_referenced(
    referencing: list[str],
) -> None:
    """Placement is about existence, not count. A seat referenced by twenty predicates and
    placed once is placed; reporting it would make the ledger noisier the better-connected
    the graph became.
    """
    assertions = [AssertionRef(seat, Predicate.LEADS, DOJ) for seat in referencing]
    assertions.append(AssertionRef(VP, Predicate.IN_SCOPE, EXECUTIVE))
    assert all(f.seat_id != VP for f in unplaced_seats(assertions, TYPES))


# ──────────────────────────────────────────────────────────────────────────────
# Acyclicity — SPEC §4
# ──────────────────────────────────────────────────────────────────────────────


def test_a_containment_cycle_is_reported() -> None:
    """`COMPONENT_OF` is immediate administrative containment, which SPEC §4 names as a
    place cycles are prohibited. A cycle means two sources disagree about which body
    contains which.
    """
    a, b, c = DOJ, SENATE, str(mint(EntityType.ORGANIZATION, "us-federal", "third"))
    cycles = predicate_cycles(
        [
            AssertionRef(a, Predicate.COMPONENT_OF, b),
            AssertionRef(b, Predicate.COMPONENT_OF, c),
            AssertionRef(c, Predicate.COMPONENT_OF, a),
        ]
    )
    assert len(cycles) == 1
    assert cycles[0].predicate is Predicate.COMPONENT_OF
    # The EXACT path, not just its member set. FOUND BY MUTATION: flipping the edge
    # direction in `predicate_cycles` (subject→object recorded as object→subject) passed
    # the whole suite, because a transposed graph has the same cycles as SETS — only the
    # traversal order betrays the direction. The path is what a human reads in the
    # ledger to see WHO claims to contain WHOM; a reversed one reports the containment
    # chain backwards, which for this finding is the difference between "two sources
    # disagree about DOJ's parent" and the same sentence inverted. `a` sorts lowest, so
    # the canonical rotation must start there and follow the asserted direction a→b→c.
    assert cycles[0].path == (a, b, c, a)


def test_cross_institutional_powers_may_cycle() -> None:
    """SPEC §4: "Do not prohibit all cycles in the overall graph; cross-institutional powers
    need not form a tree."

    The President nominates to seats in a Senate that consents for them. That cycle is the
    government working as designed, and a global acyclicity check would report the
    Appointments Clause as a data defect.
    """
    assert (
        predicate_cycles(
            [
                AssertionRef(PRESIDENT, Predicate.NOMINATES_FOR, AG),
                AssertionRef(SENATE, Predicate.CONSENTS_FOR, AG),
                AssertionRef(AG, Predicate.LEADS, DOJ),
            ]
        )
        == ()
    )


def test_a_self_loop_is_a_cycle() -> None:
    """The degenerate case, which a naive walk that only compares against ANCESTORS misses."""
    cycles = predicate_cycles([AssertionRef(DOJ, Predicate.COMPONENT_OF, DOJ)])
    assert len(cycles) == 1
    assert cycles[0].path == (DOJ, DOJ)


def test_an_acyclic_chain_is_not_reported() -> None:
    assert (
        predicate_cycles(
            [
                AssertionRef(AG, Predicate.COMPONENT_OF, DOJ),
                AssertionRef(DOJ, Predicate.COMPONENT_OF, SENATE),
            ]
        )
        == ()
    )


def test_assertion_order_does_not_change_a_cycle_finding() -> None:
    """The weak half of the canonicalisation claim, kept because it is still worth holding.

    This passes even without canonical rotation, because `_find_cycles` walks
    `sorted(graph)` and so always enters from the same node for a given graph. The test
    below is the one that actually exercises the rotation.
    """
    a, b = DOJ, SENATE
    forward = predicate_cycles(
        [AssertionRef(a, Predicate.COMPONENT_OF, b), AssertionRef(b, Predicate.COMPONENT_OF, a)]
    )
    backward = predicate_cycles(
        [AssertionRef(b, Predicate.COMPONENT_OF, a), AssertionRef(a, Predicate.COMPONENT_OF, b)]
    )
    assert forward == backward
    assert len(forward) == 1


def test_the_same_cycle_reports_identically_from_different_entry_points() -> None:
    """**The test that actually exercises canonical rotation**, and the first version did not.

    `sorted(graph)` fixes the start node for a GIVEN graph, so comparing two assertion
    ORDERS proves nothing — both walks enter the cycle at the same place. What rotation
    buys is that two DIFFERENT graphs containing the same cycle, reached via different
    entry points, report the same finding.

    Here the cycle is `b → c → b` in both. Graph one approaches it through `a → c`, so the
    walk meets `c` first; graph two approaches through `d → b` and meets `b` first. Without
    rotation they report `(c, b, c)` and `(b, c, b)` — two findings for one cycle, so a
    ledger diff between two seed runs shows churn that is purely an artifact of which
    unrelated node happened to point into the cycle.

    Caught by mutation: deleting the rotation left all 19 original tests green.
    """
    b, c = (
        "urn:catalyst:gov-os:organization:us-federal:bbb",
        "urn:catalyst:gov-os:organization:us-federal:ccc",
    )
    a, d = (
        "urn:catalyst:gov-os:organization:us-federal:aaa",
        "urn:catalyst:gov-os:organization:us-federal:ddd",
    )

    via_c = predicate_cycles(
        [
            AssertionRef(a, Predicate.COMPONENT_OF, c),
            AssertionRef(c, Predicate.COMPONENT_OF, b),
            AssertionRef(b, Predicate.COMPONENT_OF, c),
        ]
    )
    via_b = predicate_cycles(
        [
            AssertionRef(d, Predicate.COMPONENT_OF, b),
            AssertionRef(b, Predicate.COMPONENT_OF, c),
            AssertionRef(c, Predicate.COMPONENT_OF, b),
        ]
    )
    assert len(via_c) == len(via_b) == 1
    assert via_c[0].path == via_b[0].path, (
        f"same cycle, two findings: {via_c[0].path} vs {via_b[0].path}. Canonical rotation "
        f"is what collapses them."
    )
    assert via_c[0].path[0] == min(b, c), "rooted at the cycle's smallest member"


def test_a_cycle_longer_than_any_depth_limit_is_still_reported() -> None:
    """**AN IMPLEMENTATION BUG, found by an adversarial audit and verified by execution.**

    The first implementation walked all simple paths and carried a `len(path) > 512` guard to
    bound the unbounded growth that implies. Measured consequence: a **600-node
    `COMPONENT_OF` ring reported ZERO cycles** — a finding silently not reported, which is
    indistinguishable from "no cycle" and is precisely the failure mode this project exists to
    refuse. The guard even carried a `pragma: no cover` comment, so it was hidden from
    coverage as well as from the caller.

    The depth limit was papering over the wrong algorithm, not protecting against a real
    input. A cycle exists iff some strongly connected component has more than one node (or a
    node self-loops), which Tarjan decides in O(V+E) with no limit at all.

    Sizes chosen to straddle the old limit and then leave it far behind: 400 passed before,
    600 silently failed, 2000 would have been hopeless.
    """
    for size in (400, 600, 2000):
        nodes = [
            str(mint(EntityType.ORGANIZATION, "us-federal", f"org-{i:05d}")) for i in range(size)
        ]
        ring = [
            AssertionRef(nodes[i], Predicate.COMPONENT_OF, nodes[(i + 1) % size])
            for i in range(size)
        ]
        cycles = predicate_cycles(ring)
        assert len(cycles) == 1, f"a {size}-node ring reported {len(cycles)} cycles"
        assert len(cycles[0].path) == size + 1
        assert len(cycles[0].members) == size, (
            "the component's full membership must be reported, not just one path through it"
        )


def test_overlapping_cycles_report_their_full_component() -> None:
    """One strongly connected component can hold many overlapping cycles, and enumerating them
    all is exponential in general.

    So the finding reports ONE representative path plus the component's COMPLETE membership.
    Showing a path alone would hide nodes a reviewer needs; enumerating every rotation would
    flood the ledger with restatements of one problem. The representative is the SHORTEST
    cycle through the component's smallest member, so it is reproducible rather than an
    artefact of traversal order.
    """
    a, b, c, d = (str(mint(EntityType.ORGANIZATION, "us-federal", f"node-{x}")) for x in "abcd")
    # Two cycles sharing an edge: a->b->c->a and a->b->d->a.
    cycles = predicate_cycles(
        [
            AssertionRef(a, Predicate.COMPONENT_OF, b),
            AssertionRef(b, Predicate.COMPONENT_OF, c),
            AssertionRef(c, Predicate.COMPONENT_OF, a),
            AssertionRef(b, Predicate.COMPONENT_OF, d),
            AssertionRef(d, Predicate.COMPONENT_OF, a),
        ]
    )
    assert len(cycles) == 1, "one entangled component, one finding"
    assert set(cycles[0].members) == {a, b, c, d}, "every entangled node is named"
    assert cycles[0].path[0] == cycles[0].path[-1] == min(a, b, c, d)
    assert len(cycles[0].path) == 4, "the SHORTEST cycle through the smallest member"


def test_two_separate_components_report_separately() -> None:
    """Disjoint cycles are disjoint findings. Collapsing them would under-report, which is the
    same defect class as the truncation above.
    """
    a, b, c, d = (str(mint(EntityType.ORGANIZATION, "us-federal", f"sep-{x}")) for x in "abcd")
    cycles = predicate_cycles(
        [
            AssertionRef(a, Predicate.COMPONENT_OF, b),
            AssertionRef(b, Predicate.COMPONENT_OF, a),
            AssertionRef(c, Predicate.COMPONENT_OF, d),
            AssertionRef(d, Predicate.COMPONENT_OF, c),
        ]
    )
    assert len(cycles) == 2
    assert {frozenset(x.members) for x in cycles} == {frozenset({a, b}), frozenset({c, d})}


def test_a_cycle_assembled_across_two_scopes_is_not_a_cycle() -> None:
    """**SPEC §4 types containment as "within a stated scope", so a cycle is a contradiction
    only INSIDE one scope.**

    `COMPONENT_OF` requires a `scope` qualifier, and two sources can legitimately describe
    containment under different scopes — an administrative hierarchy and a budgetary one need
    not agree about direction, because they are describing different relationships.

    Walking the UNION of every scope's edges assembles a path that exists in no single scope
    and reports it as a contradiction. That is a false positive, and a false positive in a
    ledger is worse than a miss: it sends a reviewer to investigate something that is not a
    problem, and it teaches them to discount the next finding.
    """
    a, b = DOJ, SENATE
    cycles = predicate_cycles(
        [
            AssertionRef(a, Predicate.COMPONENT_OF, b, {"scope": "administrative"}),
            AssertionRef(b, Predicate.COMPONENT_OF, a, {"scope": "budgetary"}),
        ]
    )
    assert cycles == (), (
        "two edges in DIFFERENT scopes do not compose into a cycle — each scope's graph is "
        "acyclic on its own"
    )


def test_a_cycle_within_one_scope_is_still_reported() -> None:
    """The other half, so the partitioning cannot be a way of never reporting anything."""
    a, b = DOJ, SENATE
    cycles = predicate_cycles(
        [
            AssertionRef(a, Predicate.COMPONENT_OF, b, {"scope": "administrative"}),
            AssertionRef(b, Predicate.COMPONENT_OF, a, {"scope": "administrative"}),
        ]
    )
    assert len(cycles) == 1
    assert cycles[0].partition == (("scope", "administrative"),), (
        "the finding names WHICH scope contradicts itself — a reviewer needs that to know "
        "which source to re-read"
    )


def test_taxonomy_schemes_partition_independently() -> None:
    """SPEC §3.4: "multiple classifications can apply in parallel and be scoped to different
    legal purposes."

    `BROADER_THAN` requires `scheme` rather than `scope`, and the partition key is read from
    the registry's own `required_qualifiers` — so a predicate marked acyclic later partitions
    correctly without anyone editing the cycle checker.
    """
    a = str(mint(EntityType.TAXON, "us-federal", "court-type"))
    b = str(mint(EntityType.TAXON, "us-federal", "appellate"))
    assert (
        predicate_cycles(
            [
                AssertionRef(a, Predicate.BROADER_THAN, b, {"scheme": "judiciary-act"}),
                AssertionRef(b, Predicate.BROADER_THAN, a, {"scheme": "crs-subject-terms"}),
            ]
        )
        == ()
    )


def test_assertions_missing_their_scope_are_still_checked_together() -> None:
    """An assertion missing a required qualifier belongs to NO scope — and is grouped under the
    empty partition rather than dropped.

    Silently excluding it would be the same defect class as the depth limit this checker used
    to carry: an input that cannot be answered returning an answer indistinguishable from
    "clean". The missing qualifier is itself a finding, owned by the qualifier-validation rule;
    this one must not quietly stop looking because of it.
    """
    a, b = DOJ, SENATE
    cycles = predicate_cycles(
        [
            AssertionRef(a, Predicate.COMPONENT_OF, b),
            AssertionRef(b, Predicate.COMPONENT_OF, a),
        ]
    )
    assert len(cycles) == 1
    assert cycles[0].partition == (), "reported as unscoped, not dropped"


@pytest.mark.parametrize("predicate", [Predicate.LEADS, Predicate.MEMBER_OF, Predicate.ADVISES])
def test_only_registry_marked_predicates_are_checked(predicate: Predicate) -> None:
    """Read from `acyclic_predicates()`, so marking a predicate acyclic in the registry is
    the single place that decision lives.
    """
    assert (
        predicate_cycles(
            [AssertionRef(DOJ, predicate, SENATE), AssertionRef(SENATE, predicate, DOJ)]
        )
        == ()
    )
