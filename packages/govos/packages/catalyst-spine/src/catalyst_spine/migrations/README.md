# migrations

Alembic owns the PostgreSQL schema. `versions/` holds the revisions; `env.py` wires the metadata.

```
uv run spine migrate postgres   # upgrade to head
uv run spine migrate status     # database revision vs the revision this build carries
```

**Not `make migrate`, for now.** It runs `spine migrate postgres`, then `spine migrate neo4j` —
registered but unimplemented, printing a refusal and exiting 1 by design (`_not_implemented` in
`packages/catalyst-spine/src/catalyst_spine/cli.py`), so no Makefile target can report success for
work that did not happen. The Alembic upgrade runs and commits first; the target then fails. Use
`spine migrate postgres` directly until the Neo4j projection-schema migrations land.

`migrate postgres` is idempotent — a second run against an up-to-date database is a no-op, which
makes it safe in a container start-up path. `test_the_migration_is_idempotent` in
`packages/catalyst-spine/tests/test_schema_integration.py` asserts that on a throwaway database:
upgrade, upgrade again, compare the revision. Marked `integration`, so it runs under
`make test-integration`, not `make test`.

`migrate status` exits non-zero when the database revision differs from the build's head — a
check, not just a report.

## Two rules that are not style

**A migration must not read a live Python value.** Its DDL is frozen at the revision it
describes. The baseline once imported the mutability lists from the models package, so the next
table added to one — and `PARTIALLY_IMMUTABLE_TABLES` did gain `rule_registry` in the very next
revision — would have made the *baseline* create a trigger on a table it does not create, failing
a fresh install at its last step, after all twenty-one of its tables were in place. The trigger
loops really are the last thing `upgrade()` does. Revisions now carry frozen copies named
`_..._AT_THIS_REVISION`, with a comment saying why. A migration may legitimately diverge from
today's models; that is what later revisions are for.

Nothing checks this automatically: no test reads the revision files looking for imports of live
constants, and the baseline's own comment is explicit that none would have caught the original
("nothing in the test suite would have caught it, because every test runs the whole chain"). The
rule is held by review, not by a gate.

**There must be exactly one head.** Two concurrent revisions branch the graph, and
`alembic upgrade head` then fails outright for everyone. `test_there_is_exactly_one_migration_head`
in `packages/catalyst-spine/tests/test_models.py` asserts the count against `migrate.heads()`,
offline, and names the merge command in its failure message.

## Naming is deterministic — and prefixes once, not twice

Constraint names come from the convention in `../infrastructure/db/base.py`. Because `env.py` sets
`target_metadata`, Alembic builds its throwaway `MetaData` with that convention and applies it to
names passed to `op.create_check_constraint` and `op.drop_constraint(..., type_="check")`: a SHORT
name becomes `ck_<table>_<name>`, and a name that is ALREADY the database name gets prefixed a
second time. `op.f()` marks a name as already conventional — which is why the head revision wraps
its `fact_versions` constraint names in it, those being literal `pg_constraint` names, checkable
by eye.

```mermaid
flowchart TD
  A["name passed to create_check_constraint or drop_constraint"] --> B{"wrapped in op.f?"}
  B -->|"yes"| D["used verbatim as the pg_constraint name"]
  B -->|"no"| C{"already a full ck_ name?"}
  C -->|"no, a SHORT name"| F["ck_table_shortname, correct"]
  C -->|"yes"| G["ck_table_ck_table_name, over 63 chars, hash-truncated"]
  G --> H["DROP fails: constraint does not exist"]
```

One site in that revision's `downgrade()` misses the wrapper — a live defect. It passes the full
name `ck_published_tenures_a_published_tenure_covers_at_least_one_day` to `op.drop_constraint`
bare, and `alembic downgrade --sql` emits

```
ALTER TABLE published_tenures DROP CONSTRAINT ck_published_tenures_ck_published_tenures_a_published_t_a85b;
```

— doubled, then truncated with a hash because it exceeds PostgreSQL's 63-character identifier
limit. The matching `upgrade()` creates that constraint under the undoubled name, so this step
would fail with "constraint does not exist". Verified by generating the offline SQL in both
directions; not fixed here, because this README does not own the revision.

## Write the downgrade

Every revision's downgrade should return the schema to its previous state, including dropping
constraints the upgrade added. A broken or lossy downgrade is only discovered when someone needs
it — and nothing in this repository runs `downgrade` at all, in any test or gate. The
double-prefix bug above is what that absence costs: it was found by reading the emitted SQL, not
by a failing test.

A downgrade that cannot be honest should FAIL rather than guess, and the head revision's does:
restoring `NOT NULL` on `fact_versions.publication_mode` raises if any withdrawn version exists,
because there is no truthful mode to supply for one. That is a refusal, not the defect above.
