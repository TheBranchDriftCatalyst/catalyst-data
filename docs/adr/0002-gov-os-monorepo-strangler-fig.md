---
adr: 2
title: "`gov-os` monorepo; strangler-fig the congress domain out of `catalyst-data`"
aliases:
  - "ADR-0002"
status: Accepted
date: 2026-10-05
tags:
  - adr
  - repository
related:
  - "../integration-discovery.md"
---

# ADR-0002 — `gov-os` monorepo; strangler-fig the congress domain out of `catalyst-data`

**Related:** [`../integration-discovery.md`](../integration-discovery.md)

## Context

A sibling repository, `../catalyst-data`, already contains a Dagster medallion platform with
a working Congress.gov acquisition layer, a shared extraction/IO library, and a "platinum"
knowledge-graph package that resolves canonical entities and dual-writes PostgreSQL + Neo4j.
The handoff assumed this repository was uninspected and probably minimal. It is not.

It is, however, **cold**: the last functional commit to `packages/congress-data` was
2026-05-20 and to `packages/knowledge-graph` 2026-05-19. Everything since is infrastructure
churn, and the deployed stack has been scaled to zero since 2026-08-12.

The decisive finding (recorded in full in `integration-discovery.md`) is that `catalyst-data`
is not an early iteration of the spine. It is an **extraction plane** — it finds entities in
text and merges them by surface-name similarity. It has no institutional identity, no seats,
no bitemporality, no evidence/decision separation, and no acceptance policy. Its
`CanonicalEntity.canonical_id` is a bare `uuid4()`, and its entity resolution falls back to
substring matching, which the spine's hard invariants forbid outright.

The owner's direction is explicit: a clean initial implementation in `gov-os`, with **no
baggage carried over unknowingly**, strangler-figging the congress domain out of
`catalyst-data` over time.

## Decision

**1. `gov-os` is a monorepo with a `packages/` layout**, mirroring `catalyst-data`'s own
proven structure:

```text
gov-os/
├── README.md
├── docs/{adr,integration-discovery.md,source-grounding.md,operations.md}
├── catalyst-spine-handoff/   # the normative handoff, byte-for-byte unchanged
├── k8s/{base,local,talos00}  # see ADR-0006
└── packages/
    ├── catalyst-spine/       # the spine: FastAPI + projector + web UI
    └── congress-wtf/         # later — see sequencing below
```

The spine and its first real source will co-evolve while the ingestion contract is unstable;
one repo, one task runner, and one CI pipeline keeps that honest. `congress-wtf` becomes a
sibling package rather than a separate repository.

**2. Nothing crosses from `catalyst-data` without a recorded disposition.** Every upstream
interface carries an explicit `adopt | adapt | reimplement | reject | defer | supersede`
verdict with a reason, in `docs/integration-discovery.md`. **An interface absent from that
ledger is not cleared for adoption.** This is the mechanism that delivers "no baggage kept
unknowingly" — the ledger is the audit, and it mirrors the discipline `SPEC.md` §11.2
already demands of the source-chart inventory.

**3. No dependency on `catalyst-data` or `catalyst-llm` in P0.** No `../` relative import, no
path dependency, no required sibling checkout. In particular `catalyst-contracts-core` is
**not** adopted for P0: its path dependency is exactly the coupling `AGENT_PROMPT.md`
forbids, and three of its seven exports are dispositioned `reject`.

**4. Sequencing — discovery now, extraction later.**

| Step | Work | Depends on |
|---|---|---|
| 1 | Spine standalone against synthetic fixtures. `catalyst-data` stays cold and untouched. | nothing |
| 2 | Freeze the seam: ingestion batch envelope (§12.3) + `ConfigurationSnapshot` (§12.2), exercised by fixtures only. | step 1 |
| 3 | `congress-wtf` greenfield in `packages/`, carrying over only `adapt`-dispositioned material. | step 2 |
| 4 | Cut over. `congress-data` and the legislative part of `knowledge-graph` are retired upstream. | step 3 |
| 5 | Reassess `media-ingest` / `open-leaks` — adopt the seam or stay an independent extraction graph. | step 4 |

> **Amended by ADR-0013.** `congress-wtf` v0 — Dagster ingestion triggers plus **stone capture
> only** — now runs **in parallel with step 1** rather than waiting for step 3, because stone
> capture needs no spine and senate.gov bucket state is lost every day it is not captured. The
> seam gate above still applies to everything from bronze onward; steps 2–5 are unchanged.

## Consequences

**The rewrite is real, not a move.** `congress-wtf` is written fresh against the frozen seam.
The upstream API client, the 16 Congress.gov domain models, the retry/rate-limit conventions,
the watermark discipline, and the partition key schemes are *references* — valuable ones,
representing real knowledge of Congress.gov's response shapes — but they are reimplemented
with the evidence fields they currently lack (`source_version`, `content_sha256`,
`retrieved_at`) and the completeness verdict §12.3 requires.

**Upstream keeps working, untouched.** `catalyst-data` is not modified, migrated, or broken by
any of this. Its extraction graph stays its own. Retirement happens at step 4, after a
working replacement exists — which is the whole point of a strangler fig.

**The ledger must be maintained.** When something new is needed from upstream, it gets a row
and a verdict first. Adding an undocumented import is the specific failure mode this ADR
exists to prevent.

**Re-verification is mandatory before step 3.** The inspected packages will be 5+ months
stale by then and upstream HEAD may have moved.

## Alternatives considered

**Build the spine inside `catalyst-data`.** Reuses CI, k8s, Tilt, and the existing Dagster
deployment. Rejected: it inherits a parked repo's state and couples a greenfield
correctness-critical component to a cold codebase whose core abstractions
(`CanonicalEntity`, substring resolution, asset-level graph writes) the spine must actively
reject. Co-locating them would make "no baggage unknowingly" nearly impossible to enforce.

**Separate repositories per workspace convention** (`gov-os` = spine only, `congress-wtf`
standalone). More consistent with the one-repo-per-project norm and the `catalyst_repo.yaml`
pattern. Rejected for now because it forces a versioned shared contract package across repo
boundaries from day one — the exact problem `catalyst-contracts-core` exists to solve, and
the exact coupling that made it awkward. Revisit once the seam is frozen and stable; the
`packages/` layout makes extraction to separate repos straightforward later.

**Fork `catalyst-data` and delete.** Rejected: inherits the full git history, dependency
graph, and `.beads` state of a repo whose architecture is being deliberately superseded, and
makes it ambiguous which decisions were made fresh versus inherited by accident.
