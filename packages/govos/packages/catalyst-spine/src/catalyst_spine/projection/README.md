# projection

The one-way PostgreSQL → Neo4j projector.

**The prohibitions come first, because this is the file where someone will eventually be
tempted.** The projector may not:

- infer a fact
- assess or accept a claim
- call a model
- fetch a source
- write a canonical PostgreSQL domain row

It may only read a committed snapshot, publish a bounded graph in one Neo4j transaction, and
record a projection acknowledgment afterwards. *"The projector already has a database connection,
it could just fix up this one field"* is how a read model becomes a second authority.

## One of those five is mechanical; the other four are not

An import contract named "The projector cannot infer, assess, or publish (ADR-0001 point 3)"
forbids `catalyst_spine.projection` from importing `catalyst_spine.application`, which is where
derivation, assessment and publication live. `make check` runs `lint-imports` and fails if that
contract breaks, and `packages/catalyst-spine/tests/test_import_contracts.py` plants a deliberate
projection-to-application import to prove the contract is not vacuous.

The contract deliberately permits `catalyst_spine.infrastructure` — the projector needs the
snapshot reader and the graph writer — so nothing in the import graph stops this package from
importing an HTTP client or a model client, or from writing a canonical row through a session it
obtained from infrastructure. The other four prohibitions are therefore rules a person keeps, not
properties a tool checks, which is why the whole list is restated at the top of `projector.py`:
for four of the five, the comment is the only guard there is.

## Current state

A scaffold: the loop and the prohibitions, not the mapping. `run_once` reports that it published
nothing and why. `spine project --once` **exits non-zero** on that scaffold result, so a caller
cannot read it as a completed projection — and `--rebuild` and `--verify` are refused outright
rather than aliased to `--once`, because they once both fell through to the same code path, making
`--verify` a comparison that performed no comparison and always passed.

Both refusals are pinned: `packages/catalyst-spine/tests/test_cli_contract.py` lists them in its
unimplemented register and asserts each exits non-zero, says "not implemented", and names the
flag it refused. The non-zero exit on `--once` is current behaviour — it prints the scaffold
result and exits 1 — but no test asserts it, so that branch is protected by review alone.

## Design notes that will outlive the scaffold

**A projection failure must never take the process down.** The canonical commit already succeeded
and the graph is disposable; crash-looping would turn a visibility delay into an outage. The
polling loop catches and logs every `Exception` per cycle; a one-shot run still raises to its
caller, which is correct there — a CLI invocation has someone to tell.

**Polling, not a broker.** The projection target is durable in the dataset row — the command
boundary writes `dataset_state.desired_projection_revision` in the same statement that bumps the
revision — and SPEC §9.4 holds that polling is sufficient for P0.

**Losing support is not vacancy.** When a derivation is retracted and a derived leadership fact
disappears, the correct conclusion is "no longer supported by this derivation" — never that the
seat is vacant. Reconciliation must not translate a withdrawn fact into a positive vacancy claim.

**A physical rebuild is not a domain change.** Operational checkpoints do not increment the
authoritative revision, trigger research, or re-enqueue themselves.
