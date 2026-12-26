# Illustrative synthetic contracts — v0.2

These are documentation examples for the implementation agent, not a complete canonical seed or already-running API. All depicted people/institutions/actions are fictional. No actual LLM, Dagster run, or government API was invoked to create them.

| File | Demonstrates |
|---|---|
| `manual-occupant-observation.json` | Human observation committed in PG; no invented tenure start |
| `nomination-sequence.json` | Typed action progression; graph assertions measured after catch-up |
| `research-target.json` | PG-derived person context with source/asset descriptors |
| `occupancy-change-event.json` | PG outbox event; not a promise of graph visibility |
| `configuration-snapshot.json` | Versioned spine control input for an external pipeline |
| `dagster-ingestion-batch.json` | Stable source/batch identity independent of retry attempt ID |
| `interpretation-proposal.json` | Stored model-shaped extraction output; not self-accepted |
| `policy-assessment.json` | Authenticated policy acceptance and provisional-mode alternatives |
| `projection-status.json` | Successful canonical save with a lagging graph |
| `projection-recovery-scenarios.json` | Crash, stale-worker, rebuild, and same-revision repair expectations |
| `fixtures/confirmation-record.json` | Actual local synthetic source bytes for evidence/checksum demonstration |

Fixture-only annotations (`example_only`, `expected`, `variants`, `required_variants`, `note`, etc.) must be separated from strict API DTOs. Do not blindly submit these full files to an API with `extra=forbid`.

Referenced canonical entities, policies, principals, and additional evidence IDs must be created by the implementation's synthetic test setup. Example files are independently illustrative, not necessarily successive revisions of one complete production dataset.

The interpretation example's source checksum is computed from the bundled fixture bytes. `artifact_ref` paths in these examples are relative to this `examples/` directory. Other earlier examples reference synthetic evidence the implementation must supply.

`dataset_epoch` is a fixed illustrative UUID for this example set; real initialized databases allocate their own epoch. January 2026 dates are arbitrary synthetic dates, not historical claims about an actual official.

A fixture requesting acceptance is not itself authorization. The test must configure the appropriate human/policy-service permissions. Model-confidence fields are deliberately null rather than fabricated probabilities.
