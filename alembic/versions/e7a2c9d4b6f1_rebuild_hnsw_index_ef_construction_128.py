"""rebuild hnsw index with ef_construction 128

Revision ID: e7a2c9d4b6f1
Revises: d5f1b8c2a7e4
Create Date: 2026-11-30

Recreates the partial HNSW index on document_chunk.embedding_vector with
ef_construction = 128 instead of 64 (m = 16 and WHERE active unchanged) — see decisions.md
[2026-11-30] "Rebuild the HNSW index with ef_construction = 128". The index is dropped for the
length of the build, so queries run as exact scans until it finishes.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e7a2c9d4b6f1'
down_revision: str | Sequence[str] | None = 'd5f1b8c2a7e4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX_NAME = "ix_document_chunk_embedding_hnsw"


def _rebuild(ef_construction: int) -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    op.execute(f"""
        CREATE INDEX {INDEX_NAME}
        ON document_chunk USING hnsw (embedding_vector vector_cosine_ops)
        WITH (m = 16, ef_construction = {ef_construction})
        WHERE active
    """)


def upgrade() -> None:
    """Upgrade schema."""
    _rebuild(128)


def downgrade() -> None:
    """Downgrade schema."""
    _rebuild(64)
