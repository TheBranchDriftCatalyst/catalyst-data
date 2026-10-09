# application

Four modules. `command_boundary.py` owns **the command boundary** — everything that changes
authoritative state goes through `execute()` — `publication.py` is SPEC §9.2 step 4, the
R1 publication pass that `execute()` runs between the command body and revision allocation,
and `intake.py` and `review.py` are command BODIES: the writer for one source-intake batch,
and the writer for one SPEC §5.4 review decision.

**Those two bodies are the whole input side of the system, and until `review.py` existed the
second half was missing.** Intake lands every assertion `pending` and says so; assessment is
derived from accepted decisions, publication publishes only accepted facts, and the canonical
read API serves only published facts — so `published_facts` was empty for every input the
system could be given. `CommandKind.RECORD_DECISION` was a bare enum member with no handler,
and `review_decisions` was read by `publication.py` and written by nothing outside tests.

SPEC §9.1 requires seed import, manual editing, fixture replay, later ingestion, and
tool-driven writes to all call the same typed service. **`intake.py` is the first production
caller**, reached from `spine intake <source> --snapshot <dir>`; `review.py` is the second,
reached from `spine decide <assertion-id> --decision … --reason … --actor …`. `spine seed
apply` still exits with a not-implemented message, the HTTP surface exposes only the three
health endpoints and `/v1/projection-status` (all reads) — a decision-writing endpoint is a
separate architectural question (ADR-0013 §5) and deliberately not opened here — and
`catalyst_spine.adapters` is an empty package.

What is checkable today: the only `INSERT` statements anywhere in the spine's source are in
this package — two in `command_boundary.py` (`domain_events` and `command_receipts`), the
canonical-publication writes in `publication.py` (`fact_versions`, `published_facts`,
`published_tenures`, `publication_findings`), five in `intake.py` (`entities`,
`external_identifiers`, `evidence_records`, `assertions`, `assertion_evidence`) and one in
`review.py` (`review_decisions`) — and no spine code opens a Neo4j write at all.
`review.py` issues **no `UPDATE` and no `DELETE` at all**, which is the mechanism rather than
the backstop: `review_decisions` is append-only by trigger, so a changed mind is a new
decision carrying `supersedes_decision_id`, and
`packages/catalyst-spine/tests/test_review.py` asserts the absence from the module's own AST
rather than from a grep over its prose.

"No adapter writes canonical tables directly" now holds **structurally** for both writers
that exist rather than for want of a writer. `intake.py` takes an already-parsed
`IntakeBatch` VALUE and runs inside `execute()`'s transaction; the file reading and the
digest verification live in `infrastructure/intake/`, which this package does not import.
`review.py` takes a `DecisionProposal` VALUE for the same reason, and reads the assertion's
`claim_kind` from storage rather than from the caller so SPEC §5.2's publishability gate runs
against what the assertion actually is. It is still only the import contract below that
*enforces* anything, and it covers this package only.

## What the boundary owns

A command body appends its own domain rows and returns a description of what changed; the
boundary owns everything that must be identical for every writer, in this order:

1. The dataset lock — `SELECT … FOR UPDATE` on that dataset's single `dataset_state` row. The
   revision counter lives in that locked row rather than in a sequence, because a sequence
   hands out numbers before commit, so gaps and reordering are both possible and neither is
   detectable afterwards.
2. The epoch check. A restored or reset database is a new lineage, and revision numbers from
   two lineages are not comparable. A dataset with no `dataset_state` row at all raises the
   same error, though its message wrongly blames `spine migrate postgres`: that command only
   applies Alembic migrations, and nothing in the shipped code inserts the row — only the
   integration fixture. A defect in the message, not in the check.
3. The idempotency decision: same key and same canonical payload (a sha256 of the canonical
   JSON) returns the **original** receipt — rebuilt from the stored response rather than
   recomputed, so graph lag cannot change it. `test_a_replay_returns_the_byte_identical_receipt`
   in `packages/catalyst-spine/tests/test_command_boundary_integration.py` asserts the two
   receipts are identical as canonical JSON rather than field-by-field. Same key with
   different content is a conflict. **This step precedes the revision precondition**, and that
   order is load-bearing: `decide()` runs first and `expected_revision` is checked only on the
   PROCEED path, so a retry arriving after another writer advanced the dataset replays rather
   than reporting a conflict for a command that already committed.
4. The publication pass — SPEC §9.2 step 4, `PublicationStep`, defaulting to
   `publication.publish`. It runs **after** the body, so it sees the rows the body appended in
   the same uncommitted transaction, and **before** allocation, so what it changed counts
   towards whether a revision is owed. `state_changed` is the OR of the body's and the
   publication diff's: a body that appends a review decision changes nothing publishable by
   itself, and the publication it triggers is the authoritative mutation. It is a boundary
   step rather than a body's job because the writer that forgot to call it would append an
   accepted assertion that silently never published.
5. Revision allocation — **after** both run, because whether a revision is owed is a fact
   about what was actually changed, not what was intended. An idempotent replay must not burn
   one, and a second publication pass over unchanged inputs issues no statement at all.
