# grounding

The seed's evidence. All 398 source occurrences in the institutional charts — 232 nodes and 166
relations — dispositioned against retrieved authorities, so that no claim reaches the spine on the
strength of a diagram.

**These are proposals, not an accepted seed.** `REVIEW.md` opens with "PROPOSALS AWAITING YOUR
DECISION. Nothing in this document is accepted", and its own closing item says the ledger "is
complete as a **coverage** artifact; it is not a seed". Nothing here is read by any code: the spine
has no loader for these ledgers, so every property below is a property of the *record*, not a gate.

| Path | What it holds |
| --- | --- |
| `REVIEW.md` | The reconciliation: all 398 occurrences organised by disposition and decision class rather than by chart, plus 48 audit findings. Per-occurrence detail lives in the CSVs, not here. |
| `coverage-ledger-nodes.csv` | 232 node occurrences and their dispositions. |
| `coverage-ledger-relations.csv` | 166 relation occurrences and their dispositions. |
| `proposals/` | Eight per-chart seed proposals plus `proposals/cross-chart-identity.json`. |
| `authorities/` | Eight retrieved authority snapshots plus `authorities/MANIFEST.json`. |

## Why a ledger rather than a seed file

Three properties that a seed file alone cannot give:

**Coverage is exact and auditable.** Checked, not asserted: every `occurrence_id` in
`catalyst-spine-handoff/input/source-nodes.csv` and
`catalyst-spine-handoff/input/source-relations.csv` appears exactly once in the matching ledger —
232 and 166, nothing missing and nothing invented — and no row has an empty disposition. So "we
considered this and decided X" is distinguishable from "nobody looked"; the failure this prevents
is a smaller published graph presented as complete.

**Deferral is not deletion.** Occurrences outside the current publication scope keep their
dispositions and evidence; the `mvp_scope` and `scope_note` columns record them as deferred — 292
`mvp`, 15 `mvp_partial`, 91 `phase_2` under [ADR-0011](../adr/0011-mvp-entity-scope.md) — never
silently dropped.

**Unresolved stays inspectable and unpublished.** 13 occurrences, all of them relations, are
dispositioned `unresolved`, each carrying an `open_question`. The original claim here was that
these are occurrences whose *authority* was never retrieved; that is not what the rows say. All 13
carry one to four evidence records, and the stated blocker is more often a modelling gap than an
evidence gap — §5 names a missing SPEC §4 predicate for the scope-nesting, oversight,
presidential-authority and court-creation groups, while unretrieved instruments are the blocker for
the judicial-review and reorganization-authority groups. Either way the occurrence is recorded
rather than minted. "Unpublished" is the meaning of the disposition, not an enforced exclusion.

## The disposition that paid for itself

15 relation occurrences dispositioned `split` into `LEADS; MEMBER_OF`, each yielding exactly two
assertions, carry `mvp_scope=mvp_partial`: the `LEADS` half publishes, the Cabinet `MEMBER_OF` half
defers, and the occurrence never re-opens. A single retained edge would have forced an
all-or-nothing choice — that is the argument for dispositioning at the claim level rather than the
arrow level.

It is the argument, not a finished mechanism. Of the 39 relation splits, 9 yield fewer than two
assertions (finding A3-F04), and §4.8 records a CRITICAL defect in the node splits: a `split` row
carries one `proposed_canonical_id`, so a loader keyed on that field re-collapses the split. Only 3
of 10 node splits correctly leave it null.

## Authorities are snapshots, not links

`authorities/` holds eight retrieved files, each with a sha256 in the manifest and a single
`retrieved_at` of 2026-10-05T20:48:57Z, because a URL is not an immutable snapshot. Their own dating
is weaker than that implies: `as_of` is null for five of the eight, and for
`authorities/govman/GOVMAN-2025-12-31.xml` it is an edition identifier rather than a verification
date.

Four of the eight come from three federal publishers (the Federal Register registry; the Government
Manual, kept as both XML and the original ZIP; and OPM PLUM). The other four are
community-maintained files from the unitedstates project — §7 is explicit that this is not a
government publication — and they back 2 of the 1,141 evidence records.

**Not every citation is a snapshot.** 409 of the 1,141 evidence records in `proposals/` carry
authority `web`: a live URL plus an `observed_on` date, with no stored copy in `authorities/`. For
those, the link *is* the evidence. And 16 ledger rows have no federal citation at all — 15 cite the
chart source file itself through a machine-local path, and one has zero evidence records. All 16 are
`view_only`, so nothing is published from them — the disposition doing its job rather than a hole
in the coverage.

Observation, publication, update and effective dates are kept **separately** — collapsing them is
how a page's edit date becomes an institutional effective date. That is SPEC §5.1's requirement
(`catalyst-spine-handoff/SPEC.md`), and the spine implements three of the four as columns on
`evidence_records` in
`packages/catalyst-spine/src/catalyst_spine/infrastructure/db/models/claims.py` —
`retrieved_at`, `source_published_at`, `source_updated_at` — with effective dating carried on the
claim's temporal extent rather than on the evidence row. In this directory the separation is
thinner still: the manifest keeps `retrieved_at` and `as_of`, and the proposal evidence records
carry only `observed_on` (all of them 2026-10-05).

## Reading it

Start with `REVIEW.md`. Its own stated reading order is §3 "Accept in bulk" (279 of 398 occurrences
in mechanical classes) before §4 "Needs your decision" (119 occurrences in 17 decision classes,
ordered by consequence). §1b then supersedes part of that ordering: under ADR-0011, six of the 17
decision classes fall away as deferred, and §1b lists the eleven that remain in the order that
matters. Read §8 — what this does NOT establish — before quoting any of it.
