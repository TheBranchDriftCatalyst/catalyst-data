---
adr: 20
title: "The support ledger is authoritative for support; the explanation is authoritative for a publication"
aliases:
  - "ADR-0020"
status: Accepted
date: 2026-10-08
tags:
  - adr
  - derivation
  - interface
related:
  - "[[0009-datalog-derivation-layer]]"
  - "[[0001-postgres-authority-neo4j-projection]]"
  - "[[0015-modular-frontend-architecture]]"
  - "[[0017-per-directory-documentation-system]]"
  - "catalyst-spine-handoff/SPEC.md §5.5, §7.2, §7.4, §3.4"
---

# ADR-0020 — The support ledger is authoritative for support; the explanation is authoritative for a publication

**Status:** **Accepted.** Forced by a measured P0 rather than chosen in the abstract.
**Related:** [[0009-datalog-derivation-layer|ADR-0009]] (`rule_registry`, derivations carry premise
ids), [[0001-postgres-authority-neo4j-projection|ADR-0001]], `catalyst-spine-handoff/SPEC.md` §5.5,
§7.2, §7.4

## Context — an absence rendering as a finding

Measured on the dev cluster, 2026-10-08:

| Table | Rows |
| --- | --- |
| `evidence_records` | 1920 |
| `assertion_evidence` | 1340 |
| `published_facts` | 346 |
| `derivations` | **0** |
| `derivation_premises` | **0** |
| `rule_registry` | **0** |

`api/reads.py::evidence_for_facts` resolves `published fact → derivation → premise assertions →
evidence`. That chain is correct and it is the only one the schema has: `assertion_evidence` links
evidence to ASSERTIONS, and SPEC §5.5 wants foreign keys rather than a JSONB premise list so that
"source lineage and assumptions survive every propagation step". With `derivations` empty the join
returned nothing for every fact, the API served `evidence: []`, and the UI rendered
"0 evidence record(s)" — which a reader takes as *this claim is unsupported*.

Two separate defects produced it, and they were in a chain:

1. **Nothing ever registered a rule.** `rule_registry` had a table, CHECK constraints, a partial
   unique index and a freeze trigger, and no writer. `artifacts/README.md` said so in as many
   words: "No command writes or activates that row today."
2. **So publication could not write the ledger.** `derivations` carries a composite foreign key
   onto `rule_registry`, so writing a support row would have failed on that key. The omission was
   deliberate and documented (`gov_os-svz`) — and it meant §7.4's "withdraw only when no eligible
   support remains" had no stored support to read.

The product-visible symptom is the one that matters: a committee member's name rendering beside
"evidence=0" over 1,340 live evidence links. That is the failure this project exists to refuse.

## Decision 1 — registration is part of the bootstrap, not of a migration or a command

`spine migrate postgres` calls `infrastructure/db/migrate.py::register_packaged_rules` immediately
after `initialise_dataset`, which registers every packaged `.sql` artifact under the SHA-256 of its
own bytes, active.

