# infrastructure/intake

Reading a retrieved source snapshot off disk and turning it into a proposal.

```
a directory of bytes + intake-manifest.json
  -> snapshot.load()          verify every declared sha256 against the bytes
  -> ADAPTERS[source](...)    parse into a domain IntakeBatch
  -> application/intake.py    write it through execute()
```

## What this package does not do

**It does not fetch.** There is no HTTP client in it and no dependency that could supply
one. ADR-0013 §5 makes the dependency between the two packages single-directional —
`congress-wtf` acquires, the spine decides — and ADR-0012 §4 puts the boundary at the
silver→gold step: "`congress-wtf` proposes, the command API decides." The input here is
bytes someone else already retrieved.

That is also why the offline test suite needs no network mocking. There is nothing to mock.

**It does not decide.** An adapter returns values. It writes no row, opens no connection,
and records no review decision. Acceptance is a separate act with its own actor and its own
policy version (SPEC §5.4).

**It does not resolve `eco://` refs.** `evidence_records.artifact_ref` points into the stone
layer that `congress-wtf` owns, and ADR-0013 §5 names resolving it as the subtle way the
dependency arrow reverses. Intake writes the verified digest into `content_sha256` and
leaves `artifact_ref` NULL.

## The sidecar

Every snapshot directory carries an `intake-manifest.json`. It is read by
`snapshot.py`, which verifies each declared `content_sha256` against the file on disk and
raises on a mismatch — ADR-0008's "hash-verify-on-read with hard failure".

Two of its fields have no default and never will:

| Field | Why there is no default |
| --- | --- |
| `retrieved_at` | A `datetime.now()` fallback would stamp an observation date on data nobody observed today. If the manifest does not say when the bytes were fetched, they have no observation date. |
| `population_scope` + `window` | ADR-0008 §6: "A batch that cannot state its completeness is rejected at intake, not accepted as complete." Free text rather than a boolean, because ADR-0013 §2 notes a boolean "licenses 'missing ⇒ departed' as the default operating mode". |

`as_of` must be PRESENT and may be `null`. The distinction is
POSTGRES_PROJECTION.md §2's: `null` records that the author looked and the source publishes
no currency date; an absent key records only that nobody asked.

Two sidecars are committed:

- `docs/grounding/authorities/congress-legislators/intake-manifest.json` — the real
  snapshot. Every field except `population_scope` and `window` is copied from the matching
  entry in `docs/grounding/authorities/MANIFEST.json`, and the two files are not derived
  from each other.
- `packages/catalyst-spine/tests/fixtures/congress-legislators/intake-manifest.json` — the
  offline fixture, whose own `notes` field states the exact trim rule.

## Adding a source

Four steps, none of which is a change to an existing adapter:

1. Write `your_source.py` with a `build(snapshots) -> IntakeBatch` and a `SOURCE_ID`.
2. Add one entry to `ADAPTERS` in `__init__.py`.
3. Commit a trimmed snapshot plus its sidecar under
   `packages/catalyst-spine/tests/fixtures/`, and register the directory in
   `docs/components.toml`.
4. Write the tests. `packages/catalyst-spine/tests/test_intake.py` is the pattern.

`packages/catalyst-spine/src/catalyst_spine/domain/intake.py` does the enforcing, so a new adapter inherits the rules rather than
restating them: an interval-bearing predicate is refused, an unregistered qualifier is
refused, an entity type the predicate does not accept is refused, and a dangling
observation endpoint is refused. The design reasoning is in
`docs/design/ingestion-first-source.md`.

## Registered sources

| `SOURCE_ID` | Files | Produces |
| --- | --- | --- |
| `congress-legislators` | `committees-current.yaml`, `legislators-current.yaml`, `committee-membership-current.yaml` | 49 Organization entities (`unresolved`), 531 Person entities, 1,340 `REPORTED_MEMBER_OF` observations |

The counts are of the full retrieved snapshot. The committed fixture is a trimmed subset:
3 committees, 18 member rows, 17 legislator records.
