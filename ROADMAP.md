# Roadmap — gov-os

**What this is:** the long arc, dependency-ordered. **What it is not:** a schedule. Nothing here
carries a date, because almost nothing here is time-boxed — what matters is what unblocks what.

For *this week*, read [`SESSION_STATUS.md`](SESSION_STATUS.md). For *why a thing is the way it is*,
read [`docs/adr/`](docs/adr/). This file is the map between them.

---

## The destination

> A persistent, evidence-backed map of **American public office** — what institutions and offices
> exist, how they relate, who occupies each office **right now**, **what supports every statement**,
> and which external systems should keep it current.

Three properties make it worth building, and all three are easy to lose:

1. **Every published fact resolves to its evidence.** Not "we think the Attorney General is X" but
   "this claim, from this source, retrieved on this date, accepted under this policy, derived by
   this rule version."
2. **It says what it does not know.** Unknown occupancy is not vacancy. A roster observation is not
   a tenure. Confirmation is not entry into service. A system that guesses to look complete is
   worse than no system, because it launders guesses as records.
3. **It says how much of the map it has.** A view of 1,063 officials with no denominator reads as
   *the* map of American public office. Coverage is a published, sourced, per-circle number — and
   an unsourced denominator is reported as unknown, not as a figure someone remembers.

Everything below is in service of those three.

### Current state, not history

**The scope is who holds office now, and when their tenure began.** Not who held it before, and not
what they did in it BEFORE we were watching — no ended tenures, no reconstructed voting records, no
past proceedings (ADR-0018 §0).

**Corrected 2026-10-08, with ADR-0018 §0.** This line used to read "no voting records" flat. That
was withdrawn in part: CURRENT activity, observed as it happens, is in scope — a vote cast from now
on is a present fact about an officeholder. What stays out is RECONSTRUCTION: a member's prior
voting record, ended tenures, past proceedings. Observing and reconstructing are not the same
operation, and the original line promoted one example into a category.

That is a scope decision, not a schema one: bitemporality stays non-negotiable (ADR-0004), and
**history accrues forward from first capture — it is never reconstructed.** The same discipline this
file already states for the Senate nomination buckets: state, not history.

---

## Phase 0 — Scaffold ✅

A running local stack and sixteen ADRs. `make dev` brings up PostgreSQL, Neo4j, the API, the
projector, Dagster, and the web shell in k3d. The architecture is decided; almost none of it is
built.

## Phase 1 — The spine · **← we are here**

The first acceptance gate: **a reviewed seed in PostgreSQL, projected to Neo4j, explorable in a
browser, rebuildable from scratch without touching the network.**

| | | Gate |
|---|---|---|
| **A** | Vertical slice — synthetic entity through PG → Neo4j → UI | something renders |
| **B** | **Domain schema + command boundary** · `gov_os-m2y` | `make migrate` clean; an entity round-trips through the typed command API with both revisions reported |
| **C** | First useful graph — eight views, search, inspectors, evidence | **THE ACCEPTANCE GATE** |
| **D** | Manual occupant editor, temporal leadership, change feed, exports | a human can record a head with evidence |
| **E** | Contract fixtures, policy boundaries, crash/retry/fencing tests | the honesty invariants have tests |

**B is five-sixths built** (2026-10-07): the schema, the command boundary, the assessment reducer,
and the placement/cycle validation rules are in. What remains is **R1 publication** — until it
lands nothing is published, so **C has nothing to render**. That is the only thing between here
and the acceptance gate.

The storage shape was indeed the expensive part, and the audits proved it: eleven verified defects
in shipped code, most of them in constraints and most found only by mutating the tests that were
supposed to catch them. `gov_os-dlg` is closed (the placement rule); `gov_os-77f`'s 24 seats now
have somewhere to land and a rule that correctly refuses to mint them unsourced.

**Also in Phase 1, in parallel:** the spine's own UI module (`packages/catalyst-spine/web/`,
ADR-0015) and the generated TypeScript client — which cannot be useful until the API declares real
response models for the endpoints that exist beyond health.

## Phase 2 — The ingestion plane

`congress-wtf` grows from a capture smoke test into a real acquisition pipeline.

```
stone ──▶ bronze ──▶ (iron) ──▶ silver  │  gold
└──────── congress-wtf ──────────────┘  └── the spine
                                     ▲
                       the typed command API
```

