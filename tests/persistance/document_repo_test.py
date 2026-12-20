"""document_exists and the version column on insert (decisions.md 2026-11-29)."""

from __future__ import annotations

from types import SimpleNamespace

from src.persistance import document_repo as repo


class FakeCursor:
    def __init__(self, conn: FakeConn) -> None:
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append((" ".join(sql.split()), params))

    def fetchone(self):
        return (1,) if self.conn.found else None


class FakeConn:
    def __init__(self, found: bool = False) -> None:
        self.found = found
        self.statements: list[tuple[str, object]] = []

    def cursor(self):
        return FakeCursor(self)


def test_document_exists_true_only_for_an_active_match():
    conn = FakeConn(found=True)
    assert repo.document_exists(3, "a.pdf", conn) is True
    sql, params = conn.statements[0]
    assert "active" in sql and "index_version_id = %s" in sql and "document_name = %s" in sql
    assert params == (3, "a.pdf")


def test_document_exists_false_when_nothing_matches():
    assert repo.document_exists(3, "a.pdf", FakeConn(found=False)) is False


def test_insert_row_writes_the_index_version_of_the_run():
    class InsertCursor(FakeCursor):
        def fetchone(self):
            return (99,)

    class InsertConn(FakeConn):
        def cursor(self):
            return InsertCursor(self)

    document = SimpleNamespace(
        index_run=SimpleNamespace(index_run_id=5, index_version=SimpleNamespace(index_version_id=7)),
        document_name="a.pdf", document_source="src", status=SimpleNamespace(status_id=1),
        source_hash="h", start_time=None, end_time=None, errors=[], created_by="t",
    )
    conn = InsertConn()
    assert repo._insert_document_row(conn, document) == 99
    sql, params = conn.statements[0]
    assert "index_version_id" in sql
    assert params[0] == 5 and params[1] == 7 and params[2] == "a.pdf"


def test_chunk_content_map_rows_dedupes_and_skips_unknown_refs() -> None:
    from types import SimpleNamespace

    from src.persistance.document_repo import chunk_content_map_rows

    record = SimpleNamespace(
        chunks=[
            SimpleNamespace(item_refs=["#/texts/0", "#/texts/1", "#/texts/0"]),
            SimpleNamespace(item_refs=["#/tables/0", "#/missing"]),
        ]
    )
    document = SimpleNamespace(chunks=[SimpleNamespace(chunk_id=100), SimpleNamespace(chunk_id=101)])
    ids = {"#/texts/0": 1, "#/texts/1": 2, "#/tables/0": 3}

    assert chunk_content_map_rows(record, document, ids) == [
        (100, 1, 0),
        (100, 2, 1),
        (101, 3, 0),
    ]
