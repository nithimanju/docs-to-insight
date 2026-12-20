"""parsed document, parsed content type, parsed content and chunk-content map

Revision ID: 36f94856abe4
Revises: f1b4d8a3c5e7
Create Date: 2026-12-20
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "36f94856abe4"
down_revision: str | Sequence[str] | None = "f1b4d8a3c5e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# docling-core 2.108.0 DocItemLabel values; False = not read aloud.
CONTENT_TYPES: list[tuple[str, bool]] = [
    ("caption", True),
    ("chart", False),
    ("checkbox_selected", True),
    ("checkbox_unselected", True),
    ("code", True),
    ("document_index", True),
    ("empty_value", False),
    ("field_heading", True),
    ("field_hint", True),
    ("field_item", True),
    ("field_key", True),
    ("field_region", True),
    ("field_value", True),
    ("footnote", True),
    ("form", True),
    ("formula", True),
    ("grading_scale", True),
    ("handwritten_text", True),
    ("key_value_region", True),
    ("list_item", True),
    ("marker", False),
    ("page_footer", False),
    ("page_header", False),
    ("paragraph", True),
    ("picture", False),
    ("reference", True),
    ("section_header", True),
    ("table", True),
    ("text", True),
    ("title", True),
    ("track", True),
]

_AUDIT = """
            created_date TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_by VARCHAR(255) NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            modified_date TIMESTAMPTZ,
            modified_by VARCHAR(255)"""


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(f"""
        CREATE TABLE parsed_document (
            parsed_document_id SERIAL PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            source TEXT NOT NULL,
            sha VARCHAR(64) NOT NULL,
            mime_type VARCHAR(100) NOT NULL,
            size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
            current_version INTEGER NOT NULL DEFAULT 1 CHECK (current_version >= 1),{_AUDIT},
            CONSTRAINT uq_parsed_document_sha UNIQUE (sha)
        )
    """)

    op.execute(f"""
        CREATE TABLE parsed_content_type (
            parsed_content_type_id SERIAL PRIMARY KEY,
            content_type VARCHAR(50) NOT NULL,
            spoken BOOLEAN NOT NULL,{_AUDIT},
            CONSTRAINT uq_parsed_content_type_content_type UNIQUE (content_type)
        )
    """)
    values = ",\n".join(
        f"('{name}', {str(spoken).upper()}, 'system')" for name, spoken in CONTENT_TYPES
    )
    op.execute(f"""
        INSERT INTO parsed_content_type (content_type, spoken, created_by)
        VALUES
        {values}
        ON CONFLICT (content_type) DO NOTHING
    """)

    op.execute(f"""
        CREATE TABLE parsed_content (
            parsed_content_id BIGSERIAL PRIMARY KEY,
            parsed_document_id INTEGER NOT NULL
                REFERENCES parsed_document(parsed_document_id) ON DELETE CASCADE,
            version INTEGER NOT NULL CHECK (version >= 1),
            parsed_content_type_id INTEGER NOT NULL
                REFERENCES parsed_content_type(parsed_content_type_id) ON DELETE RESTRICT,
            content TEXT NOT NULL,
            reading_order INTEGER NOT NULL CHECK (reading_order >= 0),
            stable_ref VARCHAR(100) NOT NULL,
            parent_id BIGINT REFERENCES parsed_content(parsed_content_id) ON DELETE CASCADE,
            heading_path JSONB NOT NULL DEFAULT '[]'::jsonb,
            page_no INTEGER,
            bbox JSONB,
            content_hash VARCHAR(64) NOT NULL,{_AUDIT},
            CONSTRAINT uq_parsed_content_doc_version_order
                UNIQUE (parsed_document_id, version, reading_order),
            CONSTRAINT uq_parsed_content_doc_version_ref
                UNIQUE (parsed_document_id, version, stable_ref),
            CONSTRAINT ck_parsed_content_heading_path_array
                CHECK (jsonb_typeof(heading_path) = 'array')
        )
    """)
    op.execute("CREATE INDEX ix_parsed_content_parent_id ON parsed_content (parent_id)")
    op.execute(
        "CREATE INDEX ix_parsed_content_type_id ON parsed_content (parsed_content_type_id)"
    )

    op.execute(f"""
        CREATE TABLE document_chunk_content_map (
            document_chunk_content_map_id BIGSERIAL PRIMARY KEY,
            chunk_id BIGINT NOT NULL
                REFERENCES document_chunk(chunk_id) ON DELETE CASCADE,
            parsed_content_id BIGINT NOT NULL
                REFERENCES parsed_content(parsed_content_id) ON DELETE CASCADE,
            ordinal SMALLINT NOT NULL CHECK (ordinal >= 0),{_AUDIT},
            CONSTRAINT uq_document_chunk_content_map_pair UNIQUE (chunk_id, parsed_content_id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_document_chunk_content_map_content_id "
        "ON document_chunk_content_map (parsed_content_id)"
    )

    op.execute("""
        ALTER TABLE document
        ADD COLUMN parsed_document_id INTEGER
            REFERENCES parsed_document(parsed_document_id) ON DELETE RESTRICT
    """)
    op.execute(
        "CREATE INDEX ix_document_parsed_document_id ON document (parsed_document_id)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_document_parsed_document_id")
    op.execute("ALTER TABLE document DROP COLUMN parsed_document_id")
    op.execute("DROP TABLE document_chunk_content_map")
    op.execute("DROP TABLE parsed_content")
    op.execute("DROP TABLE parsed_content_type")
    op.execute("DROP TABLE parsed_document")
