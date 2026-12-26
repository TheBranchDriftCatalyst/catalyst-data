# db — architecture

## The record graph, as the foreign keys actually draw it

```mermaid
erDiagram
    ENTITIES ||--o{ EVIDENCE_RECORDS : "source_system_id"
    ENTITIES ||--o{ ASSERTIONS : "subject_id / object_id"
    ENTITIES ||--o{ FACT_VERSIONS : "subject_id / object_id / via_seat_id"
    ENTITIES ||--o{ PUBLISHED_TENURES : "seat_id / person_id"
    ASSERTIONS ||--o{ ASSERTION_EVIDENCE : "cites"
    EVIDENCE_RECORDS ||--o{ ASSERTION_EVIDENCE : "cited by"
    ASSERTIONS ||--o{ REVIEW_DECISIONS : "decided"
    ASSERTIONS ||--o{ CONFLICT_MEMBERS : "in conflict"
    CONFLICTS ||--o{ CONFLICT_MEMBERS : "has members"
    REVIEW_DECISIONS |o--o{ CONFLICTS : "resolution_decision_id"
    ASSERTIONS ||--o{ DERIVATION_PREMISES : "is a premise of"
    DERIVATIONS ||--o{ DERIVATION_PREMISES : "rests on"
    RULE_REGISTRY ||--o{ DERIVATIONS : "rule binding"
    FACT_VERSIONS ||--o| PUBLISHED_FACTS : "current pointer"
    FACT_VERSIONS ||--o{ PUBLISHED_TENURES : "publication_id"
    PUBLISHED_TENURES {
        daterange tenure
        text capacity
        boolean exclusivity_enforced
        text end_openness
    }
```

Verified foreign keys only; 9 of the 22 tables are omitted — `dataset_state` (which almost
everything references), `interpretation_runs`, `seats`, `entity_aliases`,
`external_identifiers`, `configuration_versions`, `domain_events`, `command_receipts`,
`projection_checkpoints`. Note what is *not* drawn: no foreign key runs from `fact_versions`
or `derivations` to `assertions` — support reaches a derivation only through
`derivation_premises`.

## Three mutability classes, and forgetting to *classify* fails

Every table is classified in `models/__init__.py` — 9 append-only, 2 partially immutable,
11 mutable, 22 in total — and `packages/catalyst-spine/tests/test_models.py` asserts the three
lists cover every table in the metadata, name no table that does not exist, and are disjoint.
A new table is therefore a deliberate choice, not a default.

```mermaid
flowchart TD
    AO["Append-only: 9 tables"] --> FN1["spine_refuse_mutation: refuses UPDATE and DELETE"]
    PI["Partially immutable: 2 tables"] --> DV["derivations"]
    PI --> RR["rule_registry"]
    DV --> FN2["spine_derivation_identity_is_immutable: column names hardcoded"]
    RR --> FN3["spine_frozen_columns_are_immutable: columns from TG_ARGV, use for new tables"]
    FN2 --> EFF["refuses DELETE, freezes the named columns on UPDATE"]
    FN3 --> EFF
    MU["Mutable: 11 tables"] --> NG["no trigger"]
```

**Append-only** because evidence, assertions, decisions, interpretations and published
*versions* are history; retraction does not erase it. `domain_events` and `command_receipts` are in the
same list for a different reason — SPEC §9.3 requires a receipt to be stable across retries.

The partially-immutable class resolves a genuine tension: invalidating a derivation requires
writing to it, while an old published explanation must keep citing the rule that actually
produced it — a rewritable rule binding would make a published explanation silently cite a
different rule, a corrupted audit trail that nothing would report. `rule_registry` joined the
class later for a related reason rather than the same one: `active` and `activated_at` must
move, so a blanket append-only trigger would make activation impossible, while a rewritable
`artifact_digest` would let someone edit an artifact and then edit the number it is checked
against, making the loader's digest comparison theatre.

The two trigger functions are not interchangeable, which matters before adding a third table:
`spine_derivation_identity_is_immutable` hardcodes the derivation column names;
`spine_frozen_columns_are_immutable` takes its protected columns from `TG_ARGV` and is the one
to use for new tables. The generic one also refuses a trigger declared with zero arguments, and
a frozen column name that does not exist — either would permit every UPDATE while looking
installed.

**Triggers rather than role grants**: the three-role separation does not exist yet in the
deployment — the `CatalystCNPGAppDB` claim exposes only `database`, `owner` and
`credentialsSecret` (`ROADMAP.md` Phase 5, `docs/adr/0006-deployment-k8s-argocd.md`). A trigger
is in force whichever role connects; a grant that has not been created is enforcement that
exists only in a document.

**The gap in "forgetting fails".** The classification test is a statement about the *models*.
The triggers are created by migrations from **frozen copies** of the lists (next section: why
they must be frozen), and nothing compares a frozen copy against the live list — nor queries
`pg_trigger` at all. So adding a table to `APPEND_ONLY_TABLES` without writing the matching
`CREATE TRIGGER` in a new migration passes the whole suite and ships an unprotected table. The
two lists happen to agree today. The integration suite exercises the refusal on `assertions`,
`fact_versions`, `derivations` and `rule_registry`; the other seven protected tables are
covered by the migration loop, not by a test.