| | |
|---|---|
| **Stone capture, live** | senate.gov's nine nomination buckets first — **state, not history**: the file *is* the current state and resets at sine die, so every uncaptured day is permanently lost. Then Congress.gov on a watermark |
| **Bronze** | typed records, the record boundary *declared* not derived |
| **Iron** | reserved and **type-blocked today**. Specifying it is the prerequisite for change detection and for seat auto-discovery |
| **Silver** | normalised against the source's *own* vocabularies — CRS subject terms, action codes, bioguide IDs — version-pinned |
| **The seam** | silver → gold through the command API. Freeze the envelope *before* building against it |

**The capture is the only genuinely time-sensitive thing in this document.** Everything else can
wait; lost Senate bucket state cannot be recovered.

## Phase 3 — The semantic layer

Export and verification, never runtime.

- RDF snapshot export with SHACL Core validation as a conformance gate (`pyshacl` pinned, offline,
  inference explicitly disabled).
- One LinkML registry generating the shapes, the JSON-LD context, and a CI drift check — **never**
  the Pydantic models.
- The ORG / SKOS / PROV-O alignments recorded as mappings with per-predicate prohibitions.

Decided in ADR-0005. Nothing here enters the write path or the P0 dependency set.

## Phase 4 — Scope expansion, in concentric circles

**Every public official, outward from the constitutional core** (ADR-0018). Seven circles, each
gated on **the machinery it introduces** rather than on its row count. A circle is not started until
its gate is closed; the gate is the deliverable, the rows are the easy part.

Epic `gov_os-f8v`. Populations below are **current-state only** and marked *verified* where a
checksummed source on disk was actually counted.

| Circle | Population | Source | Gate that must land first |
|---|---|---|---|
| **C0** core — Congress, SCOTUS, Cabinet, Pres/VP | **539** members *verified*, 539/539 with a `bioguide` id | on disk | **none** — nothing blocks C0 |
| **C1** Senate-confirmed (PAS) | **762** titles · **1,063** current *verified* | on disk | the appointment-process reducers |
| **C2** full appointee layer | **9,780** current *verified* | on disk | **coverage accounting** · and ADR-0009's own revisit trigger |
| **C3** federal judiciary — **sitting judges only** | unverified | needs acquisition | identity policy |
| **C4** federal senior career service | unverified | partly Plum | identity policy |
| **C5** state — governors, legislatures, courts | unverified | ~50 adapters | **evidence standard per jurisdiction** |
| **C6** local | unverified, large | **no authoritative source exists** | **not authorised** — a deferred decision, not an implied eventually |
| **M** military — *a cross-cut, not a ring* | flag officers + Senate-confirmed + command structure. **Not** every service member | civilian DoD on disk; **uniformed structure is not** | **a rank is not a billet** |

**C0 through C2 are fully sourceable from data already retrieved and checksummed.** That is the most
useful line here: the first three circles need no network, which is the same property the P0 gate
rests on.

**The military layer is a cross-cut** (ADR-0018 §1b): it intersects C0 (a service department is a
department) and C1 (32 current PAS positions sit in military departments), and its gate is a
modelling distinction rather than an acquisition — **a billet is a Seat, a rank is a property of the
person.** An officer keeps the rank when the billet changes, and a billet outlasts every officer who
holds it. Senate-confirmed promotions arrive *en bloc*, which is the first real use of ADR-0010's
partitioned proceeding.

**The seed already contains its first continuity decision**, and it is not a hypothetical: GOVMAN
(2025-12-31) says *Department of Defense*; the Plum Book (2026-06-15) says *Office of the Secretary of
War*, across 908 rows. Two official sources, six months apart. That is a `conflicts` row and a sourced
rename-versus-successor decision (ADR-0005 §3) — **not a name to pick**.

### Two decisions are front-loaded — and the vocabulary is **not** one of them

| | Why it cannot wait |
|---|---|
| **Coverage as a published number** | 9,780 is where a denominator stops being obvious. The denominator is itself a sourced claim |
| **Person identity per circle** | `bioguide` covers 539/539 in C0 and the OPM id covers C1–C2, but C5 onward has no key — so duplicates persist *correctly*, and "unresolved identity" must not render as "missing data", or someone will fix it by merging on name |

