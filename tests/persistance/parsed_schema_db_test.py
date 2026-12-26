"""DOC-13 migration against a real Postgres.

Opt-in: runs only with DB_TESTS=1 and a reachable Postgres (the dev `db` container).
It creates a scratch database ``doc_intel_test``, runs every migration into it in a
subprocess, checks the constraints, then drops it. The real database is never touched.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("DB_TESTS") != "1", reason="set DB_TESTS=1 to run"),
]

psycopg = pytest.importorskip("psycopg")
errors = psycopg.errors

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DB = "doc_intel_test"
HOST = os.getenv("DB_TESTS_HOST", "localhost")


def _conninfo(dbname: str) -> str:
    from src.config import settings

    return (
        f"host={HOST} port={settings.POSTGRES_PORT} user={settings.POSTGRES_USER} "
        f"password={settings.POSTGRES_PASSWORD} dbname={dbname}"
    )


def _alembic(*args: str) -> None:
    env = {**os.environ, "POSTGRES_DB": TEST_DB, "POSTGRES_HOST": HOST}
    subprocess.run(
        [sys.executable, "-m", "alembic", *args], cwd=REPO_ROOT, env=env, check=True
    )


def _recreate_db() -> None:
    with psycopg.connect(_conninfo("postgres"), autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")


@pytest.fixture(scope="module")
def migrated() -> Iterator[None]:
    _recreate_db()
    _alembic("upgrade", "head")
    yield
    with psycopg.connect(_conninfo("postgres"), autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture
def conn(migrated: None) -> Iterator[psycopg.Connection]:
    with psycopg.connect(_conninfo(TEST_DB)) as connection:
        yield connection
        connection.rollback()  # each test leaves nothing behind


def _parsed_document(conn: psycopg.Connection, sha: str = "a" * 64) -> int:
    row = conn.execute(
        "INSERT INTO parsed_document (name, source, sha, mime_type, size_bytes, created_by) "
        "VALUES ('a.pdf', 'originals/aa/a.pdf', %s, 'application/pdf', 10, 'test') "
        "RETURNING parsed_document_id",
        (sha,),
    ).fetchone()
    return row[0]


def _content(
    conn: psycopg.Connection,
    doc_id: int,
    *,
    version: int = 1,
    order: int = 0,
    ref: str = "#/texts/0",
    content_type: str = "text",
    heading_path: str = "[]",
) -> int:
    row = conn.execute(
        "INSERT INTO parsed_content (parsed_document_id, version, parsed_content_type_id, "
        "content, reading_order, stable_ref, heading_path, content_hash, created_by) "
        "SELECT %s, %s, parsed_content_type_id, 'hello', %s, %s, %s::jsonb, 'h', 'test' "
        "FROM parsed_content_type WHERE content_type = %s RETURNING parsed_content_id",
        (doc_id, version, order, ref, heading_path, content_type),
    ).fetchone()
    return row[0]


def test_content_types_are_seeded(conn: psycopg.Connection) -> None:
    rows = dict(conn.execute("SELECT content_type, spoken FROM parsed_content_type"))
    assert len(rows) == 43
    assert rows["section_header"] is True
    assert rows["page_header"] is False
    assert rows["picture"] is False


def test_sha_is_unique(conn: psycopg.Connection) -> None:
    _parsed_document(conn)
    with pytest.raises(errors.UniqueViolation):
        _parsed_document(conn)


def test_reading_order_is_unique_per_version(conn: psycopg.Connection) -> None:
    doc = _parsed_document(conn)
    _content(conn, doc, order=0, ref="#/texts/0")
    _content(conn, doc, version=2, order=0, ref="#/texts/0")  # same order, new version: ok
    with pytest.raises(errors.UniqueViolation):
        _content(conn, doc, order=0, ref="#/texts/1")


def test_stable_ref_is_unique_per_version(conn: psycopg.Connection) -> None:
    doc = _parsed_document(conn)
    _content(conn, doc, order=0, ref="#/texts/0")
    with pytest.raises(errors.UniqueViolation):
        _content(conn, doc, order=1, ref="#/texts/0")


def test_same_stable_ref_in_two_documents_is_allowed(conn: psycopg.Connection) -> None:
    _content(conn, _parsed_document(conn, "a" * 64), ref="#/texts/0")
    _content(conn, _parsed_document(conn, "b" * 64), ref="#/texts/0")


def test_heading_path_must_be_an_array(conn: psycopg.Connection) -> None:
    doc = _parsed_document(conn)
    _content(conn, doc, heading_path='["1 Intro", "1.2 Scope"]')
    with pytest.raises(errors.CheckViolation):
        _content(conn, doc, order=1, ref="#/texts/1", heading_path='"1 Intro"')


def test_chunk_content_pair_is_unique(conn: psycopg.Connection) -> None:
    doc = _parsed_document(conn)
    content_id = _content(conn, doc)
    chunk_id = _chunk(conn)
    insert = (
        "INSERT INTO document_chunk_content_map (chunk_id, parsed_content_id, ordinal, "
        "created_by) VALUES (%s, %s, 0, 'test')"
    )
    conn.execute(insert, (chunk_id, content_id))
    with pytest.raises(errors.UniqueViolation):
        conn.execute(insert, (chunk_id, content_id))


def test_deleting_a_parsed_document_removes_its_content(conn: psycopg.Connection) -> None:
    doc = _parsed_document(conn)
    _content(conn, doc)
    conn.execute("DELETE FROM parsed_document WHERE parsed_document_id = %s", (doc,))
    remaining = conn.execute(
        "SELECT count(*) FROM parsed_content WHERE parsed_document_id = %s", (doc,)
    ).fetchone()
    assert remaining == (0,)


def test_document_has_nullable_parsed_document_id(conn: psycopg.Connection) -> None:
    row = conn.execute(
        "SELECT is_nullable FROM information_schema.columns "
        "WHERE table_name = 'document' AND column_name = 'parsed_document_id'"
    ).fetchone()
    assert row == ("YES",)


def test_downgrade_then_upgrade(migrated: None) -> None:
    _alembic("downgrade", "f1b4d8a3c5e7")
    with psycopg.connect(_conninfo(TEST_DB)) as connection:
        gone = connection.execute("SELECT to_regclass('parsed_content')").fetchone()
        assert gone == (None,)
    _alembic("upgrade", "head")
    with psycopg.connect(_conninfo(TEST_DB)) as connection:
        back = connection.execute("SELECT to_regclass('parsed_content')").fetchone()
        assert back is not None and back[0] is not None


def _chunk(conn: psycopg.Connection) -> int:
    """Insert the minimum rows a document_chunk needs and return its chunk_id."""
    run = conn.execute("SELECT index_run_id FROM index_run LIMIT 1").fetchone()
    if run is None:
        pytest.skip("needs an index_run row; the migrations alone create none")
    status = conn.execute("SELECT status_id FROM status LIMIT 1").fetchone()[0]
    document_id = conn.execute(
        "INSERT INTO document (index_run_id, document_name, document_source, status_id, "
        "source_hash, created_date, created_by) VALUES (%s, 'a', 'a.pdf', %s, 'x', now(), "
        "'test') RETURNING document_id",
        (run[0], status),
    ).fetchone()[0]
    return conn.execute(
        "INSERT INTO document_chunk (document_id, reading_order, content, created_date, "
        "created_by) VALUES (%s, 0, 'c', now(), 'test') RETURNING chunk_id",
        (document_id,),
    ).fetchone()[0]


def test_spoken_policy_is_kept_replaced_and_cleared(conn: psycopg.Connection) -> None:
    from src.persistance import parsed_repo
    from src.vo.parsed_vo import ParsedDocument

    def upsert(policy: dict[str, str] | None) -> dict[str, str] | None:
        parsed = ParsedDocument("p.pdf", "s", "p" * 64, "application/pdf", 1, "test")
        parsed.spoken_policy = policy
        parsed_repo._upsert_parsed_document(conn, parsed)
        return conn.execute(
            "SELECT spoken_policy FROM parsed_document WHERE sha = %s", ("p" * 64,)
        ).fetchone()[0]

    assert upsert(None) is None
    assert upsert({"table": "speak"}) == {"table": "speak"}
    assert upsert(None) == {"table": "speak"}
    assert upsert({}) == {}


def test_fetch_content_marks_pieces_of_a_sentence(conn: psycopg.Connection) -> None:
    from src.persistance.document_read_repo import fetch_content

    doc = _parsed_document(conn)
    group = _content(conn, doc, order=0, ref="#/groups/0", content_type="inline")
    piece = _content(conn, doc, order=1, ref="#/texts/0", content_type="code")
    _content(conn, doc, order=2, ref="#/texts/1", content_type="code")
    conn.execute(
        "UPDATE parsed_content SET parent_id = %s WHERE parsed_content_id = %s", (group, piece)
    )

    rows = fetch_content(doc, 1, -1, None, conn)

    assert [r["is_inline"] for r in rows] == [False, True, False]


def test_every_seeded_item_type_can_be_named_in_a_policy(conn: psycopg.Connection) -> None:
    from docling_core.types.doc.labels import GroupLabel

    from src.config.spoken_policy import check_spoken_policy

    seeded = {row[0] for row in conn.execute("SELECT content_type FROM parsed_content_type")}
    check_spoken_policy(dict.fromkeys(seeded - {g.value for g in GroupLabel}, "skip"))