**The mutable class is not one thing, and is *not* uniformly "derivable from the append-only
history".** `published_facts`, `published_tenures`, `dataset_state` and
`projection_checkpoints` are current pointers and operational checkpoints — projections of the
append-only history, which is SPEC §10.1's own justification. The other seven are not.
`entities`, `seats`, `entity_aliases` and `external_identifiers` are canonical identity rows,
freely overwritable with no log: `Entity.id`'s docstring calls it immutable, yet no trigger
freezes it — only the CHECK tying its type segment to `entity_type`, plus whatever foreign keys
happen to reference the row, constrain an UPDATE. `conflicts` and `conflict_members` record
*which* assertions were in conflict and which decision resolved it, and are overwritable too —
SPEC §10.1 does not name conflicts in its append-only list, so the classification is a
defensible reading of the spec, not a claim that the content is derivable.

## One exclusion constraint, and its scope is the whole decision

Occupancy exclusivity applies to **eligible published institutional tenures** — never to
assertion storage. A constraint on assertions would reject the write, and the spine must *store*
the conflicting candidate and surface a conflict. (SPEC §10.1's word is *eligible*;
`published_tenures` carries no eligibility column, so nothing in the constraint itself tests
eligibility — the exclusion's predicate is capacity, `exclusivity_enforced`, and end openness.)

Both halves are enforced by `packages/catalyst-spine/tests/test_models.py`: the metadata
contains *exactly one* `ExcludeConstraint` and it is
`no_two_substantive_occupants_of_a_singular_seat` on `published_tenures`; and separately,
`assertions` carries neither an exclusion nor a unique constraint **nor a unique index** over
subject+predicate — the index spelling being the door a well-meaning performance change would
use.

It is also **partial** for a reason. A plain per-seat exclusion would reject the second occupant
of every collective body, and the obvious fix — a slot number — would manufacture exactly the
per-position identity the domain refuses: a statute fixing the *number* of members confers no
identity on individual memberships. So it applies only where its scope matches the domain
(`exclusivity_enforced`, which a CHECK ties to `cardinality_at_publication = 1` so the flag
cannot disagree with the number it came from).

Where it does not, the intended answer is application validation under the dataset lock,
converting a violation into a `Conflict` row rather than letting the database raise at the
caller. **That is the design, not the current state.** No code outside the models and the
migrations touches `published_tenures`; publication and the assessment reducer are open work
(`gov_os-m2y.6`), so nothing enforces the count for a cardinality-N seat today.

Three further scope decisions, two of them forced by a measured failure:

- Only **substantive** occupancy is exclusive — design, not a bug fix: SPEC §3.3 keeps acting,
  substantive and delegated service distinct, and an acting official overlapping the
  officeholder is ordinary government, not a conflict.
- Only **closed or genuinely current** tenures participate. `an_open_tenure_states_why` is a
  biconditional, so setting `end_openness` *forces* an unbounded upper bound: a tenure that
  definitely ended but whose end date was never recorded is stored unbounded, so it overlapped
  and blocked every successor — absence of a date becoming presence of a tenure. Verified
  against PostgreSQL 17.6 on an ordinary succession.
- **Empty ranges are refused outright** — a CHECK closing a hole, not a narrowing. An empty
  `daterange` made `lower_inf`/`upper_inf` false, `upper()` NULL, and `&&` false against
  everything including itself, so three constraints and the exclusion index all passed while
  admitting three substantive occupants of one seat. Reachable from ordinary data: a one-day
  appointment written `[d, d)` is empty in half-open form.

**What this moves to the application — two classes, from two different constraints**, tracked
as `gov_os-tgd`, and neither is detected today:

1. **Openness-mediated overlap**, from the second decision above: two overlapping substantive
   tenures on a cardinality-1 seat where either carries `end_unknown` or
   `ended_date_unrecorded`. The database cannot distinguish "A left before B arrived" from "A
   and B overlapped" without inventing A's departure date.
2. **Unknown-start occupants.** `fact_versions` admits `valid_from IS NULL` with a
   `start_openness`, but `a_published_tenure_has_a_known_start` refuses `lower_inf(tenure)` — so
   an unknown-start published fact has **no tenure row at all**, and two such occupants of a
   cardinality-1 seat are invisible to the exclusion. An exclusivity check written as a SELECT
   over `published_tenures` is therefore **incomplete by construction**: it must also walk
   published facts with no tenure row, or it reports no conflict because it looked at nothing.
   Admitting an unbounded lower bound instead would be the mirror image of the first bug: "we
   did not record when B started" would become "B conflicts with every officeholder who ever
   held the seat".

Both gaps are pinned by integration tests
(`packages/catalyst-spine/tests/test_schema_integration.py`) that assert only that the storage
*supports* the handoff — they deliberately do not claim detection exists.

## Why a migration must not read a live Python value

A migration's DDL is frozen at the revision it describes. The baseline once imported the
mutability lists from the models package, so the next table added to a list would have made the
**baseline** create a trigger on a table it does not create — failing a fresh install at the
last step, with all twenty-one baseline tables already in place. Found while adding
`rule_registry`, and no test would have caught it: every test runs the whole chain, and the
list happened to match at the one revision that existed. Both migrations now carry frozen
copies with a comment saying why.

The same rule applies to any constant a *migration* captures: `MAX_QUERYABLE_DATE_SQL` in
`models/claims.py` is a literal kept in step with the domain constant by a test rather than
imported, because an import would make the DDL depend on a value a later edit could change
without producing a migration.

The deliberate exception is a CHECK generated from a closed enum. `constraints.py` reads the
enums at import time on purpose: changing a member changes the generated SQL, Alembic
autogenerate then reports a constraint diff, and the migration is the review point. The hazard
is a value that can change *without* surfacing a diff — not a generated one that cannot.
