"""parsed_document.item_count and text_chars, backfilled from parsed_content

Revision ID: 9d4b7e2c1f06
Revises: 8c2e5f1a9b47
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "9d4b7e2c1f06"
down_revision: str | Sequence[str] | None = "8c2e5f1a9b47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE parsed_document
            ADD COLUMN item_count INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0),
            ADD COLUMN text_chars BIGINT NOT NULL DEFAULT 0 CHECK (text_chars >= 0)
    """)
    op.execute("""
        UPDATE parsed_document AS pd
        SET item_count = counts.item_count, text_chars = counts.text_chars
        FROM (
            SELECT pc.parsed_document_id,
                   count(*) AS item_count,
                   coalesce(sum(length(pc.content)) FILTER (WHERE t.spoken), 0) AS text_chars
            FROM parsed_content AS pc
            JOIN parsed_content_type AS t USING (parsed_content_type_id)
            JOIN parsed_document AS d
              ON d.parsed_document_id = pc.parsed_document_id
             AND pc.version = d.current_version
            GROUP BY pc.parsed_document_id
        ) AS counts
        WHERE pd.parsed_document_id = counts.parsed_document_id
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE parsed_document DROP COLUMN text_chars, DROP COLUMN item_count")