**Not a migration**, for the reason `initialise_dataset`'s docstring already gives about the
`dataset_state` row: a migration's DDL is frozen at the revision it describes and must not depend
on a value a later edit can change. Both inputs here are such values — `dataset_id` is runtime
configuration (and `rule_registry`'s primary key contains it), and the digest is derived from a
file in the wheel, so a frozen digest literal would go stale the moment the artifact was corrected.

**Not a new mechanism.** This is the bootstrap step that already exists for the same class of
problem, extended. No new command, no new table, no new CLI verb.

**Not the reviewed configuration command either, and that is a limit rather than a claim.** SPEC
§3.4's "activate it through a reviewed configuration command" remains unimplemented —
`CommandKind.ACTIVATE_CONFIGURATION` still has no handler (`gov_os-svz`). What makes the bootstrap
an acceptable stand-in is that it has NO DISCRETION: it can register only the artifacts the
deployed image carries, under the digest of those exact bytes, and the reviewed act is the merge of
the `.sql` file. Three things it refuses rather than deciding:

- an existing registration whose **digest has moved** → `ArtifactDigestMismatch`. The fix is a new
  `rule_version`, never a new digest on the old row, because a digest that can be updated to match
  an edited file is a check that always passes;
- an existing registration that is **inactive** → `RuleNotActive`. Re-activating would let a
  deploy quietly undo a review;
- **two packaged versions of one `rule_id`** → refused, because `uq_rule_registry_one_active_per_rule`
  permits one active version and choosing between them would be inventing a reviewed decision.

## Decision 2 — `derivations` / `derivation_premises` is authoritative for SUPPORT; `fact_versions.explanation` is authoritative for a PUBLICATION

`fact_versions.explanation` already carried `rule`, `premises`, `decisions` and `derivations` as
JSONB. The question this ADR settles is which of the two records a reader must believe, because two
records of one thing with no stated precedence is how they drift.

**They answer different questions, and each is authoritative for its own:**

| Question | Record | Why it and not the other |
| --- | --- | --- |
| What supports this fact **now**? | `derivations` + `derivation_premises` | `eligible` is mutable (§7.4: "invalidate affected derivations when their premises are retracted"). `fact_versions` is append-only, so an explanation written at revision 7 cannot record a retraction at revision 9. |
| What supported **publication X**? | `fact_versions.explanation` | §7.2: "an old graph edge can still be explained by its original immutable records." An edge still in a lagging Neo4j must resolve to the explanation current when it was drawn, not to today's support set. |
| Is the premise list **referentially sound**? | `derivation_premises` | Foreign keys. §5.5 again: a JSONB array "would let a retracted assertion vanish from view while the derived fact it supported stayed published". |

So the explanation is a **snapshot**, not a second opinion, and it is not redundant: it is the only
thing that can answer the second question at all. The ledger is the only thing that can answer the
first.

**They cannot be allowed to disagree at the moment of writing**, and the mechanism is that both are
derived from the same `plan()` output in the same transaction — `publication_id` is a digest over
the derivation ids, so a divergence would change the fact's identity. A test asserts the equality
directly rather than trusting the construction.

**What is NOT fixed by this.** `fact_versions.explanation` names no `derivation_id` column and has
no foreign key; it is JSONB by design, because it must survive the invalidation of the rows it
names. A reader joining the explanation's ids to `derivations` may therefore find a row that is now
ineligible. That is correct and is the point of the split.

## Decision 3 — `evidence: []` is no longer expressible

A fact with genuinely no linked evidence and a fact whose evidence path could not be resolved are
DIFFERENT, and serving both as an empty list is the defect above with the ledger fixed. So
`evidence` is a discriminated union on `resolution`, following the precedent of `SeatOccupancy`,
`TenureStart`/`TenureEnd`, `SeatCardinality` and `Exclusivity`:

| Member | Means | Shape |
| --- | --- | --- |
| `linked` | The chain resolved to evidence. | `records`, **non-empty by constraint** |
| `none_linked` | The chain resolved and reached no evidence record. A claim about this fact's sourcing. | required `reason` |
| `unresolvable` | No eligible `derivations` row exists, so the chain cannot be walked. **Not a claim about evidence.** | required `reason` |

Three properties are deliberate:

1. **"Linked with nothing in it" is unrepresentable.** `records` has `min_length=1`, so the collapse
   cannot be reintroduced by a careless writer — only by deleting a constraint.
2. **`unresolvable` carries no count and no list.** There is no number that would be honest, and a
   renderer cannot accidentally `.length` it.
3. **`unresolvable` is a finding, not a resting state.** A published fact is supposed to have at
   least one eligible support path (§7.4), so this value means either the ledger was never written
   for that publication or every path was invalidated without the fact being withdrawn. The reason
   text says both.

The reader side was changed with it: `group_evidence` is TOTAL over the facts asked about, so no
call site falls back on `.get(fact_id, [])` — that default was the construct through which the two
absences became one value. The frontend's `{fact.evidence.length} evidence record(s)` is replaced
by a three-way `evidenceView`, and `unhandled(value: never)` makes a future fourth member a compile
error (ADR-0015 §7).

## Consequences

- **No backfill script.** `publish()` diffs the ledger alongside the facts, so the first pass after
  deployment writes the missing support for an already-published fact and reports `state_changed`
  so the boundary allocates the revision those rows carry. The 346 facts heal on the next command.
  A test reconstructs that state — legally, by savepoint rollback, since both ledger tables refuse
  DELETE — and asserts the backfill.
- **A publication now requires a registered, digest-matching, ACTIVE rule.** `publish()` calls
  `loader.load` before writing support (`_certify_rule`). An unregistered rule is a named refusal
  instead of an opaque `IntegrityError`, and an artifact edited after registration is refused
  rather than silently certifying SQL nobody approved. A dataset with nothing publishable needs no
  registered rule, because nothing cites one.
- **The registry's guarantee is still narrower than it looks**, and this ADR does not widen it. For
  R1 the artifact is a PREMISE FETCH that publication does not execute; the Python reducer decides
  the outcome and is versioned by nothing the registry sees (`gov_os-7g7`). A matching digest means
  the reviewed file is the deployed file. It does not mean the derivation's behaviour is pinned.
