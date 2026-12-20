"""parsed_repo content-type cache: one query, reload only on an unknown label."""

from __future__ import annotations

from typing import Any, Self

import pytest

from src.persistance import parsed_repo


class _Cursor:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self.conn.queries += 1

    def fetchall(self) -> list[tuple[str, int]]:
        return list(self.conn.types.items())


class _Conn:
    def __init__(self, types: dict[str, int]) -> None:
        self.types = types
        self.queries = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self)


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parsed_repo, "_content_type_cache", {})


def test_known_labels_are_served_from_cache() -> None:
    conn = _Conn({"text": 1, "list": 2})

    assert parsed_repo._content_type_ids(conn, {"text"}) == {"text": 1, "list": 2}
    assert parsed_repo._content_type_ids(conn, {"text", "list"})["list"] == 2
    assert conn.queries == 1


def test_unknown_label_reloads_once_and_picks_up_new_rows() -> None:
    conn = _Conn({"text": 1})
    parsed_repo._content_type_ids(conn, {"text"})
    conn.types["chart"] = 9

    assert parsed_repo._content_type_ids(conn, {"chart"})["chart"] == 9
    assert conn.queries == 2


def test_label_missing_from_table_still_raises() -> None:
    from src.ingest.docling.models import ParsedItem
    from src.vo.parsed_vo import ParsedDocument

    conn = _Conn({"text": 1})
    parsed = ParsedDocument(
        name="a.pdf", source="s", sha="x", mime_type="application/pdf", size_bytes=1, created_by="t"
    )
    item = ParsedItem("#/texts/0", "nope", "t", [], None, None, None)

    with pytest.raises(ValueError, match="nope"):
        parsed_repo._insert_content(conn, parsed, [item])
