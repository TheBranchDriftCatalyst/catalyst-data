# Catalyst Spine — Seed Grounding Review

**Status:** PROPOSALS AWAITING YOUR DECISION. Nothing in this document is accepted.
**Assembled:** 2026-10-05
**Scope:** all 398 source occurrences from the chart inventory (232 nodes + 166 relations)
**Ledgers:**
[`coverage-ledger-nodes.csv`](./coverage-ledger-nodes.csv) ·
[`coverage-ledger-relations.csv`](./coverage-ledger-relations.csv)
**Inputs:** `docs/grounding/proposals/chart-00.json` … `chart-07.json`, `cross-chart-identity.json`,
and three independent audit passes (unsourced-claims, identity-errors, disposition-conformance).

---

## 1. Summary

### Coverage

| | count |
|---|---|
| Node occurrences in `source-nodes.csv` | 232 |
| Node rows in the ledger | **232** |
| Relation occurrences in `source-relations.csv` | 166 |
| Relation rows in the ledger | **166** |
| Rows with `proposed_disposition=MISSING` (unworked gaps) | **0** |
| Duplicate `occurrence_id` in either ledger | **0** |
| `occurrence_id` present in a proposal but absent from the source CSVs (invented) | **0** |
| Copied source fields that do not byte-match the source CSVs | **0** |

Every source occurrence carries a proposed disposition. Coverage is exact; the problems are in
modelling and in rationale text, not in completeness.

### Disposition distribution

| disposition | nodes | relations | total |
|---|---:|---:|---:|
| `retained` | 147 | 22 | 169 |
| `corrected` | 29 | 39 | 68 |
| `view_only` | 40 | 21 | 61 |
| `split` | 10 | 39 | 49 |
| `process_only` | 4 | 27 | 31 |
| `unresolved` | 0 | 13 | 13 |
| `rejected` | 0 | 4 | 4 |
| `historical` | 1 | 1 | 2 |
| `merged_alias` | 1 | 0 | 1 |
| **total** | **232** | **166** | **398** |

### Review load

| | count |
|---|---:|
| Rows the agents themselves marked `requires_human_review=true` | 194 (104 nodes, 90 relations) |
| Rows carrying at least one auditor finding (`audit_flags`) | 271 (171 nodes, 100 relations) |
| Rows carrying **no** auditor finding at all | 127 |
| Rows whose only flag is a cross-chart merge annotation | 76 |
| Rows whose worst finding is MED or below (text/structure fix) | 76 |
| Rows whose worst finding is HIGH or CRITICAL | **119** |
| `unresolved` occurrences | **13** (all relations) |
| Rows with zero evidence records | **1** (`chart-01:line-130:node-HEALTH_XREF`, a display container) |

### What the proposals contain

- 180 proposed assertions, using 12 of the SPEC §4 predicates:
  IN_SCOPE 74 · COMPONENT_OF 47 · LEADS 16 · MEMBER_OF 15 · CONSENTS_FOR 8 ·
  REVIEWS_DECISIONS_OF 6 · NOMINATES_FOR 5 · APPOINTS_TO 4 · ADVISES 2 · GOVERNS 1 · FUNDS 1 ·
  SEAT_OF 1.
- **Zero** OCCUPIES and **zero** REPORTED_OCCUPANT. No officeholder, no incumbent, no vacancy is
  asserted anywhere in the set. This was verified adversarially: ~20,000 first+last name
  combinations extracted from the PLUM snapshot were matched against the full text of all nine
  proposal files, with zero hits.
- **Zero** directly-seeded HEADS (the derived-only rule holds). **Zero** `RELATED_TO`. **Zero**
  predicates outside the SPEC §4 registry. **Zero** CLASSIFIED_AS and **zero** BROADER_THAN —
  see finding A2-S3-5, the classification layer is missing.
- 1,141 evidence records. Every one has a non-empty `authority`, `source_url`, `locator`,
  `observed_on`, and `establishes`. All `observed_on` values are 2026-10-05.
- 40 proposed display groups.

---

## 1b. MVP scope — ADR-0011

**This review now carries a scope split.** Per [ADR-0011](../adr/0011-mvp-entity-scope.md), the MVP
seed publishes "the main machinery" — the three constitutional branches and how authority moves
between them. The ledger stays complete at 398; what changes is what gets **published**, which is
the split SPEC §11.4 anticipates.

Both ledger CSVs now carry two extra columns: **`mvp_scope`** (`mvp` | `mvp_partial` | `phase_2`)
and **`scope_note`**. Filter on them.

| Scope | Nodes | Relations | Total |
|---|---:|---:|---:|
| `mvp` | 156 | 136 | 292 |
| `mvp_partial` — publish the `LEADS` half, defer `MEMBER_OF` | 0 | 15 | 15 |
| `phase_2` | 76 | 15 | 91 |
| **total** | **232** | **166** | **398** |

| | Occurrences | Needs review | CRIT + HIGH |
|---|---:|---:|---:|
| **MVP critical path** | **307** | **148** | **75** |
| Phase 2 | 91 | 46 | 50 |

**40% of the severe findings leave the critical path for 23% of the occurrences.** Chart 05 alone
carried 35 HIGH findings, nearly all from asserting statutory existence out of publication presence
— a question about the long tail of agencies, not about the machinery.

### Deferred

- **Chart 05** (independent/semi-independent agencies, 53) and **chart 06** (government corporations
  and GSEs, 36). Real institutions, but a long tail that exercises *delegated* authority rather than
  constituting it. Several chart-06 entities are not federal agencies at all — which is exactly why
  their `us-federal` namespace segment got flagged.
- **The Cabinet** — 2 nodes, plus the `MEMBER_OF` half of 15 relations. All 15 were already
  dispositioned `split` into `LEADS; MEMBER_OF`, so the `LEADS` half publishes and the advisory half
  defers **without re-opening the occurrence**. The `split` disposition paying for itself.
- **The classification / taxonomy layer** — `CLASSIFIED_AS` and `BROADER_THAN` hierarchy. Its absence
  is now correct by scope rather than a defect.

### Which §4 decision classes this resolves

| § | Decision class | Status under ADR-0011 |
|---|---|---|
| 4.3 | Is the Cabinet an entity? (15 `MEMBER_OF`) | **Resolved by scope** — deferred |
| 4.6 | "Statutory existence" from publication presence — 33 chart-05 agencies | **Deferred** (chart 05) |
| 4.10 | Two multi-entity aggregates vs the split Fed case | **Deferred** (charts 05, 06) |
| 4.13 | `us-federal` namespace on non-federal charters | **Deferred** (GSEs, chart 06) |
| 4.15 | The classification layer does not exist | **Resolved by scope** — taxonomy deferred |
| 4.17 | Two single-row claims to fix | **Deferred** (chart 06) |

**Six of seventeen decision classes fall away.** Eleven remain, and they are the ones that matter —
they are about the Seat model, canonical identity, and the branch structure itself:

| § | Still needs your decision | Why it is MVP-blocking |
|---|---|---|
| 4.2 | 14 department-secretary Seats: `LEADS` with no `SEAT_OF`, Seat IDs minted nowhere | **The Seat model itself.** `HEADS` derivation (§7.1 R2) cannot work without it |
| 4.11 | One Seat URN minted for eight distinct offices | Seat identity collision — silently destroys offices |
| 4.4 | Six referents with multiple canonical URNs; four contested merges | Canonical identity integrity |
| 4.8 | `split` rows carry one `canonical_id`, re-collapsing the split | Mechanical — would undo 39 relation splits |
| 4.9 | 20 of 180 assertions have a null endpoint; 2 have none | Mechanical — unpublishable as-is |
| 4.5 | Should the apex federal scope exist at all? | The graph root |
| 4.14 | Branch scope canonical names: three competing forms | The three branches' identity |
| 4.1 | Military service names as aliases of military departments | §3.2 forbids conflating service with department |
| 4.7 | `COMPONENT_OF` on publication hierarchy alone — 27 assertions | Containment correctness, and the Federal Register is a *publication* registry |
| 4.16 | Judicial-branch merge's basis mis-describes the source | Courts are machinery |
| 4.12 | A Taxon's alias list absorbs an Organization's canonical name | Chart 04 — the three court-type classifications stay in MVP even though taxonomy *structure* defers |

Note on 4.12 and 4.15: deferring the taxonomy **structure** must not silently delete
`U.S. Courts of Appeals`, `U.S. District Courts`, or `Territorial Courts`. Those are court-type
classifications inside the judicial machinery and stay in MVP as whatever 4.12 concludes they are.

---

## 2. How to read this

**These are proposals. You are the accepting authority; the agents are not.** Nothing here has
been accepted, verified-and-blessed, or made authoritative. Each ledger row is an *interpretation
offered for your decision*, with the evidence that supports it and, where an auditor found a
problem, the problem stated in the `audit_flags` column.

Practical reading order:

1. **§3 Accept in bulk** — 279 of 398 occurrences in mechanical classes. Accept a whole class at
   once; the basis for each class is stated.
2. **§4 Needs your decision** — 119 occurrences, organised into 17 decision classes rather than
   119 individual calls. Ordered by consequence. Several are single decisions that unblock dozens
   of rows.
3. **§5 Unresolved** — 13 relations that could not be grounded, what was searched, and what would
   settle each.
4. **§6 Audit findings** — all 48 distinct findings the three auditors raised, severity-ordered,
   each with its status.
5. **§7 Authorities** and **§8 What this does NOT establish** — read §8 before you quote anything
   from this work to anybody.

The `audit_flags` column in each CSV is a semicolon-separated list. Flag codes are `A1-*`
(unsourced-claims auditor), `A2-*` (identity-errors auditor), `A3-*` (disposition-conformance
auditor), `LEDGER:*` (mechanical defects detected while assembling this ledger), and `xchart:*`
(annotations carried over from `cross-chart-identity.json`). Each code is cross-referenced in §6.

---

## 3. Accept in bulk

279 of the 398 occurrences (70%) fall into mechanical classes. Each group below states its basis.

### 3.1 Display containers → `view_only` (26 occurrences, no findings against 11 of them)

All 26 source rows with `node_form=subgraph` are dispositioned `view_only` with a null
`proposed_entity_type`. No exceptions, and none of them produces an institutional assertion.

**Basis:** a Mermaid `subgraph` is a drawing construct. SPEC §11.2 assigns these to `view_only`
and SPEC §3.4 requires their IDs to be namespaced `view.*`. The namespacing was verified
programmatically: the intersection of the view-ID set and the entity-canonical-ID set is empty,
and no view ID is reused across charts — including the two reused Mermaid ids `FIN` and `OTHER`,
which resolved to four distinct per-chart view IDs and none of which became an institution.

