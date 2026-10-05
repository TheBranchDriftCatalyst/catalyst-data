# ADR-0005 — Standards-aligned semantic layer, not a standards-based runtime

**Status:** Proposed — core layering decided; specific vocabulary and tooling choices pending
verification (research in flight, see "Open items")
**Date:** 2026-10-05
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
  Whether these are URNs (`urn:catalyst:seat:us-federal:attorney-general`) or dereferenceable
  `https` IRIs is **pending verification** — it is the one decision here that cannot be
  changed later, so it gets decided on evidence rather than taste.
- **Vocabulary alignment recorded declaratively**, as `exact`/`close`/`narrow` mappings on each
  spine type and predicate — not as inheritance, and not as imported axioms:
  - `Organization` → `org:Organization`; `Seat` → a project specialization of `org:Post`;
    `SEAT_OF` → `org:postIn`; `LEADS`/`HEADS` → `org:headOf`; `COMPONENT_OF` →
    `org:subOrganizationOf`; qualified tenure → the `org:Membership` n-ary pattern.
  - `Taxon` → `skos:Concept`; `BROADER_THAN` → `skos:broader`; parallel legal-purpose
    classifications → separate `skos:ConceptScheme`s.
  - `EvidenceRecord` / `InterpretationRun` / producers → `prov:Entity` / `prov:Activity` /
    `prov:Agent`, with `prov:wasDerivedFrom` and `prov:wasGeneratedBy`.
- **Mapping tests.** Each alignment is asserted in a test, so a predicate added later without
  an alignment decision fails CI rather than drifting.

### First validation milestone

- **RDF export of a selected snapshot, plus SHACL validation against that export.** No RDF
  database, no triplestore, no SPARQL endpoint. Validation runs over an exported artifact, not
  over the write path.
- **Two shape profiles**, because one will not do: an *intake* profile that admits incomplete
  incoming assertions, and a *publishable* profile for institutional records. Otherwise a
  useful partial extraction gets rejected for not yet being a complete published entity.

### Evaluate, bounded, with a hard stop

- **LinkML** as the schema-authoring source of truth, generating Pydantic + JSON Schema + SHACL
  + RDF mappings from one versioned model. This directly addresses the six-representations
  divergence risk, and its mapping slots can carry the ORG/SKOS/PROV-O alignment declaratively.
  Constraints: prove the generator path on a **small subset first** (Organization, Seat, Person,
  Assertion and their references); generated artifacts are **read-only**; and the evaluation
  **may not stall the seeded-UI milestone**. If the generator path needs heavy customization,
  keep hand-written Pydantic and implement explicit mappings instead. *Standards alignment is
  the requirement; a particular generator is not.*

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
- **Letting ontology inference merge identities or mutate institutional state.** The specific
  trap: declaring an occupancy property functional in OWL, then asserting two different
  occupants of one seat, can entail that the two *people* are the same individual — OWL has no
  Unique Name Assumption. The spine must surface a **conflict**. This single failure mode is
  why OWL reasoning is excluded from the state-transition path, and it is **pending explicit
  verification** against the OWL 2 specification.
- **Transitive property declarations on authority predicates.** `A regulates B` plus
  `B owns C` must never yield `A commands C` (§4).
- **Scoping a cardinality constraint wrongly.** A "one current substantive occupant per seat"
  rule must not be applied to a graph containing every historical occupant. Either validate an
  effective-time snapshot explicitly, or keep the interval-overlap constraint in application
  code — the latter is likely correct, and is **pending verification**.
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

## Open items — pending verification

Research is in flight to settle these on primary sources rather than assumption:

1. URN versus dereferenceable `https` IRI for minted identifiers. **Irreversible after
   publication; highest priority.**
2. Exact `org:Post` / `org:Membership` / `org:ChangeEvent` semantics, ORG's stated non-goals,
   and the correct mechanism for specializing `org:Post` without inheriting unwanted
   entailments.
3. Whether `org:ChangeEvent` + `org:originalOrganization` / `org:resultedFrom` genuinely
   expresses the rename-versus-abolition-with-successor continuity decision §3.1 requires.
4. SHACL versus ShEx, including entailment-regime pinning and Python tooling maturity.
5. Whether temporal-overlap cardinality belongs in SHACL at all, or must stay in application
   code.
6. LinkML generator reality: Pydantic v2 output quality for discriminated unions, SHACL
   coverage, and whether mapping slots can carry the alignment.
7. RDF 1.2 / star current status, and whether the reification-without-assertion distinction is
   dependable enough to target for disputed-claim export.
8. **Legislative-domain standards not yet considered at all**: USLM, Akoma Ntoso / LegalDocML,
   LegalRuleML, Popolo (which may be ORG specialized for legislatures, and therefore a closer
   fit for `Seat` than raw ORG), Open Civic Data division IDs, and the
   `unitedstates/congress-legislators` identifier crosswalk. These bear directly on
   `congress-wtf` and on whether a citable authority exists for federal organizational
   structure — which the spine currently lacks entirely.
9. The EU Core Public Organisation Vocabulary (CPOV), which extends ORG for public-sector
   structure and is a likely gap.

This ADR is revised, and its status moved to Accepted, when those return.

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
