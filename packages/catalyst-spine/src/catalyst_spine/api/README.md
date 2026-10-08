# api

The HTTP surface: `main.py` holds the routes and the two probe helpers, `schemas.py` the
response models.

Four routes exist; two are the deployment's own status surface:
`k8s/base/spine-api/deployment.yaml` points `livenessProbe` at `/health/live` and
`readinessProbe` at `/health/ready`.

| Route | Answers |
| --- | --- |
| `GET /health/live` | Process liveness. **Makes no dependency calls.** |
| `GET /health/ready` | PostgreSQL readiness for commands and canonical reads. 503 when the probe fails. |
| `GET /health/graph` | Neo4j reachability, reported **separately**. Carries `projection_state`, but the scaffold hardcodes `not_initialised` rather than reading one. |
| `GET /v1/projection-status` | The two-revision shape; the handler is still a scaffold. |

`ProjectionStatus` declares `authoritative_revision`, `projection_revision`, `dataset_epoch` and
`lag` as separate, separately-nullable fields, and that separation is the point. The handler
computes none of them: it returns `dataset_id` from settings, `projection_state =
not_initialised`, and the detail "Scaffold: no migrations applied and no seed imported yet." The
*contract* is in place; the reporting is not, so a caller cannot yet learn a real lag here.

The rest of SPEC §13.1's required surface — views, the bounded graph slice, entity search and
details, fact explanation, seat occupancy, source and asset bindings, the configuration
snapshot, research targets, the changes feed, and the two command routes, thirteen rows
(`catalyst-spine-handoff/SPEC.md` §13.1) — does not exist yet. None of it is stubbed: a stub
that answers is worse than a route that is absent.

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
