# Integration discovery — `catalyst-data` and `catalyst-llm`

**Status:** complete for the subsystems listed; read-only inspection only.
**Satisfies:** `catalyst-spine-handoff/SPEC.md` §12.5 and `AGENT_PROMPT.md` First Action 2.
**Inspected:** 2026-10-05
**Purpose:** a **strangler-fig disposition ledger**, not a reuse catalogue.
**Decisions arising:** [ADR-0002](adr/0002-gov-os-monorepo-strangler-fig.md) monorepo + strangler
fig · [ADR-0003](adr/0003-dedicated-spine-neo4j.md) dedicated Neo4j ·
[ADR-0005](adr/0005-standards-aligned-semantic-layer.md) semantic layer ·
[ADR-0008](adr/0008-source-archive-cdc.md) source archive ·
[ADR-0009](adr/0009-datalog-derivation-layer.md) derivation layer ·
[ADR-0012](adr/0012-layer-vocabulary.md) layer vocabulary (supersedes §3.2's key-layout fragment as
the citable authority) · [ADR-0013](adr/0013-congress-wtf-v0-dagster-ingestion.md) `congress-wtf` v0
(amends §6's sequencing)

## 0. Why this document is a ledger

The owner's directive is a clean initial implementation in `gov-os` with **no baggage carried
over unknowingly**, strangler-figging the congress domain out of `catalyst-data` over time.

Therefore every upstream interface below carries an explicit disposition. The guarantee this
document provides is not "here is what to reuse" — it is **nothing crosses into `gov-os`
without an recorded verdict and a reason**. An interface absent from this ledger has not been
cleared for adoption.

This mirrors the discipline `SPEC.md` §11.2 already requires of the source-chart inventory:
`unresolved` is a legitimate documented outcome; silently inheriting something is not.

Dispositions used:

| Disposition | Meaning |
|---|---|
| `adopt` | Take as-is, unchanged, as a dependency or copied file. |
| `adapt` | Take the shape/idea; rewrite against spine invariants. Original is a reference, not a parent. |
| `reimplement` | Solve the same problem from scratch. The existing solution is not a suitable base. |
| `reject` | Do not carry over. Actively incompatible with a spine invariant. |
| `defer` | Not needed for P0. Revisit at P1; unexamined until then. |
| `supersede` | The spine replaces this upstream responsibility. Upstream should eventually stop doing it. |

## 1. Provenance of this inspection

| Repository | Path | HEAD at inspection | HEAD date |
|---|---|---|---|
| `catalyst-data` | `../catalyst-data` | `712254acc0ebdc305b3dddc37af1618321c2ac3a` | 2026-09-06 |
| `catalyst-llm` | `../catalyst-llm` | `b127080b4f53809b6c5fab40b6a4e70332d5cb9b` | 2026-10-02 |

`catalyst-data` had 5 uncommitted files in its working tree; they were not read as authoritative.

**Staleness is material.** The last *functional* commits to the two relevant packages:

| Package | Last functional commit | Age at inspection |
|---|---|---|
| `packages/congress-data` | `d78d6cb` 2026-05-20 — bill_claims token budget | ~4.5 months |
| `packages/knowledge-graph` | `76ed462` 2026-05-19 — wire structured assertions | ~4.5 months |

Every `catalyst-data` commit after 2026-05-20 is Kubernetes, CloudNativePG, SSO, Renovate, or
beads hygiene. The deployed stack has been **scaled to zero since 2026-08-12** (`HIATUS` block
in `k8s/talos00/kustomization.yaml`). No pipeline in that repo has been observed running by this
inspection, and none was executed.

Treat the code as a **design reference of known-cold provenance**, never as a validated
implementation. Nothing below is a claim that any upstream asset currently works.

**Not modified:** no file in `../catalyst-data` or `../catalyst-llm` was created, edited, moved,
or executed. No `../` relative import will be introduced into `gov-os`.

## 2. What `catalyst-data` actually is

A Dagster medallion data platform (bronze → silver → gold → platinum), three code locations,
backed by MinIO for artifacts and PostgreSQL + Neo4j for the platinum graph.

```text
congress-data ─┐
media-ingest  ─┼─▶ gold: Mention / Assertion ─▶ knowledge-graph (platinum) ─▶ PG + Neo4j
open-leaks    ─┘        (via libs/dagster-io)      CanonicalEntity resolution
```

| Code location | Assets | Self-reported status (README) |
|---|---|---|
| `congress-data` | 8 | "Stages 1-2 working, 3-6 stubbed" |
| `media-ingest` | 11 | "End-to-end working" |
| `open-leaks` | 9 | "Stage 1 working, 2-6 stubbed" |

**The architectural finding that matters:** `catalyst-data` is not an early iteration of the
spine. It is an **extraction plane** — it discovers entities in text and merges them by
surface-name similarity. It has no institutional identity, no seats, no offices, no
bitemporality, no evidence/decision separation, and no acceptance policy.

The spine is not a rewrite of this. It is the **referent layer this plane has been missing**:
the thing that turns a text mention of "Attorney General" into
`urn:catalyst:gov-os:seat:us-federal:attorney-general` with an evidence-backed occupancy ledger.

The two planes meet at exactly one seam, already specified in `SPEC.md` §12.3 — the typed
ingestion batch envelope submitted to the spine command API.

## 3. Disposition ledger

### 3.1 `catalyst-llm/packages/catalyst-contracts-core`

The shared leaf-type package (~97 LOC of real source), consumed by both repos.
Path: `../catalyst-llm/packages/catalyst-contracts-core`.

| Interface | Shape | Disposition | Reason |
|---|---|---|---|
| `Provenance` | source_document_id, chunk_id, span offsets, temporal_*_ms, speaker_label, extraction_method, extraction_model, confidence, timestamp, code_location | `adapt` | Closest upstream analogue to the spine's `EvidenceRecord`, but anchored to *chunks of text*, not to *source records with versions*. Missing `content_sha256`, `source_version`, `retrieved_at`, `source_published_at`, `locator`, `source_kind`. Spine needs an evidence identity that survives re-fetch; this identifies a parse position. |
| `Mention` | frozen, extra=forbid; mention_id, text, canonical_type (free `str`), spans, vote_count/n_encoders/source_models/mean_confidence, canonical_entity_id, context, content_hash, provenance | `adapt` | A genuinely good wire shape — frozen + `extra="forbid"` is the right contract discipline and worth copying as a *house style*. It is an NER consensus record, not an institutional claim. Becomes an input to an `InterpretationRun`, never a spine entity. |
| `Assertion` | frozen; flat SPO *surface text*, amr_frame/variable/role_mapping, polarity/modality/negated/hedged, qualifiers, t_valid_from/until, is_atemporal, h3_cells, sentence pointers, confidence, provenance | `adapt` | **Name collision with a different concept — see §4.1.** Upstream `Assertion` is an extraction output over surface strings. Spine `Assertion` is an institutional claim over resolved canonical IDs with `evidence_ids[]`, `production_method`, `claim_kind`, `supersedes_assertion_id`. Do not unify. |
| `MentionType` | StrEnum: PERSON, ORG, GPE, LOC, DATE, LAW, EVENT, MONEY, NORP, FACILITY, DOCUMENT, BOOK, ROLE, STRATEGIC_ASSET, FINANCIAL_INSTRUMENT, OTHER | `reject` for spine taxonomy | Its own docstring says it is a "*convenience* vocabulary only" and "NOT universal catalyst primitives." The spine's entity types (`Organization`, `InstitutionalScope`, `Seat`, `Person`, `Taxon`, `NominationCase`, `NominationItem`, `InstitutionalAction`, `SourceSystem`) are a different and narrower universe. Accept these values as *inbound hints* on proposals; never as spine `entity_type`. |
| `AlignmentType` | sameAs, possibleSameAs, relatedTo, partOf | `reject` | `relatedTo` is precisely the unlabeled `RELATED_TO` that `SPEC.md` §4 forbids in core institutional structure. `partOf` collapses the distinctions the spine spends §4 separating (`COMPONENT_OF` vs `MEMBER_OF` vs `IN_SCOPE`). |
| `ExtractionMethod` | llm, spacy, regex, manual, structured, amr_projection, ner_ensemble | `adapt` | Maps cleanly onto the spine's `production_method` dimension (`structured_extraction`, `llm_extraction`, `human_entry`, `rule_derivation`, `model_inference`) but is not identical. Needs an explicit, tested translation table at the seam — not an alias. |

**Dependency decision:** do **not** add `catalyst-contracts-core` as a `gov-os` dependency for
P0. Its path dependency (`../../../catalyst-llm/packages/...`) is exactly the `../` coupling
`AGENT_PROMPT.md` forbids, and three of its seven exports are `reject`. The spine defines its
own domain types. Revisit at P1, when the ingestion seam is real, and then depend on it
**only** at the adapter boundary — never in `domain/`.

### 3.2 `catalyst-data/libs/dagster-io`

Shared IO/ML library, 41 source modules. Domain-agnostic by design.

| Interface | Disposition | Reason |
|---|---|---|
| `io_manager.py`, `local_io_manager.py`, `append_io_manager.py`, `io_backend.py` | `defer` | MinIO/local medallion IO managers swapped by `DAGSTER_IO_BACKEND`. Correct design for an ingestion plane; the spine's P0 persistence is PostgreSQL and needs none of it. Relevant only when `congress-wtf` is extracted. |
| `path_builder.py` / `paths.py` | `adopt` **as a convention, not as code** | Medallion key layout `{layer}/{code_location}/{group}/{asset}[/config={k}][/partition]` is a sound, stable artifact-addressing scheme. The spine stores `artifact_ref` strings pointing *into* this layout (`EvidenceRecord.artifact_ref`). Record the convention; import nothing. **ADR-0012 is now the citable authority for gov-os layer names and addressing** — it declares the `group` segment (never derived) and drops the `config=` segment; cite it, not this row. |
| `concordance.py` + `CrossSourceAligner` | `reject` as an authority, `defer` as a proposer | Produces `AlignmentEdge` with a float score. Under `SPEC.md` §5.4 an aligner cannot decide identity — it may only *propose*, with a `ReviewDecision` deciding. See §4.3. |
| `extraction.py`, `chunking.py`, `llm.py`, `embedding_*.py`, `model_cache.py`, `cluster_cache.py` | `defer` | Extraction-plane machinery. P0 requires no LLM, no API key, no embeddings (`SPEC.md` §1). Correctly factored where it lives; leave it there. |
| `versioning.py` (`code_version_from_modules`) | `adapt` | Hashes source modules into a Dagster `code_version`. The spine needs an analogous concept for `ontology_version` / rule / reducer versions (`SPEC.md` §7.2), but those must be **explicitly activated reviewed configuration versions**, not implicit source hashes — a changed hash must not silently become a new authoritative revision. |
| `logging.py`, `metrics.py`, `observability.py` | `adapt` | JSON structured logging + Prometheus + OTEL tracing, already wired and k8s-proven. `SPEC.md` §14 wants the same signals with a different required field set (`request_id`, `command_id`, `spine_revision`, `projection_revision`, `rule_version`) and explicit metric-cardinality bounds. Reimplement thin against the spec's field list; mirror the setup pattern. |
| `bench/*`, `prompts.py`, `semantic_seed.py`, `processing_tracker.py`, `executor.py`, `s3_client.py`, `manifest*.py`, `serializers.py`, `text.py`, `document.py`, `run_status_sensor.py`, `asset_factor*.py` | `defer` | Ingestion/benchmark concerns with no P0 spine role. Not examined in depth. **Not cleared for adoption.** |

### 3.3 `catalyst-data/packages/congress-data` — the strangler-fig target

The genuinely valuable domain asset, and the eventual `congress-wtf`.

| Interface | Location | Disposition | Reason |
|---|---|---|---|
| `CongressAPIClient` | `src/congress_data/client.py` | `adapt` | Congress.gov API **v3**, base `https://api.congress.gov/v3`, endpoints validated against swagger 2026-04-16. Covers bills, members, amendments, house votes (beta). Real, specific, and expensive to rediscover. Rewrite against spine evidence requirements: it must emit `source_version` + `content_sha256` + `retrieved_at` per response, which it does not today. |
| `BaseAPIClient` | `src/congress_data/core/base_api_client.py` | `adapt` | Token-bucket rate limiting (5000 req/hr), `urllib3.Retry(backoff_factor=1.0, status_forcelist=[429,500,502,503,504])`, `paginate()` generator. Sound retry/ratelimit conventions worth preserving. **Gap:** `paginate()` yields items with no completeness signal — see §4.4. |
| Domain models (16) | `src/congress_data/entities.py` | `adapt` | `Bill`, `BillDetail`, `Action`, `Cosponsor`, `BillVersion`, `Amendment`, `Member`, `Term`, `Committee`, `PolicyArea`, `Subject`, `PublicLaw`, `RollCallVote`, `MemberVote`. These encode real Congress.gov response shapes and date-parsing quirks (`_parse_date`, `_parse_datetime`, `_parse_year`). **Highest-value artifact in either repo.** Adapt, do not adopt: they are source-response DTOs and must stay on the ingestion side of the seam, never become spine entities. |
| `BillClaim` / `ClaimOperator` | `src/congress_data/claim_models.py` | `defer`, flagged interesting | LegalRuleML-flavoured deontic (`obligation`/`permission`/`prohibition`) vs structural operator split, with `ClaimCondition` and `ClaimTemporalWindow`. Conceptually adjacent to the spine's typed-literal assertions, but LLM-synthesised. `SPEC.md` §1 defers the legal interpreter explicitly. Revisit at P1; do not let it shape P0's predicate registry. |
| `Watermark` / `WatermarkManager` | `src/congress_data/watermark.py` | `adapt` | Incremental-pull state blobs in S3, `save()` only on success. Matches `INGESTION_AND_AGENTS.md` §5 ("never advance acquisition checkpoints past records not durably retained"). Keep the discipline; the checkpoint belongs to `congress-wtf`, never to the spine. |
| Partitions | `src/congress_data/partitions.py` | `adapt` | `DynamicPartitionsDefinition` — `congress_bill` keyed `{congress}-{bill_type}-{number}` (e.g. `119-hr-1234`), `congress_member` keyed `bioguide_id` (e.g. `S000148`). These are real, stable **source record identities** and feed the spine's `(source_system, namespace, value)` external-identifier tuples and `partition_contract` descriptor. |
| Head assets | `assets/head.py` | `adapt` | `bills_list_incremental` → `bills_manifest`, `members_list_incremental` → `members_manifest`. Discovery/manifest pattern. |
| Tail assets | `assets/bill_tail.py`, `assets/member_tail.py` | `adapt` | Per-partition bronze/silver fan-out. |
| Gold/extraction/graph assets | `assets/gold.py`, `extraction.py`, `embeddings.py`, `entity_candidates.py`, `graph.py`, `chunks.py`, `bill_claims.py`, `structured_assertions.py` | `defer` | README says stages 3-6 stubbed. `structured_assertions.py` (Cosponsor/PublicLaw → Assertion with deterministic temporal validity) is the closest existing analogue to a spine-eligible deterministic mapping and should be re-read when designing the first auto-acceptance policy fixture. |
| `schedules.py`, `sensors.py`, `config.py` | `defer` | Orchestration. Explicitly out of spine scope (`SPEC.md` §2.1 — scheduling is the external pipeline's). |

**No `Seat`, `Office`, `Organization`, or occupancy concept exists anywhere in `congress-data`.**
The institutional spine has no upstream analogue to inherit from. This is greenfield, as the
handoff assumed.

### 3.4 `catalyst-data/packages/knowledge-graph` — superseded

The platinum layer. This is the collision zone: it does canonical identity resolution and
PG + Neo4j dual-write, which is the spine's job, done differently and more weakly.

| Interface | Disposition | Reason |
|---|---|---|
| `CanonicalEntity` (in `dagster_io/models.py`) | `supersede` | `canonical_id` is a bare `uuid4()` with `canonical_name`, `aliases`, `external_ids`, `embedding`, `mention_count`, `first_seen`/`last_seen`. No lifecycle status, no dataset scoping, no identity/continuity decision record, no entity type beyond `MentionType`. `SPEC.md` §3.1 requires application-owned immutable IDs plus an explicit sourced continuity decision for rename/abolition. Not a base to build on. |
| `AlignmentEdge` | `supersede` | Float-scored `sameAs`/`possibleSameAs` with no decision record, no actor, no policy version. The spine expresses the same intent as an `Assertion` + `ReviewDecision` pair. |
| `assets/canonical_entities.py` | `supersede` | Cross-source resolution + dual-write to PG and Neo4j from inside a Dagster asset. Directly contradicts `SPEC.md` §9.1 — only the spine command service changes authoritative state, and no submitter writes graph edges. |
| `assets/assertion_graph.py` | `supersede` + **`reject` the resolution strategy** | See §4.3. Its `_resolve_entity_id()` falls back to substring matching (`if key in name or name in key`). This violates a hard constraint. |
| `assets/entity_alignments.py` | `supersede` | Same authority problem. |
| `GraphDBResource` (`resources.py`) | `reject` | Writes `:Entity` / `:Statement` / `:ASSERTS` / `:Negated` / `:NovelPredicate` to Neo4j and upserts `canonical_entities`, `alignment_edges`, `assertions`, `speaker_profiles` to PostgreSQL, with ad-hoc `_ensure_*_schema(cur)` DDL at runtime. Incompatible with Alembic-owned schema (`SPEC.md` §10.1), projector-only graph writes (§10.3), and the `:SpineProjected` namespace + `:GraphProjectionState` fence (§10.2). Note the per-record `session.run()` loop — no batching, no single-transaction snapshot. |
| `rdf_bridge.py` + n10s | `defer` | RDF/Turtle-star bridge via neosemantics. `SPEC.md` §3.4: "P0 is not an OWL/RDF reasoner," but reserve stable IRIs/URNs so RDF export can be added later. Honour the URN reservation; ship no RDF in P0. The n10s init Job is already disabled upstream (`b7a9de6`). |
| `api/` (Apollo GraphQL over Neo4j) | `reject` for P0 | `@neo4j/graphql` auto-generates a CRUD surface over the graph. The spine's API is a finite typed command union with **no unrestricted query route** (`SPEC.md` §13.1), and the graph is read-only-by-construction. A generated mutation surface over the projection is the opposite of the required boundary. |
| `load_entity_overrides()` | `defer`, flagged interesting | A PG-backed human-override table — a primitive HITL mechanism. The spine's `ReviewDecision` is the principled version. Worth reading before designing the manual-decision command. |

### 3.5 Infrastructure

| Interface | Disposition | Reason |
|---|---|---|
| CNPG PostgreSQL (`k8s/talos00/cnpg-postgres-knowledge.yaml`, `cnpg-dagster-postgres.yaml`) | `adopt` as deployment target at P1 | CloudNativePG clusters with Barman cloud backup, `en_US.utf8` collation pinned (`ee0695e`). A real asset — the spine's PG can land as a separate cluster here. Scaled to 0. Irrelevant to P0, which is Docker Compose and loopback-bound. |
| Neo4j deployment | `reject` sharing — see ADR-0003 | Per owner decision the spine gets a dedicated instance. |
| ExternalSecrets (`externalsecret-congress.yaml`) | `adopt` as convention | `secretKey: CONGRESS_API_KEY` ← `remoteRef.key: congress-data-secrets`, ESO `v1` (migrated off `v1beta1` in `03db700`). Matches `SPEC.md` §12.1: "store secret references, not secrets." Spine `credential_ref` fields point at names in this scheme. |
| Dagster `EnvVar(...)` resource config | `adopt` as convention | `LLM_*`, `EMBEDDING_*`, `CONGRESS_API_KEY` resolved from env, never committed. |
| ArgoCD / Tilt / Taskfile / Renovate | `defer` | P1 deployment concern. |
| Prometheus `ServiceMonitor`, `PrometheusRule`, Grafana dashboard | `adapt` at P1 | Observability is already wired for this namespace; the spine should emit compatible signals per `SPEC.md` §14. |

## 4. Contract mismatches requiring explicit resolution

These are the substance of the eventual seam. Each must be settled in code, not assumed.

### 4.1 Two different concepts named `Assertion`

| | upstream `catalyst_contracts_core.Assertion` | spine `Assertion` (`SPEC.md` §5.2) |
|---|---|---|
| Subject/object | `subject_text` / `object_text` — surface strings | `subject_id` / `object_id` — FKs to canonical entities, XOR a typed literal |
| Predicate | free `str` from a label pack's vocab | registered predicate with domain/range/temporal/evidence rules (§4) |
| Evidence | one embedded `Provenance` (one chunk) | `evidence_ids[]` — many `EvidenceRecord` FKs |
| Status | `confidence: float` | four independent dimensions: `production_method`, `claim_kind`, `assessment`, `publication_mode` |
| Time | `t_valid_from` / `t_valid_until` (effective only) | `temporal_extent` with both effective **and** recorded time (§6) |
| History | immutable, emit-and-forget | `supersedes_assertion_id` chain + append-only `ReviewDecision` |

**Resolution:** do not unify. The seam is
`upstream Assertion[] → InterpretationRun.proposed_assertions → identity resolution + policy → spine Assertion`.
This is already `SPEC.md` §5.3 + §12.3 verbatim. Name the spine type distinctly in code
(e.g. `SpineAssertion` at the adapter boundary) so no import ever silently resolves to the wrong one.

### 4.2 `confidence: float = 1.0` defaults to certainty

Both `Provenance.confidence` and `Assertion.confidence` default to `1.0`. `SPEC.md` §5.3 is
explicit: "Confidence may be absent or explicitly uncalibrated; never manufacture a numerical
probability." Every record leaving `catalyst-data` therefore arrives looking maximally certain.

**Resolution:** the intake adapter must treat a `1.0` that was not explicitly set as **absent**,
not as certain. Since the upstream model cannot distinguish defaulted from asserted, the spine
must require `confidence` to be explicitly flagged as calibrated — with an evaluation reference
— or discard it. Regression test required.

### 4.3 Entity resolution by substring match

`packages/knowledge-graph/src/knowledge_graph/assets/assertion_graph.py`, `_resolve_entity_id()`:

```python
# Try substring match (text contained in an entity name)
for name, cid in name_index.items():
    if key in name or name in key:
        return cid
```

This merges "John Adams" with "John Quincy Adams", and any `Term` with any `Determination`.
`SPEC.md` §3.1: "Namesakes never merge solely on name similarity." §3.3 requires overlapping
occupancy claims to surface as a **conflict**, not resolve silently.

**Resolution:** `reject` outright. Nothing crossing the seam auto-links. Inbound records carry
*candidate* resolutions with their method; the spine's identity service decides, and ambiguity
is persisted as unresolved rather than guessed. This is the single most important thing not to
inherit.

### 4.4 Pagination without a completeness signal

`BaseAPIClient.paginate()` yields items from `offset`/`limit` pages (Congress.gov default
`limit=250`) and stops on a short page or `max_items`. It returns no indication of whether the
enumeration was complete, truncated, or interrupted.

**Verified concrete bug, 2026-10-05.** `core/base_api_client.py:132` reads
`if not next_url or len(items) < page_size:` followed by `break` — so a **short page is treated as
exhaustion**. `watermark.py` then advances the watermark on success, past data that was never
retrieved. §12.3 forbids exactly this: *"Do not advance a connector checkpoint past unpersisted
data."* Any short page from a transient upstream condition silently truncates the pull and the
watermark makes the loss permanent.

Two further client defects found in the same pass: the API's default response format **changed to
XML in April 2026**, so `format=json` must now be sent explicitly; and `X-RateLimit-Remaining` is
returned but never read. Worth fixing upstream regardless of the strangler-fig schedule — it is
losing data today.

`SPEC.md` §12.3 is unambiguous: "Snapshot completeness is an explicit field" and "Never
interpret missing entities in an incomplete/paginated response as departures."

**Resolution:** the spine's ingestion envelope requires `completeness` as a non-defaulting
field. A batch that cannot state its completeness is rejected at intake, not accepted as
complete. `congress-wtf` must thread a real completeness verdict through `paginate()`.

### 4.5 Temporal fields are unpopulated placeholders

`Assertion.t_valid_from` / `t_valid_until` carry the comment
`PLACEHOLDER — stamping is bead llm-mln` and are `None` in practice. There is **no recorded-time
dimension anywhere upstream** — only `Provenance.timestamp`, which is extraction wall-clock, not
"when the system learned or accepted this."

**Resolution:** the spine owns bitemporality (`SPEC.md` §6). Effective time arrives from the
source where available; recorded time is always stamped by the spine at commit. Never infer
effective time from `Provenance.timestamp`. Upstream's `is_atemporal` flag is a useful idea and
maps onto the spine's `unknown` temporal form — adapt it.

### 4.6 Two writers for one Neo4j

`GraphDBResource.sync_entities_to_neo4j` / `sync_alignment_edges_to_neo4j` /
`sync_assertions_to_neo4j` write `:Entity`, `:Statement`, `:ASSERTS` directly from Dagster
assets, with runtime DDL and per-record `session.run()`.

`SPEC.md` §10.2–10.3 requires the projector be the sole writer, all copies namespaced
`:SpineProjected`, one `:GraphProjectionState` node per dataset holding the epoch/revision/digest
and the projector lock, and each snapshot published atomically in **one** transaction with
fencing against stale workers.

**Resolved by ADR-0003:** dedicated spine Neo4j. Upstream keeps its extraction graph untouched;
the spine's fencing and rebuild guarantees hold because it owns its instance outright.

### 4.7 Raw responses are parsed and discarded — the evidence chain has no floor

`CongressAPIClient` fetches, `entities.py` parses into Pydantic DTOs, and **the raw response body
is never retained**. There is no content hash, no response archive, and no stored request
context. `WatermarkManager` persists only a pull watermark, not the data it was pulled from.

This is not merely a missed optimization. The spine's `EvidenceRecord` carries
`content_sha256` and `artifact_ref` precisely because `SPEC.md` §5.1 states *"A URL is not an
immutable snapshot"* — so without an archive, the deepest claim any evidence record can make is
"a URL said so once, and we no longer have what it said." (An earlier version of this paragraph
also claimed the archive is required for §7.4/§10.3 replay; ADR-0008's verification corrected
that — graph rebuild rests on current PostgreSQL alone. What the archive enables is
re-normalization and re-interpretation of historical source state.)

**Resolution — ADR-0008.** Source acquisition is reframed as polled change detection over an
immutable, content-addressed response archive, with the source's own controlled vocabularies
reified and versioned. `congress-wtf` adds, relative to upstream: `source_version`,
`content_sha256`, `retrieved_at`, full request context, and an explicit completeness verdict.
P0 uses local fixtures under the identical addressing contract; S3/MinIO is the P1 deployment.

### 4.8 The source's controlled vocabularies are available upstream but unused

`entities.py` models `PolicyArea` and `Subject`, and `Action` carries an action code — so
Congress.gov's own controlled vocabularies are *visible* to the upstream code. They are treated
as free-text fields rather than as authority-controlled terms, and `bill_claims.py` reaches for
an LLM where a code vocabulary may suffice.

This matters because `SPEC.md` §8.1 forbids text-matching classification outright: *"A word such
as 'confirmed' appearing somewhere in text is not a valid classifier."* An enumerable action-code
vocabulary is what makes deterministic action classification legitimate rather than heuristic.
CRS Legislative Subject Terms are a `skos:ConceptScheme` candidate under ADR-0005 — **verified
flat**: three facets with no broader/narrower relations, so no `skos:broader` hierarchy may be
fabricated (ADR-0008 verification item 3).

**Disposition:** `adapt` the field modelling; **reject** treating these as free strings. The
enumerability question is now answered (ADR-0008 open items 2 and 3): the LoC action-code list is
authoritative for `sourceSystem` 9 but 403s to automated fetch, no authoritative House list
exists, and nomination actions carry no `sourceSystem` at all — so classification must be
per-stream, not global.

### 4.9 AMR output will arrive at the seam, and resolves nothing by itself

`ExtractionMethod.AMR_PROJECTION` exists upstream, `Assertion` carries `amr_frame`,
`amr_variable`, `amr_role_mapping`, and `is_novel_predicate`, and there is an active BART
AMR-parser fine-tune track. So AMR-derived proposals are a live inbound shape, not hypothetical.

AMR genuinely represents structure a flat SPO triple cannot — an announcement *saying* that a
committee approved a nomination nests the approval inside the saying, rather than asserting it.
That is useful at the interpretation stage. But an AMR variable for a committee does **not**
resolve to a canonical entity, and the PropBank frame `approve-01` does **not** become the domain
event `SENATE_CONFIRMED`. Both still require the spine's identity-resolution and acceptance
steps, which AMR does not eliminate.

**Disposition:** `defer` the parsing; at the seam, treat AMR output as a proposal like any other,
carrying its `InterpretationRun` provenance. Per ADR-0005, an AMR graph must never become the
only retained representation of a source — its own guidelines document limitations around tense,
aspect, quantifier scope, and cross-sentence information, so the original passage and explicitly
extracted dates are always retained alongside it.

## 5. Explicitly not inspected

Not cleared for adoption; listed so the gap is visible rather than implied.

- `packages/media-ingest` (11 assets) and `packages/open-leaks` (9 assets) — read only at README
  level. Relevant at P1 if non-legislative sources feed the spine.
- `packages/catalyst-data-ui` — frontend. The spine ships its own React/Cytoscape explorer; this
  was not evaluated as a starting point.
- `libs/dagster-io/src/dagster_io/bench/*` and `scripts/benchmark/*` — extraction benchmark
  harness.
- `scripts/training/*`, `libs/notebooks`, `notebooks/`, BART AMR-parser fine-tune track.
- `catalyst-llm` beyond `catalyst-contracts-core`: `catalyst-exgraph`, `catalyst-contracts-mcp`,
  `catalyst-langgraph`, `tool-host`, `openclaw`. **`catalyst-contracts-mcp` is likely relevant at
  P1** when the spine's MCP adapter is built (`INGESTION_AND_AGENTS.md` §9) and should be
  inspected then.
- `docs/concordance/`, `docs/blog/`, `docs/feature-request/`, `reports/repo_stats`.
- `.beads/` issue history in either repo.
- No test suite in either repo was executed.

## 6. Strangler-fig sequencing

Per owner decision: discovery now, extraction later. The spine does **not** wait on this.

> **Amended by ADR-0013:** `congress-wtf` v0 — Dagster triggers plus stone capture only — runs in
> parallel with step 1, because stone capture needs no spine and senate.gov bucket state cannot be
> backfilled. The seam gate (step 2) still governs everything from bronze onward.

1. **P0 — spine standalone.** Build against synthetic fixtures per `SPEC.md` §17.1. No upstream
   dependency, no `../` import, no network. `catalyst-data` stays cold and untouched.
2. **P0 exit — freeze the seam.** The ingestion batch envelope (§12.3) and
   `ConfigurationSnapshot` (§12.2) become real and versioned, exercised only by fixtures.
3. **P1a — `congress-wtf` greenfield in `gov-os/packages/`.** Rewrite acquisition against the
   frozen seam, carrying over only `adapt`-dispositioned material from §3.3 — the API client,
   the 16 domain models, retry/ratelimit conventions, watermark discipline, partition key
   schemes. Add the evidence fields (`source_version`, `content_sha256`, `retrieved_at`) and the
   completeness verdict that upstream lacks.
4. **P1b — cut over.** `congress-wtf` submits batches to the spine command API. `catalyst-data`'s
   `congress-data` location is retired; `knowledge-graph`'s platinum layer is retired for
   legislative entities.
5. **P1c — reassess.** `media-ingest` / `open-leaks` either adopt the same seam or stay an
   independent extraction graph. Not decided here.

Nothing in step 1 may import from, or require the presence of, `../catalyst-data`.

## 7. Verification limits

This document records a read-only source inspection on the dates and commits in §1. It does not
establish that any upstream pipeline runs, that any asset materialises, that the deployed stack
functions, or that any upstream test passes — the stack has been scaled to zero since
2026-08-12 and nothing was executed. Dispositions are architectural judgements against
`SPEC.md`, not claims about runtime behaviour.

Re-verify before step 3: the inspected packages will be ~5+ months stale by then, and
`catalyst-data` HEAD may have moved.
