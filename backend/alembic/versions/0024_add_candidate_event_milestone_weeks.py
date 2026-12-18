"""add milestone week tracking columns to vacancy_candidate_events

Revision ID: 0024_cand_milestone_weeks
Revises: 0023_cand_internal_transfer
Create Date: 2026-12-18 18:05:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0024_cand_milestone_weeks"
down_revision: Union[str, None] = "0023_cand_internal_transfer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_NEW_COLUMNS = (
    "offer_made_week",
    "offer_made_year",
    "offer_accepted_week",
    "offer_accepted_year",
    "rejected_week",
    "rejected_year",
)


def _has_column(conn, table_name: str, col_name: str) -> bool:
    insp = sa.inspect(conn)
    if not insp.has_table(table_name):
        return True
    return col_name in {c["name"] for c in insp.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    for col_name in _NEW_COLUMNS:
        if not _has_column(bind, "vacancy_candidate_events", col_name):
            op.add_column(
                "vacancy_candidate_events",
                sa.Column(col_name, sa.Integer(), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    for col_name in reversed(_NEW_COLUMNS):
        if _has_column(bind, "vacancy_candidate_events", col_name):
            op.drop_column("vacancy_candidate_events", col_name)
