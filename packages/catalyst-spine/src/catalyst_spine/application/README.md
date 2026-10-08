# application

One module, one job: **the command boundary**. Everything that changes authoritative state
goes through `execute()` in `command_boundary.py`.

SPEC §9.1 requires seed import, manual editing, fixture replay, later ingestion, and
tool-driven writes to all call the same typed service. **The boundary has no production caller
today:** `spine seed apply` exits with a not-implemented message, the HTTP surface exposes
only the three health endpoints and `/v1/projection-status` (all reads),
`catalyst_spine.adapters` is an empty package, and the only callers of `execute()` and
`execute_with_retry()` in the repository are tests.

What is checkable today: the only `INSERT` statements anywhere in the spine's source
are the two in `command_boundary.py` — `domain_events` and `command_receipts` — and no spine
code opens a Neo4j write at all. "No adapter writes canonical tables directly, and no
submitter writes Neo4j" is therefore true, but true because those writers have not been built,
not because a gate would stop them. The one mechanism that *would* is the import contract
below, and it covers this package only.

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
4. Revision allocation — **after** the body runs, because whether a revision is owed is a fact
   about what the body did, not what it intended. An idempotent replay must not burn one.
5. The outbox — `domain_events`, written in the same transaction as the change, and only when
   the body reported one. `Mutation` refuses to be constructed with events and
   `state_changed=False`, so a no-op cannot emit a false notification.
6. The durable receipt. Written on the no-op path too, with `commit_state` NO_OP and no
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
