# catalyst-spine — architecture

## Two stores, one direction

```mermaid
flowchart TD
  subgraph PG["PostgreSQL — authoritative"]
    EV["evidence_records"]
    IR["interpretation_runs"]
    AS["assertions"]
    RD["review_decisions"]
    CF["conflicts"]
    ASMT["assessment — derived, no column"]
    DV["derivations"]
    FV["fact_versions — append-only"]
    PF["published_facts — one pointer row per fact"]
  end
  subgraph NEO["Neo4j — disposable projection"]
    NJ["projected fact and typed edge — NOT BUILT"]
  end
  EV -->|"assertion_evidence"| AS
  IR -->|"interpretation_run_id"| AS
  AS -->|"assertion_id"| RD
  AS -->|"derivation_premises"| DV
  AS -->|"conflict_members"| CF
  RD --> ASMT
  CF -->|"can only demote"| ASMT
  ASMT -.->|"eligible — designed, not wired"| DV
  DV -.->|"shared fact_id, no FK"| FV
  FV -->|"publication_id FK"| PF
  PF -.->|"no mapper exists"| NJ
```

PostgreSQL owns everything. Neo4j is to hold **selected copies only**, written exclusively by
the projector. The five consequences below are deliberate and load-bearing, but only two are
mechanically checked today.

1. A canonical mutation commits in **one PostgreSQL transaction** — no business transaction
   spans both stores, no two-phase commit, no broker. **Built and checked.** `execute()` in
   `src/catalyst_spine/application/command_boundary.py` runs inside the caller's transaction,
   takes `SELECT … FOR UPDATE` on the dataset row, and allocates the revision under that lock.
   The contract "The command boundary reaches nothing external (SPEC §9.2)" forbids the
   application layer importing neo4j, httpx, urllib, urllib3, requests or socket; an
   `integration`-marked runtime tripwire in `tests/test_command_boundary_integration.py` patches
   `Path.write_text`, `Path.write_bytes`, `httpx.Client.request` and `neo4j.GraphDatabase.driver`
   during a real command and asserts none fire — under `make test-integration` against a real
   PostgreSQL, not the offline suite.
2. Graph publication is a separate, later, independently transactional step. **Not built.**
   `src/catalyst_spine/projection/projector.py` is a scaffold: `run_once` logs a no-op and
   reports that it published nothing and why. There is no mapper, and no Neo4j write exists
   anywhere in the package — the only Neo4j code is the availability probe behind the graph
   health endpoint in `src/catalyst_spine/api/main.py`. The Neo4j migration subcommand exits
   non-zero, unimplemented.
3. The projector may not infer, assess, call a model, fetch a source, or write a canonical row.
   **Partly checked.** The contract "The projector cannot infer, assess, or publish (ADR-0001
   point 3)" forbids `catalyst_spine.projection` from importing `catalyst_spine.application`,
   where derivation, assessment and publication live; `tests/test_import_contracts.py` proves it
   fires by writing a violating probe module into the tree and asserting `lint-imports` exits
   non-zero. Nothing mechanical stops the projector fetching a source or writing a canonical
   row: the projection package may import infrastructure, and SPEC §15's three separate
   PostgreSQL roles (migration / app / projector) — where that boundary was meant to live — are
   not provisionable on the current operator claim. See `docs/STATUS.md`.
4. There is no reverse sync. A Neo4j edit is damage to be repaired by a rebuild. **Trivially
   true today**, because nothing writes Neo4j at all; no gate would catch a reverse path being
   added.
5. Every response that touches the graph should declare both revisions, so lag is visible rather
   than silently papered over. **Partly built.** `ProjectionStatus` in
   `src/catalyst_spine/api/schemas.py` keeps `authoritative_revision` and `projection_revision`
   as two separately-nullable fields, and `tests/test_openapi_contract.py` asserts both that
   every route declares a response model and that those two fields stay separate. But the
   handler returns both as null with a `not_initialised` state, and the graph health endpoint —
   which does touch the graph — returns availability and a projection state and neither
   revision. The contract is a typed shape waiting for values, not an answered question.

`make check` runs `lint-imports` over the whole import graph; the contracts are declared in
`pyproject.toml`. There are six, all currently kept: the two named above, "The two packages
never import each other (ADR-0013 §5)", "The domain layer has no I/O (SPEC §16)", and the two
layering contracts below.

## Layering

```mermaid
flowchart TD
  API["api"] --> APP["application"]
  APP --> DOM["domain — pure, no I/O"]
  INF["infrastructure"] --> DOM
  PRJ["projection"] --> INF
  PRJ -.->|"forbidden by contract"| APP
  DOM -.->|"forbidden — drivers and outer layers banned by name"| INF
```

