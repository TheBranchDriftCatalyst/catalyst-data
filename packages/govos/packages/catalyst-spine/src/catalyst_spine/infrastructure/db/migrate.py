"""Programmatic Alembic access, so `spine migrate postgres` works in a container.

The `alembic` CLI reads `alembic.ini`, which sits beside the package and is therefore
absent from the installed wheel. Building the `Config` in code — with
`script_location` resolved from `__file__` — is what makes the same command work from
a source checkout and from the image the Dockerfile builds.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, text

from catalyst_spine.infrastructure.db.engine import EnginePurpose, create_spine_engine
from catalyst_spine.infrastructure.rules import catalog, loader
from catalyst_spine.infrastructure.rules.errors import (
    DIGEST_MISMATCH,
    RULE_NOT_ACTIVE,
    ArtifactDigestMismatch,
    RuleNotActive,
)
from catalyst_spine.settings import settings

#: `.../catalyst_spine/migrations`, inside the package and therefore inside the wheel.
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def alembic_config(url: str | None = None) -> Config:
    """Build the config. `url` overrides `settings`, for tests against a throwaway database.

    The override exists because SPEC §17.3 requires integration tests against a REAL
    PostgreSQL, and those must not be able to migrate a developer's actual database by
    inheriting its DSN from the environment. Passing the URL explicitly makes the target
    visible at the call site instead of implicit in process state.
    """
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", url or settings.postgres_dsn)
    return config


def upgrade(revision: str = "head", url: str | None = None) -> None:
    command.upgrade(alembic_config(url), revision)


def current_revision(url: str | None = None) -> str | None:
    """The revision the database is actually at, or None if unmigrated.

    Read with a real connection rather than from a file, because the question "is this
    database up to date" is about the database. A `/health/ready` probe that answered it
    from the filesystem would report ready against an empty database.
    """
    engine = create_spine_engine(EnginePurpose.MIGRATION, url)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def head_revision() -> str | None:
    """The newest revision the code carries. No database connection."""
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def heads() -> tuple[str, ...]:
    """ALL heads. More than one means the revision graph has branched.

    Branching is why this exists as a separate call: `alembic upgrade head` fails
    outright on multiple heads, so a branch created by two concurrent migrations would
    break `make migrate` for everyone. A test asserts there is exactly one.
    """
    return tuple(ScriptDirectory.from_config(alembic_config()).get_heads())


def initialise_dataset(dataset_id: str, url: str | None = None) -> tuple[str, bool]:
    """Ensure the dataset's `dataset_state` row exists. Returns `(epoch, minted)`.

    **Nothing created this row before, and that made every command fail on a freshly
    migrated database** (gov_os-6uc). `execute()` opens with `SELECT ... FOR UPDATE` on
    `dataset_state` and raises when the row is absent, so a clean install could not accept a
    single command — and the error told the operator the row "is created by `spine migrate
    postgres`", which was not true of any code. Two defects: a missing bootstrap step, and
    guidance that sent people to a command that would not fix it. This makes the message true
    rather than rewriting it.

    # WHY HERE AND NOT IN A MIGRATION

    A migration's DDL is frozen at the revision it describes and must not depend on a value a
    later edit can change — the rule this package learned the hard way when the baseline
    imported a live Python list and would have broken a fresh install at its last step. The
    dataset id is **runtime configuration**, so a migration inserting it would produce
    different data per environment while claiming to be the same revision. It belongs in the
    command that wraps the migration.

    # CREATE IF ABSENT, NEVER MODIFY

    Minting the epoch is the act that declares a NEW LINEAGE: POSTGRES_PROJECTION.md §2 says a
    fresh database gets a new epoch and that revisions from unrelated epochs must not be
    compared as one timeline. So this is `ON CONFLICT DO NOTHING` — on a restored backup the
    row already exists and keeps **its own** epoch. Modifying it would silently fuse two
    lineages, which is worse than any error: every receipt and projection marker written under
    the old epoch would start being compared against revisions from the new one.

    The insert and the read are one statement, so two concurrent callers cannot both mint.
    `RETURNING` fires only for the inserting transaction, which is exactly how `minted` is
    known rather than guessed.
    """
    engine = create_spine_engine(EnginePurpose.MIGRATION, url)
    try:
        with engine.begin() as connection:
            inserted = connection.execute(
                text(
                    "INSERT INTO dataset_state (dataset_id, dataset_epoch)"
                    " VALUES (:dataset_id, :epoch)"
                    " ON CONFLICT (dataset_id) DO NOTHING"
                    " RETURNING dataset_epoch"
                ),
                {"dataset_id": dataset_id, "epoch": str(uuid4())},
            ).scalar_one_or_none()
            if inserted is not None:
                return str(inserted), True
            existing = connection.execute(
                text("SELECT dataset_epoch FROM dataset_state WHERE dataset_id = :dataset_id"),
                {"dataset_id": dataset_id},
            ).scalar_one()
            return str(existing), False
    finally:
        engine.dispose()


# ──────────────────────────────────────────────────────────────────────────────
# Rule registration — ADR-0009's `rule_registry`, filled from the packaged bytes
# ──────────────────────────────────────────────────────────────────────────────

#: The note every bootstrap registration carries. `a_registration_states_its_note`
#: requires a non-empty one, and SPEC §3.4 treats a registration as a reviewed act — so
#: the note has to say what the review actually was, which here is the code review of the
#: artifact file itself rather than an operator's decision at deploy time.
BOOTSTRAP_REGISTRATION_NOTE: Final = (
    "registered by `spine migrate postgres` from the packaged artifact's own bytes. "
    "The reviewed act is the merge of the .sql file: this bootstrap has no discretion — "
    "it can register only the artifacts the deployed image carries, under the digest of "
    "those exact bytes, and it refuses rather than updating a digest that has moved. "
    "Changing WHICH version is active is a different act and is not done here "
    "(SPEC §3.4's reviewed configuration command, gov_os-svz)."
)

_REGISTER_RULE: Final = """
INSERT INTO rule_registry (dataset_id, rule_id, rule_version, artifact_digest, active,
    activated_at, note)
VALUES (:dataset_id, :rule_id, :rule_version, :artifact_digest, true, now(), :note)
ON CONFLICT (dataset_id, rule_id, rule_version) DO NOTHING
RETURNING rule_id
"""

_READ_REGISTRATION: Final = """
SELECT artifact_digest, active
  FROM rule_registry
 WHERE dataset_id = :dataset_id
   AND rule_id = :rule_id
   AND rule_version = :rule_version
"""


class RuleRegistrationRefused(RuntimeError):
    """The packaged artifacts cannot be registered as they stand.

    A bootstrap that shrugged this off would leave a deployment whose publications fail on
    `fk_derivations_cites_a_registered_rule` — or, worse, one whose derivations cite a
    `rule_version` whose file has since changed. Both are refusals here, where the operator
    is watching, rather than later inside a command.
    """


@dataclass(frozen=True, slots=True)
class RuleRegistration:
    """What happened to one `(rule_id, rule_version)` during the bootstrap."""

    rule_id: str
    rule_version: str
    artifact_digest: str
    #: True when THIS call inserted the row. False when it was already there with the same
    #: digest, active. Reported rather than collapsed, because "registered now" against a
    #: database you believed was already deployed means the registry did not come with it.
    registered: bool


def register_packaged_rules(
    connection: Connection, dataset_id: str
) -> tuple[RuleRegistration, ...]:
    """Register every packaged `.sql` rule artifact for one dataset. ADR-0009.

    # WHY HERE AND NOT IN A MIGRATION — the same reason as `initialise_dataset`

    `rule_registry`'s primary key is `(dataset_id, rule_id, rule_version)` and `dataset_id`
    is RUNTIME CONFIGURATION, so a migration inserting these rows would write different data
    per environment while claiming to be one revision. The digest is worse still: it is
    derived from the bytes of a file in the wheel, which is exactly the "live Python value"
    a migration must never import (the rule this package learned from the baseline, and
    which `c3e81f40a9b7` restates). A migration freezing a digest literal would also go
    stale the moment the artifact was corrected, with no way to notice.

    So registration lives beside `initialise_dataset`, in the command that wraps the
    migration. `spine migrate postgres` is already the documented bootstrap and is already
    safe in a container start-up path.

    # CREATE IF ABSENT, NEVER MODIFY — and refuse rather than reconcile

    `ON CONFLICT DO NOTHING`, then READ BACK AND CHECK. Three outcomes:

      * absent          → registered, active, with the digest of the shipped bytes;
      * present, agrees → nothing written, reported as already registered;
      * present, differs or inactive → REFUSED.

    The third is the whole point. `artifact_digest` is frozen by
    `trg_rule_registry_identity_immutable`, so "fix it up" is not available even if it were
    desirable — and it is not: `rules/errors.py::DIGEST_MISMATCH` records why. "Re-register
    the new text under a NEW rule_version rather than updating the digest: rule_registry
    freezes (dataset_id, rule_id, rule_version, artifact_digest, registered_at) precisely so
    this check cannot be edited away." A bootstrap that silently tolerated the divergence
    would hand `loader.load` a registry row certifying SQL nobody approved, and the
    publication path would then refuse every command with no operator ever having been told
    the deployed artifact had moved.

    An INACTIVE existing row is refused for the mirror-image reason: deactivation is a
    deliberate act (SPEC §7.2 — "registration is not activation"), and a bootstrap that
    re-activated it on the next deploy would quietly undo a review.
    """
    references = sorted(catalog.artifact_references())
    if not references:
        raise RuleRegistrationRefused(
            "no rule artifacts are packaged, so nothing can be registered and every "
            "publication would fail on fk_derivations_cites_a_registered_rule. This is a "
            "BUILD defect — `artifacts/*.sql` is missing from the installed package — not a "
            "database problem. Guarding it here keeps a wheel built without its artifacts "
            "from migrating cleanly and failing at the first command."
        )

    by_rule: dict[str, list[str]] = {}
    for rule_id, rule_version in references:
        by_rule.setdefault(rule_id, []).append(rule_version)
    ambiguous = sorted(rule_id for rule_id, versions in by_rule.items() if len(versions) > 1)
    if ambiguous:
        raise RuleRegistrationRefused(
            f"the package ships more than one version of {ambiguous!r}, and this bootstrap "
            f"has no way to decide which one is ACTIVE — `uq_rule_registry_one_active_per_rule` "
            f"permits exactly one. Choosing would be inventing a reviewed decision. "
            f"Activating a different version of an existing rule is SPEC §3.4's reviewed "
            f"configuration command (gov_os-svz); until that exists, ship one version per rule."
        )

    registrations: list[RuleRegistration] = []
    for rule_id, rule_version in references:
        artifact = loader.read(rule_id, rule_version)
        keys = {"dataset_id": dataset_id, "rule_id": rule_id, "rule_version": rule_version}
        inserted = connection.execute(
            text(_REGISTER_RULE),
            {**keys, "artifact_digest": artifact.digest, "note": BOOTSTRAP_REGISTRATION_NOTE},
        ).scalar_one_or_none()
        if inserted is None:
            stored_digest, active = connection.execute(text(_READ_REGISTRATION), keys).one()
            if stored_digest != artifact.digest:
                raise ArtifactDigestMismatch(
                    DIGEST_MISMATCH,
                    dataset_id,
                    rule_id,
                    rule_version,
                    str(stored_digest),
                    artifact.digest,
                )
            if not active:
                raise RuleNotActive(RULE_NOT_ACTIVE, dataset_id, rule_id, rule_version)
        registrations.append(
            RuleRegistration(
                rule_id=rule_id,
                rule_version=rule_version,
                artifact_digest=artifact.digest,
                registered=inserted is not None,
            )
        )
    return tuple(registrations)


def register_rules(dataset_id: str, url: str | None = None) -> tuple[RuleRegistration, ...]:
    """`register_packaged_rules` on its own connection and transaction, for the CLI.

    Separate from the connection-taking function for the same reason `initialise_dataset`
    is: the integration suite runs inside a transaction it rolls back, and a helper that
    opened its own engine could not be exercised there — so the tests would be checking a
    copy of this logic rather than this logic.
    """
    engine = create_spine_engine(EnginePurpose.MIGRATION, url)
    try:
        with engine.begin() as connection:
            return register_packaged_rules(connection, dataset_id)
    finally:
        engine.dispose()
