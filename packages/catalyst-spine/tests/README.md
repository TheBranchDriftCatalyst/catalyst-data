# tests

```
make test              # offline. No databases, no network.
make test-integration  # starts a throwaway PostgreSQL container. Docker required.
```

## Three markers

| Marker | Meaning |
| --- | --- |
| *(none)* | Offline. Must pass with no database and no network. |
| `integration` | Needs Docker. The fixtures start one throwaway PostgreSQL container per session. Deselected by default. |
| `repo_tree` | Inspects the repository rather than the installed distribution. Deselected by the wheel-only run. |

`--strict-markers` is on, so a marker name outside that list is an error, not a silent no-op. A
fourth marker, `slow`, is declared and used by no test.

`pyproject.toml` declares `integration` as "requires real PostgreSQL and Neo4j (SPEC §17.3)", and
the `make test-integration` comment agrees. **That is the intent, not the present state.** No test
here starts a Neo4j container or opens a Neo4j driver connection; all 96 integration tests pass
against a PostgreSQL container alone. The graph half of SPEC §17.3 is a gap, not a covered surface.

The `repo_tree` marker matters, though not for the reason first written here.
`make test-spine-isolated` builds a wheel into a fresh temporary directory, installs it with
`uv run --isolated --no-project`, and runs `pytest packages/catalyst-spine/tests` — **from the
repository**, so repository paths are present. Verified by running it: the tests in
`packages/catalyst-spine/tests/test_documentation_system.py` pass unchanged there. The marker
earns its place on the other module. `packages/catalyst-spine/tests/test_import_contracts.py`
runs `lint-imports`, whose `root_packages` include `congress_wtf` — the package that run
deliberately omits — so it exits with "Could not find package 'congress_wtf' in your Python path"
and the independence contract cannot be evaluated there at all. That failure would read as a
packaging defect, which is why it is deselected. (`test_documentation_system.py`'s own docstring
still gives the missing-`docs/` reason for its marker; that reason is wrong, while the marker
itself is harmless.)

## The non-vacuity bar

Several audits of this suite have found real defects **in the tests themselves**, so the
conventions below are documentation, not folklore.

**A test must be able to fail for the reason it names.** Before committing to an assertion, name
the single change to the implementation that makes it fail. If you cannot, it is decoration.

Patterns actually found here:

- A constraint test that cannot fail because PostgreSQL **canonicalises range literals on
  input**, so a constraint asserting the canonical form holds for every possible row.
- An enum test reading iteration instead of `__members__`. **Iteration skips aliases**, so a
  duplicate-value check passed vacuously.
- A timestamp comparison the database makes identical — `now()` is transaction-scoped, so two
  values written in one transaction are equal by construction.
- A property test whose `assume()` discards every falsifying input, so the implication holds
  **vacuously**. Check what a strategy actually generates: one property advertising a hundred
  examples reaches the assertion it exists for a median of six times per run — range 2-13 over 30
  seeded runs — and its other ~94 draws assert nothing.
- A property test checking only the direction a degraded answer satisfies for free.
- A refusal test whose match is absent, empty, or broad enough to pass when the **wrong**
  constraint fires. Name the constraint.
- A test asserting a mechanism ("this name is in this list") rather than a property — it passes
  forever once someone edits the list.
- A non-strict `xfail`, which goes silent the moment it starts passing. Guarded against here
  rather than found here: the suite's single `xfail` is `strict=True` and carries a companion test
  pinning the current failure mode, because `xfail` swallows ANY failure, a typo included. Nothing
  enforces it globally — `xfail_strict` is not set, so the next bare `xfail` is non-strict by
  default.

**Always include a control.** Two tests asserting refusal are both satisfied by an implementation
that refuses everything — a worse defect than the one under test. A convention, not a gate:
nothing counts controls. The one mechanical half lives in `conftest.py`, where the `refuses`
helper asserts its match string is non-empty, because an empty match always passes.

## Mutation testing

Set `PYTHONDONTWRITEBYTECODE=1` and purge `__pycache__` between cycles. A mutate-then-restore
cycle that writes the same byte count within the same second leaves a stale bytecode file Python
considers valid — invalidation is mtime-in-seconds plus size, not content — so the restored source
is ignored and the verdict is a cache artifact.
