---
title: "Architecture Decision Records"
aliases:
  - "ADR index"
---

# Architecture Decision Records

Why anything in this repository is the way it is. **Read these rather than re-deriving them**
— several record alternatives that look obviously right and are not, with the evidence that
settled them.

Twenty records, `0001`–`0020`. Each one opens with YAML frontmatter, which Obsidian renders
as properties and GitHub renders as a table, so the number, title, status, dates and
relationships are both human-readable and queryable.

## Frontmatter schema

Every ADR carries the same properties. A property is **present only when the document states
it** — there is no default, and nothing here is inferred.

| Property | Type | Always present | Meaning |
| --- | --- | --- | --- |
| `adr` | integer | yes | The record's number. Matches the filename's four-digit prefix. |
| `title` | string | yes | The H1 text after `ADR-NNNN — `, verbatim. |
| `aliases` | list | yes | `ADR-NNNN`, so `[[ADR-0016]]` resolves to this note. |
| `status` | `Accepted` or `Proposed` | yes | The whole vocabulary in use. No other value occurs. |
| `date` | `YYYY-MM-DD` | yes | The date the document's own `Date:` line carried. |
| `amended` | list of dates | no | Present only where the header records a dated amendment. |
| `corrected` | list of dates | no | Present only where the header records a dated correction. |
| `tags` | list | yes | `adr` plus one or more subject tags. Vocabulary below. |
| `related` | list | no | The `Related:` targets. Sibling ADRs as wikilinks; anything else as a plain string. |
| `extends` | list | no | Only ADR-0007, ADR-0010, ADR-0015 state one. |
| `refines` | list | no | Only ADR-0013. |
| `supersedes` | list | no | Only ADR-0009 and ADR-0012. |
| `deviates_from` | list | no | Only ADR-0004. |
| `required_by` | list | no | Only ADR-0001. |
| `resolves` | list | no | Only ADR-0016. |

**Only a sibling ADR becomes a wikilink.** `catalyst-spine-handoff/SPEC.md §13`, `SPEC §0, §3.3, §4`
and `../integration-discovery.md` are not notes in this folder, so they stay plain strings; a
wikilink to one of them would be a dead link in the graph. Every wikilink in these files
resolves to a file that exists in this directory.

**`related` is the graph; the typed keys are the document's own labels.** Where an ADR supersedes
or refines a *part* of another — ADR-0009's `defer_p1` disposition, ADR-0012's layer fragments,
ADR-0013's step sequencing — the typed key holds that phrasing as a string rather than a
wikilink, because "supersedes ADR-0005" would be a stronger claim than the document makes. In all
three cases the ADR is already in `related`, so the graph edge exists without the overclaim.

## Tag vocabulary

Eleven subject tags plus `adr` on everything. They are the areas this README already grouped the
records into, plus one tag per subject the remaining records decide on; no tag was invented for a
subject no ADR covers, and every tag below is in use.

| Tag | Derived from |
| --- | --- |
| `adr` | Every record. The handle for `FROM #adr` and for the tag pane. |
| `foundational` | The four this README names as constraining everything else. |
| `storage` | This README's "Storage and semantics" grouping. |
| `semantics` | The same grouping, plus ADR-0012's vocabulary-and-addressing subject. |
| `derivation` | ADR-0009's subject: declarative derivation. |
| `domain-model` | This README's "Domain scope" grouping, plus ADR-0004 and ADR-0016. |
| `ingestion` | This README's "Ingestion" grouping. |
| `interface` | This README's "Interface" grouping. |
| `repository` | This README's "Repository and deployment" grouping, repository half. |
| `deployment` | The same grouping, deployment half. |
| `documentation` | This README's "The repository's own documentation" grouping. |
| `scope` | This README's "Scope" grouping, plus ADR-0004 and ADR-0011. |

The tags live in each ADR's `tags` property, so the tag pane and a `tag:#ingestion` search are the
faceted entry points. They are deliberately not repeated as inline `#tags` in this file, which
would file the index under every tag it lists.

## Reading order

Start with the four that constrain everything else:

