"""Proposals: actions the agent prepared for a contact, and what a person decided.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_proposals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("thread_id", sa.String(36), nullable=False, unique=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("goal", sa.String(300), nullable=True),
        sa.Column(
            "contact_id",
            sa.Integer(),
            sa.ForeignKey("contacts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "deal_id", sa.Integer(), sa.ForeignKey("deals.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("actions", sa.JSON(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("revisions", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_proposals_status", "agent_proposals", ["status"])
    op.create_index("ix_agent_proposals_contact_id", "agent_proposals", ["contact_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_proposals_contact_id", table_name="agent_proposals")
    op.drop_index("ix_agent_proposals_status", table_name="agent_proposals")
    op.drop_table("agent_proposals")
