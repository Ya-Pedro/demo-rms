"""add recommender_name and city_text to vacancy_candidate_events

Revision ID: 0018_cand_recommender_city
Revises: 0017_candidate_events
Create Date: 2026-12-10 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "0018_cand_recommender_city"
down_revision = "0017_candidate_events"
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
    if "recommender_name" not in cols:
        op.add_column(
            "vacancy_candidate_events",
            sa.Column("recommender_name", sa.Text(), nullable=True),
        )
    if "city_text" not in cols:
        op.add_column(
            "vacancy_candidate_events",
            sa.Column("city_text", sa.String(length=255), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "vacancy_candidate_events" not in tables:
        return

    cols = _get_existing_columns(inspector, "vacancy_candidate_events")
    if "city_text" in cols or "recommender_name" in cols:
        with op.batch_alter_table("vacancy_candidate_events") as batch_op:
            if "city_text" in cols:
                batch_op.drop_column("city_text")
            if "recommender_name" in cols:
                batch_op.drop_column("recommender_name")
