"""The rule-artifact loader: `read`, `load`, `run`. ADR-0009.

THREE ENTRY POINTS, AND THE DIFFERENCE BETWEEN THE FIRST TWO IS THE WHOLE DESIGN.

`read()` needs no database. It resolves and digests a packaged artifact, so `seed
validate` can assert that every rule it will need is present and declares the parameters
the caller intends, on a checkout with nothing running.

`load()` adds the registry verification, which needs a connection. It is the only
function that answers "may this artifact be executed against this dataset", and it
answers it by comparing the bytes on disk against `rule_registry.artifact_digest`.

`run()` executes an artifact with BOUND PARAMETERS ONLY — ADR-0009: "loaded as text with
**bound parameters only**" — and refuses any parameter mapping whose names are not
exactly the artifact's own declared set.

WHERE EVALUATION HAPPENS, AND WHY THERE IS NO ENGINE HERE
----------------------------------------------------------
ADR-0009's Verification outcome: "**Rule-file discipline stands; no engine ships in
P0.**" Its Objection 2 says why, and the reason is not the one originally recorded:

    "My claim that an external engine must perform a forbidden file write is **false**
    … The actual constraint is **MVCC**. §9.2 step 4's inputs include rows appended by
    step 3 of the *same uncommitted transaction*. … What rules it out is
    **operational**: forking a subprocess while holding `SELECT … FOR UPDATE` on
    `dataset_state` converts a fork failure, OOM, or hang into a held lock on the most
    critical path in the system."
    — "**Resolution: derivation is in-process, on the same connection.**"

So `run()` takes the CALLER'S `Connection` and executes on it. It never opens a
connection, never begins or commits a transaction, and never forks. A rule evaluated
inside a §9.2 command therefore sees that command's own uncommitted rows, which is the
only way R1 can read assertions the same transaction just appended.

WHAT THE REGISTRY CAN AND CANNOT DO
-----------------------------------
No column of `rule_registry` holds a path. `read()` resolves `{rule_id}.{rule_version}`
inside the package's own `artifacts/` directory by enumerating it (see
`catalog.locate`), so a row's only power over the filesystem is to REFUSE a file the
loader already found. A compromised or mistaken registry row cannot make the loader read
something else.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy import Connection, CursorResult, text

from catalyst_spine.infrastructure.rules.catalog import (
    RULE_ID_PATTERN,
    RULE_VERSION_PATTERN,
    RuleArtifact,
    locate,
)
from catalyst_spine.infrastructure.rules.errors import (
    DIGEST_MISMATCH,
    INVALID_REFERENCE,
    PARAMETER_MISMATCH,
    RULE_NOT_ACTIVE,
    UNREGISTERED_RULE,
    ArtifactDigestMismatch,
    InvalidRuleReference,
    RuleNotActive,
    RuleParameterMismatch,
    UnregisteredRule,
)

#: The registry lookup. A CONSTANT, with the three key columns bound — the loader's own
#: SQL is held to the rule it enforces on artifacts.
#:
#: `dataset_id` is in the key because `rule_registry`'s primary key is
#: `(dataset_id, rule_id, rule_version)`. A lookup that omitted it would let a rule
#: activated in the demo dataset authorise a derivation in the federal one, which SPEC
#: §17.3's Isolation row forbids in two words: "Demo/federal PG and graph data cannot
#: mix".
REGISTRY_LOOKUP: Final = """
    SELECT artifact_digest, active
      FROM rule_registry
     WHERE dataset_id = :dataset_id
       AND rule_id = :rule_id
       AND rule_version = :rule_version