The solid arrows are allowed directions, two of them named import contracts — "Layering: api ->
application -> domain" and "Infrastructure implements domain ports, never the reverse" — and
none of them an import that necessarily exists yet: `src/catalyst_spine/api/main.py` imports
only its own schemas and settings, and the projection package imports nothing from
`catalyst_spine` at all.

The second contract's name is aspirational — there are no ports yet. The domain declares no
Protocol or ABC, and `src/catalyst_spine/adapters/__init__.py` is empty. What it enforces is the
dependency *direction*, the half that has to be true first.

`domain/` is pure: no clock, no entropy source — `identifiers.mint_person` receives its UUID as
an argument for exactly that reason, keeping the layer a set of functions that can be
property-tested deterministically. True by inspection today: nothing under the domain calls
`uuid4`, `datetime.now` or `date.today`. The contract bans the drivers and the outer layers by
name and is proven non-vacuous by `tests/test_import_contracts.py`; it does not ban the stdlib
clock, so that last part is discipline rather than a gate.

## Four independent assertion dimensions

Not a trust score: `production_method`, `claim_kind`, `publication_mode`, and a **derived**
assessment. The interesting cases are off-diagonal — an LLM-extracted explicit statement can be
institutionally publishable; a human-entered unsupported claim may stay review-only — and a
single score cannot express either.

Only the first two are columns on `assertions`. Assessment is derived from append-only
decisions plus explicit conflict handling, and `publication_mode` lives on `review_decisions`
because policy determines it rather than the submitter
(`src/catalyst_spine/infrastructure/db/models/claims.py`).
`test_assertions_has_no_assessment_column` in `tests/test_models.py` pins all three absences at
once: no `assessment`, no `verified`, no `publication_mode` on `assertions`. A writable column
would let a submitter accept its own claim by adding a field to its payload.

## The governing asymmetry

**Absence may only ever withhold.** `src/catalyst_spine/domain/assessment.py` reads absence in
several places and every one of them withholds publication:

| reads absence as | direction |
| --- | --- |
| no decisions at all → pending | withholds |
| no standing accept at this mode → not accepted | withholds |
| no superseding decision → this one stands | withholds |
| no unresolved conflict → **not disputed** | would **grant** — so it is not the grant |

The fourth would use "nobody filed a conflict" to license publication, the same error as "no
occupant record means vacant". The grant never comes from the empty conflict table: it comes
from a standing accept, and the unresolved-conflict read can only *demote* that accept to
disputed. `test_accepted_always_has_a_witness` in `tests/test_assessment.py` holds this as a
Hypothesis property — every input reducing to `accepted` contains a standing, unfailed accept
at the requested mode — and `test_adding_a_conflict_never_promotes` pins the conflict read's
one-way direction.

A **machine** decision must also record a positive attestation that the conflict scan ran and
passed — the `no_disqualifying_conflict` check from the spec's own policy fixture — which the
reducer reads rather than inferring from an empty table. This is scoped, not universal:
`MACHINE_ACTORS` is `{policy_service, seed_import}`, and
`test_a_human_accept_needs_no_machine_attestation` asserts that a human accept with no checks
at all reduces to `accepted`. SPEC §5.4 is the authority: machine acceptance requires a policy
identity, version and recorded checks; human acceptance identifies the human principal instead.
So for a human accept the positive record is the named principal, and nothing attests that
anyone looked for a conflict — a deliberate spec position, not an enforcement this document can
claim covers every accept.

## Explicit supersession, because there is no total order

`review_decisions` has no usable ordering — `recorded_at` is caller-supplied with no server
default and no uniqueness, `revision` is allocated once per command and so is shared by every
decision appended in that command, and the only index over it is non-unique
(`src/catalyst_spine/infrastructure/db/models/claims.py`). So "latest wins" is unimplementable,
and an arbitrary tiebreak would be exactly the undocumented conflict-resolution rule the spec
forbids.

Reversal is therefore explicit: a decision names the one it supersedes, the standing set is the
leaves of that supersession DAG, and a contradictory standing set is **refused rather than
resolved**. A widened foreign key makes a decision only able to supersede one on the *same*
assertion, so an override cannot be invisible to the reduction that reads by assertion.

A total order over ids *is* used, at three sites rather than one — the module's own note says
so, after mutation testing showed that sorting in a fourth, central place made all four
untestable:

- `_candidate_accept` sorts standing accepts by `(grant_rank, decision_id)`, picking the
  witness among equally valid accepts and, at the withholding ranks, which defective accept's
  defect gets reported;
- the terminal branch takes `min(decision_id)` among standing decisions of one terminal kind;
- `ReadSet.unresolved_conflicts` returns the unresolved conflict ids sorted.

The reduction must be a function of the *set*, not of the caller's query order, and
`test_the_reduction_is_a_function_of_the_set_not_of_the_row_order` checks that over every
permutation of a small read set. That the witness citation feeds a content-derived publication
id is *intent*, not a wired path: nothing outside the tests calls `publication_id`, and
`canonical_publication_payload` takes a `decision_ids` set that it sorts and deduplicates, so
the payload builder is already order-insensitive on its own.

