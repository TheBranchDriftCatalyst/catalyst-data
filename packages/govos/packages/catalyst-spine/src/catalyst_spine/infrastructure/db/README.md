# db

PostgreSQL persistence. `base.py` holds the declarative base and the constraint naming
convention; `constraints.py` generates CHECK constraints from the domain enums; `migrate.py`
gives programmatic Alembic access so `spine migrate postgres` works inside a container;
`models/` holds the tables.

## Constraint names are deterministic, and that is not cosmetic

Without a naming convention PostgreSQL invents names for unnamed constraints, Alembic's
autogenerate cannot match an existing constraint to a model one, and every revision proposes
dropping and recreating constraints that did not change — the history becomes unreadable and
`make migrate` stops being a safe no-op.

## CHECK constraints are generated from the enums

`enum_check` builds the SQL from `packages/catalyst-spine/src/catalyst_spine/domain/enums.py`,
so a closed vocabulary has one definition rather than two that drift. The trap, recorded in the
domain README: naming an enum does not pin its members, so a vocabulary the schema depends on
needs a test asserting its members explicitly — otherwise a generated CHECK can silently stop
admitting the value the project exists to represent.

## Two bugs worth knowing before you add a constraint

**A bind parameter can be swallowed.** A CHECK written with a `:name`-shaped literal had the
token consumed as a bind parameter and compiled to something else entirely — so the deployed
constraint rejected the wrong string and accepted exactly what it existed to prevent.
`alembic check` could not see it, because autogenerate renders the model the same wrong way.
`packages/catalyst-spine/tests/test_models.py` now scans every CHECK constraint in the metadata
for the same accident: a CHECK is a static predicate, so a bind parameter of any kind is itself
the defect. The scan reaches no further — the exclusion constraint's `where` clause and the
partial-index predicates are not CHECK constraints and are not inspected, so a colon-prefixed
token in one of those would still pass. None of them carries one today.

**A constraint can be vacuous.** `daterange` is a discrete range type, so PostgreSQL
canonicalises every literal on input — a constraint asserting the canonical form is true for
every possible row and can never fail. A second instance: an **empty** range makes
`lower_inf`/`upper_inf` false, `upper()` NULL, and `&&` false against everything including
itself, so three constraints and an exclusion index all passed while admitting three substantive
occupants of one seat.

Before adding a CHECK, ask what single change to the data would make it fail. If you cannot name
one, it is decoration.

See `ARCHITECTURE.md` for the mutability classification and where the one exclusion constraint
lives.