| ADR | Decision |
| --- | --- |
| [[0001-postgres-authority-neo4j-projection\|ADR-0001]] | PostgreSQL is authoritative; Neo4j is a disposable one-way projection. |
| [[0004-domain-full-protocol-thin-p0\|ADR-0004]] | Full spec fidelity on the domain model; deliberately thin on distributed-systems protocol, where each thin item names its seam. |
| [[0009-datalog-derivation-layer\|ADR-0009]] | Derivation is declarative and version-controlled. No engine ships in P0: rules are parameterised SQL artifacts, in-process. |
| [[0016-seat-identity-and-cardinality\|ADR-0016]] | Every office is *placed*; collective bodies use cardinality rather than numbered seats. |

## The index

Static, so this file stays useful without any plugin.

| ADR | Status | Date | Revisions | Title | Tags |
| --- | --- | --- | --- | --- | --- |
| [[0001-postgres-authority-neo4j-projection\|ADR-0001]] | Accepted | 2026-10-05 | — | PostgreSQL is authoritative; Neo4j is a pure projection | storage, foundational |
| [[0002-gov-os-monorepo-strangler-fig\|ADR-0002]] | Accepted | 2026-10-05 | — | `gov-os` monorepo; strangler-fig the congress domain out of `catalyst-data` | repository |
| [[0003-dedicated-spine-neo4j\|ADR-0003]] | Accepted | 2026-10-05 | — | The spine owns a dedicated Neo4j instance | storage |
| [[0004-domain-full-protocol-thin-p0\|ADR-0004]] | Accepted | 2026-10-05 | — | P0 is domain-full and protocol-thin | foundational, scope, domain-model |
| [[0005-standards-aligned-semantic-layer\|ADR-0005]] | Accepted | 2026-10-05 | — | Standards-aligned semantic layer, not a standards-based runtime | semantics |
| [[0006-deployment-k8s-argocd\|ADR-0006]] | Proposed | 2026-10-05 | — | Deployment: colocated `k8s/`, ArgoCD to talos-homelab, Tilt for development | deployment |
| [[0007-spine-as-view-layer\|ADR-0007]] | Accepted | 2026-10-05 | corrected 2026-10-08 | The spine is also the view layer: an institutional state explorer | interface |
| [[0008-source-archive-cdc\|ADR-0008]] | Accepted | 2026-10-05 | — | Source acquisition is change-data-capture over an immutable response archive | ingestion |
| [[0009-datalog-derivation-layer\|ADR-0009]] | Accepted | 2026-10-05 | — | Declarative Datalog-style derivation layer | foundational, derivation |
| [[0010-proceedings-are-cross-institutional\|ADR-0010]] | Proposed | 2026-10-05 | — | Proceedings are first-class and cross-institutional | domain-model |
| [[0011-mvp-entity-scope\|ADR-0011]] | Proposed | 2026-10-05 | amended 2026-10-08 | MVP entity scope: the main machinery first | domain-model, scope |
| [[0012-layer-vocabulary\|ADR-0012]] | Proposed | 2026-10-05 | — | Layer vocabulary, addressing, and the upstream mapping | ingestion, semantics |
| [[0013-congress-wtf-v0-dagster-ingestion\|ADR-0013]] | Proposed | 2026-10-05 | — | `congress-wtf` v0: Dagster runs the ingestion triggers, outside the spine's dependency set | ingestion |
| [[0014-event-kinds-and-person-activity\|ADR-0014]] | Proposed | 2026-10-05 | — | Three event kinds, and the Person-activity predicates | domain-model |
| [[0015-modular-frontend-architecture\|ADR-0015]] | Proposed | 2026-10-05 | — | A modular-monolith web UI: `packages/web` is the shell, each package owns `packages/<pkg>/web` | interface |
| [[0016-seat-identity-and-cardinality\|ADR-0016]] | Proposed | 2026-10-06 | amended 2026-10-07 | Seat identity: every office is PLACED, and collective bodies use cardinality | foundational, domain-model |
| [[0017-per-directory-documentation-system\|ADR-0017]] | Accepted | 2026-10-07 | — | Per-directory documentation, driven by a declared registry | documentation, repository |
| [[0018-scope-expansion-in-concentric-circles\|ADR-0018]] | Proposed | 2026-10-07 | amended 2026-10-07; corrected 2026-10-08 | Scope expansion in concentric circles, with gates between them | scope |
| [[0019-congressional-activity-vocabulary\|ADR-0019]] | Proposed | 2026-10-08 | — | The congressional activity vocabulary: a two-level position, and what a roll call refuses to support | domain-model |
| [[0020-the-support-ledger-is-authoritative\|ADR-0020]] | Accepted | 2026-10-08 | — | The support ledger is authoritative for support; the explanation is authoritative for a publication | derivation, interface |

