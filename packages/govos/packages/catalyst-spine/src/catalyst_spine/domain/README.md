# domain

Pure logic. No I/O, no clock, no entropy source, no database. An import contract named "The
domain layer has no I/O (SPEC §16)" enforces **part** of that, and `make check` fails if it
is broken — it runs `uv run lint-imports --no-logo`.

Which part matters. The contract forbids `domain/` from importing the other spine layers
(`infrastructure`, `api`, `application`, `projection`, `adapters`) and the drivers and
frameworks by name (`sqlalchemy`, `psycopg`, `neo4j`, `fastapi`, `uvicorn`, `httpx`). That is
the database-and-I/O half, and it is mechanical: `test_domain_io_is_caught` writes a probe
importing the API layer into this directory and asserts `lint-imports` catches the transitive
`fastapi` dependency, so the contract is proven non-vacuous, not merely declared.

**The clock and entropy bans are not gated.** Nothing stops a future `datetime.now(...)` or
`uuid4()` from being added here — `datetime` and `uuid` are stdlib, so no import contract
reaches them, and ruff's `DTZ` rules object only to a *naive* datetime, not to reading the
clock. Today the directory is in fact free of both (it imports `datetime.date` and
`uuid.UUID` as types, and calls neither a clock nor a random source), and
`test_mint_person_takes_its_uuid_rather_than_generating_one` pins exactly one function. The
rest is convention held by review.

| Module | Owns |
| --- | --- |
| `enums.py` | The closed vocabularies a column stores. Those CHECK constraints are **generated** from these, never retyped. |
| `predicates.py` | The typed predicate registry: domain, range, temporal behaviour, evidence requirement, qualifiers, alignment. |
| `temporal.py` | The three temporal forms as three types, plus interval intersection. |
| `identifiers.py` | URN minting and parsing, and render-time URL derivation (`derive_url`) — a URL is never an identifier. |
| `commands.py` | Canonical payload serialisation, hashing, the envelope, the receipt, the idempotency decision. |
| `assessment.py` | The assessment reducer. |
| `validation.py` | Structural validation — placement and acyclicity. Reports; never raises. |
| `fact_identity.py` | Content-derived fact, publication, derivation and conflict identifiers. |
| `publishability.py` | Which publication modes a claim kind may be accepted at. |

`enums.py` is not quite "every discriminator in the system", despite its own docstring saying
so. Eighteen of its twenty-two enums back a column and get a generated CHECK; four
(`Assessment`, `OccupancyStatus`, `LeadershipKind`, `Freshness`) have no enum-backed column
yet — `Assessment` by design, since SPEC §5.4 derives it rather than storing it. Five more
in-process discriminators live in their owning modules, because nothing persists them:
`ValueKind` and `MappingKind` in `predicates.py`, `Containment` in `temporal.py`, `CommandKind`
and `Disposition` in `commands.py`.

## Why purity is worth the constraint

Every function here is testable as a function. The reducer is *designed* to run inside a locked
transaction, against a preview snapshot, and from a read handler, and to give the same answer in
all three — which it can only guarantee by consulting nothing but its arguments.

That is the design, not yet a fact about three call sites: **`reduce` has no production caller
today** — the only callers in the repository are in
`packages/catalyst-spine/tests/test_assessment.py`. The locked transaction exists
(`execute()` in `packages/catalyst-spine/src/catalyst_spine/application/command_boundary.py`,
which takes `SELECT ... FOR UPDATE` on `dataset_state`) but does not call the reducer; the API
surface is four health and projection-status routes with no assessment read handler; and
"preview snapshot" names an intended caller that is not written. The tests *do* establish the
property that makes the three-caller plan sound: order-independence over the decision and
conflict sets, and that no input reduces to `accepted` without a standing accept decision.

`mint_person` takes its UUID as a parameter for the same reason.

## Two things that look like omissions and are not

**`validation.py` raises nothing.** A placement violation or a containment cycle is a *finding*,
and the caller dispositions it. Refusing the write instead would make a seed unimportable until
every organic statute had been retrieved — trading honest gaps for no data.

**`enums.py` is the single source of truth for the vocabularies the schema stores, and naming an
enum does not pin its members.** Mutation testing found two members deletable with zero test
failures — `OccupancyStatus.UNKNOWN` and `Capacity.ACTING` — because the only reference named
the *type* (as a `literal_enum`, as a qualifier vocabulary), not its values. Both now have a test
asserting the full member set, and any vocabulary the schema depends on needs the same.

That last sentence is a convention, not a gate. `test_predicates.py` does carry a meta-check
over the whole module — it discovers every `StrEnum` in `enums.py`, refuses aliased members,
and asserts the discovered count equals the `class … (StrEnum)` lines in the source, so a
vocabulary cannot silently drop out of checking. But nothing requires a *member-set*
assertion per enum, so a new vocabulary added without one is exactly as deletable as
`Capacity.ACTING` was.

See `ARCHITECTURE.md` for the layering these modules sit in and the asymmetry that shapes the
reducer.
