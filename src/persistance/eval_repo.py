"""Persistence for question, eval_run, eval_run_question and eval_run_question_metric."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from src.eval_run.dto.eval_dto import QuestionOutcome
from src.persistance.catalog_repo import ensure_status
from src.vo.catalog_vo import STATUS_COMPLETED, STATUS_FAILURE, STATUS_RUNNING, Status


def _now() -> datetime:
    return datetime.now(UTC)


def _status_id(conn: psycopg.Connection, name: str, created_by: str) -> int:
    return ensure_status(conn, Status(name=name, created_by=created_by)).status_id


# --- question ---------------------------------------------------------------


def upsert_questions(
    conn: psycopg.Connection, questions: list[dict[str, Any]], created_by: str = "system"
) -> dict[str, int]:
    """Insert or update ``question`` rows from the golden file. No commit.

    Returns ``question_ref -> question_id``.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT question_type, question_type_id FROM question_type")
        type_ids = dict(cur.fetchall())
        ids: dict[str, int] = {}
        for q in questions:
            type_id = type_ids.get(q["answer_type"])
            if type_id is None:
                raise ValueError(f"unknown answer_type {q['answer_type']!r} for {q['id']}")
            cur.execute(
                """
                INSERT INTO question
                    (question_ref, question_type_id, question_text, answer, source_locations,
                     requires_corpus, notes, created_date, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (question_ref) DO UPDATE SET
                    question_type_id = EXCLUDED.question_type_id,
                    question_text = EXCLUDED.question_text,
                    answer = EXCLUDED.answer,
                    source_locations = EXCLUDED.source_locations,
                    requires_corpus = EXCLUDED.requires_corpus,
                    notes = EXCLUDED.notes,
                    modified_date = EXCLUDED.created_date,
                    modified_by = EXCLUDED.created_by
                RETURNING question_id
                """,
                (
                    q["id"],
                    type_id,
                    q["question"],
                    q["answer"],
                    Jsonb(q.get("source_locations", [])),
                    bool(q.get("requires_corpus", True)),
                    q.get("notes"),
                    _now(),
                    created_by,
                ),
            )
            ids[q["id"]] = cur.fetchone()[0]
    return ids


# --- pre-flight ---------------------------------------------------------------


def preflight_snapshot(conn: psycopg.Connection, index_version_id: int) -> dict[str, Any]:
    """Facts the eval service needs before sending any request (active rows only).

    Keys: ``version_exists``, ``foreign_documents`` (documents from other versions),
    ``duplicate_hashes`` (source_hash values present more than once), ``doc_count``,
    ``chunk_count`` and ``document_names`` (names present in the database).
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM index_version WHERE index_version_id = %s", (index_version_id,)
        )
        version_exists = cur.fetchone() is not None
        cur.execute(
            """
            SELECT count(*) FROM document d
            JOIN index_run r ON r.index_run_id = d.index_run_id
            WHERE d.active AND r.index_version_id <> %s
            """,
            (index_version_id,),
        )
        foreign_documents = cur.fetchone()[0]
        cur.execute(
            "SELECT source_hash FROM document WHERE active GROUP BY source_hash HAVING count(*) > 1"
        )
        duplicate_hashes = [row[0] for row in cur.fetchall()]
        cur.execute("SELECT count(*) FROM document WHERE active")
        doc_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM document_chunk WHERE active")
        chunk_count = cur.fetchone()[0]
        cur.execute("SELECT DISTINCT document_name FROM document WHERE active")
        document_names = {row[0] for row in cur.fetchall()}
    return {
        "version_exists": version_exists,
        "foreign_documents": foreign_documents,
        "duplicate_hashes": duplicate_hashes,
        "doc_count": doc_count,
        "chunk_count": chunk_count,
        "document_names": document_names,
    }


# --- eval_run -------------------------------------------------------------------


def create_eval_run(
    conn: psycopg.Connection,
    *,
    index_version_id: int,
    top_k: int,
    golden_hash: str,
    git_sha: str | None,
    created_by: str,
) -> int:
    """Insert the RUNNING run header and commit, so a crash still leaves a record."""
    try:
        status_id = _status_id(conn, STATUS_RUNNING, created_by)
        now = _now()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO eval_run
                    (index_version_id, status_id, top_k, golden_hash, git_sha,
                     started_at, created_date, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING eval_run_id
                """,
                (index_version_id, status_id, top_k, golden_hash, git_sha, now, now, created_by),
            )
            run_id = cur.fetchone()[0]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return run_id


