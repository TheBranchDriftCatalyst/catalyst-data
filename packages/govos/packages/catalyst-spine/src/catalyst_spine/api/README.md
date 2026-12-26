# api

The HTTP surface: `main.py` holds the routes and the two probe helpers, `schemas.py` the
response models, `reads.py` the canonical SQL plus the pure mapping into those models.

Eight routes exist. Two are the deployment's own status surface:
`k8s/base/spine-api/deployment.yaml` points `livenessProbe` at `/health/live` and
`readinessProbe` at `/health/ready`.

| Route | Answers |
| --- | --- |
| `GET /health/live` | Process liveness. **Makes no dependency calls.** |
| `GET /health/ready` | PostgreSQL readiness for commands and canonical reads. 503 when the probe fails. |
| `GET /health/graph` | Neo4j reachability, reported **separately**. Carries `projection_state`, but the scaffold hardcodes `not_initialised` rather than reading one. |
| `GET /v1/projection-status` | The two-revision shape; the handler is still a scaffold. |
| `GET /v1/seats` | The offices, paginated, each with the occupancy its published facts support. |
| `GET /v1/seats/{seat_id}` | One office: its occupancy, every published fact about it, and the evidence behind each. |
| `GET /v1/officials` | People with a published `OCCUPIES` fact, paginated. |
| `GET /v1/findings` | The review queue from `publication_findings`, oldest outstanding first. |

## The canonical reads answer from PostgreSQL, and say so

ADR-0001 makes PostgreSQL authoritative and Neo4j a disposable projection, so the four `/v1/`
domain routes read PostgreSQL only — a seat's occupancy must not depend on projector lag. Each
response is `{"data": …, "provenance": …}` where the provenance carries `store: "canonical"`,
the dataset id and epoch, the authoritative revision, and the **server-captured**
`effective_on` date every temporal filter was evaluated against (SPEC §6.3 forbids a stored
`is_current` bit, "which becomes wrong when a date boundary passes"). `CanonicalProvenance`
deliberately has no projection fields: SPEC §13.1 forbids mixing a graph revision and a
canonical revision into one apparently-single-revision result.

A fact is served iff a `published_facts` pointer names its `fact_versions` row, the row is not
withdrawn, and its `publication_mode` is `institutional`. All three conditions matter and the
first is the subtle one — withdrawal DELETES the pointer rather than repointing it, so a query
reading `fact_versions` alone would still draw a retracted edge. A `mode` other than
`institutional` is refused with 400 rather than answered with institutional results
(SPEC §13.3).

**An unavailable database is a 503, never an empty page.** An empty result is the claim "we
looked and there is nothing"; the spine must not make it on the strength of a failed
connection. An empty page with a non-null `authoritative_revision` means the dataset genuinely
holds no rows; an empty page with a NULL revision means no `dataset_state` row was read at all.

## Four distinctions the response models make structural

Each is a discriminated union rather than a nullable field, so collapsing one is a type error
rather than a rendering accident.

1. **Sourced-vacant versus unknown.** `occupancy` is one of six shapes keyed on `status`.
   `explicitly_vacant` requires a non-empty `sourced_by` — the published `VACANCY_STATUS` facts
   covering the effective date — so there is no value of the model that asserts a vacancy with
   nothing behind it. `unknown` carries a `reason` and **has no occupant field at all**, so a
   reader cannot take silence for a finding. SPEC §6.2: "No occupant record means `unknown`,
   not `explicitly_vacant`", and "expiration of the last known term does not prove nobody
   subsequently filled the seat" — an expired tenure is `unknown` with
   `reason = last_known_tenure_ended`, with the ended tenures still served under
   `prior_tenures`.
2. **Openness is a discriminator, not a nullable date.** `start` and `end` are
   `{"kind": "dated", "on": …}` or `{"kind": "open", "openness": …}`; an open end is the
   absence of a date PLUS a stated reason, never a far-future sentinel (ADR-0009). There is no
   `is_current` boolean: currency is reported as the domain's three-valued `Containment`
   (`yes`/`no`/`unknown`) alongside `supports_current_tenure`, because for an interval ending
   `end_unknown` a boolean has to pick a side and both picks are wrong. `cardinality` is the
   same shape: the `unknown` member serves **no `count`**, since `seats.cardinality` is NOT
   NULL with a server default of 1 and emitting that 1 is ADR-0016 §3's named failure.
3. **`exclusivity_state = not_evaluated` is visible and explains itself.** Its model requires
   a `note`, mirroring the database's `an_unevaluated_exclusivity_states_why` biconditional.
   "Published and silently unchecked" must not be byte-indistinguishable from "published and
   verified". The fact is still served — suppressing a known occupant because one field is
   unknown manufactures a false vacancy.
4. **"No evidence is linked" versus "the evidence chain could not be resolved".** `evidence`
   is a union keyed on `resolution`, never a list. `linked` carries a NON-EMPTY `records`, so
   "linked with nothing in it" is unrepresentable; `none_linked` means the fact's eligible
   support paths were walked and reached no evidence record; `unresolvable` means the fact has
   NO eligible `derivations` row, so the chain `published fact → derivation → premise
   assertions → evidence` cannot be walked and nothing is known. Both absences carry a
   required `reason`.

   **Added after the collapse had shipped**, which is why it is worth stating at this length.
   `evidence` was a `list[EvidenceSummary]` and both cases served `[]`; the frontend rendered
   both as "0 evidence record(s)". Nothing wrote the derivation ledger, so the second case was
   every published fact in the dataset — 346 of them declaring themselves unsupported while
   1,340 `assertion_evidence` links sat in the same database. An absence rendering as a
   finding, by the exact mechanism the other three entries exist to prevent.

