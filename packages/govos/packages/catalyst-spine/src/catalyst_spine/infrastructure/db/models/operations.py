"""Commands, the change feed, and projection operations — SPEC §10.1's last two groups.

`command_receipts`, `domain_events`, `projection_checkpoints`.

The two groups are separate tables for a reason POSTGRES_PROJECTION.md §1 states as an
invariant: "Physical projection work cannot create institutional domain events or feed
itself back into ingestion." A projector retry is not a domain change. Sharing a table
would make that distinction a column value, and a column value is something a bug can
set wrongly.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from catalyst_spine.domain.enums import CommitState, GraphVisibility
from catalyst_spine.infrastructure.db.base import Base, JsonObject
from catalyst_spine.infrastructure.db.constraints import enum_check


class CommandReceipt(Base):
    """The durable, immutable result of a command. SPEC §9.1, §9.3.

    Idempotency is the whole point, and it has a precise three-way behaviour:

    - same key + same canonical payload → return THE ORIGINAL receipt, byte-identical
    - same key + different payload      → 409 Conflict
    - replay                            → checks its receipt BEFORE an obsolete
                                          revision precondition

    "This receipt is stable across retries; do not recompute a different response
    because graph lag changed." Hence `response` is stored JSONB rather than rebuilt:
    a rebuilt response would reflect today's projection state, and SPEC §9.3 says a
    projection timeout "never changes a committed command into a failed mutation."

    `graph_visibility` has exactly one admissible value, `not_guaranteed`. It is a
    column rather than a constant because it appears in the receipt body, and because a
    future value should require a migration and a conversation.
    """

    __tablename__ = "command_receipts"

    dataset_id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_epoch: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    command_id: Mapped[str] = mapped_column(Text, primary_key=True)

    #: The canonical payload hash. SPEC §9.1: "Reusing a key with a different payload
    #: returns 409 Conflict" — this column is how that is detected rather than guessed.
    payload_hash: Mapped[str] = mapped_column(Text, nullable=False)

    #: SPEC §9.1: "Validate authenticated identity rather than trusting an arbitrary
    #: `actor_id` field." Stored as what the authentication established, not as submitted.
    actor_id: Mapped[str] = mapped_column(Text, nullable=False)

    commit_state: Mapped[str] = mapped_column(Text, nullable=False)
    committed_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    graph_visibility: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=GraphVisibility.NOT_GUARANTEED.value
    )

    #: The immutable response body, returned verbatim on replay.
    response: Mapped[JsonObject] = mapped_column(JSONB, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # POSTGRES_PROJECTION.md §2: UNIQUE (dataset_id, dataset_epoch, command_id).
        # It is the primary key here, which is the same guarantee stated once.
        enum_check("command_receipts", "commit_state", CommitState),
        enum_check("command_receipts", "graph_visibility", GraphVisibility),
        CheckConstraint("payload_hash ~ '^[0-9a-f]{64}$'", name="payload_hash_is_lowercase_sha256"),
        # A committed command has a revision; a no-op does not allocate one. SPEC §9.2
        # step 5: "Allocate the next dataset revision **for an actual authoritative
        # mutation**." An idempotent seed replay must not burn a revision.
        CheckConstraint(
            f"""
            (commit_state = '{CommitState.COMMITTED.value}' AND committed_revision IS NOT NULL)
            OR (commit_state = '{CommitState.NO_OP.value}' AND committed_revision IS NULL)
            """,
            name="committed_implies_revision",
        ),
        Index("ix_command_receipts_created_at", "dataset_id", "created_at"),
    )


class DomainEvent(Base):
    """The public change feed. SPEC §9.4. Written in the SAME transaction as the change.

    Ordered by `(dataset_epoch, revision, event_index)` — a composite, not a single
    sequence, because "do not compare revisions from unrelated epochs as though they
    were a single timeline" (POSTGRES_PROJECTION.md §2) applies to the feed too.

    "The graph worker may coalesce several pending revisions into a complete
    latest-state snapshot; notification/event consumers **must not skip intervening
    domain events**." So this table retains every committed change even when the
    projector jumps over several, and the projector's own progress lives in
    `projection_checkpoints` where it cannot be mistaken for one.

    ADR-0014 names this as the THIRD of three event kinds and the only one the spine
    writes. The others — a source's asserted action, and an iron-layer representation
    DIFFERENCE — belong to `InstitutionalAction` and to `congress-wtf` respectively. The
    `spine.` prefix CHECK is what keeps the namespaces from blurring, because "the
    roster changed" rendering as "the member left" is exactly what collapsing them did.
    """

    __tablename__ = "domain_events"

    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    dataset_epoch: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    event_index: Mapped[int] = mapped_column(Integer, nullable=False)

    event_type: Mapped[str] = mapped_column(Text, nullable=False)

    #: A CloudEvents-compatible envelope (SPEC §9.4). JSONB because the data payload
    #: differs per event type; the ORDERING keys are real columns because the feed's
    #: contract is its order.
    envelope: Mapped[JsonObject] = mapped_column(JSONB, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "dataset_id",
            "dataset_epoch",
            "revision",
            "event_index",
            name="uq_domain_events_feed_order",
        ),
        # SPEC §9.4's event types are all `spine.<noun>.<verb>.v<N>`. Checked so an
        # ingestion-layer or iron-layer name cannot be written into the spine's feed —
        # ADR-0014 keeps the three event kinds in separate namespaces on purpose.
        CheckConstraint(
            "event_type ~ '^spine\\.[a-z_]+\\.[a-z_]+\\.v[0-9]+$'",
            name="event_type_is_a_versioned_spine_event",
        ),
        CheckConstraint("revision >= 1", name="an_event_belongs_to_a_real_revision"),
        CheckConstraint("event_index >= 0", name="event_index_non_negative"),
        Index("ix_domain_events_feed", "dataset_id", "dataset_epoch", "revision", "event_index"),
    )


class ProjectionCheckpoint(Base):
    """Projector progress and attempt diagnostics. MUTABLE, and deliberately separate.

    SPEC §10.1 lists "projector status/checkpoints and attempt diagnostics, **separate
    from domain state**" as its own record group, and POSTGRES_PROJECTION.md §1 explains
    the cost of merging them: "Operational projection checkpoints do not increment the
    authoritative revision, trigger research, or re-enqueue themselves."

    `applied_revision` is what Neo4j HAS. `dataset_state.revision` is what PostgreSQL
    OWNS. SPEC §6.3: "Neither is an institutional effective date. A
    saved-but-not-yet-projected update is pending graph visibility, not a pending
    institutional action."
    """

    __tablename__ = "projection_checkpoints"

    dataset_id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset_epoch: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)

    applied_revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    graph_digest: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset_state.dataset_id"],
            name="fk_projection_checkpoints_dataset",
        ),
        CheckConstraint("applied_revision >= 0", name="applied_revision_non_negative"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
    )
