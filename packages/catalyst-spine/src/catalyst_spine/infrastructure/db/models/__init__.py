"""All ORM models, grouped as SPEC §10.1's logical record families.

Imported for their side effect of registering on `Base.metadata` — Alembic's
autogenerate and the schema tests both read that metadata, so a model module not
imported here is a table that silently does not exist.
"""

from __future__ import annotations

from catalyst_spine.infrastructure.db.base import Base
from catalyst_spine.infrastructure.db.models.claims import (
    Assertion,
    AssertionEvidence,
    Conflict,
    ConflictMember,
    EvidenceRecord,
    InterpretationRun,
    ReviewDecision,
)
from catalyst_spine.infrastructure.db.models.identity import (
    DatasetState,
    Entity,
    EntityAlias,
    ExternalIdentifier,
    Seat,
)
from catalyst_spine.infrastructure.db.models.meaning import (
    ConfigurationVersion,
    Derivation,
    DerivationPremise,
    FactVersion,
    PublishedFact,
    PublishedTenure,
)
from catalyst_spine.infrastructure.db.models.operations import (
    CommandReceipt,
    DomainEvent,
    ProjectionCheckpoint,
)

#: Tables whose CONTENT is append-only: UPDATE and DELETE are both refused.
#:
#: SPEC §10.1: "Keep evidence/assertion/decision/interpretation/publication content
#: append-only. Current pointers/state and operational checkpoints are mutable
#: projections." Plus `domain_events` and `command_receipts`, which SPEC §9.3 requires
#: to be stable across retries — "do not recompute a different response because graph
#: lag changed."
#:
#: Enforced by a DATABASE TRIGGER rather than by convention or by role grants. A trigger
#: is in force whichever role connects, and SPEC §15's three-role separation does not
#: exist yet: the `CatalystCNPGAppDB` claim exposes only `database` and `owner`
#: (ROADMAP Phase 5). Until it does, a trigger is the only enforcement that is actually
#: in force rather than planned.
APPEND_ONLY_TABLES: tuple[str, ...] = (
    "evidence_records",
    "assertions",
    "assertion_evidence",
    "interpretation_runs",
    "review_decisions",
    "fact_versions",
    "derivation_premises",
    "domain_events",
    "command_receipts",
)

#: `derivations` is a THIRD category, and the reason is a genuine tension in the spec.
#:
#: SPEC §7.4 requires derivations to be mutated: "**Invalidate** affected derivations
#: when their premises are retracted or superseded." So `eligible` must be writable —
#: a fully append-only table could not satisfy that.
#:
#: But §7.2 requires "an old graph edge can still be explained by its original immutable
#: PostgreSQL records", and a `fact_versions.explanation` snapshot references the
#: derivations that supported it. If a derivation's `rule_id` or `rule_version` could be
#: rewritten, an existing published explanation would silently come to cite a different
#: rule than the one that actually produced it — a corrupted audit trail that nothing
#: would report.
#:
#: So: a derivation's IDENTITY and RULE BINDING are immutable, its ELIGIBILITY is not,
#: and it is never deleted. Recomputation (§7.4: "recompute the domain fact set within
#: the PostgreSQL command transaction") appends new derivations and marks superseded
#: ones ineligible, which is why `derivation_premises` can stay strictly append-only.
DERIVATION_MUTABLE_COLUMNS: tuple[str, ...] = ("eligible",)

#: Tables that are mutable by design. Listed explicitly so a new table is a deliberate
#: choice in one list or another — a test asserts the three lists together cover every
#: table in the metadata, so "I forgot to decide" fails rather than defaulting to
#: mutable, which is the permissive direction.
MUTABLE_TABLES: tuple[str, ...] = (
    "dataset_state",
    "entities",
    "seats",
    "entity_aliases",
    "external_identifiers",
    "conflicts",
    "conflict_members",
    "configuration_versions",
    "published_facts",
    "published_tenures",
    "projection_checkpoints",
)

#: Append-only except for the columns named above.
PARTIALLY_IMMUTABLE_TABLES: tuple[str, ...] = ("derivations",)


__all__ = [
    "APPEND_ONLY_TABLES",
    "DERIVATION_MUTABLE_COLUMNS",
    "MUTABLE_TABLES",
    "PARTIALLY_IMMUTABLE_TABLES",
    "Assertion",
    "AssertionEvidence",
    "Base",
    "CommandReceipt",
    "ConfigurationVersion",
    "Conflict",
    "ConflictMember",
    "DatasetState",
    "Derivation",
    "DerivationPremise",
    "DomainEvent",
    "Entity",
    "EntityAlias",
    "EvidenceRecord",
    "ExternalIdentifier",
    "FactVersion",
    "InterpretationRun",
    "ProjectionCheckpoint",
    "PublishedFact",
    "PublishedTenure",
    "ReviewDecision",
    "Seat",
]
