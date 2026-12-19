"""Widen deployments.risk_level column to fit descriptive advisory labels.

Revision ID: 0002_widen_risk_level
Revises: 0001_initial_schema
Create Date: 2026-12-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_widen_risk_level"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column(
            "deployments",
            "risk_level",
            existing_type=sa.String(length=32),
            type_=sa.String(length=120),
            existing_nullable=False,
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column(
            "deployments",
            "risk_level",
            existing_type=sa.String(length=120),
            type_=sa.String(length=32),
            existing_nullable=False,
        )
