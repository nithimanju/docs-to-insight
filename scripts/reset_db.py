"""Truncate transactional data (documents, chunks, runs) and restart their ids.

Run inside the dev container from the repo root:

    python scripts/reset_db.py                    # prompts before deleting
    python scripts/reset_db.py --yes              # no prompt
    python scripts/reset_db.py --include-versions # also wipe index_version + configs

Catalog/reference tables (status, parser, chunker, embedder, eval_type,
question_type) are never touched. Tables are listed explicitly and CASCADE is
not used, so a new table with a foreign key into these fails loudly instead of
being silently emptied.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from psycopg import sql  # noqa: E402

from src.config.postgres import connect  # noqa: E402

# Transactional tables: documents, their chunks/confidences, and index/eval runs.
TRANSACTIONAL_TABLES = [
    "document_chunk",
    "document_confidence",
    "document",
    "eval_record",
    "eval_run",
    "index_run",
]

# Per-index-configuration rows. Optional, because index_version is a catalog-like
# record that other rows are meant to reference.
VERSION_TABLES = [
    "index_chunker_config",
    "index_embedder_config",
    "index_parser_config",
    "index_version",
]


def main() -> int:
    args = _parse_args()
    tables = TRANSACTIONAL_TABLES + (VERSION_TABLES if args.include_versions else [])

    with connect() as conn:
        print("Rows to delete:")
        for table in tables:
            count = conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            ).fetchone()[0]
            print(f"  {table:<24}{count:>8}")

        if not args.yes and input("Truncate these tables? type 'yes': ").strip() != "yes":
            print("Aborted.")
            return 1

        # One statement so FK-linked tables are truncated together, atomically.
        conn.execute(
            sql.SQL("TRUNCATE {} RESTART IDENTITY").format(
                sql.SQL(", ").join(sql.Identifier(t) for t in tables)
            )
        )
    print(f"Truncated {len(tables)} tables; ids restarted.")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--yes", "-y", action="store_true", help="skip the confirmation prompt")
    parser.add_argument(
        "--include-versions",
        action="store_true",
        help="also truncate index_version and its parser/chunker/embedder config rows",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(main())
