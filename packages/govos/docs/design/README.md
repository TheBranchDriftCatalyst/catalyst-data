# docs/design

Design documents. One per implementation that needed more explanation than a module
docstring holds.

## What belongs here, and what does not

| | Records | Lifecycle |
| --- | --- | --- |
| `docs/adr/` | a **decision**, and the alternatives it refused | amended in place; superseded by a later ADR |
| `docs/design/` | **how** a decision was carried out — the field-by-field mapping, the exact rows written, the gaps | superseded by the code when the two disagree |
| a module docstring | why **this file** is shaped as it is | changes with the file |

So a design document is not an ADR with a different name. It cites ADRs rather than making
decisions, and when it contradicts the code the code wins — which is the opposite of an ADR,
where contradicting code is a defect.

The reference check in `packages/catalyst-spine/tests/test_documentation_system.py` covers
only declared `README.md` and `ARCHITECTURE.md` files, so nothing mechanically verifies the
file paths a design document names. Treat its paths as prose, not as a contract.

## Contents

- [`ingestion-first-source.md`](ingestion-first-source.md) — the first real-data ingestion.
  Which source, the field-by-field mapping into `evidence_records` / `entities` /
  `assertions`, how identifiers are minted and re-found, the three layers of idempotence,
  what the source cannot establish, and how a fetch is made offline-reproducible.
