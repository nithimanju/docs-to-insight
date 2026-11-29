"""document.index_version_id and one active copy per index version

Revision ID: c4e8a1f2b9d3
Revises: a3c9e5b7d142
Create Date: 2026-11-29

See decisions.md [2026-11-29] "One active copy of a document per index version".

- document.index_version_id (NOT NULL, FK) is back-filled from index_run.
- Two partial unique indexes on active rows: (index_version_id, document_name) and
  (index_version_id, source_hash). Deactivated documents are exempt.
- If active duplicates already exist the migration stops with a message; deactivate them
  first (python -m src.utils.script.sql.del_document --document-name ... --yes).
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4e8a1f2b9d3'
down_revision: str | Sequence[str] | None = 'a3c9e5b7d142'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TABLE document ADD COLUMN index_version_id INTEGER")
    op.execute("""
        UPDATE document d SET index_version_id = r.index_version_id
        FROM index_run r WHERE r.index_run_id = d.index_run_id
    """)
    op.execute("""
        DO $$
        DECLARE dup_names integer; dup_hashes integer;
        BEGIN
            SELECT count(*) INTO dup_names FROM (
                SELECT 1 FROM document WHERE active
                GROUP BY index_version_id, document_name HAVING count(*) > 1) t;
            SELECT count(*) INTO dup_hashes FROM (
                SELECT 1 FROM document WHERE active
                GROUP BY index_version_id, source_hash HAVING count(*) > 1) t;
            IF dup_names > 0 OR dup_hashes > 0 THEN
                RAISE EXCEPTION
                    'active duplicate documents exist (% by name, % by content) within one index '
                    'version; deactivate them first with src.utils.script.sql.del_document',
                    dup_names, dup_hashes;
            END IF;
        END $$;
    """)
    op.execute("ALTER TABLE document ALTER COLUMN index_version_id SET NOT NULL")
    op.execute("""
        ALTER TABLE document ADD CONSTRAINT fk_document_index_version
            FOREIGN KEY (index_version_id) REFERENCES index_version(index_version_id)
            ON DELETE RESTRICT
    """)
    op.execute("CREATE INDEX ix_document_index_version_id ON document (index_version_id)")
    op.execute("""
        CREATE UNIQUE INDEX uq_document_version_name_active
            ON document (index_version_id, document_name) WHERE active
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_document_version_hash_active
            ON document (index_version_id, source_hash) WHERE active
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX uq_document_version_hash_active")
    op.execute("DROP INDEX uq_document_version_name_active")
    op.execute("DROP INDEX ix_document_index_version_id")
    op.execute("ALTER TABLE document DROP CONSTRAINT fk_document_index_version")
    op.execute("ALTER TABLE document DROP COLUMN index_version_id")