6. The outbox — `domain_events`, written in the same transaction as the change, and only when
   the body or the publication diff reported one. `Mutation` refuses to be constructed with
   events and `state_changed=False`, so a no-op cannot emit a false notification. ADR-0014
   makes the R4 diff the only writer of `domain_events`, so publication events are derived
   from the diff rather than hand-emitted.
7. The durable receipt. Written on the no-op path too, with `commit_state` NO_OP and no
   committed revision.

## Forbidden inside the transaction

No Neo4j write, no HTTP fetch, no model call, no file write, no notification. Three mechanisms
stand behind that, because a comment is not enforcement — but they are not equally strong:

- **The import contract**, named "The command boundary reaches nothing external (SPEC §9.2)",
  forbids this package from reaching `neo4j`, `httpx`, `urllib`, `urllib3`, `requests` or
  `socket` anywhere in the import graph, including transitively. The strongest of the three:
  it runs in `make check` (`lint-imports`), and
  `packages/catalyst-spine/tests/test_import_contracts.py` writes a two-hop `httpx` import
  into this very directory and asserts the contract catches it, so it is known not to be
  vacuous. It says nothing about a file write or a model call.
- **A runtime tripwire test** — `test_nothing_external_is_touched_inside_the_transaction` —
  patches `Path.write_text`, `Path.write_bytes`, `httpx.Client.request` and
  `neo4j.GraphDatabase.driver`, runs a real command against a real PostgreSQL, and asserts
  none of them fired. It is the only check that covers the file write, and it is
  `integration`-marked, so it runs under `make test-integration` with Docker available, not in
  the default offline suite.
- **The shape of what a body is given.** `CommandContext` carries a SQLAlchemy `Connection`,
  the envelope, the actor id, and the revision read under the lock — no driver, no client, no
  path. A body has nothing to reach for. (`execute_with_retry` does take an `engine`, typed
  `Any`; that is the PostgreSQL engine it opens the transaction on, and it is the one
  unconstrained parameter in the module.)

Nothing here forbids a model call except the absence of anything to call it with.

## Retries

Only serialization and deadlock failures are retried — SQLSTATE `40001` and `40P01`,
identified by SQLSTATE rather than by exception class, because the driver maps several
distinct conditions onto one Python type and only those two are transient. Anything that is
not a `DBAPIError`, and any `DBAPIError` outside that set, propagates on the first attempt: a
validation error or a conflict does not become true on the second try, and a client retrying
one is in a loop. The final attempt re-raises rather than retrying, so the loop cannot
silently exhaust.

## The support ledger — what publication writes, and what it used to not write

`derivations` and `derivation_premises` ARE written, as of the fix for the P0 below. They were
not, and the reason was real at the time: `derivations` carries a composite foreign key onto
`rule_registry` and nothing anywhere registered a rule (`gov_os-svz`), so writing the ledger
would have made every publication fail on that key.

**What the omission cost.** `api/reads.py::evidence_for_facts` resolves `published fact →
derivation → premise assertions → evidence`, and that is the only chain the schema has —
`assertion_evidence` links evidence to ASSERTIONS, so no shortcut from a fact to its evidence
exists. With `derivations` empty every published fact served `evidence: []`: on the dev
cluster, 346 facts reporting zero evidence over 1,340 live `assertion_evidence` links, and the
UI rendering each as "0 evidence record(s)". An absence rendering as a finding.

**What closed it.** `infrastructure/db/migrate.py::register_packaged_rules`, called by `spine
migrate postgres` beside `initialise_dataset`, registers each packaged artifact under the
digest of its own bytes — so the foreign key is satisfiable on any migrated database.
`publish()` then diffs the ledger alongside the facts: new paths are inserted, paths the plan
no longer produces are UPDATEd `eligible = false` (SPEC §7.4 — never deleted), and an unchanged
recompute writes nothing because a `derivation_id` is a content digest.

**Which record is authoritative.** `derivations` / `derivation_premises` is authoritative for
what supports a published fact NOW; `fact_versions.explanation` is authoritative for how one
publication was explained AT THE TIME. The ledger is the only one of the two that can change
when a premise is retracted — `fact_versions` is append-only — so a reader asking "is this
still supported" must read the ledger, and a reader asking "what supported publication X" must
read that publication's explanation. They are written from the same values in the same
transaction, and a test asserts they agree.

## What publication still does NOT write, and why

Stated here as well as in `publication.py`'s docstring, because a reader looking for one of
these needs to find the answer from either direction:

- **The R1 rule artifact is not executed.** `r1_publication.v1.sql` takes the eligible
  assertion set as a bound parameter and omits `claim_kind`, so it cannot serve a path where
  eligibility is computed inside the planner. The assertions are read by a reviewed SELECT in
  `publication.py` instead of by a digested artifact. The artifact IS now verified before any
  derivation cites it (`_certify_rule` → `loader.load`): registered, digest unmoved, active.
  Verification is a smaller claim than execution and the artifact's own header says how much
  smaller — a `rule_version` "certifies PREMISE SELECTION ONLY".
- **Two SPEC §9.4 event types are unreachable** from a published-fact diff —
  `spine.assertion.assessed.v1` and `spine.assertion.conflicted.v1` — and nineteen predicates
  have no event type at all. Both are declared gaps counted on `PublicationOutcome`, not
  silence; widening the feed is `gov_os-9jj`.
