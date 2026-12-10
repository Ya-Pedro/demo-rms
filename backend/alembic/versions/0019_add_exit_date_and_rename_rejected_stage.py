"""add exit_date to vacancy_candidate_events and rename stage to Отказ финалисту

Revision ID: 0019_cand_exit_date_stage
Revises: 0018_cand_recommender_city
Create Date: 2026-12-10 13:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "0019_cand_exit_date_stage"
down_revision = "0018_cand_recommender_city"
branch_labels = None
depends_on = None


def _get_existing_columns(inspector, table_name: str) -> set[str]:
    return {col["name"] for col in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "vacancy_candidate_events" not in tables:
        return

    cols = _get_existing_columns(inspector, "vacancy_candidate_events")
    if "exit_date" not in cols:
        op.add_column(
            "vacancy_candidate_events",
            sa.Column("exit_date", sa.Date(), nullable=True),
        )

    op.execute(
        sa.text(
            "UPDATE vacancy_candidate_events "
            "SET stage = 'Отказ финалисту' "
            "WHERE stage = 'Отказ / снят'"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "vacancy_candidate_events" not in tables:
        return

    op.execute(
        sa.text(
            "UPDATE vacancy_candidate_events "
            "SET stage = 'Отказ / снят' "
            "WHERE stage = 'Отказ финалисту'"
        )
    )

    cols = _get_existing_columns(inspector, "vacancy_candidate_events")
    if "exit_date" in cols:
        with op.batch_alter_table("vacancy_candidate_events") as batch_op:
            batch_op.drop_column("exit_date")
