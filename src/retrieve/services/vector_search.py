"""Cosine top-k vector search over ``document_chunk`` (pgvector)."""

from __future__ import annotations

from typing import Any

import psycopg

from src.config.postgres import connect
from src.config.settings import EMBEDDING_DIMENSION, HNSW_EF_SEARCH, RETRIEVE_TOP_K
from src.utils.logger import logger
from src.vo.document_vo import DocumentChunk

# Deactivated documents and chunks are never returned (decisions.md 2026-11-29).
_SEARCH_SQL = """
    SELECT c.chunk_id, c.content, c.reading_order, c.content_hash,
           c.chunk_label, c.chunk_heading_path, c.chunk_region,
           c.created_by, d.document_name,
           c.embedding_vector <=> %s::vector AS distance
    FROM document_chunk c
    JOIN document d ON d.document_id = c.document_id
    WHERE c.active AND d.active
    ORDER BY c.embedding_vector <=> %s::vector
    LIMIT %s;
"""


def similarity_search(
    query_embedding: list[float],
    metadata: dict[str, Any] | None = None,
    top_k: int = RETRIEVE_TOP_K,
) -> list[DocumentChunk]:
    """Return the ``top_k`` chunks closest to ``query_embedding`` by cosine distance.

    ``metadata`` is reserved for filtering and is not applied yet.
    """
    return search_similar_chunks(query_embedding, top_k)


def search_similar_chunks(
    query_embedding: list[float],
    top_k: int = RETRIEVE_TOP_K,
    conn: psycopg.Connection | None = None,
) -> list[DocumentChunk]:
    """Run the search on ``conn``, or on a new connection when none is given."""
    try:
        if conn is None:
            with connect() as own_conn:
                return _run_search(own_conn, query_embedding, top_k)
        return _run_search(conn, query_embedding, top_k)
    except Exception:
        logger.exception("Error searching for similar chunks")
        raise


def _run_search(
    conn: psycopg.Connection, query_embedding: list[float], top_k: int
) -> list[DocumentChunk]:
    with conn.cursor() as cur:
        cur.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(HNSW_EF_SEARCH),))
        cur.execute(_SEARCH_SQL, (query_embedding, query_embedding, top_k))
        return [_to_chunk(row) for row in cur.fetchall()]


def _to_chunk(row: tuple[Any, ...]) -> DocumentChunk:
    return DocumentChunk(
        chunk_id=row[0],
        content=row[1],
        reading_order=row[2],
        content_hash=row[3],
        label=row[4],
        heading_path=row[5],
        region=row[6],
        created_by=row[7],
        document_name=row[8],
        page=_first_page(row[6]),
        score=1.0 - float(row[9]),
    )


def _first_page(region: list[dict[str, Any]] | None) -> int | None:
    """Lowest page number among the chunk's regions, or None if there are none."""
    pages = [
        r["page"] for r in region or [] if isinstance(r, dict) and r.get("page") is not None
    ]
    return min(pages) if pages else None


_HNSW_INDEX_SQL = """
    SELECT indexname FROM pg_indexes
    WHERE tablename = 'document_chunk' AND indexdef ILIKE '%USING hnsw%'
    ORDER BY indexname LIMIT 1;
"""


def hnsw_plan_warning() -> str | None:
    """A warning when an HNSW index exists but the search query would not use it, else None.

    pgvector's cost estimate is not monotonic in ``hnsw.ef_search``, so the planner can switch to a
    sequential scan (exact results, much slower) at some settings and corpus sizes
    (decisions.md 2026-11-30, "Guard"). The plan is checked at the configured ``ef_search`` with a
    placeholder vector: the choice depends on the setting, the table and its statistics, not on the
    vector's values. No HNSW index means an exact scan is intended, so there is nothing to warn about.
    """
    placeholder = [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)
    with connect() as conn, conn.cursor() as cur:
        cur.execute(_HNSW_INDEX_SQL)
        row = cur.fetchone()
        if row is None:
            return None
        index_name = row[0]
        cur.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(HNSW_EF_SEARCH),))
        cur.execute("EXPLAIN " + _SEARCH_SQL, (placeholder, placeholder, RETRIEVE_TOP_K))
        plan = [r[0] for r in cur.fetchall()]
        conn.rollback()
    if any(index_name in line for line in plan):
        return None
    return (
        f"HNSW index {index_name} exists but the search plan at hnsw.ef_search={HNSW_EF_SEARCH} does "
        "not use it, so queries are exact scans (correct but slower). The planner's cost estimate "
        "changes with ef_search, corpus size and pgvector version; check EXPLAIN and ef_search."
    )
