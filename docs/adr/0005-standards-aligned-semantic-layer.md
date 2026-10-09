---
adr: 5
title: "Standards-aligned semantic layer, not a standards-based runtime"
aliases:
  - "ADR-0005"
status: Accepted
date: 2026-10-05
tags:
  - adr
  - semantics
related:
  - "catalyst-spine-handoff/SPEC.md §3.4, §4, §5, §7"
---

# ADR-0005 — Standards-aligned semantic layer, not a standards-based runtime

**Status:** **Accepted.** No open items. The four-layer model stands, the tooling is settled on
verified evidence (see "Verification outcome"), and the identifier form was decided 2026-10-06
(see "Identifiers").
**Related:** `catalyst-spine-handoff/SPEC.md` §3.4, §4, §5, §7

## Context

`SPEC.md` separates ontology, taxonomy, and navigation as three layers (§3.4) and defines a
typed predicate registry (§4), but leaves their **formal representation unspecified**. It says
only: "P0 is not an OWL/RDF reasoner. Reserve stable IRIs/URNs so RDF/SHACL export can be
added without redefining identity."

That is the right instinct but it is not yet a decision, and the gap has a cost. The spine is
otherwise about to invent its own names and semantics for concepts that already have mature
standard counterparts — most notably **a durable office that exists independently of whoever
holds it**, which is the spine's `Seat` and is also, apparently, `org:Post` in the W3C
Organization Ontology.

A second, separate risk: the spine will otherwise independently maintain Pydantic models,
JSON Schema, graph predicate definitions, SQLAlchemy models, Alembic migrations, and any
ontology alignment — six representations of one model, which will diverge.

The relevant standards fall into distinct jobs, and conflating them is the usual failure:

| Job | Families |
|---|---|
| Graph data model | RDF |
| Serialization | Turtle, TriG, JSON-LD |
| Statements about statements | RDF-star / RDF 1.2 triple terms and reifiers |
| Vocabulary definition | RDFS, OWL 2 |
| Graph validation | SHACL, ShEx |
| Schema authoring + generation | LinkML |
| Meaning of source text | AMR (PENMAN notation), UMR |
| Declarative derivation | Datalog |
| Querying | Cypher, SPARQL |
| Reusable domain vocabularies | ORG, SKOS, PROV-O, OWL-Time, DCAT |

This is not a choice between them. A correct system can use several, at different stages. The
error to avoid is letting a validation language act as evidence, or a reasoner act as a state
machine.

## Decision

**Align to standards at the vocabulary and export boundaries. Do not make any standard the
runtime substrate.** PostgreSQL remains authoritative (ADR-0001); Pydantic v2 and PostgreSQL
constraints remain the transactional validators.

Four layers, each with one owner:

```text
1. Reserved identifiers        stable IRIs/URNs, minted once, immutable after publication
2. Vocabulary alignment        ORG / SKOS / PROV-O mappings on spine types + predicates
3. Runtime validation          Pydantic v2 + PostgreSQL constraints   (write path)
4. Export validation           RDF snapshot export + SHACL shapes     (verification only)
```

### Adopt now (cheap, and effectively irreversible if skipped)

- **Stable identifiers with a reserved namespace.** Minted once, immutable after publication.
  **Decided: `urn:catalyst:gov-os:<type>:<scope>:<slug>`** — see "Identifiers" below for the
  reasoning, the derived-URL rule, and the honest NID caveat.
- **Vocabulary alignment recorded declaratively**, as `exact`/`close`/`narrow` mappings on each
  spine type and predicate — not as inheritance, and not as imported axioms:
  - `Organization` → `org:Organization`; `Seat` → `org:Post`, constrained by a **SHACL node
    shape, not a subclass** (see Verification outcome §2); `SEAT_OF` → `org:postIn`;
    `COMPONENT_OF` → `org:subOrganizationOf`; qualified tenure → the `org:Membership` n-ary
    pattern.
  - **`HEADS` (derived only) → `org:headOf`. `LEADS` must NOT map to it** — `org:headOf` is a
    sub-property of `org:memberOf`, so using it for `LEADS` would entail `MEMBER_OF`.
  - **`org:holds` / `org:heldBy` are prohibited outright** — an acknowledged erratum, and neither
    can carry an interval.
  - `Taxon` → `skos:Concept`; **`BROADER_THAN` exports as `skos:narrower`** in the spine's
    subject order (or `skos:broader` with subject and object swapped — the directions are
    inverse); parallel legal-purpose classifications → separate `skos:ConceptScheme`s.
  - `EvidenceRecord` / `InterpretationRun` / producers → `prov:Entity` / `prov:Activity` /
    `prov:Agent`, with `prov:wasDerivedFrom` and `prov:wasGeneratedBy`.
