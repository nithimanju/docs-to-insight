"""The search query must never return deactivated documents or chunks (decisions.md 2026-11-29)."""

from __future__ import annotations

from src.retrieve.services import vector_search as vs


def test_the_search_filters_on_both_active_flags():
    sql = " ".join(vs._SEARCH_SQL.split())
    assert "WHERE c.active AND d.active" in sql
    assert sql.index("WHERE c.active AND d.active") < sql.index("ORDER BY")


def test_first_page_uses_the_lowest_region_page():
    assert vs._first_page([{"page": 7}, {"page": 3}, {"page": None}]) == 3
    assert vs._first_page(None) is None
    assert vs._first_page([]) is None


def test_ef_search_is_set_before_the_query_in_the_same_transaction():
    calls: list[tuple[str, tuple]] = []

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=()):
            calls.append((sql, params))

        def fetchall(self):
            return []

    class Conn:
        def cursor(self):
            return Cur()

    vs._run_search(Conn(), [0.0], 5)
    assert "set_config('hnsw.ef_search'" in calls[0][0] and calls[0][0].endswith("true)")
    assert calls[0][1] == (str(vs.HNSW_EF_SEARCH),)
    assert calls[1][0] is vs._SEARCH_SQL


class _PlanConn:
    """Fake connection: first fetchone is the HNSW index lookup, then EXPLAIN lines."""

    def __init__(self, index_name, plan):
        self.index_name, self.plan, self.executed = index_name, plan, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        self.executed.append(sql)

    def fetchone(self):
        return None if self.index_name is None else (self.index_name,)

    def fetchall(self):
        return [(line,) for line in self.plan]

    def rollback(self):
        pass


def _warning(monkeypatch, index_name, plan):
    conn = _PlanConn(index_name, plan)
    monkeypatch.setattr(vs, "connect", lambda: conn)
    return vs.hnsw_plan_warning(), conn


def test_no_warning_when_the_plan_uses_the_hnsw_index(monkeypatch):
    plan = ["Limit", "  ->  Index Scan using ix_hnsw on document_chunk c"]
    warning, conn = _warning(monkeypatch, "ix_hnsw", plan)
    assert warning is None
    assert any("set_config('hnsw.ef_search'" in sql for sql in conn.executed)


def test_warning_when_an_hnsw_index_exists_but_the_plan_is_a_sequential_scan(monkeypatch):
    plan = ["Limit", "  ->  Sort", "        ->  Seq Scan on document_chunk c"]
    warning, _ = _warning(monkeypatch, "ix_hnsw", plan)
    assert warning is not None and "ix_hnsw" in warning and str(vs.HNSW_EF_SEARCH) in warning


def test_no_warning_without_an_hnsw_index(monkeypatch):
    warning, conn = _warning(monkeypatch, None, ["Seq Scan on document_chunk c"])
    assert warning is None
    assert len(conn.executed) == 1  # only the index lookup, no EXPLAIN
