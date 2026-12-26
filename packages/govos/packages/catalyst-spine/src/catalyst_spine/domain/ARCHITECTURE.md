# domain — architecture

The shape is the design: getting the stages in the wrong order is the failure mode this
layering prevents. ADR-0009 §3 is the authority — "Eligibility stays outside the engine.
`Eligible` is supplied by the spine's policy and temporal filtering."

```mermaid
flowchart TD
    DC["decisions + conflicts"] -->|"assessment.py reduce() — tests only"| AS["assessment"]
    AS -->|"spine policy + as_of filtering — NOT IMPLEMENTED"| EL["Eligible"]
    EL -->|"rule layer + premises — one SQL artifact"| DF["derived facts"]
```

**Only the first stage is code here, and it is not wired to the other two** — read the diagram
as the contract the reducer satisfies, not as a pipeline that runs today. `reduce` has no production
caller outside `packages/catalyst-spine/tests/test_assessment.py`; nothing
computes `Eligible`; the rule layer ships one artifact
(`packages/catalyst-spine/src/catalyst_spine/infrastructure/rules/artifacts/r1_publication.v1.sql`).
The reducer is the rule layer's **input**, not a rival to it; the engine derives only
consequences.

## Absence may only ever withhold

The single invariant spanning every module here. Three readings of absence are safe because
they withhold; the fourth would grant, so it is not done:

- no decisions → pending ✓
- no standing accept → not accepted ✓
- no superseding decision → this one stands ✓
- no unresolved conflict → not disputed ✗ — an empty conflict table means *nobody has looked yet*

Grant and demotion each need a positive record — a standing accept with its recorded checks, a
present unresolved conflict.

**With one honest exception, in the fourth row.** The recorded conflict scan is demanded only of
the actors in `MACHINE_ACTORS` (`policy_service` and `seed_import` — a named frozenset whose
membership `test_assessment.py` asserts). Per SPEC §5.4's "Human acceptance identifies the human
principal", a `human` accept needs no checks at all, so it grants with no attestation that
anyone looked for a conflict — `test_a_human_accept_needs_no_machine_attestation` pins exactly
that. For a human accept, publication *does* rest on the conflict table being empty; the fourth
row is carried by the named principal rather than by a recorded scan. The reducer refuses
absence-as-grant mechanically for machine actors, by attribution for humans.

The same asymmetry runs through `temporal.py`: `intersect` degrades a result's openness
**conservatively**, which can only make a derived fact *less* able to support a current tenure,
never more. `test_intersection_never_invents_currency` holds that as a property over generated
interval pairs, and `test_intersection_soundness_on_every_end_shape_pair` re-runs it densely
over the full 5×5 cross product of end shapes with fixed overlapping starts, because the
generated version was measured to reach its assertion body only about six times per run.
Getting the direction wrong is how a derivation fabricates a sitting officeholder.

## Why the reducer refuses rather than resolves

The gate order is deliberate, so that each withholding reason stays reachable and distinct:

```mermaid
flowchart TD
    IN["standing decisions — the leaves of the supersession DAG"] --> AMB{"an accept beside a non-accept, or two non-accept kinds?"}
    AMB -->|"yes"| RAISE["raise AmbiguousDecisionSet"]
    AMB -->|"no"| TERM{"a standing terminal kind?"}
    TERM -->|"reject / retract / supersede"| ENDED["rejected / retracted / superseded"]
    TERM -->|"no"| SUPA{"superseded by an accepted assertion?"}
    SUPA -->|"yes"| ENDED
    SUPA -->|"no"| CAND{"a standing accept at the requested mode?"}
    CAND -->|"no"| PEND["pending"]
    CAND -->|"yes"| CHK{"a recorded check that failed?"}
    CHK -->|"yes"| PEND
    CHK -->|"no"| ATT{"machine actor with no passing conflict scan?"}
    ATT -->|"yes"| PEND
    ATT -->|"no"| CONF{"an unresolved conflict row?"}
    CONF -->|"yes"| DISP["disputed"]
    CONF -->|"no"| ACC["accepted at the requested mode"]
```

Two standing decisions that contradict raise, because resolving them needs a tiebreak and there
is nothing honest to break it with: the decision table has no total order (`recorded_at` is
caller-supplied with no server default, `revision` is shared by every decision in one command),
and sorting by id would mean a lexicographic comparison of UUID suffixes deciding whether a
named representative sits on a subcommittee.

