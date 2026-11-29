"""Cosine top-k vector search over ``document_chunk`` (pgvector)."""

from __future__ import annotations

from typing import Any

import psycopg

from src.config.postgres import connect
from src.config.settings import RETRIEVE_TOP_K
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