- **Mapping tests.** Each alignment is asserted in a test, so a predicate added later without
  an alignment decision fails CI rather than drifting. **Done** —
  `packages/catalyst-spine/tests/test_predicates.py:161-200`. The three alignment *prohibitions*
  are enforced too: `test_predicates.py:571-574` (`org:holds` refused at construction), `:213-215`
  (`LEADS` is not `org:headOf`), `:240` (`skos:narrower`).

### First validation milestone

**Not reached — tracked as `gov_os-ayu`.** Neither `rdflib` nor `pyshacl` is a dependency and no
export code exists. The reasoning below is the specification for it, not a description of it.

- **RDF export of a selected snapshot, plus SHACL validation against that export.** No RDF
  database, no triplestore, no SPARQL endpoint. Validation runs over an exported artifact, not
  over the write path.
- **Two shape profiles**, because one will not do: an *intake* profile that admits incomplete
  incoming assertions, and a *publishable* profile for institutional records. Otherwise a
  useful partial extraction gets rejected for not yet being a complete published entity.

### Evaluate, bounded, with a hard stop

- **LinkML** *(evaluation still outstanding — `gov_os-0u2`)* as the declarative registry of entity
  types, predicates, enums and alignments —
  generating **SHACL shapes, a JSON-LD context, and a CI-only JSON Schema cross-check**. Narrowed
  on evidence: **never `gen-pydantic`**, which silently drops `exactly_one_of` and `rules` and
  erases reference ranges — the three constructs SPEC §5.2 and §4 are built on. Pydantic stays
  hand-written. See Verification outcome §6 for the full scope and the generator maturity numbers.

### Keep in ordinary application code

Temporal reducers, acceptance policies, retraction and support invalidation, state transitions,
concurrency control, and PostgreSQL transaction invariants. A semantic schema must not be
expected to generate any of these.

### Defer to P1

Live AMR/UMR parsing; RDF 1.2 / star-specific interoperability profiles; OWL reasoning. Each is
a legitimate later addition, none is a P0 dependency.

**Superseded:** this ADR originally deferred a Datalog derivation layer to P1 as well. That
disposition was reversed on owner challenge — see **ADR-0009**, which adopts the declarative
rule-file discipline in P0 while leaving the engine choice open. The reasoning there is that
retraction and multi-support invalidation are the weak point of hand-written derivation code,
and that is a P0 correctness concern rather than a scale concern.

### Avoid

- **Making every taxonomy concept a class.** `skos:broader` is not `rdfs:subClassOf` and is not
  `COMPONENT_OF`. Collapsing them turns an editorial category into a governmental parent —
  precisely the "independent agencies is not a fourth branch" error §3.4 warns about.
- **Treating shape conformance as factual verification.** A fabricated appointment claim can
  satisfy every structural constraint. SHACL answers "does this match our contract", never "is
  this true".
- **Letting ontology inference merge identities or mutate institutional state.** Declaring an
  occupancy property functional in OWL, then asserting two occupants of one seat, entails that
  the two *people* are `owl:sameAs`. **Verified — it is the W3C's own worked example** (OWL 2
  §9.2.7), and reproducible today in `owlrl`, which is pure-Python, offline and pip-installable.
  The spine must surface a **conflict**. `owlrl` is therefore on a dependency denylist; see
  Verification outcome §1.
- **Transitive property declarations on authority predicates.** `A regulates B` plus
  `B owns C` must never yield `A commands C` (§4).