- `chart-01`: `line-90:node-LEGIS_AGENCIES`, `line-130:node-HEALTH_XREF`
- `chart-03` (10 department containers): `line-292:node-SG_HHS`, `line-307:node-SG_TREAS`,
  `line-320:node-SG_DOL`, `line-333:node-SG_DHS`, `line-352:node-SG_DOC`, `line-367:node-SG_DOT`,
  `line-378:node-SG_USDA`, `line-389:node-SG_DOI`, `line-402:node-SG_DOJ`, `line-425:node-SG_DOD`
- `chart-04`: `line-496:node-SPECIAL`
- `chart-05` (7): `line-559:node-REG`, `line-577:node-FIN`, `line-587:node-SCI`,
  `line-598:node-LABOR`, `line-613:node-GOVOPS`, `line-625:node-SECURITY`, `line-635:node-OTHER`
- `chart-06` (6): `line-671:node-INFRA`, `line-680:node-CIVIC`, `line-691:node-HOUSING`,
  `line-704:node-FARM`, `line-714:node-FIN`, `line-727:node-OTHER`

Fifteen of the 26 carry low-to-medium findings, none of which disputes the disposition: A3-F08
(`file://` local-path evidence URLs) on all ten chart-03 containers; A3-F10 (empty evidence array)
on `chart-01:line-130`; and cross-chart display-id annotations on the four containers whose Mermaid
ids are the reused `FIN` and `OTHER` (`chart-05:line-577`, `chart-05:line-635`,
`chart-06:line-714`, `chart-06:line-727`) — all four of which correctly resolved to distinct
per-chart view ids.

### 3.2 Navigation and functional-category boxes → `view_only` (14 occurrences)

`chart-00:line-18:node-IND`, `line-19:node-GSE`, and the five `→ … Detail` navigation arrows
(`line-34` … `line-38`); `chart-05:line-551:node-IND`; and the six `chart-01` capability boxes
(`line-77`, `line-79`, `line-81`, `line-82`, `line-83`, `line-84`).

**Basis:** none of these is an institution. A functional category ("Regulatory / Governance") is a
Taxon or a view group, never a supervisor; a `→ Detail` box is a hyperlink.

Two caveats that are **not** disposition disputes but should be settled before display:
- The labels `Independent & Semi-Independent Agencies` and `Government-Owned / Sponsored
  Enterprises` should not be published unchanged. "Semi-independent" is unattested in all three
  retrieved registries. "Government-Owned / Sponsored" asserts government ownership over a class
  that 2 U.S.C. §622(8)(A)(ii) defines as privately owned. See A2-S2-6/A2-S2-7.
- The six `chart-01` capability boxes may belong in `process_only` rather than `view_only` — see
  decision class **4.14**.

### 3.3 Edges into and out of display containers → `view_only` (21 relations)

`chart-00` 7 · `chart-05` 7 · `chart-06` 6 · `chart-01` 1. All produce zero assertions.

**Basis:** an arrow whose endpoint is a drawing container is a drawing fact. 16 of the 21 carry no
finding at all.

### 3.4 Process and capability arrows → `process_only` (27 relations + 4 nodes)

Relations: `chart-07` 16 · `chart-01` 9 · `chart-04` 2. Nodes: `chart-07:line-752:node-PEOPLE`,
`line-778:node-LAW`, `line-779:node-CONGRESS_OVERRIDE`, `line-819:node-IMPEACH`.

**Basis:** SPEC §11.2 — "concerns a process or capability rather than organizational structure."
Presentment, veto, override, elections, and the impeachment sequence are processes; none of them
is a containment or authority edge. All produce zero assertions. 23 of the 27 relations and 3 of
the 4 nodes carry no finding.

### 3.5 Unflagged `retained` node occurrences (40)

40 node rows carry **no** auditor finding at all and are dispositioned `retained` on retrieved
sources. Distribution: `chart-03` 18 · `chart-02` 9 · `chart-06` 8 · `chart-01` 4 · `chart-05` 1.

**Basis:** each resolves to a named record in the Federal Register registry and/or a GOVMAN
`AgencyName`, with a statutory `LegalAuthority` cited where one was retrieved. These are the rows
where the registry record, the Manual entry, and (where applicable) the organic statute all
agree, and where no auditor raised an overclaim.

### 3.6 Unflagged `corrected` occurrences (7 nodes + 17 relations)

**Basis:** the occurrence maps to a real entity or relation but the label, target, direction, or
predicate as drawn is wrong, and the correction is cited. The 14 clean chart-03 relation
corrections are the component-retargeting cases (e.g. a component drawn under the wrong parent).

### 3.7 Cross-chart merge annotations only (76 occurrences)

76 rows carry no substantive auditor finding — their only flags are `xchart:` annotations
recording that `cross-chart-identity.json` proposes a merge, refuses one, or notes a containment
question. None of these 76 is in a *contested* merge.

**Basis:** the merge proposals in `cross-chart-identity.json` are each backed by something other
than label similarity — a shared Federal Register record ID, a shared GOVMAN `EntityId`, or a
regulatory definition. Most of the annotations are *refusals* to merge, which is the conservative
direction. Accept the underlying disposition; the merge itself is a separate acceptance (see
decision class **4.4** for the four contested merges).

### 3.8 Textual and structural amendments — accept the disposition, amend the record (76)

76 occurrences whose worst finding is MED or below. In every one of these the **disposition is
sound** and the defect is in the supporting text or in the record shape. Accept the disposition
and record the amendment.

The counts below are occurrences *per finding*; a row can carry more than one finding, and some of
the rows listed here also carry a HIGH finding routed to §4, so the column does not sum to 76.
Every flag is attached to its row in the ledger's `audit_flags` column.

| finding | occurrences | amendment |
|---|---:|---|
| A1-F6b — COMPONENT_OF `establishes` overclaims publication hierarchy and self-cites the MANIFEST | 22 | reword `establishes` to "the registry publishes a parent/child edge between these two records"; drop the MANIFEST self-citation |
| A1-F5 — chart-07's 13 GOVMAN `Entity[N]` positional locators resolve to the wrong record (13 locators across 11 rows) | 11 | restate all 13 as `EntityId`, the convention the other seven charts use (where 147/147 EntityId→AgencyName pairings verified correct) |
| A3-F08 — evidence `source_url` is an absolute machine-local path (10 chart-00 rows) or a `file://` URI (the 10 chart-03 subgraph containers) | 20 | replace with the handoff-relative path under a distinct authority key such as `handoff-input`; never an absolute path |
| A2-S3-3 — `canonical_name` carries a citation or parenthetical instead of a name | 6 | move the citation to `authority_ref`; these strings render as node labels |
| A3-F07 — duplicate assertion triple from two occurrences (CDC/FDA/NIH COMPONENT_OF HHS) | 6 | one assertion with two supporting occurrences, not two assertions |
| A1-F7, A1-F8, A1-F9, A1-F10, A1-F11, A1-F12, A1-F13 — single-row precision defects | 7 | listed individually in §6 |
| A2-S3-1, A2-S3-2, A2-S3-4, A2-S3-9 — slug and alias hygiene | 5 | listed individually in §6 |
| A3-F09, A3-F10, A1-P3 — vocabulary inconsistency, missing provenance, unverified quotation | 4 | listed individually in §6 |

---

## 4. Needs your decision

119 occurrences across 17 decision classes. Ordered by consequence: the first five are the ones
that corrupt identity silently or block a load, and several unblock dozens of rows at once.

---

### 4.1 Military service names are published as ALIASES of the military departments

**Occurrences:** `chart-03:line-428:node-ARMY`, `line-429:node-NAVY`, `line-430:node-AF`
(CRITICAL, A2-S1-1)

**What the source shows.** chart-03 draws the three military departments under DoD and separately
names the three armed services.

**What the evidence establishes.** The Federal Register registry carries records 32, 378 and 13
for the Departments of the Army, Navy and Air Force, with `name` and `short_name` as the registry
writes them (verified locally against the snapshot). The departments and the services are
distinct. chart-03's own relation rows (`line-434`/`435`/`436`) mint three separate entities whose
canonical names are exactly "United States Army", "United States Navy", "United States Air Force",
and `cross-chart-identity.json` refused to merge department with service at the URN level.

**The defect.** The department entities' `aliases[]` lists contain `Army` / `U.S. Army`,
`Navy` / `U.S. Navy`, `Air Force` / `U.S. Air Force` — which are the *canonical names* of the
service entities. An alias is an identity-resolution key, so any name-based resolver will bind the
service to the Department, producing exactly the department/service conflation INPUT_REVIEW's
chart-03 item (c) exists to prevent. The cross-chart pass checked URN equality, not
alias-to-canonical-name equality, so it did not see this.

**Proposed disposition.** Keep `corrected`/`retained` as drawn, but strip `Army`, `U.S. Army`,
`Navy`, `U.S. Navy`, `Air Force`, `U.S. Air Force` from the three department alias lists and
attach them to the three service entities. Keep `Army Department` / `Navy Department` /
`Air Force Department` and `USA`/`USN`/`USAF` on the departments — those are the registry's own
`name` and `short_name`.

**Alternative.** Leave the aliases and add a resolver rule that alias matches never bind across
entity types. Weaker: the collision is in the data, not in one consumer.

**What the agent could not settle.** Whether the three services should be first-class
Organizations in P0 at all. 10 U.S.C. §§7062/8062/9062 were quoted by the chart agent but not
re-retrieved by the identity auditor.

---

### 4.2 The 14 department-secretary Seats: `LEADS` with no `SEAT_OF`, and the Seat IDs minted nowhere

**Occurrences:** `chart-02:line-205` … `line-220` (14 relation rows), plus
`chart-01:line-118:edge`, `chart-04:line-520:edge`, `chart-04:line-521:edge`
(CRITICAL A2-S1-4 + HIGH A3-F03; 26 rows carry a dangling-reference flag in total)

**What the source shows.** chart-02 draws each department secretary leading their department and
sitting in the Cabinet.

**What the evidence establishes.** Each `LEADS` assertion carries a `leadership_kind`
(all 16 verified) and an `authority_ref`. The modelling of leadership is right.

**The defect, in two halves.**
1. Corpus-wide there are **16 LEADS assertions and exactly 1 SEAT_OF** (`chart-03:line-412`, the
   Attorney General). SPEC §0's normative pattern is
   `(Person)-OCCUPIES->(Seat)-SEAT_OF->(Organization)` with LEADS as the *additional* leadership
   relation. Without SEAT_OF, "what offices belong to the Department of State?" returns nothing
   while "what offices lead it?" returns one. The two Supreme Court seats are worse: they are the
   objects of constitutional capabilities while belonging to no institution at all, so the Court
   would have no seats.
2. The 14 secretary Seat IDs (`seat:…:secretary-of-state`, …) are **referenced by assertions but
   minted by no node proposal**. They would enter the spine with no ledger row, no evidence of
   their own, and no reviewer. 24 such dangling IDs exist corpus-wide.

