# Retiring `catalyst-spine-handoff/` — migration map

**Status:** plan only. **Nothing has been deleted or moved.**
**Goal:** absorb everything load-bearing into the repo's own structure, then remove the handoff
directory — without losing provenance.

## The one hard constraint

`input/` is the **primary source** for the entire seed:

| File | Bytes | What it is |
|---|---|---|
| `input/original-government-charts.md` | 24,849 | The owner's original eight Mermaid charts, byte-for-byte |
| `input/source-nodes.csv` | 22,412 | 232 node occurrences with stable occurrence IDs |
| `input/source-relations.csv` | 16,808 | 166 arrow occurrences with stable occurrence IDs |
| `input/inventory-manifest.json` | 1,470 | Counts, per-chart distribution, source checksum |

Every disposition in the coverage ledger references an `occurrence_id` from these files, and
`inventory-manifest.json` records `input_sha256 = e7b20a97…` for the original pasted text. Delete
them and the reconciliation becomes **unauditable** — there is no way to re-derive what was
reviewed or to prove the ledger covers the real inventory.

`SPEC.md` §11.1 and `CHANGELOG.md` both state these are retained byte-for-byte and unreviewed.
So: **relocate, never drop.** They move to a permanent home and keep their checksums.

## Disposition map

### Relocate — must survive

| From | To | Why |
|---|---|---|
| `input/original-government-charts.md` | `seed/federal/source/original-government-charts.md` | Primary source. Byte-identical, read-only. |
| `input/source-nodes.csv` | `seed/federal/source/source-nodes.csv` | 232 occurrence IDs the ledger references. |
| `input/source-relations.csv` | `seed/federal/source/source-relations.csv` | 166 occurrence IDs the ledger references. |
| `input/inventory-manifest.json` | `seed/federal/source/inventory-manifest.json` | Counts + `input_sha256` provenance anchor. |
| `SHA256SUMS` | `seed/federal/source/SHA256SUMS.original` | Proof the relocated files were not altered in transit. |

### Convert — content absorbed, file retired

| From | Becomes | Note |
|---|---|---|
| `SPEC.md` (77KB) | `docs/spec/` — split by concern, plus the ADR deltas | **The big one.** 1,022 normative lines. See "Converting SPEC.md" below. |
| `POSTGRES_PROJECTION.md` (17KB) | `docs/spec/storage-and-projection.md` | Normative protocol. Narrowed by ADR-0004; the deltas must be folded in, not left contradicting. |
| `INGESTION_AND_AGENTS.md` (14KB) | `docs/spec/ingestion-and-agents.md` | Superseded in part by ADR-0008 (archive) and the `integration-discovery` findings. |
| `INPUT_REVIEW.md` (7.9KB) | Consumed by the grounding run → `docs/grounding/REVIEW.md` | Its purpose was to drive reconciliation. Once all 398 occurrences carry a disposition, the checklist is **discharged** and the ledger supersedes it. Keep the chart-by-chart guidance as an appendix in the review doc so the reasoning survives. |
| `SOURCES.md` (10KB) | `docs/spec/sources.md` | S1–S22 anchors are referenced by `[S*]` links throughout SPEC. Must move together or every link breaks. |
| `examples/*.json` (12 files) | `tests/fixtures/contracts/` | Synthetic contract examples. They become real fixtures — `examples/README.md` is explicit they are not production seed. |
| `examples/README.md` | Folded into the fixtures README | |

### Drop — superseded, nothing to preserve

| File | Why it can go |
|---|---|
| `README.md` | Handoff-package orientation ("give the agent AGENT_PROMPT.md and this directory"). The repo README replaces it. |
| `AGENT_PROMPT.md` | A kickoff prompt for the implementing agent. Discharged — the work it commissioned is in `docs/adr/` and the implementation plan. |
| `CHANGELOG.md` | Records the v0.1→v0.2 architecture change. The decision it documents is now ADR-0001; its "preserved unchanged" claims are captured by `SHA256SUMS.original`. Worth quoting the v0.2 rationale into ADR-0001 before dropping. |
| `HANDOFF_CHECKS.json` | 14 package-validation checks on the handoff artifacts. Scope is `handoff_artifacts_only` — it validates the *package*, not the application. Its useful content (232/166 counts, `source_sha256`, and the honest `application_implemented: false` disclaimers) belongs in the relocated manifest. |
| `tools/validate_handoff.py` | Validates the handoff package's internal consistency. Dies with the package. **Do not** mistake it for application tests — `AGENT_PROMPT.md` warns explicitly against that confusion. |

