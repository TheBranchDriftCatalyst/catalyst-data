# Session Status — gov-os

<!-- closeout:header -->

**Kind:** Catalyst Spine · evidence-backed institutional map of the US federal government · **Tracker:** beads (`bd`) · **Updated:** 2026-10-06
**Pick up here:** `gov_os-m2y` (Milestone B — the domain schema and command boundary; three issues are blocked behind it and the storage shape is the expensive thing to retrofit) · **Deadline item:** none dated, but senate.gov nomination-bucket capture loses state daily — see [`ROADMAP.md`](ROADMAP.md) Phase 2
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

**Pre-implementation.** `make dev` brings up a real 7-pod stack in k3d that serves health endpoints
and nothing else. There is no domain schema yet.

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

### Active — `gov_os-m2y`, Milestone B: the domain schema and command boundary

| | |
| --- | --- |
| **Resume here** | Entities, the typed predicate registry, the evidence→assertion→decision→derivation→publication chain, bitemporal columns, Alembic migrations, and the one-transaction command boundary with its dataset lock and durable receipts. |
| Do first, not after | The `SEAT_OF` validation rule (`gov_os-dlg`) lands **with** the schema. `end_openness` and `cardinality_openness` exist from the first row. The `EXCLUDE` constraint goes on the **published-tenure table only** — SPEC §10.1 forbids rejecting storage of conflicting candidates. |
| Why it is the gate | The storage shape is expensive to retrofit and the rules are cheap to add. `gov_os-dlg`, `gov_os-77f` and every derivation rule are blocked behind it. |
| Not in scope | `rules/` artifacts and `rule_registry` — they need `Eligible`, which needs assessment, which needs this. |

### Also open — `gov_os-77f`, source the 24 dangling Seat IDs

| | |
| --- | --- |
| State | 24 Seat IDs are referenced by assertions and minted by no node proposal. They stay `unresolved` until each has its establishing instrument. |
| Why it is good parallel work | 24 independent statute lookups — the only fan-out-shaped item currently open. The departments were created at wildly different times by different mechanisms (State 1789, Education 1979, DHS 2002), several reorganised, so there is no uniform pattern to shortcut. |

### Explicitly **not** next

| | |
| --- | --- |
| The TypeScript boundary enforcement (ADR-0015 §8) | **Vacuous until a second web module exists.** Writing it now produces rules that pass because there is nothing to violate — exactly how three other guards in this repo ended up checking nothing. It must land in the same change that creates `packages/catalyst-spine/web/`, and in CI at the same time. |
| `congress-wtf` live acquisition | The ingestion seam should be frozen against a real schema first. One exception, if the lost-state risk starts to bite: **stone capture alone** has no spine coupling and could start independently (ADR-0013). |
| Promoting the `Proposed` ADRs | Several are load-bearing — 0012's `Layer` enum is shipped code, 0013's guards are in the Makefile. Worth doing, but it is a judgement call about what "Accepted" means here, not a mechanical sweep. |

<!-- /closeout:next -->

<!-- closeout:sessions -->

## Sessions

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
