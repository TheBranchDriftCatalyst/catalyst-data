# Session Status — gov-os

<!-- closeout:header -->

**Kind:** Catalyst Spine · evidence-backed institutional map of the US federal government · **Tracker:** beads (`bd`) · **Updated:** 2026-10-07
**Pick up here:** `gov_os-m2y.6` (B6's last piece — R1 publication: derivations, premises, fact_versions, published_facts, published_tenures, the support snapshot, and withdrawal-by-terminal-version) · **Deadline item:** none dated, but senate.gov nomination-bucket capture loses state daily — see [`ROADMAP.md`](ROADMAP.md) Phase 2
<!-- /closeout:header -->

> Maintained by `/closeout-session`. Newest session first. The index keeps the **last 10**;
> older entries move to [`docs/session-archive.md`](docs/session-archive.md).
> See [How this file is maintained](#how-this-file-is-maintained) before editing by hand.

---

## 30-second orientation

PostgreSQL is authoritative. Neo4j is a **disposable projection** that can be deleted and rebuilt
from PostgreSQL at any time. A FastAPI spine owns identity, evidence, claims, decisions and derived
facts; a separate projector copies selected state into the graph and is forbidden from inferring
anything. A React shell renders both — the canvas from the projection, the state panel from
PostgreSQL, **both revisions always labelled**.

**Milestone B, five-sixths built.** 21 tables under Alembic, the typed predicate registry, temporal
extents, URN identifiers, the one-transaction command boundary, the assessment reducer, and the
placement/cycle validation rules. 421 offline tests, 56 integration against a real PostgreSQL,
345 in a wheel-only isolated environment, 6 enforced import contracts. What is missing is R1
publication — so nothing is published yet, and Milestone C has nothing to render until it is.

- **The long arc:** [`ROADMAP.md`](ROADMAP.md) — phases, gates, what is deliberately far-horizon.
- **Why anything is the way it is:** [`docs/adr/`](docs/adr/) — 16 ADRs. Do not re-derive; read.
- **Current state in detail:** [`docs/STATUS.md`](docs/STATUS.md).
- **The seed:** [`docs/grounding/REVIEW.md`](docs/grounding/REVIEW.md) — 398 source occurrences
  dispositioned against four citable federal authorities, awaiting acceptance.
- **The original spec:** `catalyst-spine-handoff/` — **read-only, checksummed, scheduled for
  retirement.** Its `input/` is the provenance anchor for every disposition and must be relocated,
  never deleted ([migration plan](docs/handoff-migration-plan.md)).

<!-- closeout:next -->

## Now / next

### Active — `gov_os-m2y.6`, B6's last piece: R1 publication

| | |
| --- | --- |
| **Resume here** | An eligible accepted assertion → `derivations` + `derivation_premises` + `fact_versions` + `published_facts` + `published_tenures`. Plus the per-publication support snapshot, withdrawal by repointing to a **terminal** `fact_version` (never DELETE — that makes withdrawn indistinguishable from never-published), and the occupancy/cardinality checks only publication can run. |
| Do first | The **republication path**, which is what `gov_os-v1f` turned out to be about: withdrawal must remove or supersede the old `published_tenures` row in the same transaction as the new one, or a person conflicts with themselves on the exclusion constraint. |
| Also owed | The two PostgreSQL timeouts (`idle_in_transaction_session_timeout`, `lock_timeout`) — still unset, and the cheapest high-value fix identified all session: one leaked connection halts every authoritative write and the outbox stops advancing, silently, on a box with no pager. |
| Decided, not yet built | A **targeted** cycle check at intake — adding edge `A→B` can only create a cycle through that edge, so "does B already reach A?" is one bounded query naming the exact path. The batch SCC pass stays for seed validate, where thousands of edges arrive at once. Same rule, two evaluations; add a property test that they agree. |

### Explicitly **not** next

| | |
| --- | --- |
| Moving validation into the rules layer | Blocked on `gov_os-9yi`, the stratification checker. We have adopted stratified negation's semantics with nothing that checks stratification — Soufflé rejects `A(x) :- !B(x). B(x) :- !A(x).` at compile time; a SQL realisation computes wrong answers **silently**. Moving the guard that catches bad data behind a guard that cannot catch bad rules is backwards. |
| Milestone C (the acceptance gate) | Needs publication output to render. Clear the three remaining non-B6 items first rather than carry them into a UI milestone, where they surface as inexplicable display behaviour. |
| `congress-wtf` live acquisition | Unchanged from last session: freeze the ingestion seam against a real schema first. Stone capture alone has no spine coupling and could start independently if the lost-state risk starts to bite. |
<!-- /closeout:next -->

<!-- closeout:sessions -->

## Sessions

### 2026-10-06 → 10-07 — Milestone B built to five-sixths, then audited until it hurt

**Commits:** 13 · **Scope:** `packages/catalyst-spine/{src,tests}`, `packages/congress-wtf`, `docs/adr/`, `pyproject.toml`, `Makefile`

**Filed:** `gov_os-m2y.1`–`.6`, `gov_os-bwo`, `gov_os-9oz`, `gov_os-lt4`, `gov_os-ijv`, `gov_os-bz6`, `gov_os-v1f`, `gov_os-1qq`, `gov_os-02w`, `gov_os-9yi`
**Closed:** `gov_os-m2y.1`–`.5`, `gov_os-dlg`, `gov_os-bwo`, `gov_os-9oz`, `gov_os-lt4`, `gov_os-ijv`, `gov_os-bz6`, `gov_os-v1f`
**Carried:** `gov_os-m2y.6` (R1 publication — the only thing between here and Milestone C), `gov_os-9yi` (gates the rules layer), `gov_os-iai` (in progress — two checks land with the generated client), `gov_os-77f` / `gov_os-e6r` (sourcing work), `gov_os-02w` / `gov_os-1qq` (deferred by decision)

Milestone B went from zero implementation to 21 tables, the command boundary, the assessment
reducer, and the validation rules. 421 offline tests, 56 integration, 345 in a wheel-only
environment, 6 enforced import contracts.

**The more useful half is what the audits found.** Three independent adversarial passes ran —
one on the B6 rule set before implementation (75 agents), two on the test suite, plus web
research grounding the architecture against external practice. Between them they produced
**eleven verified defects in shipped code**, nine of them mine. The three worst:

`intersect()` was **unsound** — it invented overlaps between provably disjoint intervals,
because the emptiness guard sat below the openness ladder and the ladder had already discarded
the known bound it needed. Both soundness property tests passed, because they `assume(overlap is
not None)` then check only the YES direction, and the degraded result answers UNKNOWN
everywhere. A fabricated interval passed a test named *"never invents coverage"*.

A `CheckConstraint("fact_id !~ ':rev[0-9]+'")` compiled to `'NULL[0-9]+'`, because SQLAlchemy
consumed `:rev` as a bind parameter. The deployed constraint rejected the literal string
`NULL42` and happily accepted `urn:fact:x:rev42` — so POSTGRES_PROJECTION §2's revision
tripwire **did not exist in any database** for the whole milestone. `alembic check` was
structurally blind: autogenerate renders the model, which renders it the same wrong way.

A 600-node containment ring reported **zero cycles**. An all-simple-paths walk with a
`len(path) > 512` guard — carrying a `pragma: no cover` comment, so hidden from coverage as well
as from the caller. Replaced with Tarjan's SCC, which needs no limit and handles 5,000 nodes.

**Two owner questions changed the design.** *"Isn't the owning organization of the president the
executive branch?"* turned out to expose that ADR-0016 §1's rule **rejected the Vice
President** — it demanded a `SEAT_OF` of every seat that `LEADS`, and the Government Manual
gives that office `ParentId="0"`. The rule became *placement* (`SEAT_OF` **or** `IN_SCOPE`),
which is exactly GOVMAN's own data model. And *"can't we make the check organization aware
instead of some arbitrary limit?"* exposed that the cycle check ignored the `scope` qualifier
`COMPONENT_OF` requires — so two sources describing containment under different scopes would
assemble into a false-positive cycle. Partitioning by scope made it both correct and cheap.

**Cost.** Roughly 8.9M subagent tokens across one workflow and four agents. Earned: every pass
found something the previous one had missed, and the audit's verdict on my own method was the
single most useful output of the session — see gotcha 11.


### 2026-10-05 — Bootstrap: spec handoff → running stack, 16 ADRs, 398 occurrences grounded

**Commits:** 11 · **Scope:** repo-wide (new repo) — `docs/adr/`, `docs/grounding/`, `packages/`, `k8s/`, root tooling

**Filed:** `gov_os-m2y`, `gov_os-iai`, `gov_os-77f`, `gov_os-dlg`, `gov_os-e6r`, `gov_os-cul`, `gov_os-do2`
**Closed:** `gov_os-do2`
**Carried:** `gov_os-m2y` (the next work), `gov_os-iai` (in progress — two of four checks land with the generated client), `gov_os-77f` / `gov_os-dlg` / `gov_os-e6r` (blocked on the schema), `gov_os-cul` (deferred — needs iron specified)

The repo did not exist at the start of this session. It now holds sixteen ADRs, a working local
stack (`make dev` → 7 pods in k3d including Dagster), a typed API surface, five enforced
architectural contracts, 108 tests, and a fully dispositioned seed corpus.

**What landed.** The architecture: PostgreSQL authoritative with a disposable Neo4j projection; a
`gov-os` monorepo strangler-figging the congress domain out of a cold `catalyst-data`; a
domain-full / protocol-thin P0; rule-based derivation; cross-institutional proceedings; the
stone→bronze→iron→silver→gold layer vocabulary; and a modular frontend where `packages/web` is the
shell and each package owns `packages/<pkg>/web`. Identifiers settled as
`urn:catalyst:gov-os:<type>:<scope>:<slug>`, with URLs derived at render time and never persisted.

**What was found rather than built** — the more valuable half. **Three guards passed while checking
nothing**: `make test-spine-isolated` (a uv workspace shares one `.venv`, so the "isolated" run
still imported the package it excluded), every API handler returning `dict[str, Any]` (the OpenAPI
schema had **zero** component schemas — a generated client would have been
`Record<string, unknown>`), and the import-contract fire-tests themselves (`python -m
importlinter.cli` has no `__main__` guard, so it imported cleanly and exited 0). A `flake.nix`
`shellHook` **executed `make dev`** — backticks inside a Nix indented string became real command
substitution, in the one branch that fires only when the kube context is the **production**
cluster. Port 5173 had two listeners across IP families, so the browser silently got a different
project's app and returned `200`. And a cross-ADR audit found quotes attributed to SPEC sections
that do not contain them, plus one ADR citing a conclusion another ADR never made.

**What the research found in the sources.** `catalyst-data`'s entity resolution merges on
`exact_name` **alone, with no threshold** — two people named "John Smith" merge unconditionally.
Congress.gov has **no deterministic enactment boundary**: code `36000` appears twice on the same
date for both "Signed by President" and "Became Public Law." The Clerk's own feed was missing 11
subcommittee seats for three named representatives, so a roster-diff-as-departure rule would have
been wrong about real people. A proposed slate-supersession rule would have dated a senator's
committee departure **ten days after his death**. And `owlrl` — pure-Python, offline,
pip-installable — reproduces OWL's functional-property merge, satisfying every P0 constraint while
silently merging two people.

**Cost.** Roughly 6M subagent tokens across five workflows and three agents. The adversarial
verification earned it: every workflow's verify stage refuted something its own research stage had
asserted, including the Soufflé engine choice, the archive's replay justification, and two of the
frontend brief's premises.

<!-- /closeout:sessions -->

<!-- closeout:gotchas -->

## Standing gotchas

Durable invariants. These **survive archival** — when a session entry ages out, any lesson worth
keeping is distilled up here first. Fuller detail lives in the ADRs and in file-level comments.

1. **A green guard is not a working guard.** Three separate checks in this repo passed while
   checking nothing. Before trusting any new test, lint rule or CI gate, **introduce a real
   violation and confirm it fails** — and where practical commit that as a test
   (`packages/catalyst-spine/tests/test_import_contracts.py` breaks its own contract in a
   `try`/`finally`).
2. **A status code is not an identity check.** `curl localhost:5173` returned `200` from a
   *different project's* dev server: Tilt bound IPv4, another project bound IPv6, and `localhost`
   prefers `::1` on macOS. Check *what* answered, not that something did.
3. **When a value can be absent, the absence needs its own discriminator saying why.** A nullable
   field collapses distinct epistemic states and forces a rule to guess or fabricate. Independently
   rediscovered three times — `end_openness`, `cardinality_openness`, proposed `start_openness`.
   Test: *can this be null for more than one reason, where the reasons change behaviour?*
4. **A Kubernetes API group implies no domain ownership.** `catalyst.io` appears ~94 times in
   `talos-homelab` as `db.catalyst.io` / `net.catalyst.io`. Minting `https://catalyst.io/…`
   identifiers would claim someone else's namespace. This is why identifiers here are URNs.
5. **Never `kubectl apply` while Tilt owns the cluster.** Tilt injects locally-built image tags;
   a raw apply resets them to names that exist in no registry, and four pods go
   `ImagePullBackOff`. Let Tilt reconcile.
6. **Verify spec citations; do not recall them.** Across sixteen documents, several quotes were
   attributed to `SPEC.md` sections that do not contain them — the real text was in
   `INGESTION_AND_AGENTS.md` and `INPUT_REVIEW.md`. The decisions survived; the citations did not.
7. **Absence of a record is never evidence of absence.** Unknown occupancy is not vacancy; a
   missing roster entry is not a departure; a slate replacement is not a dated end. Every one of
   these has a worked counterexample in the ADRs, including one that would have recorded a
   departure ten days post-mortem.
8. **Probe timeouts must be measured, not guessed.** `cypher-shell` takes 0.93–1.17s because it
   spawns a JVM, against Kubernetes' 1s default — a coin flip against its own runtime.

9. **A bound that makes an expensive algorithm terminate returns a clean-looking answer on
   every input that exceeds it.** A 600-node containment ring reported *zero* cycles because of
   a `len(path) > 512` guard. If a limit is genuinely necessary, exceeding it must be its own
   reported finding — the `{passed, failed, NOT EVALUATED}` discipline. Usually the limit means
   the algorithm is wrong: here, Tarjan's SCC needs none.
10. **A rule that ignores the qualifier its predicate requires will report false positives.**
   `COMPONENT_OF` requires `scope`, so a "cycle" assembled from two different scopes exists in
   neither. Partition by the required qualifiers — read from the registry, never hand-listed,
   because ADR-0016 §1's hand-written list has been wrong twice. A false positive in a ledger is
   worse than a miss: it teaches reviewers to discount the next finding.
11. **Choosing a mutation after writing the test is regression pinning, not mutation testing.**
   An independent audit of this repo's own method found the honest first-run figure was 64/77,
   not the "all caught" being reported — because the mutations had been picked at sites already
   known to be broken. Two blind spots recur: **a constant imported by both test and
   implementation is a closed loop no mutation can see** (renaming `CONFLICT_CHECK` passed
   everything), and **a property test guarding the direction you fear is blind to the adjacent
   one** ("never promote" without "actually demote"). Mutate like a careless developer — wrong
   enum member, weakened predicate, flipped comparison — not like someone who knows the bug.

<!-- /closeout:gotchas -->

## How this file is maintained

Written by `/closeout-session`. The index keeps the **last 10** session entries; older ones move to
`docs/session-archive.md`, newest-first, and are never deleted. Before an entry is archived, any
durable lesson in it is lifted into **Standing gotchas** phrased as an invariant — episodes age
out, invariants must not.

**Decisions and direction, never live health.** "We chose X because Y" ages well; "component Z is
failing" is wrong within a day and misleads whoever is debugging. Health belongs in dashboards.

**Keep the `<!-- closeout:* -->` anchors and the header shape.** They are what let this file be
scanned across sibling repos and edited programmatically.

Scope boundaries: the long arc lives in [`ROADMAP.md`](ROADMAP.md), decisions in
[`docs/adr/`](docs/adr/), tracked work in beads. If this file starts restating a ticket body, link
it instead.