## Converting `SPEC.md`

77KB and 1,022 lines is too much for one file, which is the verbosity complaint. It splits
cleanly along its own section boundaries:

```text
docs/spec/
├── README.md                   § 0, 1    intent, boundaries, release scope
├── domain-model.md             § 3, 4, 6 identity, predicate registry, temporal semantics
├── evidence-and-acceptance.md  § 5, 8    claims, interpretation, decisions, process contracts
├── derivation.md               § 7       derivation vs projection  ← reconcile with ADR-0009
├── storage-and-projection.md   § 9, 10   write path, PG storage, Neo4j projection (+ the old
│                                         POSTGRES_PROJECTION.md merged in)
├── seed-and-grounding.md       § 11      seed inventory, coverage ledger
├── ingestion-and-agents.md     § 12      bindings, Dagster, MCP (+ the old file merged in)
├── api-and-ui.md               § 13      API surface, eight views  ← extend with ADR-0007
├── operations.md               § 14, 15, 16  OTEL, security, layout, commands
├── acceptance.md               § 17, 18  acceptance tests, implementation order  ← narrow per ADR-0004
└── sources.md                  § 19 + SOURCES.md   S1–S22 anchors
```

**The conversion is not a copy.** The handoff predates eight ADRs, and leaving both would create
two documents disagreeing about P0. Each split file must fold in its deltas:

| Section | Delta to apply |
|---|---|
| § 1, 17, 18 | ADR-0004 — protocol-thin P0, with the deferred items and their trigger conditions stated inline |
| § 3.4, 4 | ADR-0005 — ORG/SKOS/PROV-O alignment, identifier reservation |
| § 7 | ADR-0009 — declarative rule files, and the two unresolved objections |
| § 5.1, 12 | ADR-0008 — the response archive under `artifact_ref` |
| § 13 | ADR-0007 — the state panel and the two-revision screen |
| § 12.5 | Replaced outright by `docs/integration-discovery.md` — the sibling *was* inspected |
| § 2.2, 16 | ADR-0006 — deployment, once written |

## Sequencing — deletion is last and gated

1. **Finish the grounding run.** Every one of the 398 occurrences must carry a disposition in
   `docs/grounding/coverage-ledger-*.csv`. This discharges `INPUT_REVIEW.md`. *(in progress)*
2. **Relocate `input/`** to `seed/federal/source/`. Copy, do not move. Re-run
   `shasum -a 256` and diff against `SHA256SUMS` — **every hash must match**. Commit the proof.
3. **Split and convert `SPEC.md`** into `docs/spec/`, folding in the ADR deltas. Verify every
   `[S*]` source anchor and every internal `§` cross-reference still resolves.
4. **Migrate `examples/`** to `tests/fixtures/contracts/` and confirm each JSON still parses.
5. **Quote forward** the `CHANGELOG.md` v0.2 rationale into ADR-0001 and the honest
   `HANDOFF_CHECKS.json` disclaimers into the relocated manifest.
6. **Verify nothing references the old paths.** A repo-wide grep for `catalyst-spine-handoff`
   must come back empty except this file and historical ADR citations.
7. **Delete `catalyst-spine-handoff/`** — only after 1–6 pass, in a single commit that does
   nothing else, so the removal is trivially revertable.

Steps 3–6 are mechanical and can run in parallel. Step 2 gates everything. Step 7 gates on all.

## What is deliberately lost

Worth naming, so it is a choice rather than an accident:

- **The handoff as a reproducible package.** `HANDOFF_CHECKS.json` + `SHA256SUMS` +
  `validate_handoff.py` together prove the delivered package was internally consistent. After
  migration that property is gone — the repo's own tests replace it. Acceptable: the package was a
  delivery mechanism, and it has delivered.
- **The v0.1 Neo4j-authoritative design.** Only described in `CHANGELOG.md` as the superseded
  prior. ADR-0001's alternatives section already records why it was rejected, which is the part
  worth keeping.
- **Byte-exact `SPEC.md`.** After splitting and folding in deltas, there is no single file
  matching hash `3ab47ce3…`. Mitigated by git history — provided `git init` and the first commit
  happen **before** the conversion, which is a reason not to delay initializing the repo.
