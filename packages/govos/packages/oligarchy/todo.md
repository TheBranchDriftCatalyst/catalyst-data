| OPERATOR NOTES: 

This will connect the oligarchy layers.  Business researhc into all Persons of Interest and High Value Targets

---

## Status: FAR HORIZON. Not MVP, not Milestone B, not scoped.

Recorded 2026-10-07 so the intent survives compaction and whoever picks this up inherits the
constraints rather than rediscovering them.

This directory contains **no package** — no `pyproject.toml`, no source, no tests — and is
deliberately not a uv workspace member. It reached git by accident: a `git add -A packages`
during the cycle-partitioning work swept it into `57f887a`. Left tracked rather than removed,
because the note is worth keeping.

## What the existing architecture already gives this for free

ADR-0011's forward note anticipated it in as many words:

> "The owner flags private actors and influence networks as an eventual direction. Nothing here
> forecloses it: `Organization` and `Person` are already generic, and non-government actors need
> no new entity type."

So the entity layer needs nothing. What it needs is **predicates** — and that is where both the
work and the risk are.

## The constraints that already apply

Not new rules invented for this layer. They are the project's existing discipline, and this is
where it bites hardest: the subject matter invites inference, and the sources are far weaker than
the U.S. Code.

**1. An attributed allegation is not an established fact.** SPEC §15, verbatim:

> "Keep attributed allegations distinct from independently established or adjudicated
> conclusions."

ADR-0011 names the same boundary as this work's precondition: *"a clear boundary so an attributed
allegation never renders as an established institutional fact."* The mechanism already exists —
`PublicationMode` has `exploratory` and `review_only` beside `institutional`, and `ClaimKind`
separates `reported_observation` / `institutional_event` / `interpretation` / `hypothesis`.
**Use them. This layer does not publish at `institutional`.**

**2. No transitive closure of influence.** SPEC §4 already forbids the exact shape this layer will
be tempted into:

> "No general transitive closure of authority is permitted. `A regulates B` plus `B owns C` does
> not produce `A commands C`. An institutional path is not proof of control, misconduct, or
> causation."

`PredicateSpec` carries no transitivity flag on purpose, and `test_predicates.py` asserts the
absence with the reason attached. A funding or ownership chain is a path, not a conclusion.

**3. Each new predicate needs its own evidence standard.** SPEC §4 requires domain/range rules,
temporal behaviour, evidence requirements, a display label and tests *before* a predicate exists.
A funding relation sourced to an SEC filing is not the same claim as one sourced to reporting, and
the registry is where that difference gets recorded rather than argued about later.

**4. Namesakes never merge.** SPEC §3.1 — and `catalyst-data` is the cautionary example: its
entity resolution merged on `exact_name` alone with no threshold, so two people named "John Smith"
merged unconditionally. `mint()` already refuses a readable Person slug for this reason. This layer
will have far more name collisions than the federal one and far worse consequences for getting one
wrong, because the subjects are living private individuals.

**5. ROADMAP's far-horizon entry stands.** "What it needs is new predicates with their own evidence
standards and a hard boundary so an attributed allegation never renders as established fact."

## What must be true before starting

- the spine actually publishes (R1, `gov_os-m2y.6`) — there is nothing to attach private actors to
- the rules layer exists **and** has a stratification checker (`gov_os-9yi`)
- an ADR deciding whether this is the same dataset or a separate one. The `dataset_id` boundary
  already exists and `POSTGRES_PROJECTION.md` §2 keeps federal and demo on distinct volumes; a
  third dataset with a weaker evidence standard is the obvious shape, and it would put SPEC
  §17.3's Isolation requirement — "Demo/federal PG and graph data cannot mix" — to real work here

## The one thing to get right first

Not the data model — the **publication boundary**. If this layer can reach `institutional`
publication by any path, the project's claim to be evidence-backed is worth less, because a reader
cannot tell which half of the graph they are looking at. Decide that before writing one predicate.
