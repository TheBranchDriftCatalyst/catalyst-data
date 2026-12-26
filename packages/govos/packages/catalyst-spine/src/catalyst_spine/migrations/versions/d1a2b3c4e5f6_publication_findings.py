"""publication_findings — a durable home for what a publication pass concluded

Revision ID: d1a2b3c4e5f6
Revises: c3e81f40a9b7
Create Date: 2026-10-08

**This table exists because findings had nowhere to go, and the alternative was dropping them** —
which is the failure the planner was built to prevent, so building the planner without this table
would have been building half a guard.

`conflicts` was considered and does not fit. SPEC §5.5 scopes it to "incompatible claims kept with
their evidence" and `conflict_members` names ASSERTIONS — but an ambiguous decision set is an
incompatibility between DECISIONS, and an unevaluated exclusivity check is a gap rather than a
conflict at all. Widening `ConflictKind` to cover both would make "conflict" mean "anything a pass
noticed", which costs the word its meaning in the one place the project needs it precise.

MUTABLE, and a CURRENT-STATE PROJECTION: a pass recomputes the whole dataset, so a finding no
longer re-derived has been resolved and its row is removed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1a2b3c4e5f6"
down_revision: str | None = "c3e81f40a9b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The composite FK target. `(dataset_id, id)` is trivially unique because `id` is the primary
    # key, so this costs an index and buys the guarantee that a finding cannot name an assertion
    # from another dataset — the same trick `uq_review_decisions_id_assertion` already uses.
    #
    # Added rather than reusing the single-column form on purpose: `assertion_evidence` and
    # `published_tenures.publication_id` are both known cross-dataset leaks in this schema, and
    # SPEC §17.3 requires that demo and federal data cannot mix. There was no reason to add a third.
    op.create_unique_constraint("uq_assertions_dataset_id", "assertions", ["dataset_id", "id"])

    op.create_table(
        "publication_findings",
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("finding_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("assertion_id", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("first_seen_revision", sa.Integer(), nullable=False),
        sa.Column("last_seen_revision", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("dataset_id", "finding_id", name=op.f("pk_publication_findings")),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset_state.dataset_id"],
            name="fk_publication_findings_dataset",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "assertion_id"],
            ["assertions.dataset_id", "assertions.id"],
            name="fk_publication_findings_assertion",
        ),
        # A finding with no text is a row that says something was found and not what. The whole
        # point of the queue is that a reviewer can act on an entry without re-running the pass.
        sa.CheckConstraint(
            "length(detail) > 0",
            name=op.f("ck_publication_findings_a_finding_states_what_it_found"),
        ),
        sa.CheckConstraint(
            "first_seen_revision >= 1",
            name=op.f("ck_publication_findings_first_seen_is_a_real_revision"),
        ),
        # `first_seen_revision` is what makes the queue actionable rather than merely present: a
        # finding outstanding for two hundred revisions is a different problem from one raised by
        # the command just run. This CHECK keeps the pair coherent, so "how long has this been
        # here" is always answerable.
        sa.CheckConstraint(
            "last_seen_revision >= first_seen_revision",
            name=op.f("ck_publication_findings_last_seen_is_not_before_first_seen"),
        ),
    )
    # Read by age within kind, which is how a reviewer actually approaches a queue.
    op.create_index(
        "ix_publication_findings_queue",
        "publication_findings",
        ["dataset_id", "kind", "first_seen_revision"],
        unique=False,
    )
    op.create_index(
        "ix_publication_findings_assertion",
        "publication_findings",
        ["dataset_id", "assertion_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_publication_findings_assertion", table_name="publication_findings")
    op.drop_index("ix_publication_findings_queue", table_name="publication_findings")
    op.drop_table("publication_findings")
    op.drop_constraint("uq_assertions_dataset_id", "assertions", type_="unique")
