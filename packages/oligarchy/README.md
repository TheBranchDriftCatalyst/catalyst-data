# oligarchy

**Far horizon. Deliberately unbuilt.** This README exists so the directory cannot be mistaken for
work in progress; `todo.md` holds the operator's notes.

The eventual direction is private actors and influence networks: funding, ownership and influence
relations alongside the institutional map. ADR-0011's forward note records that nothing forecloses
it — `Organization` and `Person` are generic, and non-government actors need no new entity type.

## What it would need, and what is already decided

So the entity layer needs nothing. **Predicates** are where both the work and the risk are, and
five constraints are already on record:

1. **Attributed allegations stay distinct from independently established conclusions.** SPEC §15
   requires the separation; the vocabulary exists: `PublicationMode` carries `exploratory` and
   `review_only` beside `institutional`, and `ClaimKind` separates `reported_observation` /
   `institutional_event` / `interpretation` / `hypothesis` / `forecast`. The gate table in
   `packages/catalyst-spine/src/catalyst_spine/domain/publishability.py` bars `interpretation` and
   `hypothesis` from `institutional`, and is checked for totality over `ClaimKind` at import, so a
   new kind is an error rather than a permissive default. **It is wired to nothing.** Its docstring
   puts the call sites at decision intake and R1 eligibility, both outside it; no module under the
   spine's `src` imports it — only its tests do. So the separation is a decided rule, not an
   enforced property, and "this layer does not publish at the institutional mode" is a decision on
   record, not something the code would refuse.
2. **No transitive authority closure.** "A regulates B" plus "B owns C" does not produce "A
   commands C" — SPEC §4, in those words — and an institutional path is not proof of control,
   misconduct, or causation. `PredicateSpec` carries no transitivity flag on purpose, and
   `packages/catalyst-spine/tests/test_predicates.py` asserts the absence by name over the
   dataclass's fields, with the reason attached to the failure message.
3. **Each new predicate needs its own evidence standard.** SPEC §4 requires domain/range rules,
   temporal behaviour, evidence requirements, a display label and tests before a predicate exists,
   and `PredicateSpec` refuses construction without a non-empty evidence note. Two of the relations
   this layer wants already exist, scoped to government: `FUNDS` and `OWNS` are both
   Organization → Organization, with evidence notes naming an appropriation and "a charter, statute
   or filing" respectively, and neither admits a `Person` at either end. So the work is widening
   domains and adding influence relations rather than inventing funding and ownership — and the
   widening is where the new evidence standard is needed, because `SourceKind` has no member for
   press reporting or a private corporate filing: all ten of its members are official government
   sources or `manual_entry`.
4. **Namesakes never merge** — SPEC §3.1, "Namesakes never merge solely on name similarity."
   `catalyst-data` is the worked example: its entity resolution merged on `exact_name` alone with
   no threshold, so two people named "John Smith" merged unconditionally. What enforces this today
   is narrow: `mint()` refuses to produce a Person identifier from a readable slug, and a test
   asserts that refusal. No entity resolution exists in this repository yet, so beyond that one
   refusal this is a rule awaiting a resolver rather than a guard on one. This layer would have far
   more collisions and far worse consequences — the subjects are living private individuals.
5. **Settle the publication boundary first**, before any predicate is written. If this layer can
   reach the institutional mode by any path, a reader cannot tell which half of the graph they are
   looking at, and the whole project's claim weakens.

## Why it is not started

The institutional map is not finished. The spine does not publish yet: the R1 publication rule
exists as a SQL artifact, and nothing under `src` executes it. The two modules this layer leans on
hardest — the assessment reducer in
`packages/catalyst-spine/src/catalyst_spine/domain/assessment.py` and the claim-kind gate above —
are written and heavily tested, but no production code path calls either:

```mermaid
flowchart LR
  A["assertion: claim_kind"] --> B["decision intake: the SPEC 5.4 policy site"]
  B --> C["assessment.reduce: defined, no caller in src"]
  C --> D["R1 eligibility: SQL artifact, not executed"]
  D --> E["fact_versions row"]
  G["claim-kind gate table: imported only by its tests"]
  G -.->|"intended call site"| B
  G -.->|"intended call site"| D
```

`todo.md` records the preconditions as the spine actually publishing, a rules layer with a
stratification checker (`gov_os-9yi`), and an ADR deciding whether this is a separate `dataset_id`
from the federal one. Starting here first would mean building the riskiest content on the least
finished foundation.
