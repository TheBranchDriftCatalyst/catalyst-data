---
adr: 9
title: "Declarative Datalog-style derivation layer"
aliases:
  - "ADR-0009"
status: Accepted
date: 2026-10-05
tags:
  - adr
  - foundational
  - derivation
related:
  - "[[0001-postgres-authority-neo4j-projection]]"
  - "[[0004-domain-full-protocol-thin-p0]]"
  - "[[0005-standards-aligned-semantic-layer]]"
  - "catalyst-spine-handoff/SPEC.md §7, §9.2"
supersedes:
  - "the defer_p1 disposition for Datalog recorded in ADR-0005"
---

# ADR-0009 — Declarative Datalog-style derivation layer

**Status:** **Accepted.** Direction per owner decision 2026-10-05 ("let's do with the derivation
being rule based to start, that will be easier to maintain over time"). Engine question and both
objections **resolved by verification** — see "Verification outcome" below, which supersedes the
original "Open items".
**Supersedes:** the `defer_p1` disposition for Datalog recorded in [[0005-standards-aligned-semantic-layer|ADR-0005]]
**Related:** [[0001-postgres-authority-neo4j-projection|ADR-0001]], [[0004-domain-full-protocol-thin-p0|ADR-0004]], [[0005-standards-aligned-semantic-layer|ADR-0005]], `catalyst-spine-handoff/SPEC.md` §7, §9.2

## Context

ADR-0005 initially deferred Datalog to P1 on the grounds that P0 has few derivation rules. The
owner pushed back with a concrete argument and a worked example, and the argument is better than
the deferral.

The case for adopting a declarative derivation layer **now** rather than consolidating later:

**1. The support-tuple pattern maps exactly onto the spine's `Derivation` requirement.** A rule
that carries its premise IDs through to its output:

```prolog
HeadSupport(person, org, seat, capacity, occupancy_id, leadership_id) :-
    Occupancy(person, seat, capacity, occupancy_id),
    LeadershipSeat(seat, org, leadership_id),
    Eligible(occupancy_id), Eligible(leadership_id).

Heads(person, org, seat, capacity) :- HeadSupport(person, org, seat, capacity, _, _).
```

…produces the semantic fact and its support records as **separate relations**. That is precisely
§7.2's requirement to keep multiple derivations per fact, and §7.4's requirement to withdraw a
published fact only when no eligible support remains — *"retain an independently supported
eligible path"* (`INGESTION_AND_AGENTS.md` §8) when one derivation is retracted. The structure the
spec asks for in prose is the structure the rule language produces natively.

**2. Retraction becomes recomputation rather than bespoke cleanup.** Drop `Eligible("occ-a1")`
from the export, re-evaluate, and reconcile against previously published facts. Downstream
`Heads`, `ResearchSubject`, and `ResearchContext` tuples disappear *if and only if* no support
remains. The alternative is a hand-written invalidation function per downstream relationship —
exactly the code that rots silently when a fifth derived relation is added and someone forgets
one of them.

**3. Eligibility stays outside the engine.** `Eligible` is supplied by the spine's policy and
temporal filtering. The engine never decides eligibility, never calls a model, never fetches
anything. This keeps §7's derivation-versus-projection separation intact and keeps acceptance
policy in application code where ADR-0005 put it.

**4. Confirmation correctly yields a research question, not occupancy.** With no rule implying
confirmation → occupancy, and stratified negation:

```prolog
NeedsServiceCheck(nomination, person, seat) :-
    Confirmation(nomination, person, seat, cid), Eligible(cid),
    !KnownSubstantiveService(person, seat).
```

…a confirmed nominee produces an actionable *question* while the incumbent acting official
remains head. That is §8's hard invariant — confirmation is not entry into service — expressed
as the **absence of a rule** rather than as a prohibition someone must remember.

**5. Recursive closure needs no depth bound.** Organizational containment:

```prolog
Within(child, parent)   :- ComponentOf(child, parent).
Within(child, ancestor) :- ComponentOf(child, parent), Within(parent, ancestor).
```

…and critically `Within` is a **deliberately narrow** derived predicate. It does not imply
supervision, command, or responsibility — which is §4's prohibition on transitive authority
closure, enforced by the rule set containing no such rule rather than by a reviewer noticing.

**6. Rules in version-controlled files are inspectable.** A `.dl` file is reviewable as a
specification. The same logic spread across SQLAlchemy queries, Python comprehensions, and
recursive CTEs is not.

## Decision

**Adopt a declarative, version-controlled derivation layer in P0.** Derivation rules are
authored as rule files from the start, not as imperative Python that is later extracted.

**Adopted now, regardless of engine:**

1. Derivations live in version-controlled rule files under an explicit `ruleset_version`,
   activated as reviewed configuration (ADR-0005's layer 2 discipline).
2. Every rule emits **support tuples carrying premise IDs**, persisted to PostgreSQL as
   `Derivation` records with premise links. The engine's own provenance tooling is a debugging
   aid, never the application's provenance store — the durable support ledger is PostgreSQL.
3. `Eligible` is computed by the spine from assessment, policy, and effective-time filtering,
   and supplied as input. The engine derives only consequences.
4. **Bounded snapshot recomputation**, not incremental maintenance. Export a consistent
   snapshot, evaluate, reconcile. No truth-maintenance engine, no continuously maintained
   materialization.
5. Reconciliation honours `publication_id` immutability and withdraws a published fact only when
   **no eligible support remains** (§7.4).

**Deliberately not adopted:** incremental evaluation, probabilistic or weighted rules, abductive
reasoning, the engine as a query interface for the UI, and any rule that could promote
provisional support into institutional state (§7.3 — no inference hop promotes evidence status).

## Two objections — both now resolved

Recorded as raised, then corrected by verification. **One of them was wrong as I stated it**; see
"Verification outcome".

### Objection 1 — interval arithmetic (likely the stronger one)

The spine's central derivation, §7.1 R2, is **not** a pure relational join:

```text
OCCUPIES(person, seat, interval_A, capacity)
AND LEADS(seat, organization, interval_B, leadership_kind)
=> HEADS(person, organization, intersection(interval_A, interval_B), ...)
   with NO nonempty intersection meaning NO derived tenure
```

`intersection(interval_A, interval_B)` is **date arithmetic over values**, and emptiness of the
result is a **guard on whether the fact exists at all**. Datalog is relational; it does not
natively compute interval intersections. The owner's example omits intervals entirely, which is
exactly where the difficulty lives.

**RESOLVED — and not the way I proposed.** Verification confirmed Soufflé has no date or interval
type, so R2 would become `lo=max(...), hi=min(...), lo<hi` with a sentinel for the open end. But
the fix is **not** splitting one rule across an engine (joins) and Python (intersection) — that
forces a hand-maintained multi-pass evaluation order and is the messy option, not the clean one.

The clean factoring pushes the interval into the **stored layer**: a validated `daterange` column
plus an `end_openness` discriminator, leaving the rule layer purely relational. That is
simultaneously the P0 fix and the enabling precondition for any future engine swap.

### Objection 2 — transaction atomicity

`SPEC.md` §9.2 requires, **inside one PostgreSQL transaction**: apply the versioned state
reducers and publication rules, persist current state and immutable publication explanations,
allocate the revision, and commit. It also states there is *"no Neo4j write, HTTP fetch, LLM
call, file write, or notification delivery inside this transaction."*

**I had this wrong, and the correct constraint is sharper.**

My claim that an external engine must perform a forbidden file write is **false**. Facts can be
inlined as program text and `-D-` writes results to stdout; a reviewer ran the real arm64 binary
with zero disk writes. §9.2's prohibition list does not include forking a process.

The actual constraint is **MVCC**. §9.2 step 4's inputs include rows appended by step 3 of the
*same uncommitted transaction*. Therefore:

- "Evaluate outside, revalidate under the lock" — my proposed resolution — **cannot work.** There
  is nothing outside the transaction to validate against; the inputs do not exist yet. (That
  pattern is correct for the *projector*, which reads a committed snapshot, and which ADR-0001
  point 3 forbids from inferring anyway.)
- An out-of-process engine *could* legally run inside the transaction. What rules it out is
  **operational**: forking a subprocess while holding `SELECT … FOR UPDATE` on `dataset_state`
  converts a fork failure, OOM, or hang into a held lock on the most critical path in the system.

**Resolution: derivation is in-process, on the same connection** — parameterized SQL rule
artifacts for P0. Any future engine must be **in-process and pip-pinnable**.

## Validation stays outside the engine too — and acyclicity is the test case

**Added 2026-10-07**, prompted by an owner question: *"won't prolog or datalog or whatever
enforce that?"* — about the `COMPONENT_OF` / `BROADER_THAN` cycle check SPEC §4 requires.

**Yes. Trivially.** Cycle detection is the canonical Datalog example, and it is one line:

```prolog
reaches(X, Y) :- component_of(X, Y).
reaches(X, Z) :- component_of(X, Y), reaches(Y, Z).
cycle(X)      :- reaches(X, X).
```

Recursion over a transitive closure is precisely what Datalog is for, and it is more natural
there than the Tarjan SCC walk now in `domain/validation.py`. So the question is not *can it*
— it is *which phase does the answer belong to*. Four reasons it is in the spine today, and
they are not equally strong.

### 1. Phase. Validation answers BEFORE the write; derivation runs AFTER it

This is the load-bearing one. The Verification outcome above fixes the engine's model as
**bounded snapshot recomputation** — "export a consistent snapshot, evaluate, reconcile" —
which is a post-commit batch operation. A cycle finding must be available at command intake,
inside the locked transaction, so the dataset's own ledger records it against the revision
that introduced it.

Running the engine there is specifically ruled out by this ADR's own objection resolution:
forking a subprocess while holding `SELECT ... FOR UPDATE` on `dataset_state` converts a fork
failure, OOM or hang into a held lock on the most critical path in the system. And a held lock
there halts every authoritative write.

### 2. Input set. The engine consumes assessed facts; validation consumes raw assertions

The engine takes `Eligible` plus premises — facts that have already been through assessment.
A cycle check runs over the **raw assertion graph**, before anything is assessed, because its
whole purpose is to flag the data on arrival. Different inputs, not merely different timing.

### 3. The engine does not exist yet, and the ecosystem is thinner than when this ADR was written

Checked 2026-10: **DDlog was archived by its owner in July 2026**; CozoDB's last release was
December 2023; Soufflé's was March 2024. The Verification outcome's resolution — versioned rule
files realised as parameterised SQL, engine choice left open — is vindicated rather than
embarrassed by that. But it also means "Datalog will enforce it" currently resolves to "a
`WITH RECURSIVE` CTE will enforce it", which is a real option and a different decision from the
one this ADR made.

### 4. Output shape — weaker, but it may outlive the other three

`cycle(X) :- reaches(X, X)` yields the **set of nodes** in a cycle. It does not yield a path
through them, and extracting one in Datalog is awkward. A ledger row a human acts on wants the
path: *"DOJ → Justice Management → DOJ"* is actionable; *"these four ids participate in a
cycle"* is a research task. The current implementation reports a shortest representative path
**and** the full component membership, which is strictly more than the one-liner gives.

### One argument deliberately NOT made

An earlier draft of this section claimed `seed validate` must run with no database, so the
check had to be pure Python. **That is wrong and was removed after checking.** SPEC §17.1
requires a clean checkout to *start* PostgreSQL, Neo4j, API, projector and UI — a database is
available. Recording the retraction because the argument is superficially convincing and would
otherwise be re-derived.

### When this should move, and the precondition

When the rules layer lands, acyclicity is a good candidate to migrate — it is declarative,
recursive, and has no side effects. **The precondition is the stratification checker.** The
systems grounding found this repo's single most valuable unguarded gap: we have adopted
stratified negation's semantics with nothing that checks stratification. Soufflé rejects
`A(x) :- !B(x). B(x) :- !A(x).` at compile time; a SQL realisation computes wrong answers
silently. Moving validation rules into the engine before that checker exists would put the
guard that catches bad data behind a guard that cannot catch bad rules.

### The bug this section exists because of

The first implementation walked **all simple paths** with a `len(path) > 512` guard to bound
the unbounded growth that implies. Measured: a **600-node `COMPONENT_OF` ring reported zero
cycles.** A finding silently not reported, indistinguishable from "no cycle" — the failure mode
this project exists to refuse — and the guard carried a `pragma: no cover` comment, so it was
hidden from coverage as well as from the caller. Found by an adversarial test audit, verified by
execution.

The depth limit was papering over the wrong algorithm, not protecting against a real input.
A cycle exists iff some strongly connected component has more than one node, or a node
self-loops — Tarjan decides that in O(V+E) with no limit at all, and the implementation now
handles a 5,000-node ring.

**The transferable lesson is not about graphs.** A bound introduced to make an expensive
algorithm terminate will, on the inputs that exceed it, return an answer indistinguishable from
a clean result. If a limit is genuinely necessary, exceeding it must be its own reported finding
— the same three-valued discipline as `{passed, failed, NOT EVALUATED}` elsewhere in this
system. Here no limit was necessary, so the honest fix was to remove the need for one.

## Consequences

**If the engine is Soufflé, P0 inherits a C++ toolchain.** Soufflé compiles Datalog to C++. P0
must build from a clean checkout on Apple Silicon with pinned dependencies, and §1 forbids
*"speculative infrastructure."* A source build would be a significant and visible cost. An
in-process Python-native evaluator, or a thin evaluator over the spine's own rule format, may
serve better. **Engine choice is explicitly open; the rule-file discipline is not.**

**Negation-as-failure is the sharpest footgun in the design.** `!KnownSubstantiveService(p, s)`
means *"not established in this snapshot"* — **not** "this person definitely has not served."
The system is correct precisely because that produces a `NeedsServiceCheck` research request
rather than a vacancy fact. But someone will eventually write `!Occupied(seat)` and read it as
"vacant", which would violate the spine's most emphasized invariant. This must be prevented
**structurally** — naming conventions that make the epistemic status unmissable
(`NotEstablished*` / `Needs*Check` rather than bare negation), review requirements on any rule
using negation, and a regression test asserting that no published vacancy fact can originate
from a negated premise. A comment is not sufficient.

**Loss of support is not vacancy.** When `occ-a1` is retracted and Alex's `Heads` tuple
disappears, the correct conclusion is *"the current head is no longer supported by this
derivation"* — not that the seat is vacant. The reconciliation step must not translate a
withdrawn fact into a positive vacancy assertion.

**Evaluation is bounded and auditable.** Each run records its input snapshot revision, effective
date, and policy/ontology/ruleset versions — satisfying §7.2's requirement that a changed rule
version be explicitly activated and produce a new authoritative revision when its published
effect changes.

## Worked example — seat succession, and why retraction must be recomputation

A case the owner raised that nobody would write a handler for, and which the rule layer gets right
for free. **A person does not inherit their predecessor's committee assignments.**

When Senator A leaves office and Senator B takes the same seat:

| | What must happen | Why it is easy to get wrong |
|---|---|---|
| The **seat** | persists unchanged | this is the Seat model working |
| **A's** committee memberships | **end** | but *nobody observed* "A left the committee" — no source emits that event |
| **B's** committee memberships | **`unknown`** | not inherited, and **not "none"** |

### Membership is an intersection, exactly like `HEADS`

Committee membership is predicated on holding the office — you cannot sit on a Senate committee
without being a Senator. So effective membership is the **intersection of the roster relation and
the officeholding interval**, which is structurally identical to §7.1 R2:

```prolog
EffectiveMembership(person, committee, overlap) :-
    ServesOn(person, committee, m_interval, membership_id),
    Occupancy(person, seat, capacity, o_interval, occupancy_id),
    QualifiesForCommittee(seat, committee),                % NOT a chamber match — see below
    Eligible(membership_id), Eligible(occupancy_id),
    EffectiveOverlap(m_interval, o_interval, overlap).     % pre-intersected, see Objection 1
```

**Corrected 2026-10-05.** This rule originally read
`SeatInChamber(seat, chamber), CommitteeOfChamber(committee, chamber)` — a chamber match.
That is **too narrow and fails silently**, which is the worst available mode. Verified
against the authority snapshot: five committees are typed `joint`, four of them carrying
balanced two-chamber delegations (`JSEC` 10 Senate / 10 House, `JSLC` 5/5, `JSPR` 5/5,
`JSTX` 5/5). A joint committee is not "of" one chamber, so the conjunct can never be
satisfied and every joint membership derives nothing.

Worse, `JCSE` (Commission on Security and Cooperation in Europe) has 9 Senate rows and
**zero** House rows, is typed `joint`, and is really a statutory commission whose
membership includes Executive Branch officials — a composition the source file cannot
represent at all.

So the office condition is **qualification-based**, not chamber-based.
`QualifiesForCommittee(seat, committee)` is spine-computed input alongside `Eligible`,
and for a statutory commission it must be able to answer *unknown* rather than *false*.

When A's occupancy interval closes, the intersection closes, and the membership fact **withdraws
because its support no longer covers the requested effective date**. No cleanup function. No
`on_member_departure` handler. No per-relation invalidation code to forget when a fifth derived
relation is added.

This is the retraction-by-recomputation argument on a case no one anticipated — which is the actual
test of whether the approach earns its place. A hand-written implementation would need someone to
notice that committee membership depends on occupancy and to write the cascade. The rule states the
dependency once, and the cascade is a consequence.

### B's memberships are `unknown`, not empty

There is no `ServesOn` row for B, so no membership facts derive. **That must render as
`unknown` — "committee assignments not yet observed" — never as "serves on no committees."**

Same distinction as unknown-versus-vacant (§6.2), applied to membership instead of occupancy, and
the same reason: absence of a record is absence of knowledge, not knowledge of absence. The honesty
constraint is identical to the one ADR-0007 places on seat occupancy, and the UI must carry it.

### The outbox gets the consequence for free — if R4 is a diff

§7.1 R4 specifies: *"Compare semantic before/after published PostgreSQL state and append actual
domain changes to the PostgreSQL outbox."*

So the outbox is generated by **diffing published state**, not by hand-written emissions at each call
site. That is what makes A's membership withdrawal appear in the change feed as a real domain change
with no one writing an emit call for it.

This is worth stating as a constraint rather than an observation: **a hand-emitted outbox would miss
exactly these second-order consequences.** Whoever wrote `emit(occupancy_changed)` would not also
write `emit(membership_withdrawn)` for every dependent relation, because the dependency is in the
rules, not at the call site. Diff-generated events and rule-derived facts are the same design choice
applied to two layers.

### Edge cases this handles without special-casing

| Case | Result | Mechanism |
|---|---|---|
| Member moves House → Senate | all House committee memberships end; Senate ones `unknown` | different seat, so no overlap with the old occupancy |
| Member re-elected after a gap | new interval; memberships must be **re-observed** | the old intersection closed; nothing carries forward |
| Member switches party mid-term | seat unchanged, so derivation unaffected | **correct** — real assignments often change, but that requires a new observation, and the rule rightly refuses to infer it |
| Committee abolished | memberships lose their object | the committee's own lifecycle status gates eligibility |

The party-switch row is the most interesting: the rule deliberately does **not** infer a membership
change, even though one usually happens in reality. Inferring it would be fabrication. It has to
arrive as an observation.

### Consequence for the open objections

This is a **second** rule needing interval intersection, which strengthens Objection 1's resolution:
pushing interval arithmetic into the stored layer (a validated `daterange` plus the `end_openness`
discriminator) is not a workaround for one awkward rule — it is the shared precondition for every
tenure-dependent derivation. Expect more of them.

## Verification outcome — engine decision

Verified 2026-10-05 against primary sources. **Rule-file discipline stands; no engine ships in P0.**

### P0 implementation: parameterized SQL rule artifacts, in-process

Rules live in version-controlled `.sql` artifacts (`rules/r1…r4`, `containment_closure.v1.sql`),
loaded as text with **bound parameters only**, registered in a `rule_registry` table, with
`rule_name`/`rule_version` as foreign keys on `derivations`. A CI check bans f-strings,
`.format()`, and string concatenation anywhere in the rule-loading path — SPEC §17.3's security
regression requires that no arbitrary-SQL path exist, and a rule loader is exactly where that
discipline erodes.

Every benefit this ADR was adopted for survives: rules are declarative, version-controlled,
inspectable, emit support tuples, and retraction is recomputation. What does not ship is a
separate engine process.

### Why Soufflé is excluded — the conjunction, not one fact

| Checked | Finding |
|---|---|
| macOS arm64 availability | Upstream 2.5 ships **x86_64 Linux only** — no macOS, no arm64 artifact. The project's own install page recommends `brew install --HEAD`, i.e. compile from unpinned git master. |
| Homebrew reality | **Better than feared:** homebrew/core carries 2.5 with prebuilt `arm64_tahoe` bottles, so no compilation on this machine. But a Homebrew keg is an out-of-band system prerequisite, **not** a Poetry-pinnable dependency — and SPEC §1 permits only "pinned dependencies/images". |
| Maintenance | Actively maintained (last push 2026-10-02), but an **open ARM concurrency bug** (#2476, open since 2024-03, maintainer has no Apple hardware). Mitigated in practice: `--jobs` defaults to 1 and the bottle is built without OpenMP. |
| Adoption | Homebrew analytics: **70 installs in 90 days.** A very lightly exercised path. |
| Docker fallback | No maintained official image; the `souffle/*` Docker Hub repos are stale CI images (centos last updated 2018). On Apple Silicon that means emulated amd64 or a source build. |
| PostgreSQL integration | IO types are `file`, `stdin`, `stdout`, `sqlite` — **no PostgreSQL connector.** |

So the disqualifier is **out-of-process plus out-of-band install**, against a P0 that must run from
a clean checkout with pinned dependencies. Not one decisive flaw.

### Corrections to the original rationale

Both of the grounds I called decisive failed verification. Recorded so they are not repeated:

1. **"An external engine must do a forbidden file write."** False. Facts inline as program text and
   `-D-` writes to stdout; the real binary was run with zero disk writes. The actual objection is
   MVCC — see Objection 2 above.
2. **"Openness lives in the PostgreSQL type system."** False, and the correction is a real schema
   requirement. An unbounded `daterange` answers `@> DATE '9999-12-31'` → TRUE, and `upper_inf()`
   reports *that* an interval is unbounded but never *why*. SPEC §6 distinguishes three situations
   a single open interval collapses: **continues**, **end unknown**, and **ended but the date was
   not recorded**. PostgreSQL and Datalog *both* need an explicit discriminator.

Also corrected: the owner's worked example is **not valid Soufflé as written** — `.decl`
declarations are mandatory for every relation and `.input`/`.output` directives are required, so a
10-line example needs 15–20 lines of boilerplate. Everything else in it is valid: `_` is legal, and
`!KnownSubstantiveService(person, seat)` is correctly grounded because the variables bind from the
positive `Confirmation` literal. The rule set is 2-stratum and stratifiable, so negation
stratification is not a constraint it runs into.

### Required in the schema and fixtures

Non-negotiable, arising directly from the above:

#### The principle behind `end_openness`, stated once

**When a value can be absent, the absence carries its own discriminator saying *why*.** A nullable
field collapses distinct epistemic states into one, and a rule reading it then has to either guess
or fabricate.

This has now been instantiated three times, each time derived independently, which is why it is
written down here rather than rediscovered a fourth time:

| Instance | Values | Collapses without it |
|---|---|---|
| `end_openness` (this ADR) | `continues` / `end_unknown` / `ended_date_unrecorded` | "still serving" vs "we don't know" vs "ended, date unrecorded" |
| `cardinality_openness` (ADR-0016) | `fixed` / `fixed_basis_unretrieved` / `unknown` | "eight per statute" vs "eight per a statute we haven't read" vs "no idea" |
| `start_openness` (proposed, `gov_os-cul`) | `started_date_unrecorded` and siblings | a contingent statutory effective date vs an unobserved start |

The test for whether a new field needs one: **can this be null for more than one reason, where the
reasons would lead a rule to behave differently?** If yes, it needs a discriminator.

- **`end_openness` enum** — `continues | end_unknown | ended_date_unrecorded` — with a CHECK tying
  it to `valid_to` nullability, plus `CHECK (valid_to IS NULL OR valid_to >= valid_from)`.
- A test that `end_unknown` **cannot** support a current-tenure `HEADS`. This is the enum earning
  its existence, and it is "unknown is not vacancy" enforced in the schema.
- A guard test on `@> DATE '9999-12-31'` so the open-interval trap cannot silently return.
- Defensive handling in R2: an inverted stored interval must route to a surfaced **conflict**, not
  abort the §9.2 command. Note the failure mode — an unguarded `daterange(valid_from, valid_to)`
  raises on one inverted row and kills the whole transaction, where the arithmetic form merely
  emits no tuple. Add an inverted-interval row to the golden fixture.
- Containment closure needs `DISTINCT`, a cycle filter, and `child <> ancestor` — its raw output is
  a multiset. `COMPONENT_OF` is marked as the **only** transitively closable predicate.
  *(Neither the closure artifact nor the bound below exists — `gov_os-a6t`.)*
- Bound derivation depth and fanout per SPEC §7.3. An unbounded fixpoint is not a feature to
  preserve.

These fixtures are also the engine-migration harness: if an engine is ever adopted, they are what
proves it behaves identically.

### Revisit triggers

Named, so the revisit is evidence-driven rather than taste-driven: more than roughly 15
interdependent rules; a genuine non-linear or mutually-recursive requirement; latency problems at
federal scale; or interval math already factored into the stored layer. A future engine must be
in-process and pip-pinnable — `clingo` 5.8.2 ships arm64 macOS wheels and is the leading candidate.

## Alternatives considered

**Hand-written Python plus recursive CTEs** (the prior ADR-0005 position). Fewer dependencies and
no new language. Rejected as the primary approach because the retraction story is the weak point:
invalidating dependents correctly, per derived relation, by hand, is the kind of code that is
right when written and wrong three relations later. That is the specific failure the declarative
layer prevents.

**Full truth maintenance / incremental view maintenance.** Correct and efficient at scale.
Rejected for P0 — `INGESTION_AND_AGENTS.md` §8 explicitly defers *"a full incremental
truth-maintenance engine, general abductive reasoner, probabilistic graph model."* Bounded
recomputation is adequate for 232 source occurrences and is honest about what it is.

**Put derivation rules in the database as SQL views or functions.** Keeps evaluation inside the
transaction, resolving Objection 2 outright. Genuinely worth considering and not yet dismissed —
but recursive SQL expressing multiple-support-with-independent-retraction is considerably harder
to read than the equivalent rules, which forfeits benefit 6. Revisit if Objection 2 proves
unresolvable.
