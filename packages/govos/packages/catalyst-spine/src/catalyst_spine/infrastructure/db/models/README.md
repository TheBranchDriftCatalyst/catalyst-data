# models

Twenty-two tables in four modules. The modules are not SPEC §10.1's record groups: §10.1 names
six, and the mapping is not one-to-one.

```mermaid
flowchart LR
  G1["Identity"] --> M1["identity.py"]
  G2["Claims"] --> M2["claims.py"]
  G3["Meaning"] --> M3["meaning.py"]
  G4["State / configuration"] -->|"configuration_versions only"| M3
  G5["Commands / integration"] --> M4["operations.py"]
  G6["Projection operations"] --> M4
```

`configuration_versions` is the only table of the State/configuration group that exists here; it
sits with the versioned-definition machinery.

| File | Tables |
| --- | --- |
| `identity.py` | `dataset_state`, `entities`, the constrained `seats` extension, aliases, external identifiers. |
| `claims.py` | `evidence_records`, `assertions`, their link table, `interpretation_runs`, `review_decisions`, conflicts and their members. |
| `meaning.py` | `configuration_versions`, the rule registry, `derivations` and premises, `fact_versions`, `published_facts`, `published_tenures`. |
| `operations.py` | `command_receipts`, `domain_events`, `projection_checkpoints`. |

`__init__.py` holds the three mutability lists. A table missing from all three fails a test.

## The most important things here are absences

**`assertions` has no `assessment` column.** Assessment is derived from append-only decisions
plus explicit conflict handling. A writable column would let a submitter accept its own claim by
adding a field to its payload, so a test asserts the column does not exist — adding one is the
natural "optimisation".

**`assertions` has no exclusion constraint.** The one exclusion constraint belongs on published
tenures. `test_models.py::test_exactly_one_exclusion_constraint_and_it_is_on_published_tenures`
scans every table in the metadata and asserts the set is exactly
`{("published_tenures", "no_two_substantive_occupants_of_a_singular_seat")}`; a companion test
additionally refuses a UNIQUE constraint *or* a unique index over `assertions`' subject+predicate,
which would reject a conflicting candidate just as surely. See `../ARCHITECTURE.md`.

**`interpretation_runs` has no `confidence` float.** Confidence may be absent or explicitly
uncalibrated, and a column with a NOT NULL default invites a fabricated number. The test refuses
`confidence` and `confidence_score` and requires the nullable JSONB `confidence_assessments` to
stay nullable, so "uncalibrated" remains representable without a number.

## Two patterns used throughout

**The constrained extension.** `seats` carries a redundant type column pinned to one literal and
included in its foreign key, so the database refuses to attach seat metadata to an organisation
row. Without it the parentage would be a convention, and the cardinality fields could silently
apply to something with no occupants.

**The biconditional.** Where a value may be absent, a CHECK ties the absence to its stated reason
— an open interval states why it is open, a withdrawn version has a withdrawal reason, a fixed
cardinality has a retrieved basis. Both halves matter: a reason alongside a known value is as much
a contradiction as a missing value with no reason.

## Operational separation

`domain_events` records that published canonical state changed. `projection_checkpoints` records
projector progress. They are separate tables because physical projection work must not be able to
create an institutional domain event — sharing a table would make that distinction a column value,
and a column value is something a bug can set wrongly.
