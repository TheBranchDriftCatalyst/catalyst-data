"""Version-controlled SQL rule artifacts and the loader that refuses to improvise.

ADR-0009's Verification outcome — engine decision, which this package is:

    "**Rule-file discipline stands; no engine ships in P0.** … Rules live in
    version-controlled `.sql` artifacts … loaded as text with **bound parameters
    only**, registered in a `rule_registry` table, with `rule_name`/`rule_version` as
    foreign keys on `derivations`. A CI check bans f-strings, `.format()`, and string
    concatenation anywhere in the rule-loading path — SPEC §17.3's security regression
    requires that no arbitrary-SQL path exist, and a rule loader is exactly where that
    discipline erodes."

Evaluation is IN-PROCESS, on the caller's connection, per Objection 2's resolution:
"derivation is in-process, on the same connection." Nothing here forks a process, opens
a connection, or manages a transaction.

THIS FILE IS NOT CEREMONIAL — exactly as `infrastructure/db/__init__.py` records for its
own directory. Without it this directory is an implicit NAMESPACE package, which resolves
fine from a source checkout and FAILS in the built wheel, so the API and projector
containers would start and then raise `ModuleNotFoundError` on their first derivation
while every local test passed. `make test-spine-isolated` installs the wheel into a
throwaway environment and is what catches it; that target found precisely this defect
once already.

The `artifacts/` subdirectory is DATA, not a package, and deliberately has no
`__init__.py`: it is addressed through `importlib.resources`, never imported. It is
carried into the wheel by `[tool.hatch.build.targets.wheel] packages =
["src/catalyst_spine"]`, which includes every file under the package rather than only
`.py` — a test asserts the directory is discoverable so a packaging change that dropped
it cannot pass silently.
"""

from __future__ import annotations

from catalyst_spine.infrastructure.rules.catalog import (
    ARTIFACT_DIRECTORY,
    RULE_ID_PATTERN,
    RULE_VERSION_PATTERN,
    SQL_SUFFIX,
    RuleArtifact,
    artifact_references,
    artifacts_root,
    declared_parameters,
    locate,
    reference_of,
)
from catalyst_spine.infrastructure.rules.errors import (
    ArtifactDigestMismatch,
    InvalidRuleReference,
    RuleNotActive,
    RuleParameterMismatch,
    RuleRefused,
    UnknownRuleArtifact,
    UnregisteredRule,
)
from catalyst_spine.infrastructure.rules.loader import load, read, run

__all__ = [
    "ARTIFACT_DIRECTORY",
    "RULE_ID_PATTERN",
    "RULE_VERSION_PATTERN",
    "SQL_SUFFIX",
    "ArtifactDigestMismatch",
    "InvalidRuleReference",
    "RuleArtifact",
    "RuleNotActive",
    "RuleParameterMismatch",
    "RuleRefused",
    "UnknownRuleArtifact",
    "UnregisteredRule",
    "artifact_references",
    "artifacts_root",
    "declared_parameters",
    "load",
    "locate",
    "read",
    "reference_of",
    "run",
]
