"""Persistence for parsed_document and parsed_content."""

from __future__ import annotations

import hashlib
import threading

import psycopg
from psycopg.types.json import Jsonb

from src.config.postgres import connect
from src.ingest.docling.models import ParsedItem
from src.vo.parsed_vo import ParsedDocument

_content_type_cache: dict[str, tuple[int, bool]] = {}
_content_type_lock = threading.Lock()


def _load_content_types(conn: psycopg.Connection) -> dict[str, tuple[int, bool]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT content_type, parsed_content_type_id, spoken FROM parsed_content_type"
        )
        return {label: (type_id, spoken) for label, type_id, spoken in cur.fetchall()}


def _content_types(conn: psycopg.Connection, labels: set[str]) -> dict[str, tuple[int, bool]]:
    """Cached label -> (id, spoken) map; reloaded only when a label is missing."""
    global _content_type_cache
    with _content_type_lock:
        if not labels <= _content_type_cache.keys():
            _content_type_cache = _load_content_types(conn)
        unknown = sorted(labels - _content_type_cache.keys())
        if unknown:
            raise ValueError(f"parsed_content_type has no row for labels {unknown}")
        return _content_type_cache


def _upsert_parsed_document(conn: psycopg.Connection, parsed: ParsedDocument) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO parsed_document (name, source, sha, mime_type, size_bytes, created_by, "
            "spoken_policy) VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (sha) DO UPDATE SET spoken_policy = "
            "COALESCE(EXCLUDED.spoken_policy, parsed_document.spoken_policy) "
            "RETURNING parsed_document_id",
            (
                parsed.name,
                parsed.source,
                parsed.sha,
                parsed.mime_type,
                parsed.size_bytes,
                parsed.created_by,
                None if parsed.spoken_policy is None else Jsonb(parsed.spoken_policy),
            ),
        )
        parsed.parsed_document_id = cur.fetchone()[0]


def _set_version_and_counts(
    conn: psycopg.Connection,
    parsed: ParsedDocument,
    items: list[ParsedItem],
    types: dict[str, tuple[int, bool]],
) -> None:
    parsed.item_count = len(items)
    parsed.text_chars = sum(len(i.text) for i in items if types[i.label][1])
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE parsed_document SET current_version = %s, item_count = %s, text_chars = %s, "
            "modified_date = now(), modified_by = %s WHERE parsed_document_id = %s",
            (
                parsed.current_version,
                parsed.item_count,
                parsed.text_chars,
                parsed.created_by,
                parsed.parsed_document_id,
            ),
        )


def _existing_content_ids(conn: psycopg.Connection, parsed: ParsedDocument) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT stable_ref, parsed_content_id FROM parsed_content "
            "WHERE parsed_document_id = %s AND version = %s",
            (parsed.parsed_document_id, parsed.current_version),
        )
        return dict(cur.fetchall())


def _insert_content(
    conn: psycopg.Connection,
    parsed: ParsedDocument,
    items: list[ParsedItem],
    types: dict[str, tuple[int, bool]],
) -> dict[str, int]:
    ids: dict[str, int] = {}
    with conn.cursor() as cur:
        for order, item in enumerate(items):
            cur.execute(
                "INSERT INTO parsed_content (parsed_document_id, version, "
                "parsed_content_type_id, content, reading_order, stable_ref, parent_id, "
                "heading_path, page_no, bbox, content_hash, created_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "RETURNING parsed_content_id",
                (
                    parsed.parsed_document_id,
                    parsed.current_version,
                    types[item.label][0],
                    item.text,
                    order,
                    item.stable_ref,
                    ids.get(item.parent_ref) if item.parent_ref else None,
                    Jsonb(item.heading_path),
                    item.page_no,
                    Jsonb(item.bbox) if item.bbox is not None else None,
                    hashlib.sha256(item.text.encode("utf-8")).hexdigest(),
                    parsed.created_by,
                ),
            )
            ids[item.stable_ref] = cur.fetchone()[0]
    return ids


def save_parsed(
    parsed: ParsedDocument,
    items: list[ParsedItem],
    conn: psycopg.Connection | None = None,
) -> dict[str, int]:
    """Insert or reuse the parsed_document by sha, and its content at ``parsed.current_version``.

    Fills ``parsed.parsed_document_id``, ``item_count`` and ``text_chars``; returns
    ``{stable_ref: parsed_content_id}``. Content already stored for that version is reused.
    """
    if conn is None:
        with connect() as own_conn:
            return save_parsed(parsed, items, own_conn)
    try:
        types = _content_types(conn, {i.label for i in items})
        _upsert_parsed_document(conn, parsed)
        ids = _existing_content_ids(conn, parsed) or _insert_content(conn, parsed, items, types)
        _set_version_and_counts(conn, parsed, items, types)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ids