**The jurisdiction vocabulary was listed here as a third, irreversible, C0-blocking decision. That
was wrong** (ADR-0018 §2, corrected 2026-10-08). **Adding a jurisdiction and changing one are
different operations.** The scope segment has no closed vocabulary — it is checked only against a
charset — so `us-state-ca`, `us-county-ca-alameda` and `us-school-district-ca-oakland-unified` all
mint and round-trip **today, with no code change**. Adding is free and always will be; only
re-spelling something already published is expensive. What is worth writing down before fifty state
adapters arrive is a **convention against drift**, which is additive and can be tightened later.

### Still real, now inside the circles rather than beside them

ADR-0018 supersedes this phase's old table in part. These remain, reordered:

| | Needs | Lands in |
|---|---|---|
| **Charts 05 / 06** — independent agencies, corporations (91 occurrences, dispositioned) | a scope-column flip plus ~26 flagged decisions. Not re-grounding | C0–C2 |
| **The Cabinet** | whether advisory membership earns a published edge | C0 |
| **Committee-leadership Seats** | the fold table and a seat-level cardinality policy — 496 slots with a known collision | C0 |
| **Taxonomy** — `CLASSIFIED_AS`, `BROADER_THAN` | Phase 3's alignment | any |
| **Nominations in flight** (ADR-0010's proceedings) | the action vocabulary | **C1** — this is the PAS process, so it is no longer a deferred nicety |
| **Person activity** (ADR-0014) — `SERVES_ON`, `REPORTED_MEMBER_OF` | accrued snapshots, since dated committee history exists in no source | C0, **current rosters only** |

**Narrowed by the current-state decision:** bills-as-proceedings for *historical* analysis, and the
activity timeline. The proceedings machinery is still needed — but for nominations **now in flight**,
not for reconstructing what a legislature did.

## Phase 5 — Deployment

talos00 via ArgoCD, per ADR-0006. The manifests exist; nothing has been applied. One real gap:
**SPEC §15 requires three PostgreSQL roles** (migration / application / projector) and the
`CatalystCNPGAppDB` claim exposes only `database` and `owner`. That boundary is what stops the
projector writing canonical rows at the database level rather than by convention.

## Far horizon

Recorded so the architecture does not foreclose them — **none is a current design input.**

- **Seat auto-discovery** (`gov_os-cul`) — register-diffing, not bill-parsing. Needs iron specified
  and two snapshots to diff.
- **Agent interpretation** — live LLM extraction under registered acceptance policies. The contracts
  exist; the policies do not.
- **An MCP adapter** — thin, over the same command/query services. No second write path.
- **Private actors and influence networks** — the owner's "oligarchs". `Organization` and `Person`
  are already generic enough; what it needs is new predicates with their own evidence standards and
  a hard boundary so an attributed allegation never renders as established fact.
- **Exploratory and forecast overlays** — the status fields are designed; the UI is not.

---

## The things most likely to go wrong

Not risks in the abstract — the specific ones this project has already demonstrated.

**A guard that passes while checking nothing.** Three have been found. Each looked green. The
discipline is to break the guard deliberately before trusting it, and that has to hold as the
surface grows.

**There is no CI.** Every check runs via `make check` on one machine. ADR-0015's boundary
enforcement is explicitly vacuous until a second web module exists *and* it is wired into CI — and
"wire it in later" is how the other three guards got that way.

**Citing a spec from memory.** A cross-ADR audit found quotes attributed to SPEC sections that did
not contain them, including ones justifying decisions. Sixteen documents is already past the point
where recall is reliable.

**Scope growth into the long tail.** The grounding run showed the deferred charts carried **40% of
the severe findings for 23% of the occurrences.** The machinery is a much better investment than
the agency tail, and that ratio will recur.

**Fabrication by convenience.** Every honesty invariant exists because the convenient thing is
wrong: a missing roster entry *looks* like a departure, an absent occupant *looks* like a vacancy,
a slate replacement *looks* like a dated end. The audit caught a rule that would have dated a
senator's committee departure ten days after his death.

---

## How this file is maintained

Updated when a phase boundary moves or a far-horizon item becomes real — **not** every session.
Session-by-session movement belongs in [`SESSION_STATUS.md`](SESSION_STATUS.md); decisions belong
in [`docs/adr/`](docs/adr/); tracked work belongs in beads (`bd list`).

If this file starts describing *how* rather than *what next*, it has drifted into being an ADR and
the content should move.
