"""add Преоффер vacancy status and finalist_rejection_reason dictionary

Revision ID: 0020_preoffer_fin_rej
Revises: 0019_cand_exit_date_stage
Create Date: 2026-12-10 20:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0020_preoffer_fin_rej"
down_revision: Union[str, None] = "0019_cand_exit_date_stage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_FINALIST_REJECTION_REASONS = [
    "Не прошел проверку СБ",
    "Выбрали другого кандидата",
    "Отмена потребности",
]


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    if is_postgres:
        op.execute("COMMIT")
        op.execute(
            "ALTER TYPE dictionarytype ADD VALUE IF NOT EXISTS 'FINALIST_REJECTION_REASON'"
        )
        op.execute(
            "ALTER TYPE dictionarytype ADD VALUE IF NOT EXISTS 'finalist_rejection_reason'"
        )
        op.execute("BEGIN")

    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "dictionaries" not in tables:
        return

    type_col = "type::text" if is_postgres else "type"

    op.execute(
        sa.text(
            f"""
            INSERT INTO dictionaries (type, value, sort_order, is_active, created_at)
            SELECT 'VACANCY_STATUS', 'Преоффер', 2, true, CURRENT_TIMESTAMP
            WHERE NOT EXISTS (
                SELECT 1 FROM dictionaries
                WHERE {type_col} IN ('VACANCY_STATUS', 'vacancy_status') AND value = 'Преоффер'
            )
            """
        )
    )

    for idx, reason in enumerate(DEFAULT_FINALIST_REJECTION_REASONS, start=1):
        escaped = reason.replace("'", "''")
        op.execute(
            sa.text(
                f"""
                INSERT INTO dictionaries (type, value, sort_order, is_active, created_at)
                SELECT 'FINALIST_REJECTION_REASON', '{escaped}', {idx}, true, CURRENT_TIMESTAMP
                WHERE NOT EXISTS (
                    SELECT 1 FROM dictionaries
                    WHERE {type_col} IN ('FINALIST_REJECTION_REASON', 'finalist_rejection_reason')
                      AND value = '{escaped}'
                )
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "dictionaries" not in tables:
        return

    type_col = "type::text" if is_postgres else "type"
    op.execute(
        sa.text(
            f"DELETE FROM dictionaries "
            f"WHERE {type_col} IN ('FINALIST_REJECTION_REASON', 'finalist_rejection_reason')"
        )
    )
    if "vacancies" in tables:
        op.execute(
            sa.text(
                f"""
                DELETE FROM dictionaries
                WHERE {type_col} IN ('VACANCY_STATUS', 'vacancy_status')
                  AND value = 'Преоффер'
                  AND id NOT IN (SELECT status_id FROM vacancies WHERE status_id IS NOT NULL)
                """
            )
        )
    else:
        op.execute(
            sa.text(
                f"DELETE FROM dictionaries "
                f"WHERE {type_col} IN ('VACANCY_STATUS', 'vacancy_status') AND value = 'Преоффер'"
            )
        )