`packages/catalyst-spine/tests/test_canonical_reads.py` asserts all three offline against a stub store, including by
comparing the serialised `unknown` and `explicitly_vacant` payloads directly and requiring
that neither is reachable from the other by nulling a field.
`packages/catalyst-spine/tests/test_canonical_reads_integration.py` asserts the other half — that the SQL selects
exactly the published set — against a real PostgreSQL, with non-vacuity guards so a query
returning nothing cannot look like correct withholding.

`ProjectionStatus` declares `authoritative_revision`, `projection_revision`, `dataset_epoch` and
`lag` as separate, separately-nullable fields, and that separation is the point. The handler
computes none of them: it returns `dataset_id` from settings, `projection_state =
not_initialised`, and the detail "Scaffold: no migrations applied and no seed imported yet." The
*contract* is in place; the reporting is not, so a caller cannot yet learn a real lag here.

The rest of SPEC §13.1's required surface — views, the bounded graph slice, entity search and
details, fact explanation, source and asset bindings, the configuration snapshot, research
targets, the changes feed, and the two command routes
(`catalyst-spine-handoff/SPEC.md` §13.1) — does not exist yet. None of it is stubbed: a stub
that answers is worse than a route that is absent. Note that the four canonical reads above
are NOT the spec's own route names: `/v1/seats`, `/v1/officials` and `/v1/findings` are
additions, and `/v1/seats/{seat_id}` is adjacent to but not the same as the spec's
`/v1/seats/{id}/occupancy`. The spec's names remain unserved and the reconciliation is open
work rather than a completed row.

## The health split is normative, not decorative

If liveness touched PostgreSQL, a database blip would get the pod killed and restarted, which
fixes nothing and loses in-flight work. If readiness ANDed in Neo4j, a projection outage would
take the whole service down — exactly backwards: the graph is disposable, and losing it degrades
the product rather than breaking it.

So `/health/graph` returns 200 even when Neo4j is unreachable: an unavailable graph is a reported
condition the caller must be able to read without handling an error. The handler has no failure
branch — `_probe_neo4j` catches everything and returns a `GraphProbe` — so on a reachable
process there is no status code but 200.

This is the one part of the surface with real structural tests.
`packages/catalyst-spine/tests/test_health_contract.py` monkeypatches both probe helpers to
raise and asserts `/health/live` still answers 200; monkeypatches `_probe_neo4j` to raise and
asserts `/health/ready` still answers; and asserts `/health/graph` is 200 with
`available: false`. A module-scoped autouse fixture **skips the whole file** when PostgreSQL is
reachable: the assertions are only exercised with the databases down, and the file reports
nothing at all against a live stack.

## Every response has a model

`dict[str, Any]` is banned at this boundary, and
`packages/catalyst-spine/tests/test_openapi_contract.py` enforces it: every route must declare a
`response_model` that is neither bare nor a parameterised `dict`; `components.schemas` must be
non-empty; no 2xx body may be a free-form object; `ProjectionStatus` must still carry both
revisions and the state separately; and `packages/catalyst-spine/openapi.json` must byte-match
what the app emits. A guard test asserts at least four routes were discovered, so the
parameterised checks cannot pass vacuously.

The last test runs `spine openapi` as a subprocess and requires exit 0 plus non-empty component
schemas. In the default run that is generation with no server and no database, but — unlike the
health file — the test does not *force* that condition and would pass with a stack up. The
offline property is real (verified by running the command); the test only smoke-checks it.

Offline generation is what lets the TypeScript clients build without a running backend.
`make openapi` regenerates `packages/catalyst-spine/openapi.json` and both generated `.d.ts`
copies; `make check` regenerates into a temp directory and byte-compares all three, failing on
drift. Neither runs automatically: this repository has no CI configuration, so these are gates a
developer invokes, not ones a pipeline enforces.

## Credentials are redacted from probe error text

A probe reports its failure reason rather than raising, so `_redact` replaces the configured
PostgreSQL and Neo4j passwords with `***` before truncating to 300 characters. Being exact
string replacement of the two values in `settings`, it strips the password as configured and
nothing else — a secret that reached the message re-encoded, or one not drawn from those two
settings, passes through.

Which test actually bites follows from a measured detail: on a *refused* connection neither
psycopg nor the Neo4j driver echoes the DSN, so neither error text contains a password. That is
why the two endpoint-level leak tests cannot fail in the offline run, and why deleting `_redact`
once left them green. The leak psycopg does produce is on a *reachable* server that rejects the
credentials, where the whole DSN with its password lands in the message. So the redaction is
asserted directly, on a synthetic exception carrying both secrets, in
`test_redaction_strips_both_passwords_from_driver_error_text`; the endpoint-level tests are the
end-to-end half, and earn their place against a live stack.
