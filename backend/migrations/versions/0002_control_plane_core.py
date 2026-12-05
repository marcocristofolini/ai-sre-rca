"""Add Open-Core control plane tables: tenants, memberships, quotas, metering, webhooks, and feedback.

Revision ID: 0002_control_plane_core
Revises: 0001_baseline
Create Date: 2026-12-04 00:05:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_control_plane_core"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.String(length=255), primary_key=True),
        sa.Column("slug", sa.String(length=128), nullable=False, unique=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("plan_tier", sa.String(length=64), nullable=False, server_default="free"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_tenants_slug", "tenants", ["slug"], unique=True)
    op.create_index("ix_tenants_status", "tenants", ["status"])

    op.create_table(
        "tenant_memberships",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("roles", sa.JSON(), nullable=False),
        sa.Column("allowed_clusters", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("tenant_id", "subject", name="uq_tenant_membership_subject"),
    )
    op.create_index("ix_tenant_memberships_tenant_id", "tenant_memberships", ["tenant_id"])
    op.create_index("ix_tenant_memberships_subject", "tenant_memberships", ["subject"])

    op.create_table(
        "tenant_quotas",
        sa.Column("tenant_id", sa.String(length=255), primary_key=True),
        sa.Column("plan_tier", sa.String(length=64), nullable=False, server_default="free"),
        sa.Column("max_clusters", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("max_investigations_per_month", sa.Integer(), nullable=False, server_default="500"),
        sa.Column("retention_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("audit_retention_days", sa.Integer(), nullable=False, server_default="90"),
        sa.Column("llm_enabled_allowed", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "usage_events",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("metric", sa.String(length=64), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("cluster", sa.String(length=255), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("idx_usage_events_tenant_metric_time", "usage_events", ["tenant_id", "metric", "occurred_at"])

    op.create_table(
        "webhook_endpoints",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("default_cluster", sa.String(length=255), nullable=False, server_default="unknown"),
        sa.Column("secret_fingerprint", sa.String(length=32), nullable=False),
        sa.Column("signing_secret_stored", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("idx_webhook_endpoints_tenant", "webhook_endpoints", ["tenant_id", "enabled"])

    op.create_table(
        "investigation_feedback",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("incident_id", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("verdict", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("incident_id", "tenant_id", "actor", name="uq_investigation_feedback_actor"),
    )
    op.create_index("idx_investigation_feedback_incident", "investigation_feedback", ["incident_id", "tenant_id"])


def downgrade() -> None:
    op.drop_table("investigation_feedback")
    op.drop_table("webhook_endpoints")
    op.drop_table("usage_events")
    op.drop_table("tenant_quotas")
    op.drop_table("tenant_memberships")
    op.drop_table("tenants")