### The same index, live

Dataview is a plugin. If it is installed the block below renders from the frontmatter and cannot
fall behind; if it is not, the table above is the index. Both are listed on purpose — the static
table is the one that survives being read on GitHub or in a plain editor.

```dataview
TABLE WITHOUT ID file.link AS ADR, status AS Status, date AS Date, title AS Title
FROM #adr
SORT adr ASC
```

Amended or corrected records only:

```dataview
TABLE WITHOUT ID file.link AS ADR, amended AS Amended, corrected AS Corrected
FROM #adr
WHERE amended OR corrected
SORT adr ASC
```

## Browse by area

- **storage** — [[0001-postgres-authority-neo4j-projection|ADR-0001]], [[0003-dedicated-spine-neo4j|ADR-0003]]
- **semantics** — [[0005-standards-aligned-semantic-layer|ADR-0005]], [[0012-layer-vocabulary|ADR-0012]]
- **derivation** — [[0009-datalog-derivation-layer|ADR-0009]], [[0020-the-support-ledger-is-authoritative|ADR-0020]]
- **domain-model** — [[0004-domain-full-protocol-thin-p0|ADR-0004]], [[0010-proceedings-are-cross-institutional|ADR-0010]], [[0011-mvp-entity-scope|ADR-0011]], [[0014-event-kinds-and-person-activity|ADR-0014]], [[0016-seat-identity-and-cardinality|ADR-0016]], [[0019-congressional-activity-vocabulary|ADR-0019]]
- **ingestion** — [[0008-source-archive-cdc|ADR-0008]], [[0012-layer-vocabulary|ADR-0012]], [[0013-congress-wtf-v0-dagster-ingestion|ADR-0013]]
- **interface** — [[0007-spine-as-view-layer|ADR-0007]], [[0015-modular-frontend-architecture|ADR-0015]], [[0020-the-support-ledger-is-authoritative|ADR-0020]]
- **repository** — [[0002-gov-os-monorepo-strangler-fig|ADR-0002]], [[0017-per-directory-documentation-system|ADR-0017]]
- **deployment** — [[0006-deployment-k8s-argocd|ADR-0006]]
- **documentation** — [[0017-per-directory-documentation-system|ADR-0017]]
- **scope** — [[0004-domain-full-protocol-thin-p0|ADR-0004]], [[0011-mvp-entity-scope|ADR-0011]], [[0018-scope-expansion-in-concentric-circles|ADR-0018]]
- **foundational** — [[0001-postgres-authority-neo4j-projection|ADR-0001]], [[0004-domain-full-protocol-thin-p0|ADR-0004]], [[0009-datalog-derivation-layer|ADR-0009]], [[0016-seat-identity-and-cardinality|ADR-0016]]

## Conventions

**The frontmatter owns the facts; the prose header owns the reasons.** `status`, `date`, `amended`
and `corrected` appear in the frontmatter and nowhere else, so there is one place to change them.
What stayed in prose under the H1 is what a property cannot hold: the sentence explaining *what* an
amendment changed, and the parenthetical gloss on a relationship — ADR-0018's
"ADR-0005 (identifiers — **and the reason one decision here cannot wait**)" is an argument, not a
link label, and it is kept verbatim with the link now live as a wikilink.

