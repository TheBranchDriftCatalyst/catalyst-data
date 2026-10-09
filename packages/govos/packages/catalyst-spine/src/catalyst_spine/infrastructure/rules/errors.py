"""Refusals raised by the rule-artifact loader. ADR-0009, SPEC §9.2.

Every type here derives from `domain.commands.CommandRefused`, which carries one
operational contract — SPEC §9.2:

    "Retry serialization/deadlock failures with the same command identity; ordinary
    validation/conflict errors are not transient retries."

`application.command_boundary.execute_with_retry` honours that by SQLSTATE and by type:
"A `CommandRefused` is never retried. It propagates on the first attempt, because a
validation error or a 409 does not become true on the second try." None of the failures
below becomes true on a second attempt — an unregistered rule stays unregistered, an
edited file stays edited — so retrying any of them is a loop.

THERE ARE THREE DISTINCT TYPES FOR WHAT `load()` CAN REFUSE, AND THAT IS THE POINT.
"never registered", "the file on disk no longer matches what was reviewed" and
"registered but not activated" are three different operational problems with three
different fixes — register it, revert or re-register the file, activate the version. A
single `RuleUnavailable` would force an operator to parse prose to tell them apart, and
would let a digest mismatch (which may mean someone edited a reviewed artifact) be
handled by the same `except` clause as a typo in a rule name.

WHY NO MESSAGE HERE IS FORMATTED, AND WHY THE DETAIL LIVES IN `args`
--------------------------------------------------------------------
ADR-0009's Verification outcome requires "a CI check [that] bans f-strings,
`.format()`, and string concatenation anywhere in the rule-loading path — SPEC §17.3's
security regression requires that no arbitrary-SQL path exist, and a rule loader is
exactly where that discipline erodes."

`tests/test_rule_artifacts.py` implements that scan over this whole package with NO
EXEMPTIONS — not even for a `raise`. The alternatives were worse. A per-file exemption
list rots the moment a file is renamed. A syntactic carve-out for expressions inside a
`raise` statement is defensible (control flow proves such a value cannot be bound to a
name and reach `text()`) but it is one more rule the scan can get subtly wrong while
still reporting success, and a guard that passes while checking nothing is this
project's named worst failure mode.

So this package constructs no strings at all. An exception's variable detail is passed
as additional `args` beside a constant reason. That is a better record than an
interpolated sentence in two ways that matter here: the prose is byte-identical at every
occurrence and therefore greppable in a log, and the values arrive as attributes a caller
can branch on rather than as text a caller would have to re-parse.
"""

from __future__ import annotations

from typing import Final

from catalyst_spine.domain.commands import CommandRefused

#: The constant reasons. Each quotes the authority it enforces, because an operator
#: reading one of these in a log should not have to find the ADR to know what is wrong.
INVALID_REFERENCE: Final = (
    "a rule reference is not well formed. rule_id must match ^[a-z][a-z0-9_]*$ and "
    "rule_version must match ^v[0-9]+$. This is a NAMING-CONVENTION check, not the "
    "path-traversal defence — see `catalog.locate`, which never builds a path from "
    "caller input at all."
)
UNKNOWN_ARTIFACT: Final = (
    "no artifact with that rule_id and rule_version is packaged. The loader resolves "
    "only files it finds inside its own artifacts/ directory; no database column and no "
    "caller argument can name a file outside it (ADR-0009: rules live in "
    "version-controlled .sql artifacts)."
)
UNREGISTERED_RULE: Final = (
    "the artifact exists on disk but has no rule_registry row for this dataset. "
    "ADR-0009: rules are 'registered in a rule_registry table, with "
    "rule_name/rule_version as foreign keys on derivations' — an unregistered rule "
    "cannot certify a derivation, because `derivations.rule_id`/`rule_version` would "
    "cite a rule that never existed."
)
DIGEST_MISMATCH: Final = (
    "the artifact on disk does not match the artifact_digest registered for it. The "
    "file has been edited since it was reviewed and registered, or the wrong file is "
    "deployed. Either way the rule_version recorded on a derivation would certify SQL "
    "nobody approved. Re-register the new text under a NEW rule_version rather than "
    "updating the digest: rule_registry freezes (rule_id, rule_version, "
    "artifact_digest, registered_at) precisely so this check cannot be edited away."
)
RULE_NOT_ACTIVE: Final = (
    "the artifact is registered with a matching digest but the row is not active. "
    "SPEC §7.2: 'A changed ontology, policy, reducer, or graph mapping version is "
    "activated explicitly and produces a new authoritative revision when its published "
    "effect changes.' Registration is not activation."
)
PARAMETER_MISMATCH: Final = (
    "the supplied parameter names are not exactly the artifact's declared set. BOTH a "
    "missing and an unexpected name is a refusal: SQLAlchemy raises on a missing bind "
    "parameter but silently IGNORES an extra one, so an artifact that lost its "
    "`AND dataset_id = :dataset_id` filter would otherwise run unfiltered across every "
    "dataset and return a plausible answer (SPEC §17.3 Isolation: 'Demo/federal PG and "
    "graph data cannot mix')."
)


