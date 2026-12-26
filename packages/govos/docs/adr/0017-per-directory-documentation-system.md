---
adr: 17
title: "Per-directory documentation, driven by a declared registry"
aliases:
  - "ADR-0017"
status: Accepted
date: 2026-10-07
tags:
  - adr
  - documentation
  - repository
related:
  - "[[0012-layer-vocabulary]]"
  - "[[0013-congress-wtf-v0-dagster-ingestion]]"
---

# ADR-0017 — Per-directory documentation, driven by a declared registry

**Related:** [[0012-layer-vocabulary|ADR-0012]] (declared-not-derived), [[0013-congress-wtf-v0-dagster-ingestion|ADR-0013]] §5 (a drifted contract shows up as a diff)

## Context

The repository had two documents describing itself — the root `README.md` and `docs/STATUS.md` —
and sixteen ADRs describing decisions. Nothing described a directory. A reader landing in
`infrastructure/db/models/` had the module docstrings, which are excellent on individual tables and
silent on the invariants spanning them, and nothing else.

Owner direction: each main folder denotes a component or subcomponent system; some warrant a
`README.md` and/or an `ARCHITECTURE.md`.

The risk is not writing them. It is that they rot. This repository already carries the worked
example, recorded in ADR-0012 §"Consequences": `catalyst-data`'s `PROJECTION_LAYERS.md` "names five
assets no registered code location produces, and gives three-segment prefixes where the code emits
four", and four of its documents disagreed with each other *and* with the code. ADR-0012's
conclusion was "docs must be generated, not hand-maintained" — which is right for a table of
machine facts and wrong for an explanation of why a boundary exists. Prose cannot be generated;
it can only be **checked**.

## Decision

### 1. Every directory is classified, in one declared registry

`docs/components.toml` records, for every directory in the repository, whether it is a component,
and which documents it owes:

- `docs = ["README"]` — what it is, how to use it, what it depends on, what it deliberately does
  not do.
- `docs = ["README", "ARCHITECTURE"]` — also the internal structure and the reasoning. Reserved
  for directories where the **shape is the design** and a reader who only had the code would have
  to re-derive it.
- `docs = []` — not a component. **Requires a `why`**, so "no docs" reads as a decision rather
  than an omission.

**Declared, not derived.** A rule like "every directory with an `__init__.py` is a component"
would classify `migrations/versions/` and miss `k8s/base/`. ADR-0012 §3 records the cost of the
derived form directly: upstream computed an asset's group segment by splitting its name, which
diverged from the declared value for two of three domains and propagated into two documents and
the only test that encoded it. "A declared segment is one line; a derived one is a silent drift
generator."

**Forgetting fails.** A directory with no entry fails the gate, and an entry for a directory that
no longer exists fails it too. This is the same property the mutability lists in
`packages/catalyst-spine/src/catalyst_spine/infrastructure/db/models/__init__.py` hold for tables,
and for the same reason: a new thing nobody classified must not default to the permissive answer.

### 2. The gate checks what a machine can be certain about, and nothing else

`packages/catalyst-spine/tests/test_documentation_system.py`:

1. Classification completeness, both directions.
2. Every declared document exists and is not a placeholder — a `README.md` containing a title and
   a TODO marker is **worse** than no README, because it answers "is this documented?" with yes.
3. **No document names a file that does not exist.**

It does **not** judge prose. A check that tried would be either trivially satisfied or permanently
red, and a documentation gate that is permanently red is a documentation gate that gets deleted.

### 3. An intentional reference to an absent path is declared

A document may legitimately name a path in order to say it is **not** there — `k8s/README.md` says
"There is no `k8s/kustomization.yaml`, deliberately", and that sentence is load-bearing. Such
references are declared per component as `absent_refs`, and checked in **both** directions: the day
the file appears, the sentence denying it fails a test.

That bidirectionality is what makes it a guard rather than a loophole. An allowlist checked one way
would let the escape hatch quietly become the thing it was protecting against.

## Consequences

**The gate found real rot on its first run**, and then five broken references in the documents
written against it minutes earlier — relative paths that resolved against the wrong directory.
Every one would have been invisible to review.

**A grounding pass is part of writing these, not optional.** Twenty-nine documents were written
from a reading of the code and then checked claim by claim against it: **205 corrections**, of
which the recurring class was the most instructive. Docs asserted that a rule was *enforced* when
nothing enforced it. Three of those were traced to real gate defects and fixed — the k8s
cluster-purity grep omitted the one cluster-only CRD group this repository actually uses, the same
grep never checked secret references at all despite two documents claiming it did, and `make check`
built one of three kustomizations while three separate comments claimed it built all of them.

So the documentation audit **found code defects**, which is the strongest argument for this ADR:
writing down what the system guarantees is how you discover that it does not.

**The honest limit, stated because the gate's own description once overstated it.** The reference
check covers only the declared `README.md` and `ARCHITECTURE.md` files — 29 of the repository's 57
Markdown documents. The ADRs, `docs/STATUS.md` and `SESSION_STATUS.md` are **not** covered, and
some of them do name paths that no longer resolve. Extending coverage is tracked work, not a
property this ADR may claim.

### The recurring failure mode, written down so it is not rediscovered a fourth time

**A guard that matches the vocabulary of the thing it forbids will fire on the documentation of its
own rule.** Three instances, all in one sitting:

| Guard | Fired on |
| --- | --- |
| The storage-prohibition grep (ADR-0015 §10) | the prose explaining the storage prohibition |
| The file-reference check | a document correctly stating that a path does not exist |
| The placeholder check | a document saying that a README containing a TODO marker is worse than none |

The fix is always to match the **structure** of a real violation — a usage rather than a mention, a
line-start marker rather than any occurrence, a declared exception checked in both directions.
Never an exemption list: that is where such a guard goes to die.

## Alternatives considered

**Generate the documents.** ADR-0012's own conclusion, and right for a table of machine facts. But
what is worth writing here is *why a boundary exists*, which no generator can produce. Rejected for
prose; the registry itself is the generated-adjacent part, and the gate is what keeps the prose
honest.

**One large architecture document at the repository root.** Fewer files, one place to look.
Rejected: it is the shape that rots fastest, because nothing ties any paragraph of it to the code
it describes, so no change to the code can ever invalidate it visibly. Co-location means a
directory's document is in the diff that changes the directory.

**Docstrings only, no documents.** Tempting, and the module docstrings here are genuinely good.
Rejected because a docstring cannot hold an invariant that spans a directory — "the exclusion
constraint lives on exactly one table and here is why" belongs to the directory, not to any file in
it. The two are complementary: docstrings explain a module, `ARCHITECTURE.md` explains the shape.

**No gate; rely on review.** Rejected on the evidence in this repository's own history. Review did
not catch the broken references in documents written minutes earlier, and would not have caught the
claim that a rule was enforced when it was not — because checking that requires tracing the claim
to a gate line, which is exactly the work the reviewer is trusting the author to have done.