**Two things are duplicated on purpose, and here is what holds each in step.** The relationship set
appears both as frontmatter wikilinks and in the prose `Related:` line that carries the glosses;
the frontmatter is authoritative for the *set*, the prose for the *gloss*, and the invariant is
that the sibling ADRs named in the prose line are exactly those in `related`. In the three records
whose `Status:` line is a paragraph rather than a word — ADR-0005, ADR-0008, ADR-0009 — that
paragraph is kept whole, and the invariant is that `status` is its first word. Both invariants are
mechanical; neither is currently enforced by a test.

**Amendments are made in place and kept visible.** ADR-0016 is the worked example: a dated
amendment and two numbered corrections, kept *as corrections* because the shape of a mistake is
worth more than a clean rule. When a decision changes, say what the ADR used to claim, why it was
wrong, and what replaces it — do not silently rewrite it. A dated amendment or correction also
gets an `amended` or `corrected` entry in the frontmatter, which is what makes
"what changed since the first draft?" answerable without reading all twenty.

**A retracted argument stays recorded.** ADR-0009 keeps an argument it later found false, under
the heading "One argument deliberately NOT made", because it is superficially convincing and would
otherwise be re-derived.

**Verification outcomes are separate from the original reasoning.** Where an ADR's premises were
checked against primary sources afterwards, the findings are appended rather than folded in, so a
reader can see which claims were asserted and which were tested. Three ADRs carry such a section
today — [[0005-standards-aligned-semantic-layer|ADR-0005]], [[0008-source-archive-cdc|ADR-0008]],
[[0009-datalog-derivation-layer|ADR-0009]] — each after its Consequences and before its
Alternatives. The reasoning above it is left standing, annotated with pointers into the findings,
not rewritten to match them.

**Open work belongs in a bead, not in an ADR.** An ADR records a DECISION. A follow-up is not a
decision — it is work, and work buried in a document is work nobody does. An ADR may **name** a
follow-up and point at its bead id; it must not **be** the tracker. Anything already done says so,
with the commit or the `file:line` that proves it, rather than lingering as "still needed". The
worked examples are [[0016-seat-identity-and-cardinality|ADR-0016]] §2, which cites `gov_os-77f`
inline for the 24 unsourced seats, and
[[0019-congressional-activity-vocabulary|ADR-0019]]'s follow-up table, which is five one-line
entries each naming its bead. What stays in the ADR is the *reason* a follow-up is narrow or urgent, because that is
reasoning; what moves to the bead is the instruction.

**Most follow-up-shaped language in these records is not a work item.** A named revisit trigger
(ADR-0009's "Revisit triggers", ADR-0015 §4) is a *decision criterion* — it says what evidence would
reopen the question, and it is as much a decision as the choice it guards. A "Deferred, with
reasons" entry (ADR-0014) is likewise the decision: the deferral is the ruling, and the reason is
why. Neither becomes a bead merely for sounding like one. Only an instruction to build, fix,
correct, source or write something does.

**One convention is now machine-checked; the rest are held by hand.** The automated check touching
this directory is the documentation-system gate in
`packages/catalyst-spine/tests/test_documentation_system.py`. It verifies that a declared README
exists, is not a placeholder, and names no file that does not exist — and, since the ADRs began
navigating by `[[...]]` rather than by path, that **every wikilink in `docs/adr` resolves to a note
that exists** (`test_every_adr_wikilink_resolves`, which accepts either a filename stem or an
`ADR-NNNN` alias). That extractor skips code spans, which is the fourth time this repository has hit
ADR-0017's lesson that *a guard matching the vocabulary of the thing it forbids will fire on the
documentation of its own rule* — the sentence you are reading is exactly why.

Still unchecked, and held by hand: that this index lists every ADR in the directory, that the
frontmatter `adr` number matches the filename, and that the two duplications above have not drifted.
The gate does not open ADR bodies for the file-reference check either — that walks only the
`README`/`ARCHITECTURE` docs a registry entry declares. ADR-0017 is the record that created the
gate, and it is cited by the gate three times as the authority for the component-and-README
convention it enforces.
