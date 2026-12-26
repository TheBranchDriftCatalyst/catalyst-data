# Ingestion, first source — `unitedstates/congress-legislators`

**Status:** implemented as the first vertical slice.
**Date:** 2026-10-08
**Related:** ADR-0005 (identifiers), ADR-0008 (the stone layer, completeness), ADR-0012
(layer ownership), ADR-0013 (congress-wtf acquires, the spine decides), ADR-0014 (observation
versus tenure, the ten gates), ADR-0016 (seat placement), ADR-0018 (circle C0);
`catalyst-spine-handoff/SPEC.md` §3.1, §5.1-§5.5, §6.1-§6.2, §9.1-§9.2, §12.3.

---

## 0. The source survey, verified by fetch

Every row below was checked on 2026-10-08. "Fetched" means a request was made in this
session and the response inspected; "on disk" means the bytes are already committed under
`docs/grounding/authorities/` with a digest in `MANIFEST.json`.

| Source | Verified URL | Auth | Format | Current officeholders? | The offices? | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `congress-legislators` | `https://raw.githubusercontent.com/unitedstates/congress-legislators/main/legislators-current.yaml` | **none** | YAML | **yes** — 539 current members, dated terms | partly — committees, not seats | **fetched** + on disk |
| `congress-legislators` committees | `.../committees-current.yaml`, `.../committee-membership-current.yaml` | **none** | YAML | **yes** — 3,895 roster rows, undated | 49 committees + 181 subcommittees, named | on disk |
| `congress-legislators` executive | `.../executive.yaml` | **none** | YAML | 80 **historical** Presidents/VPs | the two elected executive offices | on disk — **out of scope** (ADR-0018 §0) |
| Federal Register agencies | `https://www.federalregister.gov/api/v1/agencies.json` | **none** | JSON | **no** | 473 agencies with reciprocated `parent_id`/`child_ids` | **fetched** + on disk |
| govinfo bulkdata (GOVMAN) | `https://www.govinfo.gov/bulkdata/json/GOVMAN` | **none** | JSON listing → ZIP → XML | yes, per edition — 3,588 title/name pairs | 231 entity nodes, 7 `Category` values, `LegalAuthority` | **fetched** (listing) + XML on disk |
| govinfo **API** | `https://api.govinfo.gov/collections` | **api.data.gov key** (`DEMO_KEY` accepted) | JSON | n/a | n/a | **fetched with `DEMO_KEY`** — a key is required |
| `api.congress.gov` | `https://api.congress.gov/v3/member?format=json` | **key required** | JSON | yes | yes | **fetched → HTTP 403** |
| USAspending | `https://api.usaspending.gov/api/v2/references/toptier_agencies/` | **none** | JSON | **no** | 220 agencies, budget only | **fetched** |
| OPM PLUM | `https://escs.opm.gov/escs-net/api/pbpub/download-data` | **none** | CSV | **yes** — 6,942 filled + 2,838 vacant current | 7,139 distinct titles, 1,243 organizations | on disk, not fetched this session |
| `theunitedstates.io` JSON mirror | `https://theunitedstates.io/congress-legislators/legislators-current.json` | — | — | — | — | **fetched → HTTP 404**, no longer served |
| GSA | — | — | — | — | — | **not checked** |

Two results worth stating plainly because they shape the choice:

- **`api.congress.gov` is not usable without a key.** The P0 constraint ("no API key") rules
  it out, and ADR-0014 separately found it has *no* committee-membership endpoint at all.
- **The upstream repository publishes no JSON.** The README mentions JSON and CSV, but the
  repository root holds only YAML (verified against the GitHub contents API), and the old
  `theunitedstates.io` JSON mirror now 404s. So YAML parsing is required, and `pyyaml` —
  already in `uv.lock` as a transitive dependency of `uvicorn[standard]` — is now a declared
  dependency of `catalyst-spine` rather than an accidental one.

---

## 1. Which source is first, and why

**`unitedstates/congress-legislators`, via its three current-state files.**

It is the only verified zero-key source that names **individual current officeholders** with
a **stable identifier on every record** — `bioguide` on 539 of 539 — and ADR-0018 §1 puts it
in circle **C0**, whose gate is "none". Everything else on the list gives organisations
(Federal Register, USAspending), needs a key (`api.congress.gov`, the govinfo API), is
historical (`executive.yaml`), or belongs to a later circle behind a gate that has not landed
(OPM PLUM is C1/C2, gated on the appointment-process reducers and coverage accounting).

Within that source, the first slice is **committee membership**, not congressional seats. The
reason is that committee membership needs **no inference at all**:

| | Committee membership | Chamber membership |
| --- | --- | --- |
| The object's name | in the file — `name: House Committee on Agriculture` | not in the file; `terms[].type` is `rep`/`sen` |
| The claim | "this bioguide is on this committee" — a roster row | requires mapping a two-letter code to an organisation |
| The predicate | `REPORTED_MEMBER_OF`, Person → Organization | would need a Seat, which this source cannot establish |

A congressional seat would also need a `SEAT_OF` or an `IN_SCOPE` to be placed (ADR-0016 §1),
and `SEAT_OF` requires `required_source_kinds = {constitution, statute, executive_order,
regulation}` plus an `authority_ref` qualifier. A community-maintained dataset is
`public_dataset`, so the registry refuses it. **That refusal is the registry working, not an
obstacle**, and it is why the first slice is the one that needs nothing the source cannot
give.

`source_kind` is therefore `public_dataset` — not `official_api`, not
`official_publication`. The publisher's own caveat, recorded verbatim in
`docs/grounding/authorities/MANIFEST.json`: *"Community-maintained public-domain dataset
(unitedstates/congress-legislators); not a government publication and it carries no official
currency statement or certification."*

---

## 2. The exact mapping

### 2.1 Snapshot → `evidence_records`

One row per **source record**, not per response. ADR-0008's design correction:
"`source_version` must be per-record, not per-response. 250 records share one response body.
Use a record-subtree digest."

| Column | Value | Source of the value |
| --- | --- | --- |
| `id` | `urn:catalyst:gov-os:evidence:sha256:<hex>` | `fact_identity.evidence_id` over `(dataset_id, source_system_id, source_record_id, source_version)` — the schema's own uniqueness key |
| `dataset_id` | configured | `settings.dataset_id` |
| `source_system_id` | `urn:catalyst:gov-os:source_system:us-federal:congress-legislators` | minted on first run |
| `source_record_id` | `committee:HSAG` / `legislator:C000127` / `committee-membership:SSAF:B001236` | logical, never positional |
| `source_version` | sha256 of the record's own canonical JSON subtree | the record's fields, less the exclusions in §2.5 |
| `source_kind` | `public_dataset` | sidecar, closed vocabulary |
| `source_url` | the raw.githubusercontent.com URL | sidecar (= `MANIFEST.json` `url`) |
| `source_published_at` | **NULL** | sidecar `as_of`, which is `null` for all three files |
| `source_updated_at` | **NULL** | the source publishes none; `raw.githubusercontent.com` sends no `Last-Modified` |
| `retrieved_at` | `2026-10-05T20:48:57Z` | sidecar, copied from `MANIFEST.json` `retrieved_at` |
| `content_sha256` | the file digest | recomputed from the bytes on disk and compared to the sidecar; a mismatch raises |
| `artifact_ref` | **NULL** | §2.6 |
| `excerpt` | the record's full canonical JSON | the record, verbatim — including `terms`, `title`, `party`, `rank` |
| `locator` | `{snapshot, adapter, pointer, source_rank?, source_key, local_path, population_scope, window}` | RFC 6901 pointer + the completeness pair |

**`population_scope` and `window` ride in `locator`** because SPEC §12.3 puts them on a batch
receipt and **no batch-receipt table exists in the schema** (§5.3 below). ADR-0014's decision
6 forbids the other obvious home — predicate `qualifiers` — because qualifiers are part of
fact identity, so "re-observing the same row with a different completeness verdict would mint
a different `fact_id`". `locator` is per-evidence provenance and nothing hashes it.

### 2.2 `committees-current.yaml` → `entities` + `external_identifiers`

One row per parent committee. 49 in the retrieved snapshot; all 49 have a 4-character
`thomas_id`.

| Column | Value |
| --- | --- |
| `id` | `urn:catalyst:gov-os:organization:us-federal:<slug(name)>`, e.g. `…:house-committee-on-agriculture` |
| `entity_type` | `organization` |
| `canonical_name` | the source's `name` string, **verbatim** |
| `lifecycle_status` | **`unresolved`** — see below |
| `external_identifiers` | one row, `namespace = thomas_id`, `value = HSAG`, `identifies_entity = true` |

**`unresolved`, not `active`, is the load-bearing choice in this whole design.**
`LifecycleStatus` answers "whether the institution itself exists, independent of who occupies
it", and a community-maintained YAML file is not the instrument that establishes a
congressional committee — a chamber rule or a statute is, and none has been retrieved.
ADR-0016 §2 set the precedent by leaving 24 referenced Seats unresolved "because the organic
statute establishing each office was never retrieved", and SPEC §11.2 requires an unresolved
entity to stay inspectable and **unpublished**.

Marking them `active` would be the one-line version of exactly the error ADR-0011 records as
the source of **35 HIGH findings in chart 05**: "asserting statutory existence out of
publication presence."

