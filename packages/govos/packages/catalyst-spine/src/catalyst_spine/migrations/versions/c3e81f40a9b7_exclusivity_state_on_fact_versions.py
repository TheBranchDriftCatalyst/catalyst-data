"""exclusivity state on fact_versions

Revision ID: c3e81f40a9b7
Revises: b7c41e9a2d05
Create Date: 2026-10-08

WHETHER occupancy exclusivity was actually checked for a published fact, and by what.

Three-valued for the same reason `Freshness` is: **"published and silently unchecked" is
byte-indistinguishable from "published and verified"**, so the absence of a conflict has to be
separable from the absence of a check. Without this column the one honest thing the system can say
about an unverifiable exclusivity claim — nobody looked — has nowhere to live, and a reader takes
silence for assurance.

Two published-fact classes genuinely cannot be covered by the database, and NEITHER is refused
publication:

  - an unknown start: `published_tenures` CHECKs `NOT lower_inf(tenure)`, so the fact has no
    representable tenure row and the exclusion constraint never sees it;
  - an unsourced seat cardinality: against an unknown N a second occupant is neither permitted nor
    excessive, so there is no derivable conflict either.

Publishing both is the deliberate choice, because the occupancy IS known in each and withholding it
would make a filled office read as unknown. **Unknown is not vacant cuts both ways.**
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3e81f40a9b7"
down_revision: str | None = "b7c41e9a2d05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# FROZEN at this revision, never imported. A migration's DDL is fixed at the revision it describes
# and must not read a live Python value — the rule the baseline learned when it imported a
# mutability list and would have broken a fresh install at its last step.
_NOT_EVALUATED_AT_THIS_REVISION = "not_evaluated"
_STATES_AT_THIS_REVISION = (
    "enforced_by_database",
    "enforced_by_application",
    "not_evaluated",
)


def upgrade() -> None:
    # ── THIS MIGRATION REFUSES TO GUESS, and that is why it checks first ─────────────
    #
    # `fact_versions` is APPEND-ONLY by trigger: `spine_refuse_mutation` raises on UPDATE, so a
    # backfill is impossible by construction. And a backfill would be dishonest anyway — for a fact
    # published before this column existed there is NO WAY TO KNOW whether its exclusivity was
    # checked. Stamping `not_evaluated` on it would be a guess that reads as a finding; stamping
    # `enforced_by_database` would be a fabricated assurance.
    #
    # So: assert the table is empty and fail loudly otherwise. It is empty in practice because R1
    # publication has not shipped and nothing else writes this table. If that assumption is ever
    # false, an operator has to decide what those rows claim — which is exactly the conversation a
    # silent default would have skipped.
    existing = op.get_bind().execute(sa.text("SELECT count(*) FROM fact_versions")).scalar_one()
    if existing:
        raise RuntimeError(
            f"fact_versions already holds {existing} row(s), and this migration cannot honestly "
            f"assign them an exclusivity_state: the table is append-only so they cannot be "
            f"backfilled, and for a fact published before the column existed there is no way to "
            f"know whether its exclusivity was ever checked. Decide explicitly what those rows "
            f"claim before applying this revision."
        )

    op.add_column(
        "fact_versions",
        sa.Column(
            "exclusivity_state",
            sa.Text(),
            nullable=False,
            server_default=_NOT_EVALUATED_AT_THIS_REVISION,
        ),
    )
    op.add_column("fact_versions", sa.Column("exclusivity_note", sa.Text(), nullable=True))

    # The server default is `not_evaluated` ON PURPOSE. A writer that forgets to set the state
    # lands on the honest value rather than on an assurance — and the biconditional below then
    # forces it to say WHY, so forgetting produces an explanation rather than silence.
    op.create_check_constraint(
        "exclusivity_state_enum",
        "fact_versions",
        "exclusivity_state IN ("
        + ", ".join(f"'{state}'" for state in _STATES_AT_THIS_REVISION)
        + ")",
    )
    op.create_check_constraint(
        "an_unevaluated_exclusivity_states_why",
        "fact_versions",
        f"(exclusivity_state = '{_NOT_EVALUATED_AT_THIS_REVISION}')"
        " = (exclusivity_note IS NOT NULL)",
    )
    op.create_check_constraint(
        "an_exclusivity_note_is_not_empty",
        "fact_versions",
        "exclusivity_note IS NULL OR length(exclusivity_note) > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_fact_versions_an_exclusivity_note_is_not_empty", "fact_versions", type_="check"
    )
    op.drop_constraint(
        "ck_fact_versions_an_unevaluated_exclusivity_states_why", "fact_versions", type_="check"
    )
    op.drop_constraint("ck_fact_versions_exclusivity_state_enum", "fact_versions", type_="check")
    op.drop_column("fact_versions", "exclusivity_note")
    op.drop_column("fact_versions", "exclusivity_state")
