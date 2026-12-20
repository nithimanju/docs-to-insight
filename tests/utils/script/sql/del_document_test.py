"""del_document: dry run by default, one transaction, soft delete only, nothing else touched."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.utils.script.sql import del_document as dd


class FakeCursor:
    def __init__(self, conn: FakeConn) -> None:
        self.conn = conn
        self._row: tuple = (0,)
        self._rows: list = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        text = " ".join(sql.split())
        self.conn.statements.append((text, params))
        if text.startswith("UPDATE document SET"):
            self.conn.updated = True
            self._rows = [(i,) for i in range(1, self.conn.documents + 1)]
        elif text.startswith("SELECT DISTINCT parsed_document_id"):
            self._rows = [(10,), (20,)]
        elif text.startswith("UPDATE "):
            self.conn.child_updates.append(text.split()[1])
        elif text.startswith("SELECT count(*) FROM document_chunk"):
            self._row = (0 if self.conn.updated else self.conn.chunks,)
        elif text.startswith("SELECT count(*) FROM document_confidence"):
            self._row = (0 if self.conn.updated else self.conn.confidences,)
        elif text.startswith("SELECT count(*) FROM document"):
            self._row = (0 if self.conn.updated else self.conn.documents,)

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


class FakeConn:
    def __init__(self, documents=3, chunks=40, confidences=6) -> None:
        self.documents, self.chunks, self.confidences = documents, chunks, confidences
        self.statements: list[tuple[str, object]] = []
        self.child_updates: list[str] = []
        self.commits = self.rollbacks = 0
        self.updated = False
        self.info = SimpleNamespace(host="db", dbname="doc_intel")

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def sqls(self) -> list[str]:
        return [s for s, _ in self.statements]


@pytest.fixture
def use_conn(monkeypatch):
    def install(conn: FakeConn) -> FakeConn:
        monkeypatch.setattr(dd, "_connect", lambda dbname: conn)
        return conn

    return install


def test_count_targets_counts_only_active_rows():
    conn = FakeConn(2, 30, 4)
    counts = dd.count_targets(conn)
    assert (counts.documents, counts.chunks, counts.confidences) == (2, 30, 4)
    assert all("active" in sql for sql in conn.sqls())


def test_the_name_filter_is_a_bound_parameter_not_text():
    conn = FakeConn()
    dd.count_targets(conn, ["a.pdf'; DROP TABLE document; --"])
    assert all("DROP TABLE" not in sql for sql in conn.sqls())
    assert all(params == (["a.pdf'; DROP TABLE document; --"],) for _, params in conn.statements)


def test_deactivate_updates_document_then_both_child_tables_and_never_deletes():
    conn = FakeConn()
    assert dd.deactivate_documents(conn, ["x.pdf"]) == 3
    assert not any(sql.startswith("DELETE") or "TRUNCATE" in sql for sql in conn.sqls())
    assert conn.sqls()[0].startswith("UPDATE document SET active = false")
    assert "WHERE active AND document_name = ANY(%s)" in conn.sqls()[0]
    assert conn.child_updates == ["document_chunk", "document_confidence"]
    assert all("active = false" in sql for sql in conn.sqls())


def test_children_are_skipped_when_no_document_matched():
    conn = FakeConn(documents=0)
    assert dd.deactivate_documents(conn) == 0
    assert conn.child_updates == []


def test_dry_run_changes_and_commits_nothing(use_conn, capsys):
    conn = use_conn(FakeConn())
    assert dd.main([]) == 0
    assert not conn.updated and conn.commits == 0
    out = capsys.readouterr().out
    assert "active before: 3 document(s), 40 chunk(s), 6 confidence row(s)" in out
    assert "dry run" in out and "doc_intel" in out


def test_yes_deactivates_in_one_transaction(use_conn, capsys):
    conn = use_conn(FakeConn())
    assert dd.main(["--yes"]) == 0
    assert conn.updated and conn.commits == 1 and conn.rollbacks == 0
    out = capsys.readouterr().out
    assert "active before: 3 document(s), 40 chunk(s), 6 confidence row(s)" in out
    assert "active after:  0 document(s), 0 chunk(s), 0 confidence row(s)" in out


def test_nothing_to_deactivate_does_not_touch_the_database(use_conn, capsys):
    conn = use_conn(FakeConn(documents=0, chunks=0, confidences=0))
    assert dd.main(["--yes"]) == 0
    assert not conn.updated and conn.commits == 0
    assert "nothing to deactivate" in capsys.readouterr().out


def test_an_error_while_updating_rolls_back_and_never_commits(use_conn, monkeypatch):
    conn = use_conn(FakeConn())

    def boom(*args, **kwargs):
        raise RuntimeError("update failed")

    monkeypatch.setattr(dd, "deactivate_documents", boom)
    with pytest.raises(RuntimeError, match="update failed"):
        dd.main(["--yes"])
    assert conn.commits == 0 and conn.rollbacks == 1


def test_unmatched_names_are_reported(use_conn, capsys):
    use_conn(FakeConn(documents=1))
    dd.main(["--document-name", "a.pdf", "--document-name", "b.pdf"])
    assert "matched no active document" in capsys.readouterr().out


def test_yes_bumps_the_read_cache_counters_after_commit(use_conn, monkeypatch):
    from src.cache.read_cache import InProcessCache

    cache = InProcessCache(10)
    monkeypatch.setattr(dd, "build_read_cache", lambda: cache)
    use_conn(FakeConn())
    dd.main(["--yes"])
    assert [cache.generation(n) for n in ("list:", "doc:10:", "doc:20:", "doc:30:")] == [1, 1, 1, 0]


def test_dry_run_leaves_the_read_cache_alone(use_conn, monkeypatch):
    from src.cache.read_cache import InProcessCache

    cache = InProcessCache(10)
    monkeypatch.setattr(dd, "build_read_cache", lambda: cache)
    use_conn(FakeConn())
    dd.main([])
    assert cache.generation("list:") == 0
