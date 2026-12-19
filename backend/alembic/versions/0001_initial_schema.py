"""Initial OpsRecall PostgreSQL schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("hindsight_bank_id", sa.String(length=120), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False, unique=True),
        sa.Column("role", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_org_id", "users", ["org_id"])
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "incidents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("incident_code", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("service", sa.String(length=120), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_messages", _json_type(), nullable=False),
        sa.Column("log_evidence", sa.Text(), nullable=True),
        sa.Column("deployment_changes", _json_type(), nullable=False),
        sa.Column("root_cause", sa.Text(), nullable=True),
        sa.Column("investigation_steps", _json_type(), nullable=False),
        sa.Column("failed_fixes", _json_type(), nullable=False),
        sa.Column("successful_resolution", sa.Text(), nullable=True),
        sa.Column("engineer_feedback", sa.Text(), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("related_incident_ids", _json_type(), nullable=False),
        sa.Column("pattern_tags", _json_type(), nullable=False),
        sa.Column("aliases", _json_type(), nullable=False),
        sa.Column("data_origin", sa.String(length=32), nullable=False),
        sa.Column("verification_status", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.String(length=512), nullable=True),
        sa.Column("retained_in_hindsight", sa.Boolean(), nullable=False),
        sa.Column("hindsight_ref", sa.String(length=200), nullable=True),
        sa.Column("match_status", sa.String(length=32), nullable=False),
        sa.Column("match_confidence_label", sa.String(length=64), nullable=True),
        sa.Column("no_prior_match", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("org_id", "incident_code", name="uq_incidents_org_code"),
    )
    op.create_index("ix_incidents_incident_code", "incidents", ["incident_code"])
    op.create_index("ix_incidents_org_service", "incidents", ["org_id", "service"])
    op.create_index("ix_incidents_org_status", "incidents", ["org_id", "status"])
    if op.get_bind().dialect.name == "postgresql":
        op.create_index("ix_incidents_pattern_tags_gin", "incidents", ["pattern_tags"], postgresql_using="gin")

    op.create_table(
        "investigations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("incident_id", sa.String(length=36), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("band_room_id", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("final_diagnosis", _json_type(), nullable=True),
        sa.Column("match_outcome", sa.String(length=32), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("confidence_label", sa.String(length=64), nullable=True),
        sa.Column("confidence_breakdown", _json_type(), nullable=True),
        sa.Column("matched_incident_ids", _json_type(), nullable=False),
        sa.Column("confidence_notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_investigations_org_id", "investigations", ["org_id"])
    op.create_index("ix_investigations_incident_id", "investigations", ["incident_id"])

    op.create_table(
        "agent_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("investigation_id", sa.String(length=36), sa.ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_agent", sa.String(length=80), nullable=False),
        sa.Column("to_agent", sa.String(length=80), nullable=True),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("payload", _json_type(), nullable=False),
        sa.Column("band_event_id", sa.String(length=120), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_events_org_id", "agent_events", ["org_id"])
    op.create_index("ix_agent_events_investigation_id", "agent_events", ["investigation_id"])

    op.create_table(
        "retrieved_memories",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("investigation_id", sa.String(length=36), sa.ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("memory_text", sa.Text(), nullable=False),
        sa.Column("source_incident_code", sa.String(length=40), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("hindsight_ref", sa.String(length=200), nullable=True),
    )
    op.create_index("ix_retrieved_memories_org_id", "retrieved_memories", ["org_id"])
    op.create_index("ix_retrieved_memories_investigation_id", "retrieved_memories", ["investigation_id"])

    op.create_table(
        "recommendations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("investigation_id", sa.String(length=36), sa.ForeignKey("investigations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("supporting_evidence", _json_type(), nullable=False),
        sa.Column("risk_flags", _json_type(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False),
        sa.Column("engineer_decision", sa.String(length=64), nullable=True),
        sa.Column("from_memory", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_recommendations_org_id", "recommendations", ["org_id"])
    op.create_index("ix_recommendations_investigation_id", "recommendations", ["investigation_id"])

    op.create_table(
        "feedback",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("incident_id", sa.String(length=36), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("investigation_id", sa.String(length=36), sa.ForeignKey("investigations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("engineer_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("failed_attempts", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_feedback_org_id", "feedback", ["org_id"])
    op.create_index("ix_feedback_incident_id", "feedback", ["incident_id"])

    op.create_table(
        "patterns",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("contributing_factors", _json_type(), nullable=False),
        sa.Column("incident_ids", _json_type(), nullable=False),
        sa.Column("occurrence_count", sa.Integer(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("preventive_action", sa.Text(), nullable=True),
    )
    op.create_index("ix_patterns_org_id", "patterns", ["org_id"])

    op.create_table(
        "deployments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service", sa.String(length=120), nullable=False),
        sa.Column("change_description", sa.Text(), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("risk_level", sa.String(length=32), nullable=False),
        sa.Column("historical_reasons", _json_type(), nullable=False),
        sa.Column("recommended_checks", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_deployments_org_id", "deployments", ["org_id"])

    op.create_table(
        "postmortems",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("incident_id", sa.String(length=36), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_markdown", sa.Text(), nullable=False),
        sa.Column("lessons_learned", _json_type(), nullable=False),
        sa.Column("preventive_actions", _json_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_postmortems_org_id", "postmortems", ["org_id"])
    op.create_index("ix_postmortems_incident_id", "postmortems", ["incident_id"])

    op.create_table(
        "memory_log",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("query_or_summary", sa.Text(), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_memory_log_org_id", "memory_log", ["org_id"])

    op.create_table(
        "copilot_messages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("conversation_id", sa.String(length=80), nullable=False),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("incident_id", sa.String(length=36), sa.ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("cited_incidents", _json_type(), nullable=False),
        sa.Column("answer_source", sa.String(length=32), nullable=True),
        sa.Column("recalled_count", sa.Integer(), nullable=False),
        sa.Column("confidence_label", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_copilot_messages_conversation_id", "copilot_messages", ["conversation_id"])
    op.create_index("ix_copilot_messages_org_id", "copilot_messages", ["org_id"])
    op.create_index("ix_copilot_messages_incident_id", "copilot_messages", ["incident_id"])


def downgrade() -> None:
    op.drop_table("copilot_messages")
    op.drop_table("memory_log")
    op.drop_table("postmortems")
    op.drop_table("deployments")
    op.drop_table("patterns")
    op.drop_table("feedback")
    op.drop_table("recommendations")
    op.drop_table("retrieved_memories")
    op.drop_table("agent_events")
    op.drop_table("investigations")
    op.drop_table("incidents")
    op.drop_table("users")
    op.drop_table("organizations")
