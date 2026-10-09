# rules

Derivation rules as version-controlled SQL artifacts, loaded with bound parameters only.

| File | Role |
| --- | --- |
| `loader.py` | `read`, `load`, `run`. Resolve, verify against the registry, execute with bound parameters. |
| `catalog.py` | Finding, reading, digesting and introspecting the packaged artifacts. `artifact_references()` discovers rules by listing the artifacts directory rather than from a hand-written list, so a new file cannot arrive unnoticed. |
| `errors.py` | Six distinct refusal types. |
| `artifacts/` | The `.sql` files themselves. |

**Two of the three entry points are now on the shipping path; `run` is not.**

| Entry point | Who calls it in production |
| --- | --- |
| `read` | `packages/catalyst-spine/src/catalyst_spine/infrastructure/db/migrate.py`'s `register_packaged_rules`, from `spine migrate postgres` — it digests each packaged artifact to register it. |
| `load` | `packages/catalyst-spine/src/catalyst_spine/application/publication.py`'s `_certify_rule`, before any `derivations` row cites a rule version. |
| `run` | NOBODY. Only `packages/catalyst-spine/tests/test_rule_artifacts.py`. R1's artifact is a premise fetch that takes the eligible set as a parameter, and publication computes eligibility inside the planner — see that module's docstring. |

So a registered `rule_version` on a derivation means: the file was present, its bytes still
hash to the digest reviewed at registration, and the version is active. It does NOT mean the
SQL produced the derivation — the Python reducer did, and the artifact's own header is blunt
that `rule_version` "certifies PREMISE SELECTION ONLY".

```mermaid
flowchart TD
  L["load: verify against rule_registry, needs a connection"] -->|"calls"| R["read: resolve and digest, no database"]
  L -->|"verified artifact"| X["run: execute on the caller's connection"]
  R -.-> E1["InvalidRuleReference"]
  R -.-> E2["UnknownRuleArtifact"]
  L -.-> E3["UnregisteredRule"]
  L -.-> E4["ArtifactDigestMismatch"]
  L -.-> E5["RuleNotActive"]
  X -.-> E6["RuleParameterMismatch"]
```

## No engine ships, and that is a decision with two reasons

The first is availability. Upstream shipped no artifact for this platform; a Homebrew bottle
exists and works, but a Homebrew keg is an out-of-band system prerequisite rather than a
pinnable dependency, and the candidate's IO types are `file`, `stdin`, `stdout` and `sqlite` —
no PostgreSQL connector. Availability alone was not decisive: ADR-0009 names the conjunction
as the disqualifier — "out-of-process plus out-of-band install" — and says so explicitly:
"Not one decisive flaw."

The second has two halves worth keeping apart. **MVCC** rules out the obvious workaround: a
rule's inputs include rows appended by the same uncommitted transaction, so "evaluate outside,
revalidate under the lock" has nothing outside the transaction to evaluate against. ADR-0009
then concedes that an out-of-process engine *could* legally run inside the transaction — what
actually rules it out is **operational**. Forking a subprocess while holding
`SELECT … FOR UPDATE` on `dataset_state` would convert a fork failure, an out-of-memory kill,
or a hang into a held lock on the most critical path in the system, halting every
authoritative write. That lock is real: the command boundary takes it.

The ADR's resolution is that evaluation is **in-process, on the caller's connection**. `run()`
implements its half — it takes the caller's `Connection`, executes on it, and never opens a
connection, begins a transaction, commits, or forks.

## Three refusals from `load`, deliberately distinct — of six in the package

`load` refuses three ways: the rule is not registered for this dataset, the artifact on disk
does not match the registered digest, or the version is registered but not active. Three
operational problems with three fixes — register it, revert or re-register the file, activate
the version — which one shared error would send to the same place. Diagnosing the first as a
typo is the mistake the type distinction prevents: the file was found on disk, so the missing
thing is the registration, not the name.

`load` also propagates the two refusals `read` raises before any lookup — a malformed
reference and a well-formed reference with no packaged file — and `run` raises a sixth for a
parameter-set mismatch. A parametrized test asserts each of the six derives from `RuleRefused`
and from `CommandRefused`.

All are non-retryable, mechanically rather than aspirationally: `is_retryable` returns false
for anything that is not a `DBAPIError` carrying a retryable SQLSTATE, and `CommandRefused` is
a plain `Exception`. A validation error does not become true on the second attempt.

## What actually carries the safety here

The **digest check** and the **exact-parameter-set assertion**. The AST scan that bans string
building is a tripwire, not a guarantee: it cannot see every way to construct a string — one
built in another package, a method reached through `getattr`, anything assembled at runtime
from data. A naive version flagged the loader's own filename construction, and an earlier
version that checked `eval`/`exec`/`compile` on attribute access as well as on bare names
reported three false positives immediately, two of them legitimate `.compile()` calls:
`re.compile` for the reference patterns, and
`text(sql).compile().params`, which is the public API the loader is required to use instead of
a private attribute. An unlabelled partial guard reads as a complete one.

The database **never names a path**. `rule_registry` has no path or filename column — only
`dataset_id`, `rule_id`, `rule_version`, `artifact_digest`, `active`, `registered_at`,
`activated_at` and `note` — so a row can never direct a filesystem read. Its only power is to
refuse. On the loader's side, `catalog.locate` lists the package's own artifacts directory and
accepts an entry only when its decomposed name equals the requested rule id and version, so no
path is built from caller input at all and traversal is impossible rather than merely refused.
The `rule_id`/`rule_version` regexes in `read` are a naming-convention guard that produces a
specific refusal, which is what `errors.py` says about them in so many words.

## A trap recorded because it was measured

Bind-parameter extraction is a regex over the whole statement with **no notion of a SQL
comment**. A `--` comment that mentions a parameter name with its colon therefore *declares*
that parameter. A test pins that behaviour directly.

This cuts two ways, only one caught at runtime. A comment that declares a parameter nothing
uses leaves the declared set larger than what the caller supplies, and the
exact-parameter-set assertion refuses it — that is what happened on
`artifacts/r1_publication.v1.sql`'s first writing. The dangerous direction is the reverse:
with `:dataset_id` written in the header, **deleting the `WHERE` line that used it leaves the
declared set unchanged**, so `run` would execute an unfiltered statement without complaint.
That was measured, not theorised — the offline suite stayed green and only the integration
tests caught it.

What mostly closes it is a separate test, `test_no_parameter_is_declared_only_by_a_comment`,
which strips the `--` lines and asserts that the executable body declares the full set and the
comments declare nothing. It partitions by whole lines, so a trailing comment on the same line
as SQL still counts as body — a colon token there keeps the same hole open, and that partition
is not itself asserted against. Neither the runtime check nor the test is sufficient alone, so
an artifact's prose must name parameters without their colons, in header comments and
trailing ones alike.