- **Scoping a cardinality constraint wrongly.** A "one current substantive occupant per seat"
  rule must not be applied to a graph containing every historical occupant. **Answered:** the
  interval-overlap constraint is a PostgreSQL `EXCLUDE` over a `daterange`; SHACL validates an
  effective-time snapshot, where it collapses to simple cardinality. (This bullet originally
  proposed keeping the interval-overlap constraint in application code, pending verification —
  superseded by the Verification outcome, §1 and §5.)
- **Letting an AMR graph become the only retained representation of a source.** AMR's own
  guidelines document limitations around tense, aspect, quantifier scope, and cross-sentence
  information. The original passage and explicitly extracted dates must always be retained.
- **Maintaining equivalent constraints in two validation languages.** Pick SHACL or ShEx, not
  both.

## Consequences

**The spine gains interoperability for close to nothing in P0.** Reserving identifiers and
recording mappings costs little now and is extremely expensive to retrofit after publication —
immutable IDs cannot be renamed, which is the whole point of them.

**Validation is layered, with validation on the hot path staying fast and typed.** Pydantic and
PostgreSQL reject bad writes; SHACL verifies exported snapshots. Neither pretends to be the
other.

**One genuine new risk: scope creep.** The standards layer is intellectually attractive and
could absorb arbitrary effort. ADR-0004's reasoning applies directly — the P0 gate is a seeded,
inspectable, rebuildable graph. Everything here is sequenced behind it except identifier
reservation and alignment recording, which are the two items that must not wait.

**AMR is relevant upstream, not here.** `catalyst-data` already emits
`ExtractionMethod.AMR_PROJECTION` with `amr_frame` fields, so AMR output will eventually arrive
at the ingestion seam. Critically, an AMR variable for a committee does **not** resolve to a
canonical entity, and the PropBank frame `approve-01` does **not** become the domain event
`SENATE_CONFIRMED`. Both require the spine's identity-resolution and acceptance steps, which
AMR does not eliminate. The seam must treat AMR output as a proposal like any other.

## Verification outcome

Verified 2026-10-05 against primary sources. Eight of nine open items are closed. The layering
holds; three choices were sharpened and one was made considerably stronger than this ADR had it.

### 1. OWL — the safety case is stronger than stated, and reproducible today

The functional-property trap is not merely true, it is **the W3C's own worked example.** OWL 2
§9.2.7 states that two values of a functional property entail `SameIndividual`, then explicitly
anticipates and rejects the reading the spine would want:

> *"One might expect the previous ontology to be inconsistent … OWL 2, however, does not make the
> unique name assumption."*

Worse, it is reproducible **now**, in a library that satisfies every P0 constraint: `owlrl` 7.6.2
is pure-Python, offline, and pip-installable. It implements `prp-fp` at `OWLRL.py:466-474`, then
applies `eq-rep-s/p/o` at `OWLRL.py:395-403` — **copying every triple about one person onto the
other.** Nothing about it would trip a "no network, no LLM, no external service" review. It would
simply merge two people.

**So `owlrl` goes on a dependency denylist**, with a comment citing those line numbers. A
prohibition is the only thing that actually prevents this; neither a subclass hierarchy nor a shape
expresses "do not run a reasoner."

Also avoided permanently:

- `owl:FunctionalProperty` or `ObjectMaxCardinality` on `OCCUPIES` or any occupancy relation —
  **ever.** Seat cardinality is a **PostgreSQL `EXCLUDE` constraint over a `daterange`**, scoped by
  the seat/capacity policy. (This answers ADR-0016's enforcement question directly.)
- `owl:TransitiveProperty` on **any** spine predicate, `COMPONENT_OF` included. Transitive
  containment, where wanted, is a **separate derived relation** materialised by `WITH RECURSIVE`
  and tagged as derived — leaving the immediate relation simple and constrainable.
- `rdfs:domain` / `rdfs:range` as validation. They infer types; they do not reject input.

### 2. How to specialise `org:Post` — do not subclass. Attach shapes. *(item 2 closed)*

**ORG-EP**, the European Parliament's ORG application profile and actively maintained, profiles ORG
**without subclassing anything**. It attaches SHACL node shapes directly to the ORG class IRIs:

```turtle
org:Organization a sh:NodeShape, rdfs:Class ;
    sh:nodeKind sh:IRI ;
    sh:pattern "^https://data…" .
```

That is the mechanism to copy. Subclassing `org:Post` would inherit the entailments this ADR exists
to avoid; a shape constrains without entailing anything.

Three prohibitions go into the alignment registry, because a prohibition is what prevents the damage:

| Prohibition | Why |
|---|---|
| `org:holds` / `org:heldBy` **must not be used** | Acknowledged erratum, and neither can carry an interval — ORG routes annotated tenure through the n-ary `org:Membership` instead |
| `org:headOf` is for **derived `HEADS` only**, never `LEADS` | `org:headOf subPropertyOf org:memberOf`, so using it for `LEADS` would entail `MEMBER_OF` |
| `BROADER_THAN` exports as `skos:narrower` in the spine's subject order | Or `skos:broader` with subject and object swapped — the spine's direction is the inverse of SKOS's |

Three free wins worth taking: `leadership_kind` as `org:Role` instances in a `skos:ConceptScheme`
(`org:Role rdfs:subClassOf skos:Concept`, so it costs nothing); `publication_id
prov:specializationOf fact_id`, which is exactly SPEC §7.2's fact/publication split; and
`InterpretationRun`'s model/prompt/config bundle shaped as a `prov:Plan`.

### 3. `org:ChangeEvent` does express rename-versus-successor *(item 3 closed)*

ORG's trigger is **identity**: a `ChangeEvent` *"is intended for situations where the resulting
organization is sufficiently distinct from the original organizations that it has a distinct
identity and distinct URI."*

So a **rename keeps one IRI and gets no ChangeEvent**; an **abolition-with-successor mints a new
IRI and gets one.** That maps onto SPEC §3.1's requirement for an explicit sourced
identity/continuity decision without any adaptation.

### 4. SHACL, not ShEx — SHACL Core only, as an export gate *(item 4 closed)*

| | |
|---|---|
| **SHACL** | W3C Recommendation since 2017-07-20. The Data Shapes WG is actively producing a 1.2 family on the Recommendation track, chartered to 2026-12-31, with "specifications not based on SHACL" explicitly out of scope |
| **ShEx** | Most recent published spec is a **Final Community Group Report from 2019-10-08** which says of itself *"It is not a W3C Standard nor is it on the W3C Standards Track."* `EXTENDS` and `ABSTRACT` exist only in an undated editor's draft |

**Configuration is part of the decision**, not an implementation detail: `pyshacl` **pinned**, run
**offline**, with **inference explicitly disabled** and **advanced features explicitly disabled**.
An entailment regime left to a library default would silently reintroduce §1's trap through the
side door.

The gate validates exactly five properties — all of them properties of the **artifact**, none
visible to Pydantic or PostgreSQL:

1. Node typing plus required-field presence and datatype on every projected entity.
2. The typed relationship registry's domain/range, as `sh:targetSubjectsOf` + `sh:targetObjectsOf`
   shape pairs per predicate.
3. Controlled vocabularies via `sh:in` — `leadership_kind`, `capacity`, the four assertion
   dimensions, and the vacancy / lifecycle / nomination-outcome values.
4. **`sh:closed true` on every projected node shape** — which catches a projector leaking an
   unregistered predicate. That is a genuinely valuable check and nothing else in the stack performs it.
5. Identity shape: `sh:nodeKind sh:IRI` plus an `sh:pattern` over the spine's namespace, per ORG-EP.

### 5. Temporal cardinality is **not** a SHACL concern *(item 5 closed)*

Seat occupancy exclusivity is an interval-overlap constraint, and SHACL shapes are per-*class*, not
per-*instance*. It lives in PostgreSQL as an `EXCLUDE` constraint over a `daterange` (§1 above).
SHACL validates a **snapshot at an effective date**, where the constraint collapses to simple
cardinality and becomes expressible.

### 6. LinkML — adopt narrowly, and **never** `gen-pydantic` *(item 6 closed)*

Adopt **one LinkML YAML** as the declarative registry of entity types, predicates, enums, and
standards mappings — the artifact this ADR already commits to. Generate exactly three things, all
committed **read-only verification artifacts**, never source code:

| Generator | Produces |
|---|---|
| `gen-shacl --use-native-names` | the export-validation shapes of §4 |
| `gen-jsonld-context` | the `@context` for the RDF snapshot export |
| `gen-json-schema` | a **CI-only** cross-check that hand-written Pydantic has not drifted from the registry |

`linkml` lives in a dev-only dependency group and is **never imported at runtime**.

**Explicitly not adopted: `gen-pydantic` as the domain model.** It silently drops `exactly_one_of`
and `rules`, and erases reference ranges — which is precisely the three constructs SPEC §5.2 and §4
are built on (the entity-XOR-literal discriminated union, the cross-record rules, and the
domain/range of every predicate). Hand-write Pydantic v2 with `model_validator`.

LinkML also **cannot** own SQLAlchemy or Alembic — verified broken, not merely immature. So of the
six divergent representations this ADR worried about, LinkML credibly owns four: the predicate
registry, the alignment, JSON Schema, and SHACL. The relational layer stays hand-written with
Alembic owning migrations, as SPEC §2.2 requires.

Disposition is `evaluate_bounded` rather than `adopt_now` for an honest reason: the three endorsed
generators score **32%, 55% and 62%** on LinkML's own compliance dashboard, and `gen-shacl` is
documented **Beta**. Good enough to prove on a five-class subset; not good enough to commit to unseen.

### 7. RDF-star — defer, and one trap to avoid permanently *(item 7 closed)*

The capability claim is **true** and was verified in two independent Working Group documents: a
triple term references a proposition **without asserting it**, while the annotation syntax both
reifies **and** asserts. There is also a third form the earlier framing missed — `<< s p o ~ :r >>`
is both readable and non-asserting.

But maturity fails in exactly the wrong place: Concepts is at Candidate Recommendation while
**every concrete syntax — Turtle, TriG, N-Triples — is still a Working Draft.** The abstract model
is nearly stable; nothing you could actually write to a file is.

**The trap, and it is a real one:** `catalyst-data` has Turtle-star round-trip tests against n10s.
Those encode **RDF-star Community Group semantics, in which the embedded triple IS asserted** —
the exact inverse of the spine's disputed-claim requirement. The same bytes mean opposite things in
GraphDB and in RDF 1.2. Do not treat those tests as a semantic contract, and do not extend the
pattern into the spine.

The spine's PostgreSQL `Assertion` / `ReviewDecision` / `Derivation` / `PublishedFactVersion` chain
already expresses strictly more than RDF 1.2 can, with real types and real constraints.

### 8. Legislative-domain standards *(item 8 closed — recorded in ADR-0008 and ADR-0014)*

USLM 2.1.0, Akoma Ntoso, LegalRuleML, Popolo, OCD-IDs and the `congress-legislators` crosswalk were
all investigated. Their findings live where they are actionable — ADR-0008 for the acquisition
layer and ADR-0014 for the Person-activity predicates — rather than being restated here. The one
result that belongs in this ADR: **no government-published RDF/SKOS/OWL ontology of US federal
organizational structure exists**, verified by search. The spine is not duplicating one.

## Identifiers — decided 2026-10-06

```text
urn:catalyst:gov-os:<type>:<scope>:<slug>
urn:catalyst:gov-os:seat:us-federal:attorney-general
    └─org──┘ └proj┘ └ty┘ └─scope──┘ └────slug─────┘
```

**URN, not a dereferenceable `https` IRI.** The deciding factor was that an https IRI bakes a
domain into every identifier permanently, and there is no domain to commit to. `catalyst.io`
appears throughout the homelab but as **Kubernetes API groups** (`db.catalyst.io`,
`net.catalyst.io`) — a naming convention implying no ownership. A URN commits to nothing, cannot
404, and no registrar or DNS failure can invalidate it.

SPEC agrees in its examples, though not consistently — §3.1 gives
`urn:catalyst:gov-os:seat:us-federal:attorney-general` as `<type>:<scope>:<slug>` while §9.3's receipt uses
`urn:catalyst:demo:command:example` as `<dataset>:<type>:<name>`. **The spec wobbles on segment
order**, so this picks a deliberate shape rather than breaking a convention.

**`urn:catalyst:gov-os:` over `urn:catalyst-gov:`** because one NID with hierarchy inside is how URN
namespaces are meant to work (`urn:ietf:rfc:2648`, not `urn:ietf-rfc:`); it mirrors the
`db.catalyst.io` / `net.catalyst.io` convention already in use; and it scales to further catalyst
projects without minting a fresh unregistered NID each time. **`gov-os` rather than `spine`**
because these identify *institutional entities*, which belong to the project rather than to one
deployable — `congress-wtf` will reference them without minting any.

`<scope>` stays distinct from `dataset_id`: `us-federal` is the jurisdiction, `federal`/`demo` is
which database. The demo dataset holds synthetic entities that are still `us-federal`-shaped.

### URLs are derived, never stored

A URL is a pure function of the URN and a configured base, resolved **at render time**:

```text
urn:catalyst:gov-os:seat:us-federal:attorney-general
  → {base}/id/seat/us-federal/attorney-general
```

The base is runtime configuration, **absent by default** — so P0 needs no public deployment, and an
unset base means there is no URL and the UI renders the URN. Changing the host changes every URL and
no identifier.

**The hard rule: never persist a derived URL.** Not in an assertion, a published fact, an evidence
record, a graph property, or a ledger row. The moment one is stored it is an identifier again and
the domain commitment returns. The subtle case is RDF export — if it emits derived https IRIs as
`@id`, consumers treat *those* as identity. So the export keeps the URN as canonical `@id` and
offers the https form as `rdfs:seeAlso`: a link, not an identity. The SHACL identity shape (§2 of
the Verification outcome) therefore patterns on `urn:`, not on a host.

### The honest caveat

**`catalyst` is not an IANA-registered NID.** RFC 8141 namespaces go through a registration process;
`urn:catalyst:` is squatting on an unregistered one. This is extremely common in practice and breaks
nothing technically, but it is formally improper and is recorded rather than omitted. The clean
alternative — `urn:uuid:` plus a separate readable slug — was rejected because it forfeits the
human-readable identifier §3.1 explicitly wanted.

### When this actually locks

Not at "publication", which was an earlier and too-absolute framing. The real boundary is:

> **Does the database contain decisions that cannot be reproduced from the seed?**

While everything is re-derivable — true now and through Milestone C — changing the namespace is
`regenerate the seed → make reset-hard → re-seed`, which sidesteps append-only history entirely by
replacing a reproducible artifact rather than mutating records. It stops being cheap once the
database holds what the seed cannot regenerate: manually entered occupants, accepted ingestion
batches, human `ReviewDecision`s. Then §10.1's append-only rule means superseding every affected
assertion, and §7.2's "an old graph edge can still be explained by its original immutable records"
breaks. It is never cheap for anything outside the spine holding a copy — of which there are
currently none.

**Applied:** 1,010 occurrences rewritten across `docs/grounding/` (8 chart proposals,
`cross-chart-identity.json`, the node ledger, `REVIEW.md`). All JSON parses, 232/166 ledger rows
intact, zero old-form URNs remain.

## Alternatives considered

**Invent the spine's own vocabulary entirely.** What the spec currently implies by omission.
Rejected: it discards free interoperability and, more importantly, discards the *design review*
that an established vocabulary provides. ORG having independently arrived at "a post exists
independently of its holder" is meaningful corroboration that the seat model is right.

**Go fully RDF-native: triplestore as the authoritative store, SHACL as the validator, OWL for
classification.** Rejected. It contradicts ADR-0001, replaces transactional integrity with
open-world semantics in the one place the spine most needs closed-world rejection, and makes
inference — the thing that must never silently merge identities — load-bearing.

**Standards alignment deferred entirely to P1.** Tempting under ADR-0004's logic. Rejected for
one specific reason: identifier minting is irreversible. Everything else here can wait; that
cannot, because IDs are immutable after publication by design.
