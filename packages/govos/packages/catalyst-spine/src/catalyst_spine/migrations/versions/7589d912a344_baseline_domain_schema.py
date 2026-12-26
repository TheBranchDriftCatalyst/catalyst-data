"""baseline domain schema

Revision ID: 7589d912a344
Revises:
Create Date: 2026-10-07 18:19:44.982954+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7589d912a344"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# ── FROZEN, and they must stay frozen ────────────────────────────────────────────
#
# These were originally IMPORTED from `catalyst_spine.infrastructure.db.models`, which
# made this migration's DDL depend on a live Python list. The next table added to
# `PARTIALLY_IMMUTABLE_TABLES` would have made the BASELINE try to create a trigger on a
# table the baseline does not create — so `spine migrate postgres` on a fresh database
# would fail at the last step, after twenty-one tables were already in place. Found while
# adding `rule_registry`; nothing in the test suite would have caught it, because every
# test runs the whole chain and the list happened to match at the one revision that
# existed.
#
# The same hazard `MAX_QUERYABLE_DATE_SQL` in `models/claims.py` already names: a
# migration's DDL is frozen at the moment it is generated, so it must not read a value a
# later edit can change without a migration. A migration describes the schema AT ITS OWN
# REVISION and may legitimately diverge from today's models — that is what later
# revisions are for.
#
# The live lists keep their job: `tests/test_models.py` asserts they classify every table
# in the metadata, which is a statement about the MODELS and belongs there.
_APPEND_ONLY_AT_THIS_REVISION: tuple[str, ...] = (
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
_PARTIALLY_IMMUTABLE_AT_THIS_REVISION: tuple[str, ...] = ("derivations",)


def upgrade() -> None:
    # btree_gist is REQUIRED before the exclusion constraint below, not optional.
    # `EXCLUDE USING gist (dataset_id WITH =, seat_id WITH =, tenure WITH &&)` mixes
    # equality on text with range overlap, and core GiST has no operator class for text
    # equality — only btree_gist supplies it. Without this the CREATE TABLE fails with
    # "data type text has no default operator class for access method gist".
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    # ── Append-only enforcement, in the DATABASE ─────────────────────────────────
    #
    # SPEC 10.1 requires evidence/assertion/decision/interpretation/publication content
    # to be append-only. A TRIGGER rather than role grants, because SPEC 15's three-role
    # separation (migration / application / projector) does not exist yet — the
    # CatalystCNPGAppDB claim exposes only `database` and `owner` (ROADMAP Phase 5). A
    # trigger is in force whichever role connects; a grant that has not been created is
    # enforcement that exists only in a document.
    #
    # ERRCODE 42501 (insufficient_privilege) rather than a bare RAISE, so the application
    # can tell "structurally forbidden" from a transient failure and must not retry it.
    # SPEC 9.2: "ordinary validation/conflict errors are not transient retries."
    op.execute(
        """
        CREATE OR REPLACE FUNCTION spine_refuse_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $fn$
        BEGIN
            RAISE EXCEPTION
                'append-only: % on %.% is refused',
                TG_OP, TG_TABLE_SCHEMA, TG_TABLE_NAME
            USING ERRCODE = '42501',
                  HINT = 'SPEC 10.1 keeps this content append-only. Record a new row '
                         'that supersedes this one; retraction does not erase history.';
        END;
        $fn$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION spine_derivation_identity_is_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $fn$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'append-only: a derivation is never deleted'
                USING ERRCODE = '42501',
                      HINT = 'SPEC 7.4 INVALIDATES a derivation by setting eligible = '
                             'false. Deleting it would orphan the fact_versions '
                             'explanation that cites it.';
            END IF;
            IF ROW(NEW.id, NEW.dataset_id, NEW.fact_id, NEW.rule_id,
                   NEW.rule_version, NEW.revision, NEW.created_at)
               IS DISTINCT FROM
               ROW(OLD.id, OLD.dataset_id, OLD.fact_id, OLD.rule_id,
                   OLD.rule_version, OLD.revision, OLD.created_at)
            THEN
                RAISE EXCEPTION
                    'a derivation''s identity and rule binding are immutable; only '
                    'eligible may change'
                USING ERRCODE = '42501',
                      HINT = 'SPEC 7.2 requires an old graph edge to stay explainable by '
                             'its ORIGINAL records. Rewriting rule_version would make a '
                             'published explanation cite a rule that did not produce it.';
            END IF;
            RETURN NEW;
        END;
        $fn$
        """
    )

    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "command_receipts",
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("dataset_epoch", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("command_id", sa.Text(), nullable=False),
        sa.Column("payload_hash", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Text(), nullable=False),
        sa.Column("commit_state", sa.Text(), nullable=False),
        sa.Column("committed_revision", sa.Integer(), nullable=True),
        sa.Column("graph_visibility", sa.Text(), server_default="not_guaranteed", nullable=False),
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "\n            (commit_state = 'committed' AND committed_revision IS NOT NULL)\n            OR (commit_state = 'no_op' AND committed_revision IS NULL)\n            ",
            name=op.f("ck_command_receipts_committed_implies_revision"),
        ),
        sa.CheckConstraint(
            "commit_state IN ('committed', 'no_op')",
            name=op.f("ck_command_receipts_commit_state_enum"),
        ),
        sa.CheckConstraint(
            "graph_visibility IN ('not_guaranteed')",
            name=op.f("ck_command_receipts_graph_visibility_enum"),
        ),
        sa.CheckConstraint(
            "payload_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_command_receipts_payload_hash_is_lowercase_sha256"),
        ),
        sa.PrimaryKeyConstraint(
            "dataset_id", "dataset_epoch", "command_id", name=op.f("pk_command_receipts")
        ),
    )
    op.create_index(
        "ix_command_receipts_created_at",
        "command_receipts",
        ["dataset_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "dataset_state",
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("dataset_epoch", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column("configuration_revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "active_definition_versions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("configuration_digest", sa.Text(), server_default="", nullable=False),
        sa.Column("desired_projection_revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "desired_projection_revision <= revision",
            name=op.f("ck_dataset_state_projection_target_not_ahead_of_committed"),
        ),
        sa.CheckConstraint("revision >= 0", name=op.f("ck_dataset_state_revision_non_negative")),
        sa.PrimaryKeyConstraint("dataset_id", name=op.f("pk_dataset_state")),
    )
    op.create_table(
        "domain_events",
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("dataset_epoch", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("event_index", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("envelope", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type ~ '^spine\\.[a-z_]+\\.[a-z_]+\\.v[0-9]+$'",
            name=op.f("ck_domain_events_event_type_is_a_versioned_spine_event"),
        ),
        sa.CheckConstraint(
            "event_index >= 0", name=op.f("ck_domain_events_event_index_non_negative")
        ),
        sa.CheckConstraint(
            "revision >= 1", name=op.f("ck_domain_events_an_event_belongs_to_a_real_revision")
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_domain_events")),
        sa.UniqueConstraint(
            "dataset_id",
            "dataset_epoch",
            "revision",
            "event_index",
            name="uq_domain_events_feed_order",
        ),
    )
    op.create_index(
        "ix_domain_events_feed",
        "domain_events",
        ["dataset_id", "dataset_epoch", "revision", "event_index"],
        unique=False,
    )
    op.create_table(
        "configuration_versions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "active = false OR activated_at IS NOT NULL",
            name=op.f("ck_configuration_versions_active_implies_a_date"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_configuration_versions_dataset"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_configuration_versions")),
        sa.UniqueConstraint(
            "dataset_id", "kind", "version", name="uq_configuration_versions_version"
        ),
    )
    op.create_index(
        "uq_configuration_versions_one_active_per_kind",
        "configuration_versions",
        ["dataset_id", "kind"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "derivations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("fact_id", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("rule_version", sa.Text(), nullable=False),
        sa.Column("eligible", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_derivations_dataset"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_derivations")),
    )
    op.create_index(
        "ix_derivations_fact", "derivations", ["dataset_id", "fact_id", "eligible"], unique=False
    )
    op.create_table(
        "entities",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("canonical_name", sa.Text(), nullable=False),
        sa.Column("lifecycle_status", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "array_length(string_to_array(id, ':'), 1) = 6",
            name=op.f("ck_entities_id_has_exactly_six_segments"),
        ),
        sa.CheckConstraint(
            "entity_type IN ('organization', 'institutional_scope', 'seat', 'person', 'taxon', 'proceeding', 'proceeding_item', 'institutional_action', 'source_system')",
            name=op.f("ck_entities_entity_type_enum"),
        ),
        sa.CheckConstraint(
            "lifecycle_status IN ('active', 'inactive', 'abolished', 'superseded', 'proposed', 'unresolved')",
            name=op.f("ck_entities_lifecycle_status_enum"),
        ),
        sa.CheckConstraint(
            "starts_with(id, 'urn:catalyst:gov-os:' || entity_type || ':')",
            name=op.f("ck_entities_id_is_a_urn_whose_type_segment_matches"),
        ),
        sa.CheckConstraint(
            "length(canonical_name) > 0", name=op.f("ck_entities_canonical_name_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset_state.dataset_id"],
            name=op.f("fk_entities_dataset_id_dataset_state"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entities")),
        sa.UniqueConstraint(
            "dataset_id", "id", "entity_type", name="uq_entities_dataset_id_id_entity_type"
        ),
        sa.UniqueConstraint("dataset_id", "id", name="uq_entities_dataset_id_id"),
    )
    op.create_index(
        "ix_entities_dataset_id_entity_type",
        "entities",
        ["dataset_id", "entity_type"],
        unique=False,
    )
    op.create_table(
        "interpretation_runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("producer_id", sa.Text(), nullable=False),
        sa.Column("producer_kind", sa.Text(), nullable=False),
        sa.Column(
            "input_evidence_versions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("input_spine_revision", sa.Integer(), nullable=True),
        sa.Column("configuration_version", sa.Text(), nullable=False),
        sa.Column("ontology_version", sa.Text(), nullable=False),
        sa.Column("model_or_extractor_id", sa.Text(), nullable=False),
        sa.Column("model_revision", sa.Text(), nullable=True),
        sa.Column("prompt_or_extractor_version", sa.Text(), nullable=False),
        sa.Column("parameters_digest", sa.Text(), nullable=True),
        sa.Column(
            "declared_assumptions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("confidence_assessments", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("calibration_ref", sa.Text(), nullable=True),
        sa.Column("external_artifact_ref", sa.Text(), nullable=True),
        sa.Column("trace_ref", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_interpretation_runs_dataset"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interpretation_runs")),
    )
    op.create_table(
        "projection_checkpoints",
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("dataset_epoch", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("applied_revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column("graph_digest", sa.Text(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "applied_revision >= 0",
            name=op.f("ck_projection_checkpoints_applied_revision_non_negative"),
        ),
        sa.CheckConstraint(
            "attempts >= 0", name=op.f("ck_projection_checkpoints_attempts_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_projection_checkpoints_dataset"
        ),
        sa.PrimaryKeyConstraint(
            "dataset_id", "dataset_epoch", name=op.f("pk_projection_checkpoints")
        ),
    )
    op.create_table(
        "assertions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Text(), nullable=False),
        sa.Column("predicate", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Text(), nullable=True),
        sa.Column("literal_value", sa.Text(), nullable=True),
        sa.Column(
            "qualifiers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("temporal_kind", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("end_openness", sa.Text(), nullable=True),
        sa.Column("start_openness", sa.Text(), nullable=True),
        sa.Column("observed_on", sa.Date(), nullable=True),
        sa.Column("asserted_by", sa.Text(), nullable=False),
        sa.Column("production_method", sa.Text(), nullable=False),
        sa.Column("claim_kind", sa.Text(), nullable=False),
        sa.Column("interpretation_run_id", sa.Text(), nullable=True),
        sa.Column("supersedes_assertion_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "\n            (valid_from IS NULL OR valid_from < DATE '2200-01-01')\n            AND (valid_to IS NULL OR valid_to < DATE '2200-01-01')\n            AND (observed_on IS NULL OR observed_on < DATE '2200-01-01')\n            ",
            name=op.f("ck_assertions_assertions_no_sentinel_dates"),
        ),
        sa.CheckConstraint(
            "\n            CASE temporal_kind\n              WHEN 'dated_interval' THEN\n                   observed_on IS NULL\n               AND (valid_to IS NULL) = (end_openness IS NOT NULL)\n               AND (valid_from IS NULL) = (start_openness IS NOT NULL)\n              WHEN 'observed_on' THEN\n                   observed_on IS NOT NULL\n               AND valid_from IS NULL AND valid_to IS NULL\n               AND end_openness IS NULL AND start_openness IS NULL\n              WHEN 'unknown' THEN\n                   observed_on IS NULL\n               AND valid_from IS NULL AND valid_to IS NULL\n               AND end_openness IS NULL AND start_openness IS NULL\n              ELSE false\n            END\n            ",
            name=op.f("ck_assertions_assertions_temporal_shape_matches_its_kind"),
        ),
        sa.CheckConstraint(
            "claim_kind IN ('reported_observation', 'institutional_event', 'interpretation', 'hypothesis', 'forecast')",
            name=op.f("ck_assertions_claim_kind_enum"),
        ),
        sa.CheckConstraint(
            "end_openness IS NULL OR end_openness IN ('continues', 'end_unknown', 'ended_date_unrecorded')",
            name=op.f("ck_assertions_end_openness_enum"),
        ),
        sa.CheckConstraint(
            "predicate IN ('COMPONENT_OF', 'IN_SCOPE', 'SEAT_OF', 'LEADS', 'MEMBER_OF', 'OCCUPIES', 'REPORTED_OCCUPANT', 'SERVES_ON', 'REPORTED_MEMBER_OF', 'NOMINATES_FOR', 'CONSENTS_FOR', 'APPOINTS_TO', 'REVIEWS_DECISIONS_OF', 'ADVISES', 'REGULATES', 'FUNDS', 'OWNS', 'GOVERNS', 'CLASSIFIED_AS', 'BROADER_THAN', 'HEADS', 'VACANCY_STATUS', 'LIFECYCLE_STATUS', 'PROCEEDING_OUTCOME')",
            name=op.f("ck_assertions_predicate_enum"),
        ),
        sa.CheckConstraint(
            "production_method IN ('structured_extraction', 'llm_extraction', 'human_entry', 'rule_derivation', 'model_inference')",
            name=op.f("ck_assertions_production_method_enum"),
        ),
        sa.CheckConstraint(
            "start_openness IS NULL OR start_openness IN ('started_date_unrecorded', 'start_contingent', 'start_unknown')",
            name=op.f("ck_assertions_start_openness_enum"),
        ),
        sa.CheckConstraint(
            "temporal_kind IN ('dated_interval', 'observed_on', 'unknown')",
            name=op.f("ck_assertions_temporal_kind_enum"),
        ),
        sa.CheckConstraint(
            "(object_id IS NULL) != (literal_value IS NULL)",
            name=op.f("ck_assertions_exactly_one_of_object_or_literal"),
        ),
        sa.CheckConstraint(
            "supersedes_assertion_id IS NULL OR supersedes_assertion_id <> id",
            name=op.f("ck_assertions_an_assertion_does_not_supersede_itself"),
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from",
            name=op.f("ck_assertions_assertions_end_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "object_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_assertions_object",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "subject_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_assertions_subject",
        ),
        sa.ForeignKeyConstraint(
            ["interpretation_run_id"],
            ["interpretation_runs.id"],
            name=op.f("fk_assertions_interpretation_run_id_interpretation_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_assertion_id"],
            ["assertions.id"],
            name=op.f("fk_assertions_supersedes_assertion_id_assertions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assertions")),
    )
    op.create_index(
        "ix_assertions_object", "assertions", ["dataset_id", "object_id", "predicate"], unique=False
    )
    op.create_index(
        "ix_assertions_subject",
        "assertions",
        ["dataset_id", "subject_id", "predicate"],
        unique=False,
    )
    op.create_table(
        "entity_aliases",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.CheckConstraint("length(alias) > 0", name=op.f("ck_entity_aliases_alias_not_blank")),
        sa.ForeignKeyConstraint(
            ["dataset_id", "entity_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_entity_aliases_entity",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entity_aliases")),
        sa.UniqueConstraint("dataset_id", "entity_id", "alias", name="uq_entity_aliases_alias"),
    )
    op.create_table(
        "evidence_records",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("source_system_id", sa.Text(), nullable=False),
        sa.Column("source_record_id", sa.Text(), nullable=False),
        sa.Column("source_version", sa.Text(), nullable=True),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("source_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_sha256", sa.Text(), nullable=True),
        sa.Column("artifact_ref", sa.Text(), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("locator", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "artifact_ref IS NULL OR starts_with(artifact_ref, 'eco://sha256/')",
            name=op.f("ck_evidence_records_artifact_ref_is_content_addressed"),
        ),
        sa.CheckConstraint(
            "content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_evidence_records_content_sha256_is_lowercase_hex"),
        ),
        sa.CheckConstraint(
            "source_kind IN ('constitution', 'statute', 'regulation', 'executive_order', 'congressional_record', 'official_publication', 'official_api', 'official_web_page', 'public_dataset', 'manual_entry')",
            name=op.f("ck_evidence_records_source_kind_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "source_system_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_evidence_records_source_system",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_records")),
        sa.UniqueConstraint(
            "dataset_id",
            "source_system_id",
            "source_record_id",
            "source_version",
            name="uq_evidence_records_source_record_version",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(
        "ix_evidence_records_retrieved_at",
        "evidence_records",
        ["dataset_id", "retrieved_at"],
        unique=False,
    )
    op.create_table(
        "external_identifiers",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("source_system_id", sa.Text(), nullable=False),
        sa.Column("namespace", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("identifies_entity", sa.Boolean(), server_default="true", nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id", "entity_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_external_identifiers_entity",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "source_system_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_external_identifiers_source_system",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_external_identifiers")),
    )
    op.create_index(
        "ix_external_identifiers_entity",
        "external_identifiers",
        ["dataset_id", "entity_id"],
        unique=False,
    )
    op.create_index(
        "uq_external_identifiers_identifying",
        "external_identifiers",
        ["dataset_id", "source_system_id", "namespace", "value"],
        unique=True,
        postgresql_where=sa.text("identifies_entity"),
    )
    op.create_table(
        "fact_versions",
        sa.Column("publication_id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("fact_id", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Text(), nullable=False),
        sa.Column("predicate", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Text(), nullable=True),
        sa.Column("literal_value", sa.Text(), nullable=True),
        sa.Column(
            "qualifiers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("temporal_kind", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("end_openness", sa.Text(), nullable=True),
        sa.Column("start_openness", sa.Text(), nullable=True),
        sa.Column("observed_on", sa.Date(), nullable=True),
        sa.Column("publication_mode", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("via_seat_id", sa.Text(), nullable=True),
        sa.Column(
            "explanation",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(predicate = 'HEADS') = (via_seat_id IS NOT NULL)",
            name=op.f("ck_fact_versions_only_heads_names_a_via_seat"),
        ),
        sa.CheckConstraint(
            "\n            (valid_from IS NULL OR valid_from < DATE '2200-01-01')\n            AND (valid_to IS NULL OR valid_to < DATE '2200-01-01')\n            AND (observed_on IS NULL OR observed_on < DATE '2200-01-01')\n            ",
            name=op.f("ck_fact_versions_fact_versions_no_sentinel_dates"),
        ),
        sa.CheckConstraint(
            "\n            CASE temporal_kind\n              WHEN 'dated_interval' THEN\n                   observed_on IS NULL\n               AND (valid_to IS NULL) = (end_openness IS NOT NULL)\n               AND (valid_from IS NULL) = (start_openness IS NOT NULL)\n              WHEN 'observed_on' THEN\n                   observed_on IS NOT NULL\n               AND valid_from IS NULL AND valid_to IS NULL\n               AND end_openness IS NULL AND start_openness IS NULL\n              WHEN 'unknown' THEN\n                   observed_on IS NULL\n               AND valid_from IS NULL AND valid_to IS NULL\n               AND end_openness IS NULL AND start_openness IS NULL\n              ELSE false\n            END\n            ",
            name=op.f("ck_fact_versions_fact_versions_temporal_shape_matches_its_kind"),
        ),
        sa.CheckConstraint(
            "end_openness IS NULL OR end_openness IN ('continues', 'end_unknown', 'ended_date_unrecorded')",
            name=op.f("ck_fact_versions_end_openness_enum"),
        ),
        sa.CheckConstraint(
            "fact_id !~ '(^|:)r?[0-9]{4}-[0-9]{2}-[0-9]{2}' AND fact_id !~ '(^|[^a-z0-9])rev[0-9]+'",
            name=op.f("ck_fact_versions_fact_id_embeds_no_date_or_revision"),
        ),
        sa.CheckConstraint(
            "predicate IN ('COMPONENT_OF', 'IN_SCOPE', 'SEAT_OF', 'LEADS', 'MEMBER_OF', 'OCCUPIES', 'REPORTED_OCCUPANT', 'SERVES_ON', 'REPORTED_MEMBER_OF', 'NOMINATES_FOR', 'CONSENTS_FOR', 'APPOINTS_TO', 'REVIEWS_DECISIONS_OF', 'ADVISES', 'REGULATES', 'FUNDS', 'OWNS', 'GOVERNS', 'CLASSIFIED_AS', 'BROADER_THAN', 'HEADS', 'VACANCY_STATUS', 'LIFECYCLE_STATUS', 'PROCEEDING_OUTCOME')",
            name=op.f("ck_fact_versions_predicate_enum"),
        ),
        sa.CheckConstraint(
            "publication_mode IN ('institutional', 'exploratory', 'forecast', 'review_only')",
            name=op.f("ck_fact_versions_publication_mode_enum"),
        ),
        sa.CheckConstraint(
            "start_openness IS NULL OR start_openness IN ('started_date_unrecorded', 'start_contingent', 'start_unknown')",
            name=op.f("ck_fact_versions_start_openness_enum"),
        ),
        sa.CheckConstraint(
            "temporal_kind IN ('dated_interval', 'observed_on', 'unknown')",
            name=op.f("ck_fact_versions_temporal_kind_enum"),
        ),
        sa.CheckConstraint(
            "(object_id IS NULL) != (literal_value IS NULL)",
            name=op.f("ck_fact_versions_exactly_one_of_object_or_literal"),
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from",
            name=op.f("ck_fact_versions_fact_versions_end_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "object_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_fact_versions_object",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "subject_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_fact_versions_subject",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "via_seat_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_fact_versions_via_seat",
        ),
        sa.PrimaryKeyConstraint("publication_id", name=op.f("pk_fact_versions")),
        sa.UniqueConstraint(
            "publication_id", "dataset_id", "fact_id", name="uq_fact_versions_publication_fact"
        ),
    )
    op.create_index(
        "ix_fact_versions_fact",
        "fact_versions",
        ["dataset_id", "fact_id", "revision"],
        unique=False,
    )
    op.create_table(
        "seats",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), server_default="seat", nullable=False),
        sa.Column("cardinality", sa.Integer(), server_default="1", nullable=False),
        sa.Column("cardinality_basis", sa.Text(), nullable=True),
        sa.Column("cardinality_openness", sa.Text(), nullable=False),
        sa.Column("selection_method", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(cardinality_openness = 'fixed') = (cardinality_basis IS NOT NULL)",
            name=op.f("ck_seats_fixed_cardinality_requires_a_retrieved_basis"),
        ),
        sa.CheckConstraint(
            "cardinality_openness IN ('fixed', 'fixed_basis_unretrieved', 'unknown')",
            name=op.f("ck_seats_cardinality_openness_enum"),
        ),
        sa.CheckConstraint("entity_type = 'seat'", name=op.f("ck_seats_parent_is_a_seat")),
        sa.CheckConstraint(
            "selection_method IN ('presidential_nomination_senate_consent', 'presidential_appointment', 'agency_head_appointment', 'popular_election', 'chamber_election', 'career_appointment', 'ex_officio', 'designation', 'unknown')",
            name=op.f("ck_seats_selection_method_enum"),
        ),
        sa.CheckConstraint("cardinality >= 1", name=op.f("ck_seats_cardinality_at_least_one")),
        sa.ForeignKeyConstraint(
            ["dataset_id", "id", "entity_type"],
            ["entities.dataset_id", "entities.id", "entities.entity_type"],
            name="fk_seats_parent_is_an_entity_typed_seat",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seats")),
    )
    op.create_table(
        "assertion_evidence",
        sa.Column("assertion_id", sa.Text(), nullable=False),
        sa.Column("evidence_id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["assertion_id"],
            ["assertions.id"],
            name=op.f("fk_assertion_evidence_assertion_id_assertions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence_records.id"],
            name=op.f("fk_assertion_evidence_evidence_id_evidence_records"),
        ),
        sa.PrimaryKeyConstraint("assertion_id", "evidence_id", name=op.f("pk_assertion_evidence")),
    )
    op.create_index(
        "ix_assertion_evidence_evidence", "assertion_evidence", ["evidence_id"], unique=False
    )
    op.create_table(
        "derivation_premises",
        sa.Column("derivation_id", sa.Text(), nullable=False),
        sa.Column("assertion_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["assertion_id"],
            ["assertions.id"],
            name=op.f("fk_derivation_premises_assertion_id_assertions"),
        ),
        sa.ForeignKeyConstraint(
            ["derivation_id"],
            ["derivations.id"],
            name=op.f("fk_derivation_premises_derivation_id_derivations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "derivation_id", "assertion_id", name=op.f("pk_derivation_premises")
        ),
    )
    op.create_index(
        "ix_derivation_premises_assertion", "derivation_premises", ["assertion_id"], unique=False
    )
    op.create_table(
        "published_facts",
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("fact_id", sa.Text(), nullable=False),
        sa.Column("publication_id", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "revision >= 1", name=op.f("ck_published_facts_a_pointer_belongs_to_a_real_revision")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_published_facts_dataset"
        ),
        sa.ForeignKeyConstraint(
            ["publication_id", "dataset_id", "fact_id"],
            ["fact_versions.publication_id", "fact_versions.dataset_id", "fact_versions.fact_id"],
            name="fk_published_facts_version_of_the_same_fact",
        ),
        sa.ForeignKeyConstraint(
            ["publication_id"],
            ["fact_versions.publication_id"],
            name=op.f("fk_published_facts_publication_id_fact_versions"),
        ),
        sa.PrimaryKeyConstraint("dataset_id", "fact_id", name=op.f("pk_published_facts")),
    )
    op.create_table(
        "published_tenures",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("seat_id", sa.Text(), nullable=False),
        sa.Column("person_id", sa.Text(), nullable=False),
        sa.Column("capacity", sa.Text(), nullable=False),
        sa.Column("tenure", postgresql.DATERANGE(), nullable=False),
        sa.Column("end_openness", sa.Text(), nullable=True),
        sa.Column("cardinality_at_publication", sa.Integer(), nullable=False),
        sa.Column("exclusivity_enforced", sa.Boolean(), nullable=False),
        sa.Column("publication_id", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.column("dataset_id"), "="),
            (sa.column("seat_id"), "="),
            (sa.column("tenure"), "&&"),
            where=sa.text("capacity = 'substantive' AND exclusivity_enforced"),
            using="gist",
            name="no_two_substantive_occupants_of_a_singular_seat",
        ),
        sa.CheckConstraint(
            "capacity IN ('substantive', 'acting', 'delegated_performance', 'unknown')",
            name=op.f("ck_published_tenures_capacity_enum"),
        ),
        sa.CheckConstraint(
            "end_openness IS NULL OR end_openness IN ('continues', 'end_unknown', 'ended_date_unrecorded')",
            name=op.f("ck_published_tenures_end_openness_enum"),
        ),
        sa.CheckConstraint(
            "upper_inf(tenure) OR upper(tenure) < DATE '2200-01-01'",
            name=op.f("ck_published_tenures_no_sentinel_upper_bound"),
        ),
        sa.CheckConstraint(
            "NOT lower_inf(tenure)",
            name=op.f("ck_published_tenures_a_published_tenure_has_a_known_start"),
        ),
        sa.CheckConstraint(
            "cardinality_at_publication >= 1",
            name=op.f("ck_published_tenures_cardinality_at_least_one"),
        ),
        sa.CheckConstraint(
            "exclusivity_enforced = (cardinality_at_publication = 1)",
            name=op.f("ck_published_tenures_exclusivity_follows_cardinality"),
        ),
        sa.CheckConstraint(
            "upper_inf(tenure) = (end_openness IS NOT NULL)",
            name=op.f("ck_published_tenures_an_open_tenure_states_why"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "person_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_published_tenures_person",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "seat_id"],
            ["entities.dataset_id", "entities.id"],
            name="fk_published_tenures_seat",
        ),
        sa.ForeignKeyConstraint(
            ["publication_id"],
            ["fact_versions.publication_id"],
            name=op.f("fk_published_tenures_publication_id_fact_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_published_tenures")),
    )
    op.create_index(
        "ix_published_tenures_person",
        "published_tenures",
        ["dataset_id", "person_id"],
        unique=False,
    )
    op.create_index(
        "ix_published_tenures_seat", "published_tenures", ["dataset_id", "seat_id"], unique=False
    )
    op.create_table(
        "review_decisions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("assertion_id", sa.Text(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("decision_actor_id", sa.Text(), nullable=False),
        sa.Column("actor_kind", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("supersedes_decision_id", sa.Text(), nullable=True),
        sa.Column("policy_id", sa.Text(), nullable=True),
        sa.Column("policy_version", sa.Text(), nullable=True),
        sa.Column(
            "checks", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("publication_mode", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(decision = 'accept') = (publication_mode IS NOT NULL)",
            name=op.f("ck_review_decisions_only_an_accept_grants_a_publication_mode"),
        ),
        sa.CheckConstraint(
            "\n            actor_kind <> 'policy_service'\n            OR (policy_id IS NOT NULL\n                AND policy_version IS NOT NULL\n                AND jsonb_array_length(checks) > 0)\n            ",
            name=op.f("ck_review_decisions_machine_acceptance_needs_policy_and_checks"),
        ),
        sa.CheckConstraint(
            "actor_kind IN ('human', 'policy_service', 'seed_import')",
            name=op.f("ck_review_decisions_actor_kind_enum"),
        ),
        sa.CheckConstraint(
            "decision IN ('accept', 'reject', 'retract', 'supersede', 'defer')",
            name=op.f("ck_review_decisions_decision_enum"),
        ),
        sa.CheckConstraint(
            "publication_mode IS NULL OR publication_mode IN ('institutional', 'exploratory', 'forecast', 'review_only')",
            name=op.f("ck_review_decisions_publication_mode_enum"),
        ),
        sa.CheckConstraint(
            "length(reason) > 0", name=op.f("ck_review_decisions_a_decision_states_its_reason")
        ),
        sa.CheckConstraint(
            "supersedes_decision_id IS NULL OR supersedes_decision_id <> id",
            name=op.f("ck_review_decisions_a_decision_does_not_supersede_itself"),
        ),
        sa.ForeignKeyConstraint(
            ["assertion_id"],
            ["assertions.id"],
            name=op.f("fk_review_decisions_assertion_id_assertions"),
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_decision_id", "assertion_id"],
            ["review_decisions.id", "review_decisions.assertion_id"],
            name="fk_review_decisions_supersedes_same_assertion",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_decision_id"],
            ["review_decisions.id"],
            name=op.f("fk_review_decisions_supersedes_decision_id_review_decisions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_decisions")),
        sa.UniqueConstraint("id", "assertion_id", name="uq_review_decisions_id_assertion"),
    )
    op.create_index(
        "ix_review_decisions_assertion",
        "review_decisions",
        ["dataset_id", "assertion_id", "recorded_at"],
        unique=False,
    )
    op.create_table(
        "conflicts",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("dataset_id", sa.Text(), nullable=False),
        sa.Column("conflict_kind", sa.Text(), nullable=False),
        sa.Column(
            "detected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("detected_at_revision", sa.Integer(), nullable=False),
        sa.Column(
            "detail", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("resolution_decision_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "conflict_kind IN ('occupancy_exclusivity', 'cardinality_exceeded', 'contradictory_literal', 'predicate_cycle')",
            name=op.f("ck_conflicts_conflict_kind_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset_state.dataset_id"], name="fk_conflicts_dataset"
        ),
        sa.ForeignKeyConstraint(
            ["resolution_decision_id"],
            ["review_decisions.id"],
            name=op.f("fk_conflicts_resolution_decision_id_review_decisions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conflicts")),
    )
    op.create_index(
        "ix_conflicts_unresolved",
        "conflicts",
        ["dataset_id"],
        unique=False,
        postgresql_where=sa.text("resolution_decision_id IS NULL"),
    )
    op.create_table(
        "conflict_members",
        sa.Column("conflict_id", sa.Text(), nullable=False),
        sa.Column("assertion_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["assertion_id"],
            ["assertions.id"],
            name=op.f("fk_conflict_members_assertion_id_assertions"),
        ),
        sa.ForeignKeyConstraint(
            ["conflict_id"],
            ["conflicts.id"],
            name=op.f("fk_conflict_members_conflict_id_conflicts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("conflict_id", "assertion_id", name=op.f("pk_conflict_members")),
    )
    op.create_index(
        "ix_conflict_members_assertion", "conflict_members", ["assertion_id"], unique=False
    )

    # Attached last, so every table exists. Generated from the model-module lists, so a
    # new append-only table cannot be added without either appearing here or failing
    # tests/test_models.py's "every table is explicitly classified" assertion.
    for table in _APPEND_ONLY_AT_THIS_REVISION:
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_append_only
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION spine_refuse_mutation()
            """
        )
    for table in _PARTIALLY_IMMUTABLE_AT_THIS_REVISION:
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_identity_immutable
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION spine_derivation_identity_is_immutable()
            """
        )
    # ### end Alembic commands ###


def downgrade() -> None:
    for table in _PARTIALLY_IMMUTABLE_AT_THIS_REVISION:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_identity_immutable ON {table}")
    for table in _APPEND_ONLY_AT_THIS_REVISION:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}")
    op.execute("DROP FUNCTION IF EXISTS spine_derivation_identity_is_immutable()")
    op.execute("DROP FUNCTION IF EXISTS spine_refuse_mutation()")
    # btree_gist is deliberately NOT dropped: another schema in the same database may
    # depend on it, and dropping a shared extension is not this migration's business.
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index("ix_conflict_members_assertion", table_name="conflict_members")
    op.drop_table("conflict_members")
    op.drop_index(
        "ix_conflicts_unresolved",
        table_name="conflicts",
        postgresql_where=sa.text("resolution_decision_id IS NULL"),
    )
    op.drop_table("conflicts")
    op.drop_index("ix_review_decisions_assertion", table_name="review_decisions")
    op.drop_table("review_decisions")
    op.drop_index("ix_published_tenures_seat", table_name="published_tenures")
    op.drop_index("ix_published_tenures_person", table_name="published_tenures")
    op.drop_table("published_tenures")
    op.drop_table("published_facts")
    op.drop_index("ix_derivation_premises_assertion", table_name="derivation_premises")
    op.drop_table("derivation_premises")
    op.drop_index("ix_assertion_evidence_evidence", table_name="assertion_evidence")
    op.drop_table("assertion_evidence")
    op.drop_table("seats")
    op.drop_index("ix_fact_versions_fact", table_name="fact_versions")
    op.drop_table("fact_versions")
    op.drop_index(
        "uq_external_identifiers_identifying",
        table_name="external_identifiers",
        postgresql_where=sa.text("identifies_entity"),
    )
    op.drop_index("ix_external_identifiers_entity", table_name="external_identifiers")
    op.drop_table("external_identifiers")
    op.drop_index("ix_evidence_records_retrieved_at", table_name="evidence_records")
    op.drop_table("evidence_records")
    op.drop_table("entity_aliases")
    op.drop_index("ix_assertions_subject", table_name="assertions")
    op.drop_index("ix_assertions_object", table_name="assertions")
    op.drop_table("assertions")
    op.drop_table("projection_checkpoints")
    op.drop_table("interpretation_runs")
    op.drop_index("ix_entities_dataset_id_entity_type", table_name="entities")
    op.drop_table("entities")
    op.drop_index("ix_derivations_fact", table_name="derivations")
    op.drop_table("derivations")
    op.drop_index(
        "uq_configuration_versions_one_active_per_kind",
        table_name="configuration_versions",
        postgresql_where=sa.text("active"),
    )
    op.drop_table("configuration_versions")
    op.drop_index("ix_domain_events_feed", table_name="domain_events")
    op.drop_table("domain_events")
    op.drop_table("dataset_state")
    op.drop_index("ix_command_receipts_created_at", table_name="command_receipts")
    op.drop_table("command_receipts")
    # ### end Alembic commands ###