def fail_eval_run(
    conn: psycopg.Connection,
    run_id: int,
    error: str,
    created_by: str,
    *,
    doc_count: int | None = None,
    chunk_count: int | None = None,
) -> None:
    """Mark the run FAILURE with a reason and commit."""
    try:
        status_id = _status_id(conn, STATUS_FAILURE, created_by)
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE eval_run
                SET status_id = %s, error = %s, ended_at = %s,
                    doc_count = coalesce(%s, doc_count), chunk_count = coalesce(%s, chunk_count)
                WHERE eval_run_id = %s
                """,
                (status_id, error[:4000], _now(), doc_count, chunk_count, run_id),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def write_results(
    conn: psycopg.Connection,
    run_id: int,
    outcomes: list[QuestionOutcome],
    question_ids: dict[str, int],
    *,
    doc_count: int,
    chunk_count: int,
    created_by: str,
) -> str:
    """Insert every per-question row and finish the run in ONE transaction.

    Returns the final run status (COMPLETED, or FAILURE if any question failed).
    Nothing is written if any statement fails.
    """
    failed = [o for o in outcomes if o.status == STATUS_FAILURE]
    final_status = STATUS_FAILURE if failed else STATUS_COMPLETED
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT metric_name, eval_record_id FROM eval_record")
            record_ids = dict(cur.fetchall())
        status_ids: dict[str, int] = {}
        now = _now()
        with conn.cursor() as cur:
            for o in outcomes:
                if o.status not in status_ids:
                    status_ids[o.status] = _status_id(conn, o.status, created_by)
                res = o.resolution
                cur.execute(
                    """
                    INSERT INTO eval_run_question
                        (eval_run_id, question_id, status_id, hit, match_path, matched_rank,
                         retrieved, latency_ms, error, description, created_date, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING eval_run_question_id
                    """,
                    (
                        run_id,
                        question_ids[o.question_ref],
                        status_ids[o.status],
                        res.hit if res else None,
                        match_path(res) if res else None,
                        res.matched_rank if res else None,
                        Jsonb(o.retrieved),
                        o.latency_ms,
                        o.error,
                        o.description,
                        now,
                        created_by,
                    ),
                )
                row_id = cur.fetchone()[0]
                for name, value in o.metrics.items():
                    if name not in record_ids:
                        raise ValueError(f"metric {name!r} has no eval_record row")
                    cur.execute(
                        "INSERT INTO eval_run_question_metric "
                        "(eval_run_question_id, eval_record_id, metric_value) VALUES (%s, %s, %s)",
                        (row_id, record_ids[name], float(value)),
                    )
            final_status_id = _status_id(conn, final_status, created_by)
            cur.execute(
                """
                UPDATE eval_run
                SET status_id = %s, doc_count = %s, chunk_count = %s, ended_at = %s, error = %s
                WHERE eval_run_id = %s
                """,
                (
                    final_status_id,
                    doc_count,
                    chunk_count,
                    _now(),
                    f"{len(failed)} question(s) failed" if failed else None,
                    run_id,
                ),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return final_status


def match_path(resolution: Any) -> str | None:
    """Single path label for a question: quote, page_fallback, mixed, or None."""
    paths = resolution.paths_used
    if not paths:
        return None
    return paths[0] if len(paths) == 1 else "mixed"
