"""Baseline Tracecroft AI v0.8.0 schema.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-04 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "investigations",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("tenant_id", sa.String(length=255), nullable=False, server_default="default"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("alert_name", sa.String(length=255), nullable=False),
        sa.Column("cluster", sa.String(length=255), nullable=False),
        sa.Column("namespace", sa.String(length=255), nullable=True),
        sa.Column("pod", sa.String(length=255), nullable=True),
        sa.Column("root_cause", sa.Text(), nullable=False),
        sa.Column("fingerprint_text", sa.Text(), nullable=False),
        sa.Column("embedding", VECTOR(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_investigations_status", "investigations", ["status"])
    op.create_index("ix_investigations_tenant_id", "investigations", ["tenant_id"])
    op.create_index("ix_investigations_alert_name", "investigations", ["alert_name"])
    op.create_index("ix_investigations_cluster", "investigations", ["cluster"])
    op.create_index("ix_investigations_created_at", "investigations", ["created_at"])
    op.execute(
        "CREATE INDEX IF NOT EXISTS investigations_embedding_hnsw "
        "ON investigations USING hnsw (embedding vector_cosine_ops)"
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("incident_id", sa.String(length=64), nullable=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=255), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_audit_events_incident_id", "audit_events", ["incident_id"])
    op.create_index("ix_audit_events_tenant_id", "audit_events", ["tenant_id"])
    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"])

    op.create_table(
        "alert_occurrences",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("cluster", sa.String(length=255), nullable=False),
        sa.Column("namespace", sa.String(length=255), nullable=True),
        sa.Column("target_kind", sa.String(length=32), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column("group_key", sa.String(length=64), nullable=False),
        sa.Column("group_id", sa.String(length=64), nullable=False),
        sa.Column("alert_name", sa.String(length=255), nullable=False),
        sa.Column("severity", sa.String(length=64), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notifications", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint("tenant_id", "cluster", "fingerprint", "starts_at", name="uq_alert_occurrence_identity"),
    )
    op.create_index("idx_alert_occurrences_group", "alert_occurrences", ["tenant_id", "group_key", "starts_at"])
    op.create_index("idx_alert_occurrences_seen", "alert_occurrences", ["tenant_id", "last_received_at"])
    op.create_index("ix_alert_occurrences_group_id", "alert_occurrences", ["group_id"])

    op.create_table(
        "remediation_plans",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("incident_id", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("cluster", sa.String(length=255), nullable=False),
        sa.Column("namespace", sa.String(length=255), nullable=False),
        sa.Column("deployment", sa.String(length=255), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_remediation_plans_tenant_id", "remediation_plans", ["tenant_id"])
    op.create_index("ix_remediation_plans_incident_id", "remediation_plans", ["incident_id"])

    op.create_table(
        "orchestration_jobs",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("cluster", sa.String(length=255), nullable=False),
        sa.Column("incident_id", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("error_type", sa.String(length=255), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("progress_sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="orchestration_jobs_tenant_idem_uq"),
    )
    op.create_index("orchestration_jobs_claim_idx", "orchestration_jobs", ["status", "lease_expires_at", "submitted_at"])
    op.create_index("orchestration_jobs_tenant_created_idx", "orchestration_jobs", ["tenant_id", "submitted_at"])

    op.create_table(
        "orchestration_progress_events",
        sa.Column("job_id", sa.String(length=64), sa.ForeignKey("orchestration_jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sequence", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("orchestration_progress_events_created_idx", "orchestration_progress_events", ["job_id", "sequence"])

    op.create_table(
        "awareness_entities",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("cluster", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("namespace", sa.String(length=255), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_incident_id", sa.String(length=64), nullable=False),
        sa.Column("observation_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("tombstoned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tombstone_snapshot_id", sa.String(length=128), nullable=True),
        sa.Column("tombstone_source", sa.String(length=128), nullable=True),
    )
    op.create_index("awareness_entities_scope_last_seen_idx", "awareness_entities", ["tenant_id", "cluster", "last_seen"])
    op.create_index("awareness_entities_scope_kind_namespace_idx", "awareness_entities", ["tenant_id", "cluster", "kind", "namespace"])

    op.create_table(
        "awareness_relationships",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("cluster", sa.String(length=255), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("relationship", sa.String(length=128), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("evidence_ids", sa.JSON(), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_incident_id", sa.String(length=64), nullable=False),
        sa.Column("observation_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("tombstoned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tombstone_snapshot_id", sa.String(length=128), nullable=True),
        sa.Column("tombstone_source", sa.String(length=128), nullable=True),
    )
    op.create_index("awareness_relationships_scope_last_seen_idx", "awareness_relationships", ["tenant_id", "cluster", "last_seen"])
    op.create_index("awareness_relationships_scope_endpoints_idx", "awareness_relationships", ["tenant_id", "cluster", "source_id", "target_id"])

    op.create_table(
        "awareness_observations",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("cluster", sa.String(length=255), nullable=False),
        sa.Column("incident_id", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index(
        "awareness_observations_scope_target_time_idx",
        "awareness_observations",
        ["tenant_id", "cluster", "target_id", "observed_at"],
    )


def downgrade() -> None:
    op.drop_table("awareness_observations")
    op.drop_table("awareness_relationships")
    op.drop_table("awareness_entities")
    op.drop_table("orchestration_progress_events")
    op.drop_table("orchestration_jobs")
    op.drop_table("remediation_plans")
    op.drop_table("alert_occurrences")
    op.drop_table("audit_events")
    op.drop_table("investigations")
