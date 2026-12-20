"""seed Docling group labels into parsed_content_type

Revision ID: 8c2e5f1a9b47
Revises: 36f94856abe4
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "8c2e5f1a9b47"
down_revision: str | Sequence[str] | None = "36f94856abe4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GROUP_TYPES: list[str] = [
    "comment_section",
    "form_area",
    "inline",
    "key_value_area",
    "list",
    "ordered_list",
    "picture_area",
    "section",
    "chapter",
    "sheet",
    "slide",
    "unspecified",
]


def upgrade() -> None:
    values = ",\n".join(f"('{name}', FALSE, 'system')" for name in GROUP_TYPES)
    op.execute(f"""
        INSERT INTO parsed_content_type (content_type, spoken, created_by)
        VALUES
        {values}
        ON CONFLICT (content_type) DO NOTHING
    """)


def downgrade() -> None:
    names = ", ".join(f"'{name}'" for name in GROUP_TYPES)
    op.execute(f"DELETE FROM parsed_content_type WHERE content_type IN ({names})")