The 181 **subcommittees are not ingested.** Their `thomas_id` is a two-digit *local* suffix,
so joining them means reconstructing `parent code + suffix` — one added assumption, which
ADR-0008 §2 assigns to a named layer step rather than to an adapter's convenience. They would
also need `COMPONENT_OF`, whose `scope` qualifier is required and which the registry marks
acyclic. And two of the 230 rosters (`SSCM39`, `SSJU27`) are **empty lists rather than absent
keys**, which ADR-0014 requires render `unknown` — a distinction worth building deliberately.

### 2.3 `legislators-current.yaml` → `entities` + `external_identifiers`

One row per legislator **named by a kept roster row** — 531 of 539 in the full snapshot; the
other 8 have no committee rows at all (ADR-0014 counted them: five House leadership by
convention, three seated 33-83 days before the snapshot).

| Column | Value |
| --- | --- |
| `id` | `urn:catalyst:gov-os:person:us-federal:<uuid4>` — **opaque** |
| `entity_type` | `person` |
| `canonical_name` | `name.official_full`, verbatim; fallback in §2.3.1 |
| `lifecycle_status` | `active` |
| `external_identifiers` | one row per identifier value, 16 namespaces |

`lifecycle_status = active` on a Person records that **the entity exists in the map**. It is
not a vitality claim and no derivation may read it as one — ADR-0014's Lindsey Graham case
(a slate dated his committee departures ten days post-mortem) is the standing reminder that a
roster naming someone is not evidence they are alive, let alone in office.

`identifies_entity` is **declared per namespace**, never defaulted:

| Namespaces | `identifies_entity` | Why |
| --- | --- | --- |
| `bioguide`, `thomas`, `lis`, `govtrack`, `icpsr`, `opensecrets`, `votesmart`, `cspan`, `wikidata`, `wikipedia`, `ballotpedia`, `house_history`, `maplight`, `pictorial`, `google_entity_id` | `true` | each names the person |
| `fec` | **`false`** | an FEC committee id identifies a **campaign committee**, not a candidate. It is the only list-valued namespace (537 of 539 records carry one; several carry two), which is the shape a one-to-one person key cannot have |

A namespace the table does not classify produces a **finding** and is not stored. SPEC §3.1
makes "does this key identify the entity or a record?" a declared answer, and defaulting it
either lets a record locator claim to identify a person or drops the uniqueness guarantee
that stops two people sharing a key.

#### 2.3.1 The one name fallback

When the legislator record is absent from `legislators-current.yaml`, or carries no
`official_full` (one of 539 does not), `canonical_name` is **the membership row's own `name`
string** — also verbatim, also from the source. Composing `first + " " + last` was rejected:
it would be the adapter's string rather than the source's, and a composed display name is
exactly the kind of value that later reads as something a source said. Both fallbacks emit a
`Finding`.

### 2.4 `committee-membership-current.yaml` → `assertions`

One row per membership row under a 4-character committee code. **1,340** of the 3,895 rows.

| Column | Value | Why |
| --- | --- | --- |
| `id` | `urn:catalyst:gov-os:assertion:sha256:<hex>` | content-derived; §4 |
| `subject_id` | the Person's URN | resolved by `bioguide` |
| `predicate` | **`REPORTED_MEMBER_OF`** | ADR-0014 decision 2: Person → Organization, `observed_on` only |
| `object_id` | the committee Organization's URN | resolved by `thomas_id` |
| `literal_value` | NULL | the XOR CHECK; this is an entity-valued claim |
| `qualifiers` | **`{}`** | §3.3 |
| `temporal_kind` | **`observed_on`** | the predicate admits nothing else |
| `observed_on` | `2026-10-05` | §3.1 |
| `valid_from` / `valid_to` / `end_openness` / `start_openness` | **all NULL** | an observation has no interval, so there is no end to be open about |
| `asserted_by` | the source system's URN | the source is the party whose statement this is; the spine relayed it |
| `production_method` | **`structured_extraction`** | §3.4 |
| `claim_kind` | **`reported_observation`** | ADR-0014 gate G6: "NEVER `institutional_event`" |
| `interpretation_run_id` | NULL | §5.2 |
| `supersedes_assertion_id` | NULL | nothing is superseded; this is a first observation |

Then one `assertion_evidence` row per (assertion, evidence) pair. Two sources reporting the
same claim produce **two link rows and one assertion**, because SPEC §5.5 requires "source
lineage and assumptions survive every propagation step" and SPEC §10.1 insists on a real link
table since "JSONB is not a substitute for referential integrity".

