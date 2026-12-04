"""Add clusters, cluster_tokens, api_keys, and notification_routes tables.

Revision ID: 0003_clusters_apikeys_notifications
Revises: 0002_control_plane_core
Create Date: 2026-12-04 01:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_clusters_apikeys_notifications"
down_revision = "0002_control_plane_core"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clusters",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False, server_default="agent"),
        sa.Column("telemetry_config", sa.JSON(), nullable=False),
        sa.Column("agent_status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("agent_version", sa.String(length=64), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("tenant_id", "name", name="uq_clusters_tenant_name"),
    )
    op.create_index("ix_clusters_tenant_id", "clusters", ["tenant_id"])
    op.create_index("idx_clusters_tenant_status", "clusters", ["tenant_id", "agent_status"])

    op.create_table(
        "cluster_tokens",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("cluster_id", sa.String(length=64), sa.ForeignKey("clusters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="investigator"),
        sa.Column("token_prefix", sa.String(length=24), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_cluster_tokens_token_hash", "cluster_tokens", ["token_hash"], unique=True)
    op.create_index("idx_cluster_tokens_cluster", "cluster_tokens", ["cluster_id", "role"])

    op.create_table(
        "api_keys",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("key_prefix", sa.String(length=24), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("roles", sa.JSON(), nullable=False),
        sa.Column("allowed_clusters", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_api_keys_key_hash", "api_keys", ["key_hash"], unique=True)
    op.create_index("idx_api_keys_tenant", "api_keys", ["tenant_id", "revoked_at"])

    op.create_table(
        "notification_routes",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("cluster_pattern", sa.String(length=255), nullable=False, server_default="*"),
        sa.Column("min_severity", sa.String(length=32), nullable=False, server_default="warning"),
        sa.Column("target_fingerprint", sa.String(length=32), nullable=False),
        sa.Column("target_stored", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("idx_notification_routes_tenant", "notification_routes", ["tenant_id", "enabled"])


def downgrade() -> None:
    op.drop_table("notification_routes")
    op.drop_table("api_keys")
    op.drop_table("cluster_tokens")
    op.drop_table("clusters")
