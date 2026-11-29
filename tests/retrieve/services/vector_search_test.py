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