**No `review_decisions` row is written**, so every assertion's derived `assessment` is
`pending` and nothing is published. SPEC §5.4: "A submitter cannot assign itself privileged
acceptance by adding a field to its payload." ADR-0014 gate G7 adds the specific form: "no
roster difference may auto-accept as a tenure change — or a tenure END."

**No `seats` row and no `domain_events` row.** No Seat is minted (§1), and ADR-0014 reserves
the spine's event feed for committed domain changes written by the publication diff, "never
hand-emitted". Intake moves no published fact, so by gate G10 it emits nothing.

### 2.5 What is excluded from a record's version digest, and why

| Record | Excluded | Reason |
| --- | --- | --- |
| committee | `subcommittees` | the adapter reads none of it, and 31 of 49 committees carry one — including it would churn every parent committee's version on an edit to a body that is out of scope |
| membership row | `rank` | ADR-0014: `rank` is "a SOURCE LOCATOR, not a fact", assigned by the upstream scraper as "a per-party counter in rough seniority order that ignores party", and "never published". Measured over a real 49-day window, **20 of 41** row-level differences were rank shifts caused by *other people's* movements. Digesting it would mint 20 evidence rows for changes to nothing the spine stores |
| legislator | nothing | `terms` is digested and excerpted in full, even though no claim is made from it — SPEC §5.1 requires the source's own text and "explicitly extracted dates" to be retained |

`rank` is still recorded, in `evidence_records.locator` as `source_rank`. A source locator in
the locator column is the column doing its job.

### 2.6 `artifact_ref` stays NULL

It is a content address into the **stone layer** (`eco://sha256/<hex>`, ADR-0012 §2) that
`congress-wtf` owns. The spine has not seen that store, and ADR-0013 §5 names resolving such
a ref as *the subtle way* the dependency arrow reverses. Writing one would claim these bytes
are retrievable from an archive nothing here has verified exists.

The digest that **is** verified — recomputed from the bytes on disk and compared against the
sidecar, with a hard failure on mismatch — goes in `content_sha256`. ADR-0013 §5 is explicit
that an evidence record "is complete and useful without the bytes": it carries the locator,
the observation date, and what the source establishes.

---

## 3. Identifiers (ADR-0005), and re-ingest

### 3.1 The one date that is not the source's

`observed_on = retrieved_at.date()` = **2026-10-05**, because all three files record
`as_of: null`. ADR-0014 verified why: across all 3,895 rows of
`committee-membership-current.yaml` the complete member key set is exactly
`{name, party, rank, bioguide, title, chamber}` — **zero date keys of any kind**.

So this is the one date in the pipeline that comes from our own act rather than from the
source, and it is worth being exact about what it claims. It claims that **we saw this
content on this date** — which is true, recorded in a committed sidecar, and precisely what
`REPORTED_MEMBER_OF` means ("was reported as a member of … as of this observation"). It does
**not** claim the roster was accurate on that date, that the person held the position then, or
that anything began or ended then.

`SourceSnapshot.retrieved_at` has **no default and no `datetime.now()` fallback.** A snapshot
whose sidecar does not record when the bytes were fetched has no observation date, and intake
refuses it. That is the single most load-bearing line in `domain/intake.py`: a `now()`
fallback is how a verification timestamp gets invented.

The two dates stay separable in storage, as SPEC §5.1 requires: `source_published_at` holds
the source's `as_of` when it has one, `retrieved_at` holds ours. A reader can always tell
which an observation rests on.

### 3.2 URN form

```
urn:catalyst:gov-os:organization:us-federal:house-committee-on-agriculture
urn:catalyst:gov-os:person:us-federal:3f2a…-…                 (uuid4, opaque)
urn:catalyst:gov-os:source_system:us-federal:congress-legislators
```

`<type>:<scope>:<slug>`, per ADR-0005. `<scope>` is the **jurisdiction** `us-federal`, not the
dataset (ADR-0018 §2: "`us-federal` is the jurisdiction, `federal`/`demo` is which database").

**A Person's URN is never minted from a name.** `identifiers.mint()` refuses
`EntityType.PERSON` outright and `mint_person()` takes a UUID and nothing else. The research
precedent in its docstring is specific: `catalyst-data`'s entity resolution merged on
`exact_name` **alone with no threshold**, so two people named "John Smith" merged
unconditionally.

### 3.3 Where bioguide / ICPSR / FEC actually go

**Into `external_identifiers`, never into a URN.** `mint()`'s own error message says it:
"If you are importing a person the sources identify by a stable external key (a bioguide ID,
say), that key belongs in `external_identifiers`, not in the URN." ADR-0018 §6 says the same
of OPM's `Individual Unique ID`: it is "an OPM-internal id, so it belongs in
`external_identifiers`, never in the URN."

