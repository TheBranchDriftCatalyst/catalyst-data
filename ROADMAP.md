# Roadmap — gov-os

**What this is:** the long arc, dependency-ordered. **What it is not:** a schedule. Nothing here
carries a date, because almost nothing here is time-boxed — what matters is what unblocks what.

For *this week*, read [`SESSION_STATUS.md`](SESSION_STATUS.md). For *why a thing is the way it is*,
read [`docs/adr/`](docs/adr/). This file is the map between them.

---

## The destination

> A persistent, evidence-backed map of the US federal government — what institutions and offices
> exist, how they relate, who occupies each office, **what supports every statement**, and which
> external systems should keep it current.

Two properties make it worth building, and both are easy to lose:

1. **Every published fact resolves to its evidence.** Not "we think the Attorney General is X" but
   "this claim, from this source, retrieved on this date, accepted under this policy, derived by
   this rule version."
2. **It says what it does not know.** Unknown occupancy is not vacancy. A roster observation is not
   a tenure. Confirmation is not entry into service. A system that guesses to look complete is
   worse than no system, because it launders guesses as records.

Everything below is in service of those two.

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

## Phase 4 — Scope expansion

Everything deliberately descoped from the MVP, in rough dependency order:

| | Needs |
|---|---|
| **Charts 05 / 06** — independent agencies, government corporations (91 occurrences, already dispositioned) | a scope-column flip plus working ~26 flagged decisions. Not re-grounding |
| **The Cabinet** | a decision on whether advisory membership earns a published edge |
| **Taxonomy** — `CLASSIFIED_AS`, `BROADER_THAN`, SKOS concept schemes | Phase 3's alignment |
| **Bills as proceedings** (ADR-0010) | the action vocabulary, and the presentment loop's absence-based outcomes sourced rather than derived |
| **Person activity** (ADR-0014) — `SERVES_ON`, `REPORTED_MEMBER_OF`, the timeline view | accrued snapshots, since dated committee history exists in no source |
| **Committee-leadership Seats** | the fold table and a seat-level cardinality policy — 496 slots with a known collision |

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
