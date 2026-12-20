"""Deactivate ingested documents and their chunks; keep every row and the index/eval data.

See decisions.md [2026-11-29] "Soft delete: deactivate documents instead of deleting them".

Sets ``active = false`` on the matching ``document`` rows and on their ``document_chunk`` and
``document_confidence`` rows. Nothing is deleted. Queries that read documents filter on
``active`` (vector search, eval pre-flight), so a deactivated document is no longer found.
Only these three tables are updated. To restore a document, set ``active = true`` on those rows again.

The database host in ``src/config/postgres.ini`` is ``db`` (the compose service), so run it
inside the dev container:

    docker exec doc-intel-dev sh -c "cd /workspace && python -m src.utils.script.sql.del_document"
    ... del_document --yes                          # deactivate every active document
    ... del_document --document-name a.pdf --yes    # only these documents (repeatable)
    ... del_document --dbname some_other_db         # target another database

Without ``--yes`` it only reports the active counts.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Any

import psycopg

from src.cache.read_cache import build_read_cache
from src.config.postgres import config

CHILD_TABLES = ("document_chunk", "document_confidence")


@dataclass
class Counts:
    documents: int
    chunks: int
    confidences: int


def _and_names(names: list[str] | None) -> tuple[str, tuple[Any, ...]]:
    return (" AND document_name = ANY(%s)", (names,)) if names else ("", ())


def count_targets(conn: psycopg.Connection, names: list[str] | None = None) -> Counts:
    """Active rows a deactivation with the same filter would change (or still would)."""
    extra, params = _and_names(names)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM document WHERE active{extra}", params)
        documents = cur.fetchone()[0]
        cur.execute(
            f"SELECT count(*) FROM document_chunk WHERE active AND document_id IN "
            f"(SELECT document_id FROM document WHERE active{extra})",
            params,
        )
        chunks = cur.fetchone()[0]
        cur.execute(
            f"SELECT count(*) FROM document_confidence WHERE active AND document_id IN "
            f"(SELECT document_id FROM document WHERE active{extra})",
            params,
        )
        confidences = cur.fetchone()[0]
    return Counts(documents, chunks, confidences)


def parsed_ids_of_active(conn: psycopg.Connection, names: list[str] | None = None) -> list[int]:
    """parsed_document_ids of the active documents a deactivation would change."""
    extra, params = _and_names(names)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT parsed_document_id FROM document "
            f"WHERE active AND parsed_document_id IS NOT NULL{extra}",
            params,
        )
        return [row[0] for row in cur.fetchall()]


def clear_read_cache(parsed_document_ids: list[int]) -> None:
    """Make the API's read cache drop the list and these documents (decisions.md, DOC-17)."""
    cache = build_read_cache()
    cache.bump("list:")
    for parsed_document_id in parsed_document_ids:
        cache.bump(f"doc:{parsed_document_id}:")


def deactivate_documents(
    conn: psycopg.Connection, names: list[str] | None = None, by: str = "del_document"
) -> int:
    """Set ``active = false`` on matching documents and their children; return documents changed.

    Runs in the caller's transaction; the caller commits or rolls back.
    """
    extra, params = _and_names(names)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE document SET active = false, modified_date = now(), modified_by = %s "
            f"WHERE active{extra} RETURNING document_id",
            (by, *params),
        )
        ids = [row[0] for row in cur.fetchall()]
        if ids:
            for table in CHILD_TABLES:  # fixed names, not user input
                cur.execute(
                    f"UPDATE {table} SET active = false, modified_date = now(), modified_by = %s "
                    "WHERE active AND document_id = ANY(%s)",
                    (by, ids),
                )
    return len(ids)


def _connect(dbname: str | None) -> psycopg.Connection:
    params = config()
    if dbname:
        params["dbname"] = dbname
    return psycopg.connect(**params)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--yes", action="store_true", help="really deactivate (default: dry run)")
    parser.add_argument("--document-name", action="append", dest="names", metavar="NAME",
                        help="only this document_name (repeatable); default is every active document")
    parser.add_argument("--dbname", help="database name; default from src/config/postgres.ini")
    args = parser.parse_args(argv)

    with _connect(args.dbname) as conn:
        target = f"{conn.info.host}/{conn.info.dbname}"
        before = count_targets(conn, args.names)
        scope = f"{len(args.names)} named document(s)" if args.names else "every active document"
        print(f"target: {target}   scope: {scope}")
        print(f"active before: {before.documents} document(s), {before.chunks} chunk(s), "
              f"{before.confidences} confidence row(s)")
        if args.names and before.documents < len(set(args.names)):
            print("note: some --document-name values matched no active document")
        if before.documents == 0:
            print("nothing to deactivate")
            return 0
        if not args.yes:
            print("dry run; pass --yes to deactivate")
            return 0
        try:
            parsed_ids = parsed_ids_of_active(conn, args.names)
            deactivate_documents(conn, args.names)
            after = count_targets(conn, args.names)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        clear_read_cache(parsed_ids)
        print(f"active after:  {after.documents} document(s), {after.chunks} chunk(s), "
              f"{after.confidences} confidence row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
