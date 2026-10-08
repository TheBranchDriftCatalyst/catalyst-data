# Architecture Decision Records

Why anything in this repository is the way it is. **Read these rather than re-deriving them**
— several record alternatives that look obviously right and are not, with the evidence that
settled them.

## Reading order

Start with the four that constrain everything else:

| ADR | Decision |
| --- | --- |
| `0001-postgres-authority-neo4j-projection.md` | PostgreSQL is authoritative; Neo4j is a disposable one-way projection. |
| `0004-domain-full-protocol-thin-p0.md` | Full spec fidelity on the domain model; deliberately thin on distributed-systems protocol, where each thin item names its seam. |
| `0009-datalog-derivation-layer.md` | Derivation is declarative and version-controlled. No engine ships in P0: rules are parameterised SQL artifacts, in-process. |
| `0016-seat-identity-and-cardinality.md` | Every office is *placed*; collective bodies use cardinality rather than numbered seats. |

Then by area:

- **Storage and semantics** — `0003-dedicated-spine-neo4j.md`, `0005-standards-aligned-semantic-layer.md`
- **Domain scope** — `0010-proceedings-are-cross-institutional.md`, `0011-mvp-entity-scope.md`, `0014-event-kinds-and-person-activity.md`, `0019-congressional-activity-vocabulary.md`
- **Ingestion** — `0008-source-archive-cdc.md`, `0012-layer-vocabulary.md`, `0013-congress-wtf-v0-dagster-ingestion.md`
- **Interface** — `0007-spine-as-view-layer.md`, `0015-modular-frontend-architecture.md`
- **Repository and deployment** — `0002-gov-os-monorepo-strangler-fig.md`, `0006-deployment-k8s-argocd.md`
- **The repository's own documentation** — `0017-per-directory-documentation-system.md`
- **Scope** — `0018-scope-expansion-in-concentric-circles.md`

## Conventions

**Amendments are made in place and kept visible.** ADR-0016 is the worked example: a dated
amendment and two numbered corrections, kept *as corrections* because the shape of a mistake is
worth more than a clean rule. When a decision changes, say what the ADR used to claim, why it was
wrong, and what replaces it — do not silently rewrite it.

**A retracted argument stays recorded.** ADR-0009 keeps an argument it later found false, under
the heading "One argument deliberately NOT made", because it is superficially convincing and would
otherwise be re-derived.

**Verification outcomes are separate from the original reasoning.** Where an ADR's premises were
checked against primary sources afterwards, the findings are appended rather than folded in, so a
reader can see which claims were asserted and which were tested. Three ADRs carry such a section
today — `0005-standards-aligned-semantic-layer.md`, `0008-source-archive-cdc.md`,
`0009-datalog-derivation-layer.md` — each after its Consequences and before its Alternatives. The
reasoning above it is left standing, annotated with pointers into the findings, not rewritten to
match them.

**None of the three conventions above is machine-checked.** They are held by hand. The only automated
check touching this directory is the documentation-system gate in
`packages/catalyst-spine/tests/test_documentation_system.py`, which verifies that a declared
README exists, is not a placeholder, and names no file that does not exist. It never opens the
ADRs themselves, and nothing verifies that this index lists every ADR in the directory. The gate
cites ADR-0017 three times as the authority for the component-and-README convention it enforces;
that record was written after the gate, and is the last entry listed above.