**Proposed disposition.** Keep the relation dispositions. Before any load: emit SEAT_OF alongside
every LEADS, and mint a node proposal (or an explicit "derived entity" row) for each of the 24
dangling IDs with its own evidence. Add a validation rule: a Seat that is the subject of LEADS or
the object of SEAT_OF/CONSENTS_FOR/NOMINATES_FOR/APPOINTS_TO must have at least one SEAT_OF.

**Alternative.** Derive SEAT_OF from LEADS at projection time. Rejected by the auditor's reasoning
and by SPEC §4, which defines the two predicates to mean different things — LEADS is a role,
SEAT_OF is belonging; a seat can belong without leading.

**What the agent could not settle.** The organic statute establishing each secretary's office was
not retrieved per department, so the `authority_ref` for the new SEAT_OF rows is not yet sourced.

---

### 4.3 Is the Cabinet an entity? (15 MEMBER_OF assertions depend on the answer)

**Occurrences:** `chart-02:line-177:node-CABINET` (HIGH, A2-S3-11), `chart-01:line-109:node-CABINET`
(`split`), plus the 15 MEMBER_OF and 1 ADVISES assertions in chart-02

**What the source shows.** Both charts draw a Cabinet. chart-02 minted
`urn:catalyst:gov-os:org:us-federal:cabinet` typed `Organization` and hung an ADVISES edge and fifteen
MEMBER_OF edges on it. chart-01 refused to create an entity and proposed
`urn:catalyst:gov-os:view:chart-01:cabinet` instead.

**What the evidence establishes.** Verified locally: **zero** Federal Register registry records
and **zero** GOVMAN entities for "cabinet". chart-02's typing rests on GOVMAN narrative prose
alone.

**Proposed disposition.** `cross-chart-identity.json` explicitly declines to decide and escalates
this as "the highest-consequence open identity decision in the set". The identity auditor concurs.

**The two branches.**
- *Cabinet IS an entity:* SPEC §3.1 requires an explicit sourced identity decision, and the only
  source is editorial prose in a print annual. The 15 MEMBER_OF assertions stand.
- *Cabinet is NOT an entity:* chart-02's ADVISES edge and all 15 MEMBER_OF edges lose their object
  and must be re-dispositioned (to `view_only` or `unresolved`).

**What both agents got right, and it is worth noting.** Neither let an appointment-consent or
leadership edge terminate on an institution called "Cabinet". Both insisted the real objects are
individual Seats. That is what INPUT_REVIEW's chart-01 note requires, and it holds whichever way
you decide.

---

### 4.4 Six referents carry more than one canonical URN; four merges are contested

**Occurrences:** 15 node/relation rows flagged A3-F02, plus the 5 rows flagged A3-F02b

**The six collisions** (all independently confirmed against the minted IDs):

| referent | competing URNs | cross-chart recommendation |
|---|---|---|
| Congress | `org:…:congress` vs `org:…:congress-of-the-united-states` | adopt the long form; retire the short to alias |
| Senate | `org:…:senate` vs `org:…:united-states-senate` | adopt `united-states-senate` |
| House | `org:…:house-of-representatives` vs `org:…:united-states-house-of-representatives` | **CONTESTED — not decided.** No authority writes either form: the registry writes "U.S. House of Representatives" (record 502), GOVMAN writes "The House of Representatives" (EntityId 72) |
| apex scope | `scope:…:united-states-government` vs `:federal-government` vs `:united-states-federal-government` | provisionally the first, **but do not publish** — see 4.5 |
| courts of appeals | `taxon:…:united-states-court-of-appeals` vs `org:…:united-states-courts-of-appeals` | adopt chart-04's Taxon; do not mint the Organization; re-disposition `chart-07:line-797:edge` to `unresolved` |
| Cabinet | `org:us-federal:cabinet` vs `view:chart-01:cabinet` | see 4.3 |

**Concrete consequence.** The Senate's constitutional consent **capability** is emitted five times
under **two** different subject URNs — `:senate` from `chart-01:line-117` and `line-118`,
`:united-states-senate` from `chart-00:line-32`, `chart-04:line-521`, `chart-07:line-807`. Accepted
as-is, the spine publishes one constitutional capability twice, attached to two entities. The
predicate choice itself is unanimous and correct (all five model a persisting capability, not a
confirmation event).

**Proposed disposition.** Apply the four settled `id_collisions` resolutions before seed
generation. Decide the House naming style and the Cabinet question yourself.

**What the agent could not settle.** Two canonical *names* are also duplicated and the collision
list does not mention it: "United States Federal Government" is the `canonical_name` on two
distinct scope URNs and an alias on a third; "Congress of the United States" is the
`canonical_name` on two distinct org URNs (A2-S2-2). A uniqueness constraint on
`(entity_type, canonical_name)` would fail or silently dedupe before slug resolution runs.

---

### 4.5 Should the apex federal scope exist at all?

**Occurrences:** `chart-00:line-10:node-US`, `chart-05:line-549:node-US`,
`chart-06:line-661:node-US`, plus the three `unresolved` edges `chart-00:line-23/24/25`
(HIGH A3-F02 + MED A2-S3-10)

**What the source shows.** All three charts draw a 🇺🇸 U.S. Federal Government box at the apex with
plain arrows descending to the three branches.

**What the evidence establishes.** No retrieved registry carries the federal government as a whole
as an organization: 0 of 473 Federal Register records, 0 of 174 PLUM Agency values, and in GOVMAN
every one of the 105 top-level entities has `ParentId="0"` — there is no node above them. The
Constitution vests legislative, executive and judicial power in three different places; there is
no single head. chart-00 therefore typed it `InstitutionalScope`, which is correct typing.

**The blocker.** SPEC §4 provides **no Scope→Scope predicate**, so an apex scope cannot be
connected to the three branch scopes by any registered relation. All three `US → branch` edges
were consequently dispositioned `unresolved`. An entity that exists but cannot be connected to
anything is of questionable value.

**Proposed disposition.** `cross-chart-identity.json`'s merge row for this referent says in terms
"CONTESTED AND BLOCKED ON AN OPEN DESIGN QUESTION" — yet it still assigns a `canonical_id`. The
identity auditor flags that as a defect in its own right: the array presents 28 merges with
canonical IDs assigned, and a reader skimming it will not see which are blocked.

**Alternative, which the chart agent itself raised.** Drop the apex entity and make `us-federal`
a namespace/attribute on the three branch scopes, with no apex node. This is cleaner and the three
`unresolved` edges then disappear rather than waiting on a new predicate.

**What the agent could not settle.** Whether to register a Scope→Scope nesting predicate, and if
so whether it is acyclic-validated like COMPONENT_OF and whether it carries temporal scope.

---

### 4.6 "Statutory existence" asserted from publication presence — 33 chart-05 agencies

**Occurrences:** 33 node rows, `chart-05:line-560` … `line-637` (HIGH, A1-F1). 15 of the 33 carry
`requires_human_review=false`.
EPA, EEOC, FCC, FEC, FTC, NRC, SEC, CFTC, NCUA, PRC, FCA, FHFA, NASA, NSF, NARA, NLRB, FLRA,
FMCS, FMSHRC, MSPB, NMB, OPM, FRTIB, GSA, OGE, SBA, SSA, USPS, CIA, Peace Corps, ITC, DNFSB, FMC.

**What the source shows.** chart-05 draws 36 independent agencies in seven functional containers.

**What the evidence establishes — and this is the point.** All three cited sources resolve
correctly; the auditor verified every record ID and value. What they establish is: the Federal
Register *registry lists* the body; the Government Manual *prints* it; the PLUM snapshot shows the
agency *reported positions*. None of the three establishes existence **in statute**.

**The defect.** Identical boilerplate in all 33 rationales reads: "Presence in the Federal Register
registry, the 2025 Government Manual, and the 2026-06-15 PLUM snapshot establishes source coverage
and *statutory existence as published*." The MANIFEST's own caveat for that registry says: "this is
a publication registry, not a roster of currently-existing agencies — DEFUNCT and historical bodies
are included with no status flag … **Do not treat presence here as evidence an agency currently
exists.**" The boilerplate asserts the inference the manifest forbids. `chart-05:line-560:node-EPA`
self-contradicts inside one row: its rationale states "Establishing instrument is a reorganization
plan, not an organic statute," then concludes the three sources establish "statutory existence."
USPS (Postal Reorganization Act), CIA (National Security Act) and NASA (Space Act) have real
organic statutes that were simply not opened.

**Proposed disposition.** `retained` is very likely right for all 33 — but the basis must be
restated. Replace "statutory existence as published" with "source coverage in three publications;
statutory basis NOT retrieved," and set `requires_human_review=true` on all 33. The stronger
alternative is to retrieve the organic statute per body before publishing, which is ~33 lookups.

**Why it matters more than a wording nit.** This is the attribute a reader would rely on to
distinguish a live statutory body from a registry ghost, and 15 of the 33 are currently positioned
to pass into the seed unexamined.

---

### 4.7 COMPONENT_OF built on publication hierarchy alone — 27 assertions, 5 of them unflagged

**Occurrences:** registry-only (HIGH, A1-F6a): `chart-03:line-341:edge` (TSA→DHS), `line-343`
(ICE→DHS), `line-344` (CBP→DHS), `line-345` (FEMA→DHS), `line-382` (Forest Service→USDA). All
`retained`, all `requires_human_review=false`.
Registry+GOVMAN, no instrument (MED, A1-F6b): 22 further rows in chart-01 and chart-03 — covered
in §3.8 as a text amendment.

**What the evidence establishes.** All 236 `parent_id` claims in the proposal set were verified
against the local snapshot: **236/236 correct**. The registry does publish these parent/child
edges, and referential integrity is clean in both directions.

**The defect.** SPEC §4 defines COMPONENT_OF as "immediate organizational containment, within a
stated scope," and SPEC §5.4 warns that "a source can establish 'the organization reports X'
without establishing every underlying claim as objectively true." A Federal Register publication
tree is evidence of how the Office of the Federal Register files documents. The `establishes`
field's phrase "administrative containment as published" slides from the former to the latter.
Separately, the boilerplate offers the authors' **own MANIFEST** ("referential integrity … zero
non-reciprocated edges") as corroboration — a registry's internal self-consistency is not
independent support for a real-world claim, and SPEC §5.5 says "repetition of one source by
multiple agents is not independent corroboration."

**Proposed disposition.** Set `requires_human_review=true` on the five single-source rows; reword
`establishes` on all 27; drop the MANIFEST self-citation. Retrieve 6 U.S.C. for the DHS components
and the 1905 transfer act for the Forest Service before publishing these institutionally.

