"""add internal_transfer_id and internal_transfer_name to vacancy_candidate_events

Revision ID: 0023_cand_internal_transfer
Revises: 0022_dict_enum_tl_city
Create Date: 2026-12-16 13:26:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0023_cand_internal_transfer"
down_revision: Union[str, None] = "0022_dict_enum_tl_city"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(conn, table_name: str, col_name: str) -> bool:
    insp = sa.inspect(conn)
    if not insp.has_table(table_name):
        return True
    return col_name in {c["name"] for c in insp.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind, "vacancy_candidate_events", "internal_transfer_id"):
        op.add_column(
            "vacancy_candidate_events",
            sa.Column("internal_transfer_id", sa.Integer(), nullable=True),
        )
    if not _has_column(bind, "vacancy_candidate_events", "internal_transfer_name"):
        op.add_column(
            "vacancy_candidate_events",
            sa.Column("internal_transfer_name", sa.String(length=255), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind, "vacancy_candidate_events", "internal_transfer_name"):
        op.drop_column("vacancy_candidate_events", "internal_transfer_name")
    if _has_column(bind, "vacancy_candidate_events", "internal_transfer_id"):
        op.drop_column("vacancy_candidate_events", "internal_transfer_id")
