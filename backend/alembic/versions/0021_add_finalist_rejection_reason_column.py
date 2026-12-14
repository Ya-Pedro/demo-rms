"""add finalist_rejection_reason column to vacancies and weekly_reports

Revision ID: 0021_finalist_rej_col
Revises: 0020_preoffer_fin_rej
Create Date: 2026-12-14 14:15:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0021_finalist_rej_col"
down_revision: Union[str, None] = "0020_preoffer_fin_rej"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(conn, table_name: str) -> bool:
    insp = sa.inspect(conn)
    return insp.has_table(table_name)


def _has_column(conn, table_name: str, column_name: str) -> bool:
    insp = sa.inspect(conn)
    if not insp.has_table(table_name):
        return False
    return any(col["name"] == column_name for col in insp.get_columns(table_name))


def upgrade() -> None:
    conn = op.get_bind()
    if _has_table(conn, "vacancies") and not _has_column(conn, "vacancies", "finalist_rejection_reason"):
        op.add_column(
            "vacancies",
            sa.Column(
                "finalist_rejection_reason",
                sa.Text(),
                nullable=True,
                comment="Причина отказа финалисту",
            ),
        )
    if _has_table(conn, "weekly_reports") and not _has_column(conn, "weekly_reports", "finalist_rejection_reason"):
        op.add_column(
            "weekly_reports",
            sa.Column(
                "finalist_rejection_reason",
                sa.Text(),
                nullable=True,
                comment="Причина отказа финалисту",
            ),
        )


def downgrade() -> None:
    conn = op.get_bind()
    if _has_table(conn, "weekly_reports") and _has_column(conn, "weekly_reports", "finalist_rejection_reason"):
        op.drop_column("weekly_reports", "finalist_rejection_reason")
    if _has_table(conn, "vacancies") and _has_column(conn, "vacancies", "finalist_rejection_reason"):
        op.drop_column("vacancies", "finalist_rejection_reason")