**Why these five specifically.** They are the structural backbone a reader will treat as the org
chart, and they are the five weakest-sourced of the 47 COMPONENT_OF assertions while being the
only ones not flagged for review.

---

### 4.8 `split` rows carry one `canonical_id`, which re-collapses the split

**Occurrences:** 7 node rows (CRITICAL, A2-S1-5): `chart-05:line-578:node-FED`,
`chart-07:line-758:node-EXEC`, `line-760:node-COURTS`, `line-806:node-NOMINEES`,
`chart-04:line-485:node-CIRCUIT`, `line-486:node-DISTRICT`, `line-499:node-TERRITORIAL`.
Plus 10 node splits with no products field at all and 9 relation splits yielding <2 assertions
(MED-HIGH, A3-F04).

**The defect.** A `split` row has exactly one `proposed_canonical_id` and one
`proposed_entity_type`, so a loader keyed on that field mints **one** entity and discards the
split. For `chart-05:line-578:node-FED` the entity that loads is the aggregate
`federal-reserve-system`, while the Board of Governors — where the appointed seats actually sit —
exists only inside one assertion. For `chart-07:line-806:node-NOMINEES` the entity that loads is
an appointment-*method* Taxon (`presidential-appointment-with-senate-confirmation`) standing as the
canonical referent of a box labelled "Judges & Senior Officials", and it carries that population
label in its aliases — a class of people and a class of appointment mechanics under one ID.

Only 3 of 10 node splits correctly leave `canonical_id` null (`chart-01:line-78`,
`chart-01:line-109`, `chart-06:line-663`).

**Further:** 4 relation splits produce **zero** assertions (`chart-00:line-30`,
`chart-01:line-78`, `chart-01:line-115`, `chart-04:line-526`). SPEC §11.2 defines `split` as "one
occurrence must become several narrower claims"; zero claims is not a split. The rationales name
the products and explain why each is blocked — usually because SPEC §4 has no predicate for
"enacts statutes binding on", "establishes a court", or "confers jurisdiction on" — which is honest,
but the products are prose and will vanish when the ledger is consumed.

**Proposed disposition.** Add a `split_products[]` array to both node and relation rows, each
product carrying `{id, type, predicate?, blocked_by}`; set `canonical_id` to null on every split
node. Or re-disposition the four zero-assertion rows to `unresolved` / `process_only` with the
products enumerated as the recorded open requirement.

**Also in scope here:** a **predicate registry gap** is named across `chart-00:line-30`,
`chart-00:line-32`, `chart-04:line-523`, `line-524`, `line-526` — at least three missing
predicates ("enacts statutes binding on", "establishes", "sets jurisdiction of"). That is a SPEC
§4 decision only you can make.

---

### 4.9 20 of 180 assertions have a null endpoint; 2 have no endpoints at all

**Occurrences:** 13 rows flagged A3-F01. Both-ends-null: `chart-00:line-31:edge` and
`chart-04:line-490:edge` (both REVIEWS_DECISIONS_OF). Null subject: `chart-04:line-510:edge`
(IN_SCOPE, territorial courts deferred). Null object: 17 assertions across 12 further rows.

**What the evidence establishes.** Every one is explicitly reasoned and all carry
`requires_human_review=true`. The capability rows are the *correct* institutional reading: a Senate
consent capability persists and its object is a Seat set the chart does not name. Each carries a
`condition` field naming what it is blocked on — e.g. "Must be instantiated per (district court,
court of appeals) pair. Blocked on enumerating both classes as Organizations."

**The defect is placement, not judgment.** A predicate is a typed binary relation. An assertion
missing an endpoint cannot be stored, cannot be validated against the SPEC §4 domain/range table,
and will either crash a loader or silently create orphan nodes. CONSENTS_FOR, NOMINATES_FOR and
APPOINTS_TO all require a Seat range. A `corrected` or `split` disposition signals "carry this
forward."

**Proposed disposition.** Move these to a `deferred_assertions[]` field so `proposed_assertions`
contains only bindable triples, preserving the `condition` text as the recorded open requirement.

**Note.** `chart-02:line-262:edge`'s FUNDS assertion is unloadable twice over: null object *and* a
subject using the `org:…:congress` URN that 4.4 retires.

---

### 4.10 Two multi-entity aggregates retained as single Organizations, while the identical Fed case was split

**Occurrences:** `chart-06:line-696:node-FHLB` (`urn:…:org:us-federal:federal-home-loan-banks`),
`chart-06:line-705:node-FAMC` (`urn:…:org:us-federal:farm-credit-system`) (CRITICAL, A2-S1-2)

**What the evidence establishes — against the disposition.** The FHLB rationale cites 12 U.S.C.
§1423 (a Bank in each of 8–12 districts) and 12 CFR 1201.1, and concludes "individual Banks are
separately chartered entities and the Office of Finance is a further distinct component." The
Farm Credit rationale quotes 12 U.S.C. §2002(a) enumerating the System's member institution
classes and concludes it "is a named statutory system of chartered institutions, not a single
corporation… no single chartering instrument and no single leadership seat." Both slugs are plural
or set-denoting. Both are dispositioned `retained` as **one Organization each**.

Meanwhile `chart-05:line-578:node-FED`, on an identical fact pattern, was dispositioned `split`
into System / Board of Governors / twelve Reserve Banks / FOMC.

**Why it matters.** A single `federal-home-loan-banks` Organization will absorb any later per-Bank
seats, boards, financials and regulatory edges — exactly as a single `federal-reserve-system` node
would have absorbed the Board's PAS seats. After load, splitting it requires re-identifying every
inbound edge.

**Proposed disposition.** Re-disposition both to `split` on the chart-05 pattern: keep the
aggregate as an explicitly-typed aggregate (or a Taxon plus MEMBER_OF), record the component
classes as deferred-but-named, and leave the number of Banks `unknown` — chart-06 correctly
declined to assert a count. Do not let either aggregate be the subject or object of a
per-institution edge.

**What the agent could not settle.** The identity auditor did not re-retrieve 12 U.S.C. §1423,
§2002(a) or 12 CFR 1201.1, so this rests on what the proposals say those sources say. The
unsourced-claims auditor independently verified 12 U.S.C. §2002(a) word-for-word and 12 CFR
1201.1's Freddie Mac / FICO / Enterprise / Bank System definitions as exact.

---

### 4.11 One Seat URN minted for eight distinct offices

**Occurrences:** `chart-04:line-520:edge`, `chart-04:line-521:edge` (CRITICAL, A2-S1-6)

**What the source shows.** chart-04 draws the Supreme Court with a Chief Justice and Associate
Justices.

**The defect.** A single URN,
`urn:catalyst:gov-os:seat:us-federal:associate-justice-of-the-supreme-court-of-the-united-states`, is
already live inside two published assertions, and the assertion's own scope qualifier says
"Number of Associate Justice seats is fixed by Congress and currently eight." SPEC §3.3's default
is one unambiguous substantive occupant per seat. One URN for eight offices will either trigger
eight overlapping-occupancy conflicts or silently accept eight occupants on one seat, and it will
collide with any later per-seat enumeration.

A competing treatment exists in the same corpus and was not adopted: `chart-01:line-118` leaves the
object null, describing "an unenumerated Seat set pending an explicit seat-identity policy."
`cross-chart-identity.json` flagged the conflict and declined to decide.

**Proposed disposition.** Withdraw the singular URN from chart-04's two assertions and adopt
chart-01's null-object treatment until you set a collective-body seat-identity policy. Minting
eight seats requires justifying their identity per SPEC §3.3, and statutory seat numbering for
Supreme Court justiceships was not retrieved by anyone — so the honest state is `unresolved`.

**Related, lower severity (A1-F9).** The GOVMAN sentence "Currently, the total number of Associate
Justices has been fixed at eight" was verified verbatim in the 2025 edition, but the row restates
the edition's "currently" as present fact. 28 U.S.C. §1 — the statute that actually fixes the
number — was not retrieved.

---

### 4.12 A Taxon's alias list absorbs a competing Organization's canonical name

**Occurrence:** `chart-04:line-485:node-CIRCUIT` (CRITICAL, A2-S1-3)

The Taxon `urn:catalyst:gov-os:taxon:us-federal:united-states-court-of-appeals` carries
`U.S. Courts of Appeals` and `federal appellate courts` among its aliases. The cross-chart
resolution adopts this Taxon and instructs that the Organization
`urn:catalyst:gov-os:org:us-federal:united-states-courts-of-appeals` NOT be minted — but the Taxon
already answers to the Organization's name. SPEC §3.4 separates ontology from taxonomy; a Taxon
resolvable by a court aggregate's name invites CLASSIFIED_AS and REVIEWS_DECISIONS_OF to be
attached to the wrong object.

The alias is also materially inaccurate: the Taxon covers thirteen courts including the Federal
Circuit, while "federal appellate courts" additionally sweeps in CAAF and CAVC, which chart-04
types as separate Organizations.

