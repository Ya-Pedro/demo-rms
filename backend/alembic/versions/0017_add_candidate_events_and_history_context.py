"""add candidate events table and vacancy history context snapshots

Revision ID: 0017_candidate_events
Revises: 0016_add_recommender_name
Create Date: 2026-12-04 11:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "0017_candidate_events"
down_revision = "0016_add_recommender_name"
branch_labels = None
depends_on = None


def _get_existing_columns(inspector, table_name: str) -> set[str]:
    return {col["name"] for col in inspector.get_columns(table_name)}


def _get_existing_indexes(inspector, table_name: str) -> set[str]:
    return {idx["name"] for idx in inspector.get_indexes(table_name) if idx.get("name")}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "vacancy_history" in tables:
        existing_cols = _get_existing_columns(inspector, "vacancy_history")
        existing_idxs = _get_existing_indexes(inspector, "vacancy_history")

        history_cols = [
            ("context_snapshot", sa.Column("context_snapshot", sa.Text(), nullable=True)),
            ("candidate_name_snapshot", sa.Column("candidate_name_snapshot", sa.String(length=255), nullable=True)),
            ("recruiter_id_snapshot", sa.Column("recruiter_id_snapshot", sa.Integer(), nullable=True)),
            ("status_name_snapshot", sa.Column("status_name_snapshot", sa.String(length=128), nullable=True)),
            ("project_id_snapshot", sa.Column("project_id_snapshot", sa.Integer(), nullable=True)),
        ]
        for col_name, col_def in history_cols:
            if col_name not in existing_cols:
                op.add_column("vacancy_history", col_def)

        history_indexes = [
            ("ix_vacancy_history_candidate_name_snapshot", ["candidate_name_snapshot"]),
            ("ix_vacancy_history_recruiter_id_snapshot", ["recruiter_id_snapshot"]),
            ("ix_vacancy_history_status_name_snapshot", ["status_name_snapshot"]),
            ("ix_vacancy_history_project_id_snapshot", ["project_id_snapshot"]),
        ]
        for idx_name, cols in history_indexes:
            if idx_name not in existing_idxs:
                op.create_index(idx_name, "vacancy_history", cols, unique=False)

    if "vacancy_candidate_events" not in tables:
        op.create_table(
            "vacancy_candidate_events",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("vacancy_id", sa.Integer(), sa.ForeignKey("vacancies.id", ondelete="SET NULL"), nullable=True),
            sa.Column("vacancy_code", sa.String(length=50), nullable=True),
            sa.Column("position_name", sa.String(length=255), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=True),
            sa.Column("project_name", sa.String(length=255), nullable=True),
            sa.Column("block_id", sa.Integer(), nullable=True),
            sa.Column("block_name", sa.String(length=255), nullable=True),
            sa.Column("admin_manager_name", sa.String(length=255), nullable=True),
            sa.Column("candidate_name", sa.String(length=255), nullable=False),
            sa.Column("candidate_company", sa.String(length=255), nullable=True),
            sa.Column("source_id", sa.Integer(), nullable=True),
            sa.Column("source_name", sa.String(length=255), nullable=True),
            sa.Column("salary_gross", sa.Integer(), nullable=True),
            sa.Column("owner_recruiter_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("owner_recruiter_name", sa.String(length=255), nullable=True),
            sa.Column("co_recruiter_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("co_recruiter_name", sa.String(length=255), nullable=True),
            sa.Column("stage", sa.String(length=64), nullable=False),
            sa.Column("is_offer", sa.Boolean(), server_default=sa.false(), nullable=False),
            sa.Column("offer_rejection_reason", sa.Text(), nullable=True),
            sa.Column("event_date", sa.Date(), nullable=False),
            sa.Column("week_number", sa.Integer(), nullable=False),
            sa.Column("year", sa.Integer(), nullable=False),
            sa.Column("comment", sa.Text(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_by_name", sa.String(length=255), nullable=True),
            sa.Column("is_migrated", sa.Boolean(), server_default=sa.false(), nullable=False),
            sa.Column("legacy_history_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("legacy_history_id", name="uq_vacancy_candidate_events_legacy_history_id"),
        )

        event_indexes = [
            ("ix_vacancy_candidate_events_id", ["id"]),
            ("ix_vacancy_candidate_events_vacancy_id", ["vacancy_id"]),
            ("ix_vacancy_candidate_events_vacancy_code", ["vacancy_code"]),
            ("ix_vacancy_candidate_events_project_id", ["project_id"]),
            ("ix_vacancy_candidate_events_block_id", ["block_id"]),
            ("ix_vacancy_candidate_events_candidate_name", ["candidate_name"]),
            ("ix_vacancy_candidate_events_owner_recruiter_id", ["owner_recruiter_id"]),
            ("ix_vacancy_candidate_events_co_recruiter_id", ["co_recruiter_id"]),
            ("ix_vacancy_candidate_events_stage", ["stage"]),
            ("ix_vacancy_candidate_events_is_offer", ["is_offer"]),
            ("ix_vacancy_candidate_events_event_date", ["event_date"]),
            ("ix_vacancy_candidate_events_week_number", ["week_number"]),
            ("ix_vacancy_candidate_events_year", ["year"]),
            ("ix_vacancy_candidate_events_created_by_id", ["created_by_id"]),
        ]
        for idx_name, cols in event_indexes:
            op.create_index(idx_name, "vacancy_candidate_events", cols, unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "vacancy_candidate_events" in tables:
        for idx_name in _get_existing_indexes(inspector, "vacancy_candidate_events"):
            op.drop_index(idx_name, table_name="vacancy_candidate_events")
        op.drop_table("vacancy_candidate_events")

    if "vacancy_history" in tables:
        existing_idxs = _get_existing_indexes(inspector, "vacancy_history")
        for idx_name in (
            "ix_vacancy_history_project_id_snapshot",
            "ix_vacancy_history_status_name_snapshot",
            "ix_vacancy_history_recruiter_id_snapshot",
            "ix_vacancy_history_candidate_name_snapshot",
        ):
            if idx_name in existing_idxs:
                op.drop_index(idx_name, table_name="vacancy_history")

        existing_cols = _get_existing_columns(inspector, "vacancy_history")
        for col_name in (
            "project_id_snapshot",
            "status_name_snapshot",
            "recruiter_id_snapshot",
            "candidate_name_snapshot",
            "context_snapshot",
        ):
            if col_name in existing_cols:
                op.drop_column("vacancy_history", col_name)
