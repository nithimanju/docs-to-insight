"""eval: question, per-question results, eval_run linked to index_version

Revision ID: a3c9e5b7d142
Revises: f6b1c3d8e745
Create Date: 2026-11-15

See decisions.md [2026-11-15] "Eval storage".

- eval_run becomes a run header linked to index_version; the columns index_run_id,
  eval_record_id, metric_value and question_type_id (and their unique constraint)
  are dropped. The table must be empty (no eval has run before this migration).
- New tables: question, eval_run_question, eval_run_question_metric.
- Seeds: SKIPPED status, question_type rows (golden answer_type values), the RETRIEVAL
  eval_type and its eval_record metrics. Metric names must match
  src/eval_run/dto/eval_dto.py::METRIC_NAMES.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3c9e5b7d142'
down_revision: str | Sequence[str] | None = 'f6b1c3d8e745'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_QUESTION_TYPES = (
    ("single_fact", "One fact on one page"),
    ("multi_hop", "Needs two or more locations"),
    ("table_numeric", "A value read from a table"),
    ("unanswerable", "The corpus does not contain the answer"),
    ("ambiguous", "More than one defensible reading"),
)

_METRICS = (
    ("recall@1", "Share of questions with every required location in the top 1"),
    ("recall@5", "Share of questions with every required location in the top 5"),
    ("hit_rate", "Share of questions with every required location in the retrieved set"),
    ("mrr", "Mean reciprocal rank of the first rank covering every required location"),
    ("ndcg@10", "Normalised discounted cumulative gain over the top 10"),
)


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM eval_run) THEN
                RAISE EXCEPTION 'eval_run is not empty; migrate its rows by hand first';
            END IF;
        END $$;
    """)

    # --- eval_run: run header linked to index_version -----------------------
    op.execute(
        "ALTER TABLE eval_run DROP CONSTRAINT uq_eval_run_index_run_record_question_type"
    )
    op.execute("""
        ALTER TABLE eval_run
            DROP COLUMN index_run_id,
            DROP COLUMN eval_record_id,
            DROP COLUMN metric_value,
            DROP COLUMN question_type_id
    """)
    op.execute("""
        ALTER TABLE eval_run
            ADD COLUMN index_version_id INTEGER NOT NULL
                REFERENCES index_version(index_version_id) ON DELETE RESTRICT,
            ADD COLUMN top_k INTEGER NOT NULL,
            ADD COLUMN golden_hash VARCHAR(64) NOT NULL,
            ADD COLUMN git_sha VARCHAR(40),
            ADD COLUMN doc_count INTEGER,
            ADD COLUMN chunk_count INTEGER,
            ADD COLUMN started_at TIMESTAMPTZ,
            ADD COLUMN ended_at TIMESTAMPTZ,
            ADD COLUMN error TEXT
    """)
    op.execute(
        "CREATE INDEX ix_eval_run_index_version_id ON eval_run (index_version_id)"
    )

    # --- question ----------------------------------------------------------
    op.execute("""
        CREATE TABLE question (
            question_id SERIAL PRIMARY KEY,
            question_ref VARCHAR(50) NOT NULL,
            question_type_id INTEGER NOT NULL
                REFERENCES question_type(question_type_id) ON DELETE RESTRICT,
            question_text TEXT NOT NULL,
            answer TEXT NOT NULL,
            source_locations JSONB NOT NULL,
            requires_corpus BOOLEAN NOT NULL,
            notes TEXT,
            created_date TIMESTAMPTZ NOT NULL,
            created_by VARCHAR(255) NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            modified_date TIMESTAMPTZ,
            modified_by VARCHAR(255),
            CONSTRAINT uq_question_ref UNIQUE (question_ref)
        )
    """)
    op.execute("CREATE INDEX ix_question_question_type_id ON question (question_type_id)")

    # --- eval_run_question -------------------------------------------------
    op.execute("""
        CREATE TABLE eval_run_question (
            eval_run_question_id SERIAL PRIMARY KEY,
            eval_run_id INTEGER NOT NULL
                REFERENCES eval_run(eval_run_id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL
                REFERENCES question(question_id) ON DELETE RESTRICT,
            status_id INTEGER NOT NULL REFERENCES status(status_id) ON DELETE RESTRICT,
            hit BOOLEAN,
            match_path VARCHAR(30),
            matched_rank INTEGER,
            retrieved JSONB,
            latency_ms DOUBLE PRECISION,
            error TEXT,
            description TEXT,
            created_date TIMESTAMPTZ NOT NULL,
            created_by VARCHAR(255) NOT NULL,
            CONSTRAINT uq_eval_run_question UNIQUE (eval_run_id, question_id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_eval_run_question_question_id ON eval_run_question (question_id)"
    )
    op.execute(
        "CREATE INDEX ix_eval_run_question_status_id ON eval_run_question (status_id)"
    )

    # --- eval_run_question_metric -----------------------------------------
    op.execute("""
        CREATE TABLE eval_run_question_metric (
            eval_run_question_id INTEGER NOT NULL
                REFERENCES eval_run_question(eval_run_question_id) ON DELETE CASCADE,
            eval_record_id INTEGER NOT NULL
                REFERENCES eval_record(eval_record_id) ON DELETE RESTRICT,
            metric_value DOUBLE PRECISION NOT NULL,
            PRIMARY KEY (eval_run_question_id, eval_record_id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_eval_run_question_metric_eval_record_id "
        "ON eval_run_question_metric (eval_record_id)"
    )

    # --- seeds ---------------------------------------------------------------
    op.execute("""
        INSERT INTO status (status_name, status_description, created_date, created_by)
        VALUES ('SKIPPED', 'Not scored by retrieval metrics', now(), 'system')
        ON CONFLICT (status_name) DO NOTHING
    """)
    for name, description in _QUESTION_TYPES:
        op.execute(f"""
            INSERT INTO question_type
                (question_type, question_type_description, created_date, created_by)
            VALUES ('{name}', '{description}', now(), 'system')
            ON CONFLICT (question_type) DO NOTHING
        """)
    op.execute("""
        INSERT INTO eval_type (eval_name, eval_description, created_date, created_by)
        VALUES ('RETRIEVAL', 'Retrieval quality against the golden set', now(), 'system')
        ON CONFLICT (eval_name) DO NOTHING
    """)
    for name, description in _METRICS:
        op.execute(f"""
            INSERT INTO eval_record
                (eval_type_id, metric_name, eval_description, created_date, created_by)
            SELECT eval_type_id, '{name}', '{description}', now(), 'system'
            FROM eval_type WHERE eval_name = 'RETRIEVAL'
            ON CONFLICT (metric_name) DO NOTHING
        """)


def downgrade() -> None:
    """Downgrade schema (only valid while no eval has run)."""
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM eval_run) THEN
                RAISE EXCEPTION 'eval_run is not empty; remove its rows first';
            END IF;
        END $$;
    """)
    op.execute("DROP TABLE eval_run_question_metric")
    op.execute("DROP TABLE eval_run_question")
    op.execute("DROP TABLE question")
    op.execute("DROP INDEX ix_eval_run_index_version_id")
    op.execute("""
        ALTER TABLE eval_run
            DROP COLUMN index_version_id,
            DROP COLUMN top_k,
            DROP COLUMN golden_hash,
            DROP COLUMN git_sha,
            DROP COLUMN doc_count,
            DROP COLUMN chunk_count,
            DROP COLUMN started_at,
            DROP COLUMN ended_at,
            DROP COLUMN error
    """)
    op.execute("""
        ALTER TABLE eval_run
            ADD COLUMN index_run_id INTEGER NOT NULL
                REFERENCES index_run(index_run_id) ON DELETE RESTRICT,
            ADD COLUMN eval_record_id INTEGER NOT NULL
                REFERENCES eval_record(eval_record_id) ON DELETE RESTRICT,
            ADD COLUMN metric_value DOUBLE PRECISION NOT NULL,
            ADD COLUMN question_type_id INTEGER NOT NULL
                REFERENCES question_type(question_type_id) ON DELETE RESTRICT
    """)
    op.execute("""
        ALTER TABLE eval_run ADD CONSTRAINT uq_eval_run_index_run_record_question_type
            UNIQUE (index_run_id, eval_record_id, question_type_id)
    """)
    op.execute("CREATE INDEX ix_eval_run_index_run_id ON eval_run (index_run_id)")
    op.execute("CREATE INDEX ix_eval_run_eval_record_id ON eval_run (eval_record_id)")
    op.execute(
        "CREATE INDEX ix_eval_run_question_type_id ON eval_run (question_type_id)"
    )
