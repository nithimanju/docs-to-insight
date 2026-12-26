"""parsed_document.spoken_policy, the override sent at ingest

Revision ID: b2f7c4e9a105
Revises: 9d4b7e2c1f06
Create Date: 2026-12-27
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b2f7c4e9a105"
down_revision: str | Sequence[str] | None = "9d4b7e2c1f06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE parsed_document ADD COLUMN spoken_policy JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE parsed_document DROP COLUMN spoken_policy")