"""


def read(rule_id: str, rule_version: str) -> RuleArtifact:
    """Resolve and digest a packaged artifact. NO DATABASE.

    The well-formedness check runs BEFORE anything looks at the filesystem, so a
    malformed reference produces `InvalidRuleReference` rather than the generic "no such
    artifact" — a caller bug and a missing file are different problems.

    `fullmatch`, not `match`. `re.match(r"^[a-z][a-z0-9_]*$", "r1_publication\\n")` IS a
    match, because `$` in Python's `re` also matches immediately before a trailing
    newline; the anchors in the pattern are therefore not sufficient on their own.
    Verified by execution rather than assumed, and pinned by a test.
    """
    if RULE_ID_PATTERN.fullmatch(rule_id) is None:
        raise InvalidRuleReference(INVALID_REFERENCE, rule_id, rule_version)
    if RULE_VERSION_PATTERN.fullmatch(rule_version) is None:
        raise InvalidRuleReference(INVALID_REFERENCE, rule_id, rule_version)
    entry = locate(rule_id, rule_version)
    return RuleArtifact(rule_id=rule_id, rule_version=rule_version, source=entry.read_bytes())


def load(
    connection: Connection,
    dataset_id: str,
    rule_id: str,
    rule_version: str,
) -> RuleArtifact:
    """`read()`, then verify against `rule_registry`. Three distinct refusals.

    The order is registration, then digest, then activation, and it is the order of
    increasing specificity: there is no digest to compare without a row, and activating
    a version whose artifact no longer matches what was reviewed would be the wrong fix
    to offer an operator.

    ALL THREE ARE `CommandRefused`-CLASS AND NONE IS RETRIED. SPEC §9.2: "ordinary
    validation/conflict errors are not transient retries." None of them becomes true on
    a second attempt.

    `derivations.rule_id`/`rule_version` are a composite foreign key onto this table, so
    a derivation citing a rule that was never registered is refused by PostgreSQL even
    if a caller bypasses this function. The two guards answer different questions: the
    FK asks "does this rule exist", this function asks "is the FILE still the one that
    was reviewed".
    """
    artifact = read(rule_id, rule_version)
    row = connection.execute(
        text(REGISTRY_LOOKUP),
        {"dataset_id": dataset_id, "rule_id": rule_id, "rule_version": rule_version},
    ).one_or_none()

    if row is None:
        raise UnregisteredRule(UNREGISTERED_RULE, dataset_id, rule_id, rule_version)

    registered_digest, active = row
    if registered_digest != artifact.digest:
        raise ArtifactDigestMismatch(
            DIGEST_MISMATCH,
            dataset_id,
            rule_id,
            rule_version,
            registered_digest,
            artifact.digest,
        )
    if not active:
        raise RuleNotActive(RULE_NOT_ACTIVE, dataset_id, rule_id, rule_version)
    return artifact


def run(
    connection: Connection,
    artifact: RuleArtifact,
    parameters: Mapping[str, Any],
) -> CursorResult[Any]:
    """Execute an artifact on the CALLER'S connection, with bound parameters only.

    The supplied names must EXACTLY equal the artifact's declared set. Both directions
    are refusals, and the asymmetry in why is the point:

      * a MISSING name would also be caught by SQLAlchemy, loudly;
      * an UNEXPECTED name would not. SQLAlchemy silently ignores an extra entry in the
        parameter mapping, so an artifact that lost its `AND a.dataset_id = :dataset_id`
        line would still execute — unfiltered, across every dataset, returning a
        plausible-looking answer. A finding silently not reported is indistinguishable
        from a clean result, and here so is a query that answered a wider question than
        it was asked.

    The equality is also what turns a typo in the artifact into a failing test rather
    than a silent change of meaning: `:datset_id` leaves `dataset_id` unexpected and
    `datset_id` missing, and `:dataset_id::text` leaves `dataset_id` unexpected because
    SQLAlchemy does not treat a token followed by a colon as a parameter at all.

    No transaction management here. ADR-0009 Objection 2's resolution is "derivation is
    in-process, on the same connection"; beginning or committing anything would take
    that decision away from the §9.2 command boundary that owns it.
    """
    declared = artifact.parameters
    supplied = frozenset(parameters)
    missing = declared - supplied
    unexpected = supplied - declared
    if missing or unexpected:
        raise RuleParameterMismatch(
            PARAMETER_MISMATCH,
            artifact.rule_id,
            artifact.rule_version,
            tuple(sorted(missing)),
            tuple(sorted(unexpected)),
        )
    return connection.execute(text(artifact.sql), dict(parameters))
