"""Add tenant_llm_configs table for Zero-LLM, Managed, and BYOK per-tenant LLM controls.

Revision ID: 0004_tenant_llm_configs
Revises: 0003_clusters_apikeys_notifications
Create Date: 2026-12-04 02:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_tenant_llm_configs"
down_revision = "0003_clusters_apikeys_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_llm_configs",
        sa.Column("tenant_id", sa.String(length=255), primary_key=True),
        sa.Column("mode", sa.String(length=32), nullable=False, server_default="disabled"),
        sa.Column("base_url", sa.String(length=512), nullable=True),
        sa.Column("model", sa.String(length=255), nullable=True),
        sa.Column("api_key_fingerprint", sa.String(length=32), nullable=True),
        sa.Column("api_key_stored", sa.Text(), nullable=True),
        sa.Column("redact_pii", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_hypotheses", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("updated_by", sa.String(length=255), nullable=False, server_default="system"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("tenant_llm_configs")