They also do **not** go into `qualifiers`. Qualifiers are part of fact identity (SPEC §7.2),
and `REPORTED_MEMBER_OF`'s registered `allowed_qualifiers` are `{scope, authority_ref,
condition}` — so `title`, `party` and `rank` have no admissible home and the qualifiers map
is empty. An unregistered qualifier key raises.

> **A divergence worth recording.** ADR-0014 decision 2's table gives
> `REPORTED_MEMBER_OF`'s qualifiers as `role`, `capacity` and `scope`. The implemented
> registry in `domain/predicates.py` allows `{scope, authority_ref, condition}` and no
> `role`, and `capacity` appears on `REPORTED_OCCUPANT` only. This design follows the
> **registry**, which is what the database CHECK and the fact-identity digest are built from.
> Reconciling the two is an ADR-0014 amendment, not an adapter change.

### 3.4 `production_method`

**`structured_extraction`.** Of SPEC §5.2's five members it is the only one that describes a
deterministic parse of structured data. `llm_extraction` would be a lie about the mechanism,
`human_entry` a lie about the actor, `rule_derivation` is for derivations over
already-accepted claims, and `model_inference` for a model's prediction. It carries **no
trust implication** — SPEC §5.2's four dimensions are independent by design.

### 3.5 Re-ingesting the same person

The adapter never mints a second identifier for a person it has already seen. `_entity_row`
looks the person up by their **source key** first:

```sql
SELECT entity_id FROM external_identifiers
 WHERE dataset_id = :d AND source_system_id = :s
   AND namespace = 'bioguide' AND value = :bioguide AND identifies_entity