**The refusal is coarser than "no recorded relationship between them", and today that is a
known defect.** `_refuse_if_ambiguous` looks at the set of standing KINDS only: any standing
accept beside any standing non-accept raises, whatever the non-accept superseded. So a dual-mode
acceptance SPEC §5.2 sanctions — institutional and exploratory — becomes unassessable at *both*
modes once a retraction supersedes only the institutional accept, even though it names exactly
which grant it revokes. The correct behaviour is written out as
`test_revoking_the_institutional_grant_leaves_the_exploratory_fact_published`, marked
`xfail(strict=True)` against `gov_os-ads`, so it flips to a failure the day the fix lands rather
than passing in silence.

## Three temporal forms, as three types

A dated interval, a dated observation, and unknown time — separate types rather than one struct
with nullable fields, because an observation is **not** a tenure and the type system is where
that should be unarguable. `TemporalExtent` is a closed union, not a base class: `Observation`
has no end field and no path to an interval, and neither it nor `UnknownTime` can ever support
a current tenure.

```mermaid
classDiagram
    class TemporalExtent {
        <<union>>
    }
    TemporalExtent <|-- DatedInterval
    TemporalExtent <|-- Observation
    TemporalExtent <|-- UnknownTime
    class DatedInterval {
        date valid_from
        date valid_to
        EndOpenness end_openness
        StartOpenness start_openness
        contains(day) Containment
        supports_current_tenure(as_of) bool
        bool is_open_ended
    }
    class Observation {
        date observed_on
        contains(day) Containment
        supports_current_tenure(as_of) bool
    }
    class UnknownTime {
        contains(day) Containment
        supports_current_tenure(as_of) bool
    }
```

Containment is **three-valued** — yes, no, unknown. A boolean would reintroduce in the *query*
exactly the collapse the openness discriminators prevent in *storage*.

Two hazards pinned by tests rather than by comments:

- An **empty interval** is refused. A fact that held at no moment is not a representable
  institutional state.
- An **open end is never a far-future sentinel**. A sentinel makes every "is this current?"
  query silently answer yes.

## Identity is content-derived, and therefore permanent

`fact_identity.py` hashes a canonical serialisation. Four collision routes are closed
deliberately, each one reachable:

1. A **value-kind tag**: the schema constrains only that exactly one of the entity reference or
   the literal is set — never which, so without the tag a literal that looks like a URN and an
   actual reference produce one identifier for two different propositions.
2. `temporal_kind` **and both openness discriminators**, or "may still hold" collapses with
   "definitely ended", and a both-ends-open interval collapses with unknown time.
3. The **seat a leadership fact runs through**, which left the qualifier digest when it moved out
   of the qualifier map into its own column — two facts through different offices would otherwise
   share an identifier while disagreeing about which office.
4. **Sorted keys**: a map round-tripped through the database comes back reordered, and an
   insertion-ordered serialisation would mint a second identifier for one proposition.

Pinned by twelve golden fact vectors. Two also write out the canonical bytes the digest is the
sha256 of — the ordinary fully-dated case and the all-nulls `temporal_kind = unknown` case — so
a reader can verify those pairs with `shasum` rather than with the code that produced them. The
other ten pin a digest only: enough to catch a changed field list, but, in
`test_fact_identity.py`'s own words, "a golden digest whose only check is the code that produced
it proves nothing" about the serialisation itself.

## Validation reports; it does not refuse

Two rules: every referenced office must be **placed** — inside an organization *or* an
institutional scope — and the predicates marked acyclic must be acyclic **within one scope**.

The two findings are not the same kind. Requiring an owning organization **rejected the Vice
President**, whose office the US Government Manual gives `ParentId="0"` — no parent organization
at all; ADR-0016 §1 was amended for it and keeps the correction visible. Checking acyclicity
across the union of scopes **would** report a cycle assembled from two sources describing
containment under different scopes, which is no contradiction — but that one is a failure mode
the partition is built to prevent rather than an observed false positive, pinned by a
constructed two-edge case (`test_a_cycle_assembled_across_two_scopes_is_not_a_cycle`) rather
than by a real corpus run.

The partition that makes the check correct is the same one that makes it cheap — a better reason
to stop walking than a depth limit, which is what the previous `_find_cycles` used: an
all-simple-paths walk with a `len(path) > 512` guard, under which a 600-node `COMPONENT_OF` ring
reported zero cycles. That one is a measured defect, now Tarjan's algorithm, and the fix is
pinned at 400, 600 and 2000 nodes.

Both functions are pure and, like `reduce`, have no production caller yet — the only callers are
in `packages/catalyst-spine/tests/test_validation.py`. ADR-0016 §1 says the placement rule is
"checked at seed `validate` and at command intake — not a review convention"; that is the
intended wiring, not the current state.