**Proposed disposition.** Drop both aliases; keep only genuinely taxonomic variants ("circuit
courts of appeals"). Record the GOVMAN `SubEntityLevelOne EntityId 82` label as a source locator
on the occurrence, not as an alias.

---

### 4.13 The `us-federal` namespace segment on entities whose charters say they are not federal

**Occurrences:** 9 chart-06 rows (HIGH, A2-S2-1) — AMTRAK, CPB, LSC, Fannie Mae, Freddie Mac
(both occurrences), FHLBanks, Farmer Mac, Smithsonian

**What the evidence establishes.** The rows' own quoted statutes say the opposite of what the
namespace implies: 49 U.S.C. §24301(a) — Amtrak "is not a department, agency, or instrumentality of
the United States Government"; 47 U.S.C. §396(b) — CPB "will not be an agency or establishment of
the United States Government" (verified verbatim); 42 U.S.C. §2996b(a) — LSC is "a private
nonmembership nonprofit corporation". 2 U.S.C. §622(8)(A)(ii) defines a GSE as privately owned.

**The defect.** The namespace segment is the only place in the identifier where
jurisdictional/institutional character lives, and it reads as an assertion of federal character
these charters expressly deny. SPEC §3.1 says readable segments are identifiers, not regenerated
slugs — so whatever `us-federal` means becomes permanent and unfixable after publication.
ADR-0005 leaves URN-vs-IRI open, which makes now the only cheap moment to decide.

**Proposed disposition.** Declare `us-federal` explicitly as a dataset/jurisdictional-context
namespace carrying **no** claim of federal-agency status, and record that decision in ADR-0005.
Alternative: move non-agency entities to a distinct namespace. Either way, make the chapter-91 /
GSE / private-nonprofit / trust classifications first-class CLASSIFIED_AS edges — see 4.15.

---

### 4.14 Branch scope canonical names: three competing forms, and a fourth with no source

**Occurrences:** 10 node rows flagged A2-S2-3 across charts 00, 01, 02, 03, 04

The three branch scopes have one URN each but three competing canonical names in the chart
proposals — "Legislative Branch"; "Legislative Branch of the Government of the United States";
and (from chart-02's "Federal Judiciary" label) a third form. The reconciliation then adopted a
**fourth**: "Legislative branch of the United States federal government", lowercase "branch" — a
form absent from every chart proposal and, on a scan of the local GOVMAN XML, absent as an
`AgencyName` (GOVMAN uses "Legislative Branch:" only as a `Category` prefix).

The same file explicitly flags the analogous problem for the House and records GOVMAN's "The
Senate" while still adopting "United States Senate", so the standard is applied unevenly.

**Why it matters.** These are the three most-referenced objects in the spine. Their display names
appear on every scope filter and every IN_SCOPE qualifier — 74 assertions resolve to them.

**Proposed disposition.** Record the name choice as an explicit house-style decision, with a note
that **no authority names a branch as an entity**, and apply one capitalisation convention to all
three branches plus both chambers in the same decision.

**Related vocabulary question (A2-S3-8 / A3-F09, 8 rows).** chart-01 dispositions six capability
boxes `view_only` with minted view URNs naming constitutional powers
(`view:chart-01:senate-treaty-consent`, `…:senate-impeachment-trial`), while **their own edges** are
`process_only` and chart-07's structurally identical boxes are `process_only` with no ID at all.
"Impeachment" appears twice and is dispositioned two ways (`chart-01:line-79` view_only vs
`chart-07:line-819` process_only), and neither occurrence appears in
`cross-chart-identity.json`. Against the brief's own definitions, "Advice & Consent" and
"Treaties" are capabilities and read as `process_only`. Settle one rule for capability boxes and
apply it to all of them; do not mint view IDs that read as institutional capabilities.

---

### 4.15 The classification layer does not exist

**Occurrences:** 9 rows flagged A2-S3-5 (MED, but structurally large)

8 node-level Taxa plus 4 prose-only Taxa exist, and the corpus contains **zero CLASSIFIED_AS and
zero BROADER_THAN** assertions. A Taxon with no CLASSIFIED_AS edge classifies nothing.

The legal-status facts that distinguish an Article I court from an Article III court, a chapter-91
government corporation from a private nonprofit, and a GSE from a wholly-owned corporation are
currently carried as **prose inside IN_SCOPE scope qualifiers** (e.g. `chart-04:line-510:edge`:
"legal type is Article I, not Article III", "CONTESTED…"). SPEC §3.4's requirement that "multiple
classifications can apply in parallel and be scoped to different legal purposes" cannot be
satisfied by a string. INPUT_REVIEW's chart-04 section asks for these distinctions to be reviewed
individually; as drawn they are unqueryable.

**Proposed disposition.** Mint the taxonomy — including IDs for chart-06's four concepts
(government-corporation, wholly-owned, mixed-ownership, GSE) and chart-00's two (independent
establishment, 5 U.S.C. §104; Government corporation, 31 U.S.C. §9101) — wire BROADER_THAN among
them, and emit CLASSIFIED_AS from the entities whose legal type the proposals already sourced,
starting with the nine chart-04 courts/offices and the chart-06 corporations.

---

### 4.16 The judicial-branch merge's stated basis mis-describes the source

**Occurrences:** `chart-00:line-16:node-JUD`, `chart-01:line-111:node-JUD`,
`chart-02:line-260:node-JUD`, `chart-04:line-481:node-JUD` (HIGH, A1-F2)

**What the merge claims.** That GOVMAN "files exactly three top-level entities under
`<Category>Judicial Branch</Category>` that are institutions — EntityId 80 (Supreme Court), 81
(Lower Courts), 88 (Special Courts) … 'Federal Judiciary' and 'Judicial Branch' therefore range
over the same published set", with children of 88 listed as "89, 90, 92".

**What the retrieved XML actually shows** (sha256 verified against MANIFEST):
- **Six** top-level entities carry Category "Judicial Branch": 80 Supreme Court, 81 Lower Courts,
  88 Special Courts, **93 Administrative Office of the U.S. Courts, 94 Federal Judicial Center,
  95 U.S. Sentencing Commission**.
- EntityId 88 has **four** children: 89, 90, **91 (United States Tax Court)**, 92. The locator
  omits 91 — a whole Article I court.

**The defect.** "Exactly three … that are institutions" inverts the facts: of the six, the three
*omitted* (93, 94, 95) are genuine institutions, while two of the three cited (81 "Lower Courts",
88 "Special Courts") are editorial headings — `chart-04:line-496` says so in terms ("likewise
editorial headings with empty LegalAuthority"). And the reconciliation **contradicts its own
inputs**: `chart-04:line-481` states "'Judicial Branch' appears on exactly 6 of them" and names
all six correctly, and `chart-04:line-496` lists "exactly four SubEntityLevelOne records: 89, 90,
**91 United States Tax Court**, 92". The reconciler had the right numbers in front of it and
published wrong ones.

**Why it matters.** The enlarged real set includes the Administrative Office, the FJC and the
Sentencing Commission — precisely the administrative/research/policy institutions INPUT_REVIEW's
chart-04 section says to separate from courts. chart-04 itself asserts IN_SCOPE(judicial-branch)
for all three. The merge may still be correct, but its published justification is not checkable as
written, and a reviewer reading only this entry would conclude the branch contains three bodies.

**Proposed disposition.** Correct the count to six, name all six, add EntityId 91 to the children
of 88, and re-state the basis without the "ranges over the same set" step. Then decide separately
whether the branch scope covers judicial-branch support bodies before accepting "Federal
Judiciary" as the same referent — the merge's own `review_note` already says CONTESTED on exactly
this point.

---

### 4.17 Two single-row claims that must be fixed before the rows are accepted

**A. `chart-06:line-705:node-FAMC` — a reconstructed quotation inside quotation marks** (HIGH, A1-F3)

The row presents as GOVMAN text: *"conducts examinations of the various Farm Credit lending
institutions, **which are** Farm Credit Banks, the Agricultural Credit Bank, Agricultural Credit
Associations, and Federal Land Credit Associations."*

The actual text in `GOVMAN-2025-12-31.xml`, Entity 138: *"The FCA carries out its responsibilities
by **conducting** examinations of the various Farm Credit lending institutions**:** Agricultural
Credit Associations, Farm Credit Banks, Federal Land Credit Associations, and the Agricultural
Credit Bank."* The clause "which are" is not in the source; the enumeration is reordered; the verb
is re-conjugated. Separately, the `establishes` field overclaims: the sentence enumerates what FCA
*examines*, not the System's composition — the same passage continues "The FCA also examines the
service organizations owned by the Farm Credit lending institutions…".

This was the **only** one of 88 long GOVMAN quotations across all nine files that could not be
located in the retrieved XML. The other two quotations in the same row verified exact. Fix:
substitute the verbatim sentence and restate `establishes`. The System's composition is already
properly sourced in the same row to 12 U.S.C. §2002(a), verified word-for-word.

**B. `chart-06:line-681:node-CPB` — three uncited dissolution-process dates** (HIGH, A1-F4)

The `review_reason` field states: "Secondary press reporting retrieved via search describes an
1 August 2025 wind-down announcement, a 5 January 2026 board vote to dissolve, and an intention to
file articles of dissolution with the DC Mayor's Office on or about 30 January 2026."

**No URL, no outlet, no `observed_on`, no EvidenceRecord.** The row's four actual evidence items
(47 U.S.C. §396; Pub. L. 119-28; FR registry absence; GOVMAN absence) say nothing about any of the
three dates; all four were verified exact, including Pub. L. 119-28 "Rescissions Act of 2025",
approved July 24, 2025, and the verbatim §2(b)(20) CPB rescission text. SPEC §11.2 and the
grounding prohibitions bar invented dissolution dates; §5.1 requires source_url + locator +
retrieved_at. "Retrieved via search" is not a locator.

**Material mitigation, and it should be on the record.** The row labels the material UNVERIFIED,
says explicitly "it must not be seeded as fact", keeps the disposition at `retained` for identity
only, holds `lifecycle_status` at `unknown` rather than `historical`, states plainly "The funding
rescission is established; the dissolution is NOT", and names the settling source (DC DLCP
CorpOnline). On the five-way distinction INPUT_REVIEW demands — proposal vs vote vs statutory
reference vs wind-down vs completed legal dissolution — this row reasons correctly. **The
disposition is right; the three dates must be struck or converted to EvidenceRecords with
retrievable URLs.**

---

## 5. Unresolved

13 occurrences, all relations, could not be grounded. Every one carries an `open_question`. An
honest `unresolved` is a correct outcome.

### 5.1 Scope-to-scope nesting (3) — `chart-00:line-23/24/25:edge` (US → LEG/EXEC/JUD)

**Searched:** Federal Register registry (0 records for the federal government as a whole), PLUM
(0 of 174 Agency values), GOVMAN (all 105 top-level entities have `ParentId="0"`), Constitution
Articles I/II/III vesting clauses (retrieved verbatim from the National Archives transcript).
**Blocker:** SPEC §4 has no Scope→Scope predicate.
**Would settle it:** your decision in 4.5 — either register a scope-nesting predicate (and say
whether it is acyclic-validated and whether it carries temporal scope), or drop the apex scope.

### 5.2 Congressional oversight of the executive (4) — `chart-01:line-120/121:edge`, `chart-07:line-816/817:edge`

**Positive finding first:** five occurrences of this relationship across three charts and **not
one agent published an edge**. All gave the same reason — SPEC §4 requires an explicit jurisdiction
or scope on REVIEWS_DECISIONS_OF and none was retrieved. That consistency is recorded by the
reconciliation as a positive result.
**Searched:** Standing Rules of the Senate (S. Doc. 117-9, Rule XXVI ¶8(a) retrieved verbatim);
House Oversight committee print CPRT-118HPRT51680 (Rule X cl. 2(a) and 2(b)(1) retrieved verbatim).
**Not retrieved:** House Rule X clause 1 and Senate Rule XXV — the committee-to-jurisdiction
mapping; and the *current* Congress's rules (the retrieved House text is the 118th Congress print).
**Would settle it:** a scoped OVERSEES/INVESTIGATES predicate registered under SPEC §4, plus the
per-committee jurisdiction mapping. `congress-committees-current.yaml` carries per-committee
`jurisdiction` prose and `jurisdiction_source` URLs that would be a start — but it is
community-maintained with no currency statement.

### 5.3 Judicial review of executive action (1) — `chart-02:line-266:edge`

Three charts drew this relationship and three agents treated it three ways (`split` with the
product deferred, `unresolved`, `process_only`). None publishes an edge, so there is no
contradiction in the output — but the reconciliation records that these are **one requirement** so
it is not later satisfied three times.
**Would settle it:** which courts review which agencies, under what statute. Many agency statutes
contain their own review provisions, exclusive-jurisdiction channels, or preclusion clauses; none
were retrieved. This is a per-agency research task, not a chart reconciliation.

### 5.4 Presidential authority over the executive branch (1) — `chart-07:line-788:edge`

**Marked `unresolved` on exactly the right grounds.** What would settle it: a predicate-registration
decision distinguishing constitutional vesting from directive authority; the organic statute and
removal provision for each agency the claim would cover; and the current state of the removal-power
case law. **None were retrieved, and no removal-protection or litigation claim is asserted.**

### 5.5 Seat membership in a scope (1) — `chart-02:line-170:edge` (EXEC → POTUS)

**Open question:** whether the spine wants scope membership for Seats at all, or whether a Seat
reaches a scope only transitively through SEAT_OF an Organization that is itself IN_SCOPE. SPEC §4
forbids transitive authority closure, so that route needs an explicit rule.

### 5.6 Presidential reorganization authority over the EOP (1) — `chart-02:line-181:edge`

**No instrument granting a general, currently-effective reorganization authority was retrieved.**
The Reorganization Act of 1939 is cited by the registry description as historical.
**Would settle it:** a current statutory grant, or a decision to represent this as a capability on
the presidential seat.

### 5.7 Congress creating lower federal courts (2) — `chart-04:line-523/524:edge`

**Open question:** whether the spine will represent constitutive legislative authority as a
relation or as entity metadata. Until that is decided, these two and the per-court parts of
`chart-04:line-526` cannot be expressed. `line-524` adds: whether judgeships are to be seeded as
Seats at all, which would be required to express temporary-judgeship provisions.

---

## 6. Audit findings

All 48 distinct findings from the three auditors, severity-ordered. **Nothing here is softened.**
Status values: *corrected in the ledger* (the finding is recorded in `audit_flags` on every
affected row and needs no further action) · *needs owner decision* (routed to a §4 class) ·
*disputed* (I do not agree with the finding as stated).

Note on scope: all three auditors ran **report-only**; no proposal file was modified by any of
them, and none is modified by this ledger. The `audit_flags` column is the only place these
findings are attached to rows.

### CRITICAL — silent canonical corruption (29 occurrences)

| # | finding | occ | status |
|---|---|---:|---|
| A2-S1-1 | Military service names are published as **aliases of the military departments**, re-merging through the alias layer the exact pair the same chart refuses to merge | 3 | needs owner decision → **4.1** |
| A2-S1-4 | 14 of 15 department leadership seats, and both Supreme Court seats, have LEADS or a consent capability but **no SEAT_OF** (16 LEADS vs 1 SEAT_OF corpus-wide) | 17 | needs owner decision → **4.2** |
| A2-S1-5 | `split` node rows still carry **one** `canonical_id` and one `entity_type`, re-collapsing the split a loader would read | 7 | needs owner decision → **4.8** |
| A2-S1-5b | `chart-07:line-806:node-NOMINEES` alias "Judges & Senior Officials" puts a **population of people** under an appointment-method Taxon ID | 1 | needs owner decision → **4.8** |
| A2-S1-2 | FHLBanks and the Farm Credit System **retained as single Organizations on evidence that they are not single organizations**, while the identical Fed case was split | 2 | needs owner decision → **4.10** |
| A2-S1-6 | **One Seat URN minted for eight distinct offices** (Associate Justice) | 2 | needs owner decision → **4.11** |
| A2-S1-3 | A **Taxon's alias list absorbs the canonical name of a competing Organization** for the same referent | 1 | needs owner decision → **4.12** |

### HIGH (90 occurrences)

| # | finding | occ | status |
|---|---|---:|---|
| A1-F1 | **Registry/directory/roster presence asserted to establish "statutory existence"** — identical boilerplate in 33 rationales, asserting the inference the MANIFEST explicitly forbids; 15 of the 33 unflagged for review | 33 | needs owner decision → **4.6** |
| A3-F03 | **24 canonical IDs referenced by assertions but minted by no node proposal** — entities entering the spine with no ledger row, no evidence, no reviewer | 26 | needs owner decision → **4.2** |
| A3-F02 | **Six referents carry more than one canonical URN** across charts | 15 | needs owner decision → **4.4** |
| A3-F01 | **20 of 180 assertions are not loadable relations**; 2 carry no relational content at all | 13 | needs owner decision → **4.9** |
| A2-S2-3 | Three competing branch-scope canonical names; the reconciliation adopted a **fourth form that no agent proposed and no retrieved authority writes** | 10 | needs owner decision → **4.14** |
| A2-S2-1 | The **`us-federal` namespace segment applied to entities whose own cited charters deny federal character**; segment meaning undeclared and permanent after publication | 9 | needs owner decision → **4.13** |
| A2-S2-2 | **Duplicate `canonical_name`** across distinct URNs (two for "United States Federal Government", two for "Congress of the United States") | 6 | needs owner decision → **4.4** |
| A1-F6a | **COMPONENT_OF on a Federal Register `parent_id` ALONE**, all five with `requires_human_review=false`; no transfer statute retrieved | 5 | needs owner decision → **4.7** |
| A3-F02b | The Senate consent **capability emitted five times under two different subject URNs** — one constitutional capability published twice | 5 | needs owner decision → **4.4** |
| A1-F2 | Cross-chart **judicial-branch merge basis mis-states the GOVMAN set** (6 top-level entities, not 3) and **omits EntityId 91, the US Tax Court**, from the children of 88 — contradicting its own inputs, which had it right | 4 | needs owner decision → **4.16** |
| A2-S2-4 | The **identical attorney-general LEADS DOJ triple published twice** from two charts with two authority_refs; the reconciliation reviewed this exact pair, called it "correctly and consistently" modelled, and missed the duplication | 2 | needs owner decision → **4.4** |
| A1-F3 | A **paraphrase presented inside quotation marks as Government Manual text**, plus an overclaim about what the sentence establishes — the only one of 88 long GOVMAN quotations that could not be located in the retrieved XML | 1 | needs owner decision → **4.17 A** |
| A1-F4 | **Three specific dissolution-process dates carried with no URL, no publisher, and no evidence record** | 1 | needs owner decision → **4.17 B** |
| A2-S3-11 | `org:us-federal:cabinet` typed Organization on GOVMAN narrative alone, **zero registry records**, with 15 MEMBER_OF assertions depending on it | 1 | needs owner decision → **4.3** |

### MED-HIGH / MED (68 occurrences)

| # | finding | occ | status |
|---|---|---:|---|
| A3-F04 | **9 of 39 relation `split` rows yield fewer than 2 assertions** (4 yield zero) and **all 10 node `split` rows have no mechanism to express a split at all** — the node schema has no assertions field | 19 | needs owner decision → **4.8** |
| A1-F6b | **COMPONENT_OF built on publication hierarchy only** (registry + GOVMAN, no instrument); `establishes` overclaims and cites the authors' **own MANIFEST integrity check as corroboration**, which SPEC §5.5 forbids | 22 | amend text → **§3.8** |
| A1-F5 | **All 13 `GovernmentManual/Entity[N]` locators in chart-07 point at the wrong record** (13 locators across 11 occurrence rows) — 0-based offsets in 1-based XPath notation; the Supreme Court's own establishment claim lands on the **United States Botanic Garden**. Not fabrication: the `AgencyName` parentheticals are all correct and every quoted passage exists | 11 | amend text → **§3.8** |
| A3-F08 | **20 evidence records cite absolute machine-local filesystem paths** as `source_url` (two inconsistent forms; leaks a local username; self-referential). Also: of 1,141 evidence records, **409 use a generic `"web"` authority label that is not a manifest key**, collapsing 10 distinct hosts | 20 | amend text → **§3.8** |
| A2-S3-5 | **The entire classification layer is missing** — 0 CLASSIFIED_AS, 0 BROADER_THAN; legal status lives in free-text scope strings | 9 | needs owner decision → **4.15** |
| A2-S3-8 | Capability boxes dispositioned `view_only` with **minted view URNs naming constitutional powers**, while their own edges are `process_only` | 6 | needs owner decision → **4.14** |
| A2-S3-3 | `canonical_name` carries a citation or parenthetical instead of a name; **these strings render as node labels in all eight views** | 6 | amend text → **§3.8** |
| A3-F07 | **9 duplicate assertion triples; three were MISSED by the cross-chart reconciliation** (CDC/FDA/NIH COMPONENT_OF HHS from six occurrence rows) | 6 | amend → **§3.8** |
| A3-F04b | A **predicate registry gap** named across five rows: at least three missing predicates | 5 | needs owner decision → **4.8** |
| A2-S3-10 | `merges[]` **mixes registry-grounded merges with two whose only basis is label plus chart position**, and which the rows themselves describe as blocked — yet a canonical_id is assigned to each | 3 | needs owner decision → **4.5** |
| A1-F14 | **Endpoint-free assertions sit in the field a loader would materialize** | 2 | needs owner decision → **4.9** |
| A1-F7 | `chart-04:line-497:node-CLAIMS` rationale asserts the Court of Claims was "abolished … in 1982" while **the row's own evidence note concedes no abolition instrument or date was retrieved** — successorship conflated with abolition | 1 | amend text → **§3.8**. Fix: "GOVMAN describes the Federal Circuit as successor to the former Court of Claims; no abolition instrument or date was retrieved." The non-merge conclusion survives on successorship alone |
| A1-F8 | `chart-01:line-96:node-LOC` asserts the Joint Committee on the Library **"currently exists"** from `committees-current.yaml`, whose MANIFEST entry records `as_of: null` and whose maintainers disclaim currency. The sibling row `chart-01:line-101:edge` carries the caveat; this one omits it | 1 | amend text → **§3.8** |
| A2-S3-1 | `org:us-federal:office-of-special-counsel` derives from the **chart label, not from either authority** (FR 473 "Special Counsel Office"; GOVMAN 168 "United States Office of Special Counsel"), and PLUM shows ≥5 other agencies with SPECIAL COUNSEL positions — so the namesake family is larger than the row contemplates | 1 | amend → **§3.8**. Adopt `united-states-office-of-special-counsel` |
| A2-S3-11 | `urn:catalyst:gov-os:authority:us-federal:constitution-of-the-united-states` uses a **type segment that is not one of SPEC §3.2's nine types**, with `proposed_entity_type` null | 1 | amend → **§3.8**. Do not publish the string; carry the Constitution as `authority_ref` + EvidenceRecord |

### LOW-MED / LOW / NOTE (8 occurrences)

| # | finding | occ | status |
|---|---|---:|---|
| A3-F09 | **The same source concept receives different dispositions across charts with no reconciliation entry** — "Impeachment" is `view_only` in chart-01 and `process_only` in chart-07; neither occurrence appears in `cross-chart-identity.json` | 2 | needs owner decision → **4.14** |
| A2-S3-2 | Inconsistent `us-` vs `united-states-` slug prefix inside one department's component set (ICE/CBP vs Secret Service/Marshals). Inherited from the registry's own spellings, but still two conventions in one view | 2 | amend → **§3.8** |
| A1-F9 | The 2025 edition's "Currently … eight" Associate Justices **restated as present fact**; 28 U.S.C. §1 not retrieved. chart-04 applies the edition-date caveat elsewhere but not here | 1 | amend → **§3.8** / **4.11** |
| A1-F10 | `chart-02:line-229:node-NSC` locator says 13 EOP units carry the `EXECUTIVE OFFICE OF THE PRESIDENT - ` prefix; actual is **12 prefixed + 1 bare value**. `chart-02:line-178` enumerates it correctly, so this is an internal inconsistency | 1 | amend → **§3.8** |
| A1-F11 | `chart-03:line-426:node-DOD` says PLUM contains no `DEPARTMENT OF DEFENSE` Agency value **"at all"**; `DEPARTMENT OF DEFENSE OFFICE OF THE INSPECTOR GENERAL` exists (2 rows). Drop "at all". *For the record: this row handles the naming question correctly — it asserts no redesignation, keeps the canonical name, and cites SPEC §3.1* | 1 | amend → **§3.8** |
| A1-F12 | `chart-01:line-101:edge` locator writes thomas_id **`JSCE`; the file says `JCSE`** — a transposition in a field the same row calls "a stable thomas_id join key" | 1 | amend → **§3.8** |
| A1-F13 | `chart-07:line-788:edge` attributes a quote to ProgramAndActivities heading **ESTABLISHMENT**; it sits under **ACTIVITIES**. Both quotes verified present | 1 | amend → **§3.8** |
| A2-S3-4 | `chart-01:line-66:node-HOUSE` alias value is `HOUSE (FR short_name)` — **a provenance note stored in an identity-resolution field** | 1 | amend → **§3.8** |
| A2-S3-9 | `chart-01:line-98:node-AOC` gives an **Organization a Seat's title as its canonical name**, with the Seat unminted; reserve both slugs now | 1 | amend → **§3.8** |
| A3-F10 | `chart-01:line-130:node-HEALTH_XREF` is the **only occurrence of 398 with an empty evidence array** | 1 | amend → **§3.8** |
| A1-P3 | **Could not be verified by the auditor:** the FHFA 2018 final-rule quotations in `chart-06:line-718:node-ICO` ("FICO is a mixed-ownership, tax-exempt government corporation, chartered in 1987 by the former Federal Home Loan Bank Board"; the obligation-maturity sentence; "impending dissolution"). `federalregister.gov` 302s to a bot wall. These underpin the FICO wind-down reasoning | 1 | **unverified** — retry via the govinfo FR granule for 83 FR 63054 |

### Findings that apply to the corpus rather than to rows

These carry no `audit_flags` entry because no single occurrence owns them.

1. **`chart-02` declares 7 display groups with no backing node occurrence** (A3-F06 / view_group_integrity #2). `chart-02` has **0** rows with `node_form=subgraph` in `source-nodes.csv` and **0** `view_only` node rows, yet declares 7 `proposed_view_groups`. Every other chart that declares groups carries a `view_only` node row per container. Not a fabrication — no entity was created, no authority edge drawn — but it is a **ledger gap** against SPEC §11.2: these groups are not traceable to an occurrence row.
   Corpus-wide: `source-nodes.csv` has 26 `subgraph` rows against 40 proposed view groups, so **14 groups have no subgraph occurrence anchor**. Three of chart-02's seven (`class-executive`, `class-legislative`, `class-judicial`) are Mermaid **`classDef` style declarations**, which are not groupings in any sense and should not be view groups at all.
   **This is also the one concrete hint that the source extraction may be incomplete** — two auditors independently flagged that neither of them re-parsed `input/original-government-charts.md`, so if the extraction missed a Mermaid node or arrow, every count in this ledger agrees and the gap is invisible. Resolving chart-02's subgraphs against the raw chart text would settle it.

2. **Two spellings per display group** (view_group_integrity #1), affecting 21 groups across six charts. Node rows use `urn:catalyst:gov-os:view:chart-NN:slug`; group rows use `view.chart-NN.slug`; chart-03 uses a **third** form with a dot instead of a colon (`urn:catalyst:gov-os:view:chart-03.hhs-group`). One display group with two IDs materializes as two view groups. Pick one spelling and rewrite both emission sites.

3. **View-group `members[]` lists use bare chart-local Mermaid IDs** (A2-S2-5), so the display-ID reuse the view namespacing was designed to cure survives inside membership data. `view.chart-05.independent-and-semi-independent-agencies` and `view.chart-06.government-related-entities` both contain the bare strings `FIN` and `OTHER` — the exact two IDs the reconciliation refused to merge. The group-level check passed; the member references were not checked. Rewrite `members[]` to occurrence_ids or canonical ids.

4. **Two display groups titled after departments contain members whose containment the same chart rejected or corrected** (A2-S2-6). `view.chart-03.justice-group` ("Department of Justice") includes `OSC`, while `chart-03:line-418:edge` **rejects** DOJ containment of OSC. `view.chart-03.defense-group` ("Department of Defense") includes `MARINES` and `SPACE`, while `chart-03:line-437/438:edge` **retarget** their containment to the Departments of the Navy and the Air Force. A UI rendering these groups would reinstate exactly the two errors INPUT_REVIEW chart-03 items (a) and (c) exist to remove, with no edge to audit.

5. **`view.chart-06.government-related-entities` keeps the label "Government-Owned / Sponsored Enterprises"** (A2-S2-7) that `chart-00:line-19` found asserts a false ownership relation and said "should not be published unchanged." chart-06 did split the taxonomy in prose; its view group inherited the fused label verbatim.

6. **`view.chart-02.eop-components` is labelled "EOP"**, which is also the source label of `chart-02:line-178:node-EOP`, the real Executive Office of the President. IDs do not collide; labels do.

7. **One of four retrieved authorities is effectively unused.** `congress-legislators` is cited **2 times** in 1,141 evidence records. `legislators-current.yaml`, `committee-membership-current.yaml` and `executive.yaml` are cited **zero** times. That may be entirely correct for a structural pass that deliberately asserts no officeholders — but the coverage claim should say so rather than imply four authorities were used.

8. **`cross-chart-identity.json` cites other proposal files 21 times** under a distinct authority key `prior-grounding-proposal` with repo-relative paths. This is **not** a laundered citation: in every instance where the underlying statute was not re-opened it says so in terms (e.g. "LIMITATION: 12 U.S.C. 2002(a) was not re-retrieved in this pass"). Recorded as correct handling of a non-authority. The 10 citations of the input chart file establish only what the diagram draws, and say so.

### What the auditors checked and found clean — recorded so you have the negative results

- **No fabricated URL and no invented verification date** in 1,141 evidence records. 31 distinct cited URLs were fetched live, weighted to contested claims; every one existed and every quoted passage matched. All four local authority snapshots' sha256 match MANIFEST byte-for-byte.
- **626 Federal Register `id=N` references** → all resolve in the 473-record snapshot, 0 nonexistent. **24 id→name pairings** → 24/24. **236 parent_id claims** → 236/236.
- **147 GOVMAN EntityId→AgencyName pairings** → 147/147; 0 nonexistent EntityIds. **88 long GOVMAN quotations** → 85 verbatim, 2 after resolving ellipses, 1 not located (A1-F3).
- **21 PLUM row-count claims** → 21/21.
- **All 1,141 `observed_on` = 2026-10-05**, consistent with every `grounded_at` and with MANIFEST `retrieved_at`. No future-dated or back-dated observation. The one anomalous-looking date (2026-03-26, 37 occurrences) traces to MANIFEST's record of the govinfo ZIP's `Last-Modified` header.
- **Domain/range conformance: 0 violations** across all 180 assertions, typing each endpoint from its URN type segment. No IN_SCOPE pointing at an Organization, no COMPONENT_OF crossing into a scope, no consent capability terminating on an Organization. No Taxon, scope or view group is the subject or object of an authority predicate. No scope receives LEADS or COMPONENT_OF.
- **Qualifier requirements:** all 16 LEADS carry a `leadership_kind`; all 6 REVIEWS_DECISIONS_OF carry a non-empty explicit `scope` (159–347 chars).
- **Litigation prohibition held.** Zero occurrences of Humphrey, Seila, "Collins v", "Trump v", "Supreme Court held", F.3d, "S. Ct.", "slip op", "cert. granted", "pending litigation", "currently before the". chart-05 names removal protections **only to refuse them** ("Statutory removal conditions for this body, and their current judicial construction, were NOT retrieved; no removal-protection attribute is proposed and none should be inferred"). `chart-07:line-788` marks the presidential-authority edge `unresolved` on exactly those grounds. INPUT_REVIEW's sharpest warning was heeded.
- **Field fidelity: 0 mismatches** across all 398 occurrences between the proposals' copied source fields and the source CSVs — `source_local_id`, `source_label`, `parent_subgraph`, `target_local_id`, `arrow_syntax`, `source_edge_label`. This rules out a hidden class of defect, e.g. an agent misreporting `arrow_syntax` to make a bidirectional arrow look directed. Re-verified independently while assembling this ledger.
- **All 3 bidirectional `<-->` arrows** (`chart-00:line-30/31/32`) are dispositioned `split`.
- **Near-duplicate slug scan** over all 142 distinct org URNs found no same-entity-two-URN pairs beyond the six known collisions.
- **Seat inventory:** 19 distinct Seat URNs. None is a manufactured single head of a collective body — all 16 LEADS target the fifteen statutorily single-headed executive departments; **no chair or member seat is invented** for any of the 36 chart-05 agencies, the 29 chart-06 entities, or any multi-member court.
- **GOVMAN leadership-table staleness independently confirmed:** table `EntityLeaderShipTableId="40"` carries a `WebAddress` for one person and a `NameColumnValue` for a different one. Good grounds for refusing to seed occupants.

### What no auditor could check

Stated plainly, because it bounds what this review is worth.

1. **70 of the 101 distinct cited URLs were never fetched** — overwhelmingly single-use govinfo USCODE granules (28 U.S.C. 991, 16 U.S.C. 831, 18 U.S.C. 4121, 20 U.S.C. 41, 42 U.S.C. 2996b, 12 U.S.C. 1811, 29 U.S.C. 1302, 49 U.S.C. 24301, 42 U.S.C. 12651, 6 U.S.C. 381, 50 U.S.C. 3021, 15 U.S.C. 1023, 21 U.S.C. 1702, 19 U.S.C. 2171, 42 U.S.C. 4342, 42 U.S.C. 6611, and others). All 31 fetched resolved and matched — a good base rate, **not an extrapolation**.
2. **No edition diff.** Each row's named U.S. Code edition (2023 or 2024) was fetched and the quoted text found there. Editions were not diffed, so a row citing the 2023 edition could be quoting superseded law. `chart-01:line-98:node-AOC` shows the risk is real.
3. **The identity auditor retrieved no statute or regulation at all.** Where it cites a statutory quotation (Amtrak, CPB, LSC, FHLBanks, Farm Credit System) it is citing what the proposal *says* the statute says. Findings 4.10 and 4.13 would change if any of those claims is wrong. The unsourced-claims auditor independently verified several of them.
4. **Two retrieval-failure claims the proposals make about themselves were not retested** — cpb.org "DNS SERVFAIL" and congress.gov/crsreports.congress.gov "HTTP 403". These are load-bearing: they are the stated reason the CPB dissolution could not be settled from a primary source.
5. **The CPB dissolution question itself.** Nobody queried the DC Department of Licensing and Consumer Protection corporate registry. On what was verified, chart-06's recommendation — identity `retained`, `lifecycle_status` `unknown`, **not** `historical` — is the correct outcome.
6. **The source extraction was never re-derived from `input/original-government-charts.md`.** Counts were verified against the CSVs and the CSVs against SPEC §11.1's 232/166. If the extraction missed a Mermaid node or arrow, every downstream count agrees and the gap is invisible. See corpus finding 1.
7. **Whether the 141 factual rows carrying `requires_human_review=false` are individually safe to accept.** Their citations were audited; their modelling was not. Findings A1-F1 and A1-F6 cover the 48 that at least one auditor considers mis-set.
8. **Whether any *refused* merge should have been accepted.** The 20 refusals are recorded as unaudited-but-conservative, not confirmed. Verifying that two distinct-looking entities are in fact one requires primary sources nobody retrieved.

---

## 7. Authorities used

From `docs/grounding/authorities/MANIFEST.json`. All retrieved **2026-10-05T20:48:57Z**. All four
local snapshots' sha256 were independently re-verified against the manifest byte-for-byte.

| key | publisher | as_of | records | sha256 (first 12) |
|---|---|---|---:|---|
| `federal-register-agencies` | Office of the Federal Register (NARA) | **null** | 473 | `7a806d209d75` |
| `us-government-manual` | Office of the Federal Register / GPO (govinfo) | 2025-12-31 *(edition date)* | 231 | `c558509ebc70` |
| `us-government-manual-zip` | same (original ZIP, retained for byte re-verification) | 2025-12-31 | 1 | `314c9b15694f` |
| `opm-plum-all` | U.S. Office of Personnel Management | **2026-06-15** | 18,051 | `a560ab334763` |
| `congress-legislators-current` | unitedstates project (community, CC0) | **null** | 539 | `bd32e62b1c89` |
| `congress-committees-current` | unitedstates project (community, CC0) | **null** | 49 | `3885591df904` |
| `congress-committee-membership-current` | unitedstates project (community, CC0) | **null** | 3,895 | `f07d5156772e` |
| `congress-executive` | unitedstates project (community, CC0) | **null** | 80 | `a2ab6d1043f9` |

Other primary sources cited across the proposals: `govinfo.gov` (205 evidence records),
`archives.gov` (78), `senate.gov` (43), `opm.gov` (41), `ecfr.gov` (10), `federalregister.gov` (6),
`census.gov` (2), `noaa.gov` (2), `congress.gov` (1), `rules.senate.gov` (1).

### The publishers' own caveats — read these, they bound every claim

**Federal Register agency registry.** The endpoint publishes **no** currency date and **no** stated
limitations; there is no metadata envelope at all. From the MANIFEST, verified from the data:
> "this is a publication registry, not a roster of currently-existing agencies — DEFUNCT and
> historical bodies are included with no status flag distinguishing them from live agencies …
> **Do not treat presence here as evidence an agency currently exists, and do not treat absence
> as evidence it does not.**"

Example: record 557 "ACTION" is present, and its own description says its functions were
transferred away by 1995. Scope is "agencies that publish in the Federal Register", which is not
the executive branch — it includes legislative and judicial bodies and excludes entities that
never publish.

**US Government Manual (GOVMAN).** `as_of` **2025-12-31 is an edition identifier, not a
verification date** — the XML contains no revision or currency statement anywhere, and the ZIP's
`lastModified` on govinfo is 26-Mar-2026, i.e. the 2025 edition was still being republished after
its nominal edition date. There is no 2026 edition. The publisher's caveat:
> "Narrative text is descriptive prose written for a print annual and ages quickly; **named
> incumbents in the leadership tables reflect the edition, not retrieved_at.**"

Coverage is editorial: 231 entity nodes, far coarser than PLUM's ~1,200 organizations, and it
includes International Organizations and Quasi-Official Agencies that are not federal agencies.

**OPM PLUM. A DATED OBSERVATION, NOT PROOF OF CURRENT OCCUPANCY.** OPM's own statements, verbatim:
> "Individual agencies are responsible for the accuracy, completeness, reliability and up-to-date
> status of the information listed." / "OPM is publishing data reported by agencies **as of
> June 15, 2026**." / "OPM confirms that the information on this website is complete, accurate,
> reliable, and up-to-date **as of March 4, 2024** for the agencies that have provided
> certifications." / "Information for entities not included in prior Plum Books, as well as
> newly-established entities …, acting incumbencies, and historical incumbencies, **will be
> included later**."

**Two dates conflict and both are the publisher's.** Accuracy is delegated to agencies, not
asserted by OPM. By OPM's own admission coverage is incomplete. One row is a
**position-incumbency**, not a position and not a person: `Position Status` has three values —
Historical 8,271 / Filled 6,942 / Vacant 2,838 — so the file mixes current and past incumbencies
and must be filtered before any position or headcount is derived.

**unitedstates/congress-legislators. A DATED OBSERVATION, NOT PROOF OF CURRENT OCCUPANCY.**
Community-maintained, **not a government publication**, with **no official currency statement or
certification**. `as_of` is null on all four files. Fetched from branch `main`, so the snapshot is
whatever `main` held at `retrieved_at`; the GitHub commits API was rate-limited at fetch time, so
**no commit SHA or timestamp was captured** and the sha256 is the only fixed identifier. The
project's own warning, repeated in the grounding brief: the current/historical split "may not be
updated immediately when a legislator leaves office." Currency can only be judged from in-data
term dates (max term start 2026-09-02). `party` in the membership file means majority/minority
**role**, not party affiliation — a frequent misreading.

### Not fetched, and why

- **OPM PLUM "All Data (XML)"** — no retrievable URL exists. The menu listing it is rendered
  `display: none` with all four links `href="#"`. Probing with `?format=xml`, `?fileType=xml`,
  `?type=xml` each returned HTTP 200 `text/csv`, byte-identical. `/download-data/xml` returned 404.
  **No XML URL was invented or substituted.**
- **congress-legislators commit provenance** — GitHub commits API HTTP 403 (rate limit,
  unauthenticated); authenticated tool returned "Bad credentials".
- **GOVMAN 2026 edition** — does not exist. The bulkdata listing offers 2025, 2024, 2022, 2011–2021.

### Explicitly rejected as an identifier source

**Open Civic Data IDs are not used for federal entities.** Verified: OCD deliberately re-points
identifiers to the latest boundaries, so one ID spans different jurisdictions across a redraw;
they are minted by a volunteer committer process; and there is no OCD registry of federal
officeholders. They violate the spine's identity requirements.

---

## 8. What this does NOT establish

Blunt, because this is the section that prevents the work from being misread.

1. **No current officeholder is accepted, proposed, or implied anywhere.** Zero OCCUPIES and zero
   REPORTED_OCCUPANT assertions exist in the entire set, verified adversarially. No person's name
   appears as an occupant of any seat. If you need "who holds office X today", this work does not
   answer it and was not trying to.

2. **Registry membership is not proof of current operation.** The Federal Register registry
   includes defunct bodies with no status flag. The Government Manual is an annual print directory
   whose prose "ages quickly" by its publisher's own statement. Presence in either establishes
   that the publication lists the body — nothing more. 33 occurrences currently overclaim exactly
   this (finding A1-F1, decision 4.6) and must be reworded before acceptance.

3. **Unknown is not vacancy.** Absence of an occupant record means `unknown`. Expiry of a term
   does not prove nobody filled the seat. A missing entry in a registry proves nothing in either
   direction.

4. **No statutory basis is established for the 33 chart-05 agencies.** Three publications were
   consulted; no organic statute, public law, reorganization plan, or CFR provision was retrieved
   for any of them.

5. **Publication hierarchy is not organizational command.** The 47 COMPONENT_OF assertions, 27 of
   them resting on a Federal Register publication tree, establish how the Office of the Federal
   Register files documents. They do **not** establish operational command, budget authority, or
   legal control. No transitive authority is inferred anywhere: "A regulates B" plus "B owns C"
   never yields "A commands C".

6. **No dissolution, abolition, or wind-down is established.** The CPB dissolution is **not**
   established — only the funding rescission (Pub. L. 119-28, verified). The Court of Claims
   abolition is **not** established — only successorship. The FICO wind-down rests on quotations
   the auditor could not retrieve. The Office of Policy Development's `historical` disposition
   rests on **supersession, not on a retrieved abolition instrument**, and three of its four
   evidence items are negative or secondary.

7. **No removal protection, no litigation posture, no judicial holding is asserted.** chart-05
   names removal protections only to refuse them. `chart-07:line-788` is `unresolved` on exactly
   these grounds. Nothing in this set should be read as describing the current state of
   removal-power law.

8. **No branch is an organization.** Legislative, Executive and Judicial are `InstitutionalScope`.
   None has a head, a chief executive, or a supervisory relation to anything. No authority writes
   a branch as an entity at all.

9. **No merge rests on label similarity — except two that say so.** The apex-scope merge and the
   judicial-branch merge are marked CONTESTED in their own `review_note` and rest partly on label
   plus diagram position. They are routed to decisions 4.5 and 4.16 and should not be accepted as
   grounded merges.

10. **The source extraction itself was never independently re-derived.** Every count in this
    ledger agrees with the source CSVs, and the source CSVs agree with SPEC §11.1. If the
    extraction from `original-government-charts.md` missed a Mermaid node or arrow, nothing in
    this review would catch it. chart-02's seven view groups with zero subgraph occurrences is a
    live hint that it should be checked.

11. **398 occurrences accounted for is not 398 occurrences resolved.** 13 are `unresolved`. 119
    carry a HIGH or CRITICAL finding. 24 canonical IDs are referenced by assertions but minted by
    no reviewable row. 20 assertions cannot be loaded as typed relations. This ledger is complete
    as a **coverage** artifact; it is not a seed.