```

That is the partial unique index SPEC §3.1 describes, and it is the whole of identity
resolution: no name comparison, no similarity threshold, no embedding.

On a hit, the existing URN is reused and **`canonical_name` and `lifecycle_status` are not
updated.** A source's new spelling of a name is a *rename claim*, and SPEC §3.1 requires an
explicit sourced decision for one ("A legal abolition and successor organization do not
automatically constitute a rename"); ADR-0005 §3 supplies the rule — a rename keeps one
identifier and gets no change event. Overwriting silently would make that decision by
default, in the permissive direction. It would also let a `lifecycle_status` a reviewer
raised to `active` be knocked back to `unresolved` by the next pull.

---

## 4. Idempotence — three independent layers

Re-running on unchanged upstream data writes **zero rows and allocates no revision**. Three
mechanisms, each sufficient for a different case.

### Layer 1 — the same bytes: command replay

`command_id` is **derived**, not generated:

```
urn:catalyst:gov-os:command:intake:<sha256 of the batch's (source_key, digest) pairs>
```

So a second run over the same snapshot presents the same `command_id` and the same canonical
payload, `decide()` returns `REPLAY`, the body never runs, and `execute()` returns the
**original receipt rebuilt from storage**. SPEC §12.3 names the wrong answer explicitly:
"Batch idempotency is based on stable source/snapshot/partition/binding/interpretation
identity and canonical payload — **not a newly generated Dagster retry run ID**."

The id has eight colon-separated segments, so `identifiers.parse()` refuses it — the same
property `command_boundary.event_id` has, and for the same reason: a command is not an
institutional entity and must not be resolvable as one.

### Layer 2 — the same record in different bytes: evidence identity

A new snapshot in which one record changed is a new command, so layer 1 does not fire. Then
every **unchanged record** finds its own `evidence_records` row already present, because
`evidence_id` is derived from exactly the four columns of
`uq_evidence_records_source_record_version`. One changed record costs one evidence row, not
1,340.

### Layer 3 — the same claim: assertion identity

`assertion_id` is derived from `(dataset, subject, predicate, value_kind, value, qualifiers,
temporal extent, production_method, claim_kind)`. An observation whose claim content is
unchanged finds its own primary key taken and is skipped. This is the layer that matters when
**two sources report the same thing**: one assertion, two `assertion_evidence` rows — not two
assertions, which would read as a disagreement.

`production_method` and `claim_kind` are hashed, and that is deliberate: a
`reported_observation` and an `institutional_event` naming the same subject, predicate, object
and date are two different claims (SPEC §6.1), and a `fact_id`-shaped digest would give them
one id — making gate G6 unenforceable at the storage layer. Evidence is **not** hashed, for
the reason in the paragraph above.

### Why `observed_on` is read back, not recomputed

The three layers interact in one place that would otherwise be wrong. A record whose content
has not changed keeps the `retrieved_at` of the observation that **first** produced that
content, because `_evidence_row` reads the stored row back and derives `observed_on` from it.
Stamping the current run's date instead would assert an observation that, for this record
version, nothing distinguishes from the first — and because `evidence_records` is append-only,
the first retrieval date would stay in the evidence while a later one went into the claim.

The cost is honest and stated: **the spine cannot record "we checked again on day 30 and it
still said this."** `evidence_records`' uniqueness forces one row per distinct record content,
and the repeat-observation fact belongs to the observation record in `congress-wtf`'s stone
layer (ADR-0008 §3: "re-fetching an unchanged response produces a new observation of an
existing artifact, not a second artifact").

### Where `Mutation.state_changed` comes in

If all three layers find everything present, every writer returns "not created" and
`state_changed` is `False`. `execute()` then allocates **no revision** and writes a `no_op`
receipt. POSTGRES_PROJECTION.md §3 requires exactly that: a replay "must not create duplicate
domain facts/events or an unnecessary authoritative revision."

---

## 5. What this source cannot tell you

**The governing rule: absence may only ever withhold, never grant.** Each row below is a
thing the spine therefore does not say.

### 5.1 It cannot establish a tenure

The file states **2,787 dated terms**, with `start` and `end` on every one. None becomes an
`OCCUPIES` or a `SERVES_ON`, and three independent mechanisms stop it:

1. `domain/intake.admissible_predicates()` admits only predicates whose **only** temporal
   form is `observed_on` — computed from the registry, not from a list. `OCCUPIES` and
   `SERVES_ON` are interval-bearing and are refused.
2. `SERVES_ON`'s registry entry requires `required_source_kinds = {congressional_record,
   official_publication}`. A `public_dataset` is neither.
3. SPEC §6.1 states the principle: a roster observation "cannot establish the legal
   appointment date or the beginning of the person's tenure."

The dates are **retained**, in full, in `evidence_records.excerpt` — SPEC §5.1 requires the
source's own text and its explicitly extracted dates to be kept. A reviewer can promote one to
an `OCCUPIES` later, with its own evidence and its own decision. Nothing promotes it
automatically.

ADR-0014 decision 4 is the corroborating finding: **dated committee-membership history is not
obtainable at all.** Congress.gov API v3 has no membership endpoint (108 paths, none);
`CommitteeEndpoint.md` contains zero occurrences of "member"; CDIR 302s. Adopted resolutions
are the only dated authority and they are prose.

### 5.2 It cannot say an absence means a departure

A member who disappears from a later snapshot has not necessarily left. ADR-0014's
counterexample is in the data: `S.Res.38` lists "Mr. Graham" on Judiciary and EPW;
`S.Res.810` of 2026-07-21 replaces both and lists "Ms. Graham". **Lindsey Graham died
2026-07-11** — so an "end at the action date" rule dates his departures to ten days
post-mortem.

This slice therefore computes **no departures at all**. It ingests a snapshot; it does not
diff two. When a differencing step is built, ADR-0014's rule applies: any departure licensed
by absence yields `end_openness = ended_date_unrecorded`, **never a date**.

ADR-0014 also measured that the authority is demonstrably incomplete: the Clerk's feed was
missing **11 House subcommittee seats for three named representatives** who appeared on the
committees' own pages. Absence is not evidence.

### 5.3 It cannot state its own completeness, so the sidecar must

`MANIFEST.json` records `as_of: null` for all three files and the publisher states no
currency guarantee. ADR-0008 §6: "A batch that cannot state its completeness is rejected at
intake, not accepted as complete." So `population_scope` and `window` are **required sidecar
fields with no defaults**, authored by whoever captured the bytes, and they are free text
rather than a boolean — ADR-0013 §2: a boolean "licenses 'missing ⇒ departed' as the default
operating mode".

> **Gap: there is no batch-receipt table.** SPEC §12.3 specifies one, with `completeness`
> among its columns. The schema has none, so the completeness pair lives in
> `evidence_records.locator` and is recorded per evidence row at first sight. A later
> snapshot's differing completeness verdict over an unchanged record has nowhere to go. That
> is a schema gap, not a design choice.

### 5.4 It cannot establish that a committee exists

Hence `lifecycle_status = unresolved` on all 49, and nothing published. §2.2.

### 5.5 It cannot establish a vacancy, in either direction

No `VACANCY_STATUS` assertion is written. With no tenure, SPEC §6.2's computed occupancy for
any seat is `unknown` — never `explicitly_vacant`, and never `occupied`. "No occupant record
means `unknown`, not `explicitly_vacant`."

And because the claim is an **observation**, there is no interval and therefore **no
`end_openness` to set**. A missing end here is not "still in office"; there is no interval at
all, so nothing downstream can read one as continuing. ADR-0009's three-valued openness
discriminator does not apply to this shape, which is a stronger guarantee than setting it to
`end_unknown` would be.

ADR-0018 notes where the first legitimate `explicitly_vacant` will come from: OPM PLUM's
**2,838 sourced vacancies** — "the first legitimate source for `explicitly_vacant` rather
than `unknown`". That is circle C1/C2, behind its own gate.

### 5.6 Three more, briefly

| It cannot say | So the spine | |
| --- | --- | --- |
| which chamber a member sits in | does not mint House/Senate organisations from `terms[].type` | §1 |
| who chairs a committee | drops `title` — no admissible qualifier, and ADR-0014 defers minting 496 committee-leadership Seats | §3.3 |
| a member's party | drops `party` — and the membership file's `party` is `majority`/`minority`, a **role within the committee**, which `MANIFEST.json` flags as "a frequent misreading" | |

### 5.7 Summary of absences

| Absence | Representation | Not |
| --- | --- | --- |
| no `as_of` on the file | `source_published_at` NULL; `observed_on` = our verified `retrieved_at` | not "current today" |
| no committee establishing instrument | `lifecycle_status = unresolved`, unpublished | not `active` |
| no legal appointment date | no `OCCUPIES`; dates retained in `excerpt` | not an interval |
| no end date | no interval at all, so no `end_openness` | not `continues` |
| no occupancy evidence for any seat | no `VACANCY_STATUS`; computed occupancy `unknown` | not `explicitly_vacant` |
| no acceptance decision | assessment `pending`, nothing published | not accepted |
| identifier namespace not in the declared table | finding; the identifier is **not stored** | not defaulted to `identifies_entity = true` |
| bioguide in a roster but not in the legislator file | Person created from the roster row's own name, bioguide only, plus a finding | not silently composed |

---

## 6. Offline reproducibility

### 6.1 The spine never fetches

There is no HTTP client in `infrastructure/intake/` and no dependency that could supply one.
ADR-0013 §5 makes the dependency single-directional and ADR-0012 §4 puts the boundary at the
silver→gold step. The input to intake is a **directory of bytes** plus an
`intake-manifest.json` sidecar.

That is also why the offline suite needs no network mocking: there is nothing to mock. The
import-linter contract "The command boundary reaches nothing external (SPEC §9.2)" already
forbids `application/` from reaching `httpx`, `urllib`, `requests` or `socket` anywhere in its
import graph, transitively — and `application/intake.py` imports `domain/` and SQLAlchemy only.

### 6.2 The sidecar, and why it is not `MANIFEST.json`

`docs/grounding/authorities/MANIFEST.json` is the grounding run's own record and does not
carry `population_scope` or `window`. Rather than retrofit fields onto a file documenting a
different activity, intake reads its own sidecar — and the sidecar's author is the party making
the completeness claim. Two are committed:

| Sidecar | Covers |
| --- | --- |
| `docs/grounding/authorities/congress-legislators/intake-manifest.json` | the real snapshot: 49 committees, 3,895 roster rows, 539 legislators. Every field except `population_scope` and `window` is copied from the matching `MANIFEST.json` entry, and the generator asserted each digest against the bytes before writing |
| `packages/catalyst-spine/tests/fixtures/congress-legislators/intake-manifest.json` | the offline fixture |

### 6.3 The fixture is a strict subset, and says so

Nothing in it is synthetic. Its own `notes` field states the trim rule verbatim:

- the three committees `HSAG` (house), `SSAF` (senate), `JSTX` (joint);
- the **first 6** member rows of each — 18 rows;
- the legislator records for the bioguide ids those rows name, **except `M000355`**, withheld
  so the `member_absent_from_legislator_roster` path has a real input.

The YAML is re-serialised by `yaml.safe_dump`, so the bytes are not byte-identical to upstream
and the recorded digests are the **fixture's own**, computed from the bytes in that directory.
`retrieved_at` and `as_of` are carried over unchanged, because the retrieval they describe is
the one that produced this content.

Each snapshot's `population_scope` says what the fixture actually is — "the first 6 member
rows of each of 3 parent committee rosters, 18 rows in all; **NOT the full roster of any
committee**". A fixture that claimed the full population would be a lie inside the test data.

### 6.4 Verification on read

`snapshot.load()` recomputes each declared `content_sha256` from the bytes on disk and
**raises** on a mismatch — ADR-0008's "hash-verify-on-read with hard failure". It is not a
warning and it does not fall back to the computed value: bytes that are not the bytes someone
recorded have unknown provenance, and an evidence row pointing at unknown provenance is worse
than no evidence row.

`yaml.safe_load`, never `yaml.load`, so a tampered snapshot is a parse error rather than code
execution. The digest check runs first and would already have failed, but a loader that is
only safe because something upstream verified is one refactor from being unsafe.

### 6.5 Running it

```bash
# Parse, verify digests, run the structural checks, print what WOULD be written.
# No database connection, no engine import.
uv run spine intake congress-legislators \
  --snapshot packages/catalyst-spine/tests/fixtures/congress-legislators --dry-run