## Discriminated absence

When a value can be absent, the absence carries its own discriminator saying **why** — a
nullable field collapses distinct epistemic states into one, and a rule reading it has to
guess. Stated once, in ADR-0009, and instantiated three times:

| Field | Values | Collapses without it |
| --- | --- | --- |
| `end_openness` | continues / end_unknown / ended_date_unrecorded | "still serving" vs "we don't know" vs "ended, date unrecorded" |
| `start_openness` | started_date_unrecorded / start_contingent / start_unknown | a contingent statutory date vs an unobserved start |
| `cardinality_openness` | fixed / fixed_basis_unretrieved / unknown | "eight per statute" vs "eight per a statute we have not read" vs "no idea" |

All three are real columns with generated CHECK constraints — the first two on `assertions` and
on `fact_versions`, the third on `seats`, where a further CHECK ties `cardinality_basis` to the
`fixed` value so a retrieved basis cannot be claimed without being named.

The same refusal appears under other names: `OccupancyStatus` separates `explicitly_vacant`
from `unknown`, and `Freshness` carries `not_checked`. The test for a new field: can it be null
for more than one reason, where the reasons would make a rule behave differently? If yes, it
needs a discriminator.

## Identity

`urn:catalyst:gov-os:<type>:<scope>:<slug>`, minted once. A URN rather than a dereferenceable
URL because a URL bakes a domain into every identifier permanently, and there is no domain to
commit to.

"Immutable after publication" is ADR-0005's headline wording, and the same ADR retires it as
"an earlier and too-absolute framing": the namespace actually locks when the database holds
decisions that cannot be reproduced from the seed. While everything is re-derivable, changing
it is regenerate-reset-reseed. Nothing in the schema freezes an identifier either — `entities`
carries neither the append-only nor the identity-immutable trigger — so immutability here is
discipline plus the re-derivability window, not a database guarantee.

Two rules the code does enforce rather than document: a **Person URN is never minted from a
name** (`identifiers.mint` refuses `PERSON` outright; namesakes must not merge), and a
**derived URL can never round-trip back as an identifier** (`identifiers.parse` rejects
anything URL-shaped, so a stored URL fails loudly on read, and an integration test asserts the
database refuses one too).

Fact, publication, derivation and conflict ids are **content-derived** — sha256 digests over a
canonical serialisation, in `src/catalyst_spine/domain/fact_identity.py`. `publication_id` is
the primary key of `fact_versions`, so recomputing an unchanged explanation yields the same id
and collides on that key rather than minting a new row; making the collision a silent no-op
rather than an error is the writer's job, and no such writer exists yet.

## The command transaction, in order

Two steps are ordered, not merely present. The receipt is consulted **before**
`expected_revision`, so a retry arriving after another writer advanced the dataset replays
instead of reporting a conflict for a command that already committed; and the revision is
allocated **after** the body ran, because whether a revision is owed is a fact about what the
body did, not what it intended.

```mermaid
sequenceDiagram
    participant C as caller transaction
    participant E as command boundary
    participant B as command body
    participant P as PostgreSQL
    C->>E: envelope, actor_id, body
    E->>P: SELECT FOR UPDATE on dataset_state
    P-->>E: stored epoch and revision
    E->>E: refuse on epoch mismatch
    E->>P: SELECT command_receipts for this command_id
    P-->>E: stored payload_hash and response, or nothing
    E-->>C: replay the stored receipt, or refuse a changed payload
    E->>E: only now, check expected_revision
    E->>B: CommandContext with connection and current_revision
    B->>P: append domain rows
    B-->>E: Mutation, carrying state_changed
    E->>P: INSERT domain_events at revision and event_index
    E->>P: UPDATE dataset_state revision and desired_projection_revision
    E->>P: INSERT command_receipts with the response
    E-->>C: Receipt
```

The two writes before the receipt happen only when the body reported `state_changed`;
`revision` and `desired_projection_revision` move in one statement, so no committed change is
ever briefly not-yet-wanted in the graph.

## Derivation

No rule engine ships. Rules are version-controlled parameterised SQL artifacts loaded with
bound parameters only, and `run()` in `src/catalyst_spine/infrastructure/rules/loader.py` takes
the **caller's connection** — it never opens one, never begins or commits a transaction, and
never forks. That last part is not a preference: a rule's inputs include rows appended by the
same uncommitted transaction, so there is nothing outside it to evaluate against, and forking a
subprocess while holding the dataset lock would turn a fork failure into a held lock on the
system's most critical path.

The command transaction is therefore the designed call site, but not yet an exercised one:
nothing in the application layer calls the loader, so the only callers today are the tests.

See `src/catalyst_spine/infrastructure/rules/README.md`.
