"""hnsw index on chunk embeddings

Revision ID: d5f1b8c2a7e4
Revises: c4e8a1f2b9d3
Create Date: 2026-11-30

Partial HNSW index on document_chunk.embedding_vector (WHERE active) with cosine
distance, the pgvector defaults m = 16 and ef_construction = 64 — see decisions.md
[2026-11-30] "HNSW index parameters and query setting".

Run it after the bulk load, on a frozen corpus: building the index afterwards is much
faster than inserting into an index that already exists. The search query must keep the
literal ``c.active`` predicate, or the planner cannot use this partial index. Query time
recall is set per session with ``hnsw.ef_search`` (not part of the index).
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd5f1b8c2a7e4'
down_revision: str | Sequence[str] | None = 'c4e8a1f2b9d3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX_NAME = "ix_document_chunk_embedding_hnsw"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(f"""
        CREATE INDEX {INDEX_NAME}
        ON document_chunk USING hnsw (embedding_vector vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
        WHERE active
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
