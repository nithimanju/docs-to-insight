"""Persistence for parsed_document and parsed_content."""

from __future__ import annotations

import hashlib
import threading

import psycopg
from psycopg.types.json import Jsonb

from src.config.postgres import connect
from src.ingest.docling.models import ParsedItem
from src.vo.parsed_vo import ParsedDocument

_content_type_cache: dict[str, int] = {}
_content_type_lock = threading.Lock()


def _load_content_type_ids(conn: psycopg.Connection) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute("SELECT content_type, parsed_content_type_id FROM parsed_content_type")
        return dict(cur.fetchall())


def _content_type_ids(conn: psycopg.Connection, labels: set[str]) -> dict[str, int]:
    """Cached label -> id map; reloaded from the table only when a label is missing."""
    global _content_type_cache
    with _content_type_lock:
        if not labels <= _content_type_cache.keys():
            _content_type_cache = _load_content_type_ids(conn)
        return _content_type_cache


def _upsert_parsed_document(conn: psycopg.Connection, parsed: ParsedDocument) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO parsed_document (name, source, sha, mime_type, size_bytes, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (sha) DO UPDATE SET sha = EXCLUDED.sha "
            "RETURNING parsed_document_id, current_version",
            (
                parsed.name,
                parsed.source,
                parsed.sha,
                parsed.mime_type,
                parsed.size_bytes,
                parsed.created_by,
            ),
        )
        parsed.parsed_document_id, parsed.current_version = cur.fetchone()


def _existing_content_ids(conn: psycopg.Connection, parsed: ParsedDocument) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT stable_ref, parsed_content_id FROM parsed_content "
            "WHERE parsed_document_id = %s AND version = %s",
            (parsed.parsed_document_id, parsed.current_version),
        )
        return dict(cur.fetchall())


def _insert_content(
    conn: psycopg.Connection, parsed: ParsedDocument, items: list[ParsedItem]
) -> dict[str, int]:
    type_ids = _content_type_ids(conn, {i.label for i in items})
    unknown = sorted({i.label for i in items} - type_ids.keys())
    if unknown:
        raise ValueError(f"parsed_content_type has no row for labels {unknown}")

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
                    type_ids[item.label],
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
    """Insert or reuse the parsed_document by sha, and its current version's content.

    Fills ``parsed.parsed_document_id`` and ``parsed.current_version``; returns
    ``{stable_ref: parsed_content_id}``. Content already stored for that version is reused.
    """
    if conn is None:
        with connect() as own_conn:
            return save_parsed(parsed, items, own_conn)
    try:
        _upsert_parsed_document(conn, parsed)
        ids = _existing_content_ids(conn, parsed) or _insert_content(conn, parsed, items)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ids
