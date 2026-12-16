"""ensure TEAM_LEAD and CITY values exist in PostgreSQL dictionarytype enum

Revision ID: 0022_dict_enum_tl_city
Revises: 0021_finalist_rej_col
Create Date: 2026-12-16 12:20:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "0022_dict_enum_tl_city"
down_revision: Union[str, None] = "0021_finalist_rej_col"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("COMMIT")
    for val in ("TEAM_LEAD", "team_lead", "CITY", "city"):
        op.execute(f"ALTER TYPE dictionarytype ADD VALUE IF NOT EXISTS '{val}'")
    op.execute("BEGIN")


def downgrade() -> None:
    # PostgreSQL ENUM values cannot be removed safely without recreating the type.
    pass