# The real snapshot, against a migrated database.
uv run spine migrate postgres
uv run spine intake congress-legislators \
  --snapshot docs/grounding/authorities/congress-legislators
```

`--dry-run` is the honest form of "validate": it does the whole parse and reports, unlike
`spine seed validate`, which exits non-zero precisely because it validates nothing.

### 6.6 Measured, against the real snapshot

Verified 2026-10-08 by applying `docs/grounding/authorities/congress-legislators/` to a
throwaway PostgreSQL through `execute()`:

| | First run | Re-run, same snapshot |
| --- | --- | --- |
| receipt | `committed`, revision 1 | **replayed**, original receipt returned |
| `entities` | **581** — 49 committees + 531 people + 1 source system | +0 |
| `external_identifiers` | **6,555** | +0 |
| `evidence_records` | **1,920** — 49 + 531 + 1,340 | +0 |
| `assertions` | **1,340** | +0 |
| `assertion_evidence` | **1,340** | +0 |
| `review_decisions` / `fact_versions` / `domain_events` | **0** | 0 |
| findings | **0** | — |

Every constraint in the schema accepted every row, and the re-run allocated no revision.

---

## 7. Adding a second source

Four steps, none of which touches an existing adapter:

1. `infrastructure/intake/your_source.py` with a `build(snapshots) -> IntakeBatch` and a
   `SOURCE_ID`.
2. One entry in `ADAPTERS` in `infrastructure/intake/__init__.py`.
3. A trimmed snapshot plus its sidecar under `packages/catalyst-spine/tests/fixtures/`, and
   a `docs/components.toml` entry for the directory.
4. Tests.

`domain/intake.py` does the enforcing, so a new adapter inherits the rules rather than
restating them: an interval-bearing predicate is refused, an unregistered or missing qualifier
is refused, an entity type the predicate does not accept is refused, a dangling observation
endpoint is refused, a batch with no snapshot is refused, two differing records under one
`source_record_id` are refused, and `unplaced_seats` + `predicate_cycles` run over every
batch — wired in before the first Seat-bearing adapter arrives rather than remembered then.

`application/intake.py` needs no change at all: it writes `IntakeBatch` values.

---

## 8. Findings in the existing code, recorded not fixed

| Finding | Where | Disposition |
| --- | --- | --- |
| `FINDING_SEGMENT` was minted by `finding_id` but **missing from `CONTENT_ID_SEGMENTS`**, so `is_content_id(finding_id(...))` answered `False` — a shape check that did not recognise its own module's output. Invisible because both tests over that tuple pass on any subset: a segment left out is simply never checked | `domain/fact_identity.py` | **fixed** — the tuple is now every segment the module mints, with the vacuity noted in its comment |
| `TENURE_SEGMENT` had the same omission | `domain/fact_identity.py` | **fixed** in the same edit |
| ADR-0014 decision 2 gives `REPORTED_MEMBER_OF` the qualifiers `role`, `capacity`, `scope`; the registry allows `{scope, authority_ref, condition}` | ADR-0014 vs `domain/predicates.py` | **not fixed.** The registry is what the CHECK constraint and the identity digest are built from, so the adapter follows it. Reconciling is an ADR amendment |
| **175 of the 207 distinct URNs under `docs/grounding/` cannot be parsed or stored.** Measured: 974 occurrences use type segments `org` (638), `scope` (174), `view` (63) and `authority` (4) — none of which is an `EntityType` value, so `identifiers.parse()` refuses them and so does the `entities.id_is_a_urn_whose_type_segment_matches` CHECK. Only `seat` (71) and `taxon` (24) are valid | `docs/grounding/` | **not fixed.** It is seed data for a seed loader that does not exist yet (`spine seed apply` exits non-zero on purpose), and rewriting it is the `regenerate the seed -> reset -> re-seed` operation ADR-0005 describes under "when this actually locks" — cheap today, and out of this slice's scope. **Worth a ticket:** the day a seed loader is written, it will fail on 175 identifiers |
| `application/README.md` stated "the only `INSERT` statements anywhere in the spine's source are the two in `command_boundary.py`" and "the boundary has no production caller today" | `application/README.md` | **amended** to name `intake.py`. A concurrent change in that directory will make the sentence stale again |
| SPEC §12.3's batch receipt has no table | the schema | **not fixed.** §5.3 above; a migration and a model, which is more than this slice |
| `entities` has no evidence link and there is no `entity_evidence` table, so `canonical_name` has nowhere to record its provenance | the schema | **not fixed.** The evidence row is written anyway and stays inspectable by `locator`; the missing foreign key is recorded in `ProposedEntity.record`'s docstring |
