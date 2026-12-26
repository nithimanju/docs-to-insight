"""Read queries for parsed documents: list, metadata and content.

A parsed document is visible when it has content at the given content version and an active
``document`` row under the given index version.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from src.config.postgres import connect

_VISIBLE = """
    pd.active
    AND pd.current_version = %(content_version)s
    AND d.document_id IS NOT NULL
"""

_LATEST_ACTIVE_DOCUMENT = """
    LEFT JOIN LATERAL (
        SELECT doc.document_id, s.status_name
        FROM document AS doc
        JOIN status AS s ON s.status_id = doc.status_id
        WHERE doc.parsed_document_id = pd.parsed_document_id
          AND doc.active
          AND doc.index_version_id = %(index_version_id)s
        ORDER BY doc.document_id DESC
        LIMIT 1
    ) AS d ON TRUE
"""


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _query(
    sql: str, params: dict[str, Any], conn: psycopg.Connection | None
) -> list[dict[str, Any]]:
    if conn is None:
        with connect() as own_conn:
            return _query(sql, params, own_conn)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def list_documents(
    name_query: str,
    after: int,
    limit: int,
    index_version_id: int,
    content_version: int,
    conn: psycopg.Connection | None = None,
) -> list[dict[str, Any]]:
    """Visible documents whose name contains ``name_query``, with id > ``after``, by id."""
    sql = f"""
        SELECT pd.parsed_document_id, pd.name, pd.mime_type, pd.created_date
        FROM parsed_document AS pd
        {_LATEST_ACTIVE_DOCUMENT}
        WHERE {_VISIBLE}
          AND pd.name ILIKE %(pattern)s ESCAPE '\\'
          AND pd.parsed_document_id > %(after)s
        ORDER BY pd.parsed_document_id
        LIMIT %(limit)s
    """
    params = {
        "pattern": f"%{_escape_like(name_query)}%",
        "after": after,
        "limit": limit,
        "index_version_id": index_version_id,
        "content_version": content_version,
    }
    return _query(sql, params, conn)


def fetch_metadata(
    parsed_document_id: int,
    index_version_id: int,
    content_version: int,
    conn: psycopg.Connection | None = None,
) -> dict[str, Any] | None:
    sql = f"""
        SELECT pd.parsed_document_id, pd.name, pd.source AS source_path, pd.sha AS sha256,
               pd.mime_type, pd.size_bytes, pd.item_count, pd.text_chars, pd.created_by,
               pd.created_date, d.document_id, d.status_name AS document_status,
               coalesce(pd.spoken_policy, '{{}}'::jsonb) AS spoken_policy
        FROM parsed_document AS pd
        {_LATEST_ACTIVE_DOCUMENT}
        WHERE {_VISIBLE} AND pd.parsed_document_id = %(parsed_document_id)s
    """
    params = {
        "parsed_document_id": parsed_document_id,
        "index_version_id": index_version_id,
        "content_version": content_version,
    }
    rows = _query(sql, params, conn)
    return rows[0] if rows else None


def fetch_content(
    parsed_document_id: int,
    content_version: int,
    after: int,
    limit: int | None,
    conn: psycopg.Connection | None = None,
) -> list[dict[str, Any]]:
    """Content rows with reading_order > ``after``, in reading order; all of them if no limit."""
    sql = """
        SELECT pc.parsed_content_id, pc.reading_order, pc.stable_ref,
               t.content_type, t.spoken, pc.content AS text, pc.parent_id,
               pc.heading_path, pc.page_no, pc.bbox,
               coalesce(parent_type.content_type = 'inline', FALSE) AS is_inline
        FROM parsed_content AS pc
        JOIN parsed_content_type AS t
          ON t.parsed_content_type_id = pc.parsed_content_type_id
        LEFT JOIN parsed_content AS parent ON parent.parsed_content_id = pc.parent_id
        LEFT JOIN parsed_content_type AS parent_type
          ON parent_type.parsed_content_type_id = parent.parsed_content_type_id
        WHERE pc.parsed_document_id = %(parsed_document_id)s
          AND pc.version = %(content_version)s
          AND pc.active
          AND pc.reading_order > %(after)s
        ORDER BY pc.reading_order
        LIMIT %(limit)s
    """
    params = {
        "parsed_document_id": parsed_document_id,
        "content_version": content_version,
        "after": after,
        "limit": limit,
    }
    return _query(sql, params, conn)