class RuleRefused(CommandRefused):
    """Base for every refusal from the rule-artifact loader.

    Exists so a caller can say `except RuleRefused` when it genuinely does not care
    which of the six it was — the command boundary's retry logic is such a caller — and
    so a new member cannot escape the never-retried classification by accident.
    """


class InvalidRuleReference(RuleRefused):
    """The rule_id or rule_version is not well formed. Refused before any lookup."""

    def __init__(self, reason: str, rule_id: str, rule_version: str) -> None:
        super().__init__(reason, rule_id, rule_version)
        self.rule_id = rule_id
        self.rule_version = rule_version


class UnknownRuleArtifact(RuleRefused):
    """Well formed, but no such file is packaged.

    DISTINCT from `InvalidRuleReference` on purpose. "You asked for something malformed"
    and "we have no such rule" send an operator to different places: the first is a bug
    in the caller, the second is a missing or misnamed artifact file.
    """

    def __init__(self, reason: str, rule_id: str, rule_version: str) -> None:
        super().__init__(reason, rule_id, rule_version)
        self.rule_id = rule_id
        self.rule_version = rule_version


class UnregisteredRule(RuleRefused):
    """No `rule_registry` row for (dataset_id, rule_id, rule_version)."""

    def __init__(self, reason: str, dataset_id: str, rule_id: str, rule_version: str) -> None:
        super().__init__(reason, dataset_id, rule_id, rule_version)
        self.dataset_id = dataset_id
        self.rule_id = rule_id
        self.rule_version = rule_version


class ArtifactDigestMismatch(RuleRefused):
    """The file on disk is not the file that was registered.

    Carries both digests, because "which one is wrong" is the operator's first question
    and a bare "digest mismatch" cannot answer it.
    """

    def __init__(
        self,
        reason: str,
        dataset_id: str,
        rule_id: str,
        rule_version: str,
        registered_digest: str,
        artifact_digest: str,
    ) -> None:
        super().__init__(
            reason, dataset_id, rule_id, rule_version, registered_digest, artifact_digest
        )
        self.dataset_id = dataset_id
        self.rule_id = rule_id
        self.rule_version = rule_version
        self.registered_digest = registered_digest
        self.artifact_digest = artifact_digest


class RuleNotActive(RuleRefused):
    """Registered, digest matches, but `active` is false."""

    def __init__(self, reason: str, dataset_id: str, rule_id: str, rule_version: str) -> None:
        super().__init__(reason, dataset_id, rule_id, rule_version)
        self.dataset_id = dataset_id
        self.rule_id = rule_id
        self.rule_version = rule_version


class RuleParameterMismatch(RuleRefused):
    """The supplied parameter names are not exactly the artifact's declared set."""

    def __init__(
        self,
        reason: str,
        rule_id: str,
        rule_version: str,
        missing: tuple[str, ...],
        unexpected: tuple[str, ...],
    ) -> None:
        super().__init__(reason, rule_id, rule_version, missing, unexpected)
        self.rule_id = rule_id
        self.rule_version = rule_version
        self.missing = missing
        self.unexpected = unexpected
