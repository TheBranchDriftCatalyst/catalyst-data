# artifacts

The rule files. One per rule version, named `{rule_id}.{rule_version}.sql` — **the filename is
load-bearing**, because no `rule_registry` column holds a path. The loader LISTS this directory
and accepts the entry whose decomposed name equals the requested `(rule_id, rule_version)`
(`catalog.locate`, `catalog.reference_of`); a registry row's only power over the filesystem is to
refuse a file the loader already found.

Current: `r1_publication.v1.sql` — the only artifact here, and the only entry in the test suite's
`DECLARED_PARAMETERS` table. Nothing in the shipped code path RUNS it: `loader.run` is called only
from the integration tests. It is however LOADED on the publication path —
`application/publication.py::_certify_rule` calls `loader.load` before writing any `derivations`
row, so the registry row, the digest and the active flag are all checked against the rule every
derivation cites.

## Adding a rule

1. Write `{rule_id}.{rule_version}.sql`. The id must match `^[a-z][a-z0-9_]*$` and the version
   `^v[0-9]+$`, checked with `fullmatch` (not `match`, which would accept a trailing newline) in
   `loader.read` and mirrored by CHECK constraints on `rule_registry` in both the model and its
   migration. Those checks keep the registry key in one-to-one correspondence with a well-formed
   filename; they are NOT what prevents traversal. Nothing builds a path from caller input, so a
   `../…` id matches no entry — `catalog`'s docstring says so, and the refusal message in
   `errors.py` calls the regex a naming-convention check.
2. Use **named bind parameters only** — no interpolation of any kind — and `--` line comments
   only: the comment-stripping guard in the test suite asserts the file contains no `/* … */`, because a block
   comment would make its body/comment split silently wrong.
3. Nothing to do — registration is automatic, and this step used to be the gap that broke the
   product. `spine migrate postgres` calls `infrastructure/db/migrate.py::register_packaged_rules`,
   which enumerates THIS DIRECTORY and registers each artifact under the SHA-256 of its own bytes,
   active. `shasum -a 256` on the file is authoritative, because the digest is taken over the
   file's BYTES rather than decoded text, so an operator can reproduce the registered value with a
   standard tool.

   It lives in the migrate command and not in a migration for the reason `initialise_dataset`
   gives: a migration must not depend on a value a later edit can change, and both inputs here are
   such values — `dataset_id` is runtime configuration and the digest comes from a file in the
   wheel.

   **Create if absent, never modify.** An existing row whose digest has MOVED is a refusal, not an
   update (`errors.DIGEST_MISMATCH`: re-register under a NEW `rule_version`), and an existing row
   that is INACTIVE is a refusal too — re-activating it would let a deploy quietly undo a review.
   Shipping two versions of one `rule_id` is also refused, because nothing here may decide which
   is active; that decision is still SPEC §3.4's reviewed configuration command, and
   `CommandKind.ACTIVATE_CONFIGURATION` still has no handler (`gov_os-svz`).

   **The history, because it explains a P0.** For the whole life of this table nothing inserted a
   row. `derivations` carries a composite FK onto it, so publication could not write the SPEC §5.5
   support ledger; `evidence_for_facts` walks `fact → derivation → premise assertions → evidence`,
   so with no derivations every published fact served an empty evidence list — 346 facts on the
   dev cluster reporting zero evidence over 1,340 live `assertion_evidence` links.

   What the table enforces is real: a non-empty note, an activation
   timestamp on any active row, at most one active version per rule (a partial unique index), and
   a trigger freezing `(dataset_id, rule_id, rule_version, artifact_digest, registered_at)` so
   nobody can edit an artifact and then edit the number it is checked against. A derivation
   cannot cite an unregistered rule — a VALIDATED composite foreign key refuses it, exercised
   against a real database in `packages/catalyst-spine/tests/test_schema_integration.py`.
4. Declare its parameter set in `DECLARED_PARAMETERS` in
   `packages/catalyst-spine/tests/test_rule_artifacts.py`. Nothing needs adding to `catalog.py`,
   which discovers artifacts by listing this directory. Two tests then apply: the declared set
   must exactly equal what SQLAlchemy extracts from the file, so a typo'd parameter name is a
   failing test rather than a silently unfiltered query; and a coverage test asserts every
   packaged artifact has a row, so a new rule cannot arrive unchecked.

## Write the comment header as carefully as the query

For R1 the file is a premise fetch; eligibility, mode selection and fact identity all live in
Python. Its value is that the file is **a reviewable statement of what publication copies and
what it refuses to copy** — no eligibility decision, no transitive step, no as-of filter. Each
refusal is a line someone could add in a hurry, visible in a diff of this file. The refusals are
the content.

A registered `rule_version` therefore certifies PREMISE SELECTION ONLY. The Python that decides
the outcome is versioned by nothing the registry sees — a gap recorded in both the artifact's own
header and `RuleRegistry`'s docstring, because a matching digest does not pin the derivation's
behaviour.

## Two cautions

**A `--` comment mentioning a colon-prefixed token declares a bind parameter.** Extraction is a
regex with no notion of comments, pinned by a test that asserts exactly that. Write prose without
colon-prefixed tokens — and never write a `::` cast on a parameter, which SQLAlchemy does not
treat as a parameter at all (`text("SELECT :x::jsonb").compile().params` is empty). A documented
`:dataset_id` in this artifact's prose once kept the parameter declared after its `WHERE` line
was deleted; a test now re-checks the set with the comments stripped.

**`ORDER BY` is not the whole determinism story, though it is not decoration either.** Ordering
an artifact's own output is pinned by a test — dropping `ORDER BY a.id` from R1 fails it — and it
keeps a premise list from following PostgreSQL's physical row order. But the system's other
determinism properties come from elsewhere: stable derived identifiers are content digests
(`packages/catalyst-spine/src/catalyst_spine/domain/fact_identity.py`), and event ordering comes
from `(dataset_epoch, revision, event_index)` allocated under the dataset lock in the command
boundary, never from a sort inside a rule file.
