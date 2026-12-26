# Session Status — catalyst-data

<!-- closeout:header -->

**Kind:** Dagster ingestion plane + knowledge graph + Catalyst Spine (evidence-backed map of US public office) · **Tracker:** beads (`bd`, prefix `CD-`; gov-os issues imported as `gov_os-*`, labelled `imported-from-gov-os`) · **Updated:** 2026-10-11
**Pick up here:** `CD-it08` — **P0**: seven predicates are gated on a constitutive instrument that *cannot exist* for a chamber-constituted body, so no congressional committee can ever be established. Then `CD-98ng.1` (specify the IRON layer — the seam between the extraction ladder and the spine).
**Repo note:** gov-os merged in here on 2026-10-09 and lives at `packages/govos/`. `workspace/gov-os` still exists as a second copy and is retired — see `CD-d2bt` for the deletion audit and its one unmet precondition.
<!-- /closeout:header -->

> Maintained by `/closeout-session`. Newest session first. The index keeps the **last 10**;
> older entries move to [`docs/session-archive.md`](docs/session-archive.md).
> See [How this file is maintained](#how-this-file-is-maintained) before editing by hand.

---

## 30-second orientation

**Two layers in one repo, and they are different epistemic categories — not two halves of one
pipeline.**

The **extraction plane** (`packages/{congress-data,media-ingest,open-leaks,knowledge-graph}`,
`libs/dagster-io`) runs Dagster over a medallion ladder — bronze documents, silver chunks, gold
mentions and propositions, platinum canonical entities — and answers *"what did this text say?"*

The **spine** (`packages/govos/`) is PostgreSQL-authoritative with Neo4j as a **disposable
projection** whose projector is forbidden from inferring. It answers *"what is institutionally
true, and who says so?"* Evidence → candidate assertion → append-only review decision → published
fact → derivation ledger. A React shell renders it, with every value carrying its provenance.

The two share `stone` (content-addressed bytes) and meet at `IRON` — a layer ADR-0012 **reserves
and rejects at construction**, still unspecified (`CD-98ng.1`). One ladder's gold is the other
ladder's raw material, and **trust does not carry across**: an extracted proposition enters the
spine as a candidate at the lowest tier, never as a fact.

**State.** The full spine chain runs end to end on real congressional data — 49 committees, 181
subcommittees, 1,340+ membership observations, working evidence links. 1,044 offline tests, 251
integration, 9 enforced import contracts. One `tilt up` here brings up both stacks (29 resources,
two namespaces, two deliberately separate Neo4j instances). Acquisition is reproducible. Nothing
is deployed to talos00 and that is intentional (`CD-lyqj`).

- **The product argument:** [`PRODUCT.md`](PRODUCT.md) — vision, refusals, and a corrections
  ledger of the errors this document itself has made.
- **The long arc:** [`ROADMAP.md`](ROADMAP.md) — phases, gates, far horizon.
- **Why anything is the way it is:** [`packages/govos/docs/adr/`](packages/govos/docs/adr/) — 20
  ADRs with YAML frontmatter and an enforced wikilink graph. Do not re-derive; read.
- **The ontology on the extraction side:** [`ONTOLOGY.md`](ONTOLOGY.md) and
  [`docs/PROJECTION_LAYERS.md`](docs/PROJECTION_LAYERS.md). Note `ONTOLOGY.md` §20 declares §19
  stale — read it as direction, not inventory.
- **The seed:** [`packages/govos/docs/grounding/REVIEW.md`](packages/govos/docs/grounding/REVIEW.md).
- **The original spec:** `packages/govos/catalyst-spine-handoff/` — **read-only, checksummed**
  (26/26 verify), scheduled for retirement.

<!-- closeout:next -->

## Now / next

### Active — `CD-it08`, the vocabulary cannot name the authority it demands

| | |
| --- | --- |
| **Resume here** | `_ESTABLISHING_INSTRUMENT` gates **seven** predicates (`SEAT_OF`, `NOMINATES_FOR`, `CONSENTS_FOR`, `APPOINTS_TO`, `REVIEWS_DECISIONS_OF`, `REGULATES`, `GOVERNS`) on `{constitution, statute, executive_order, regulation}` — and `SourceKind` can name neither a chamber rule nor a resolution. senate.gov: *"Senate Rule XXV establishes standing committees."* So the whole appointment-and-oversight vocabulary is unreachable for both chambers and every committee in them. |
| Do first | Add `chamber_rule` and `resolution` to `SourceKind`, add them to the gate, and restate the requirement in the registry as **a constitutive instrument appropriate to the institution** rather than an enumeration that happens to describe executive-branch bodies. |
| Then | `CD-76c5` — the UI label "NOT established" asserts institutional status where the data supports only an evidence state. The Pydantic docstring is already correct; only the surfaced word lies. |
| Also owed | `CD-98ng.1`, specifying IRON. ADR-0012 reserves it and rejects it at construction; it is the rung where an extraction-ladder output becomes a spine proposal. Naming it makes two overlapping stories into one. |

### Explicitly **not** next

| | |
| --- | --- |
| The k8s package-ownership restructure | Planned and approved (`~/.claude/plans/wondrous-napping-swing.md`), blocked on `CD-br9q.3` — retiring gov-os's own Dagster workloads first, so manifests about to be deleted are not moved twice. |
| Deploying anything to talos00 | `CD-lyqj`. catalyst-data is parked (`replicas: 0` × 11); gov-os has **never** been deployed there and its images are unqualified with no pull secret, so a unified Application would ship three `ImagePullBackOff` Deployments. |
| Merging the two `Assertion` tables | They are on **two ladders that share stone**, not two rungs of one. catalyst-data's is gold on the extraction ladder; the spine's is a *candidate* at the bottom of the institutional one. Trust does not carry across — `CD-98ng`. |
<!-- /closeout:next -->

<!-- closeout:sessions -->

## Sessions

### 2026-10-08 → 10-11 — The chain runs end to end; then gov-os moves into catalyst-data

**Commits:** 40 · **Scope:** `packages/govos` (merged in), `packages/*`, `k8s`, `docs`, `Tiltfile`, `Taskfile.yml`, root tooling

**Filed:** `gov_os-fc5` (consolidation epic), `CD-br9q` (one Dagster), `CD-yx2f` (doc-linter expansion), `CD-98ng` (layer composition), `CD-it08`, `CD-76c5`, `CD-tpoe`, `CD-804m`, `CD-px78`, `CD-d2bt`, `CD-lyqj`, ~40 from the ADR sweep
**Closed:** `gov_os-6x8`, `gov_os-enz`, `gov_os-hfr`, `gov_os-kue`, `CD-8tnr`, `CD-br9q.1`, `CD-br9q.2`
**Carried:** `CD-it08` (P0 — the vocabulary gap above) · `CD-br9q.3` (retire gov-os's Dagster; gates the k8s plan) · `CD-d2bt` (delete `workspace/gov-os`, pending a push)

**The full chain ran for the first time.** Ingest → review decision → publication → derivation ledger → read API → UI, on real congressional data: 581 entities, 1,920 evidence records, 1,340 assertions from `congress-legislators`, then 181 subcommittees and 2,555 more roster rows. The UI shows 49 committees with clickable rosters and working evidence links. Acquisition is reproducible — the Dagster pipeline reproduces the committed seed's `content_sha256` byte-for-byte.

**Four P0s closed, and each had been invisible rather than hard.** `CommandKind.RECORD_DECISION` was a bare enum member with no handler, so *nothing could ever publish* and `published_facts` was structurally empty forever. One seatless `HEADS` assertion aborted every command in the dataset. A second source keyed on the same identifier silently minted a duplicate person. And the read API queried a predicate set disjoint from what ingest produced, so 1,340 real assertions could publish and never be visible.

**Then gov-os merged in** via `git subtree` (not a copy — 53 commits grafted, `git blame` walks through the boundary to original paths), beads exported and re-imported 188/188 with zero missing, authority snapshots sha256-verified, handoff checksums 26/26 still good. One `tilt up` at this root now brings up both stacks: 29/29 resources healthy, two namespaces, two Neo4j instances deliberately kept separate (55 n10s procedures vs 0).

**What was found rather than built is the more valuable half.** The Tiltfile had been **failing to load since `41fbb53`** — Tilt kept running a months-old config, rebuilding from stale instructions, while every resource reported green; the error existed only in `tilt get uiresource '(Tiltfile)'`. The gzipped observation log lost **400 of 400** records under concurrent append. `clerk.house.gov` serves a nonexistent roll call as **HTTP 200, `application/xml`, well-formed** — four signals saying success. 31 of 36 subcommittee `thomas_id` suffixes collide across parents, and five subcommittees share one name, so the composite key alone would still have merged them. Dagster had been serving a webserver out of the *retired repo's* venv via a leaked `VIRTUAL_ENV`.

**Costs, plainly.** I reported the stack green when `viewer-api` was failing, because my check read only `buildHistory` — empty for a `serve_cmd` resource that dies at runtime. Three of my claims in an agent briefing were wrong and the agent measured rather than complied (relative paths were never a blocker; Neo4j never collided; the real blocker was a resource-*name* clash). I twice specified a fix that would have been wrong — a unique index that refuses a legitimate write, and a port that would have replaced a foreign collision with a sibling one. And an external review caught that I had spent the session saying 49 committees await an "organic statute": **chamber rules establish congressional committees, and no such statute exists.**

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

- **A Tiltfile load error freezes the whole config while every resource reports green.** Tilt keeps running the last config that *did* load and rebuilds from it, emitting fresh image tags from stale instructions. `tilt get uiresource '(Tiltfile)'` is the only place the error appears. Also: `touch` does not wake Tilt — it compares content, not mtime.
- **Check Tilt resources on `updateStatus` AND `runtimeStatus`.** `buildHistory` is empty for a `serve_cmd` resource that dies at runtime, so a scan reading it alone reports a dead service as healthy.
- **Chamber rules — not statutes — establish congressional committees.** Senate Rule XXV, House Rule X; select and joint committees come from resolutions. A vocabulary that demands a statute can never establish one.
- **"Absent from the dataset I downloaded" is not "absent from the public record."** State the dataset, period and query when reporting an absence, or the claim is about your fetch rather than the world.
- **A bare tool name resolves off `PATH`,** which on this machine means another repo's venv. `uv run` pins the interpreter; nothing else does. This produced two separate bugs — a Dagster webserver that could import nothing, and a test suite that collected nothing.
- **An exit code is not an effect.** A loop reporting "labelled 188" applied zero, because `&&` tested a status while the output was discarded. Verify by counting the tool's own success lines.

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
