"""parsed_repo: content-type cache, content version and the counts stored at ingest."""

from __future__ import annotations

from typing import Any, Self

import pytest

from src.ingest.docling.models import ParsedItem
from src.persistance import parsed_repo
from src.vo.parsed_vo import ParsedDocument


class _Cursor:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn
        self.last_sql = ""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self.conn.queries += 1
        self.conn.executed.append((sql, params))
        self.last_sql = sql

    def fetchall(self) -> list[tuple[Any, ...]]:
        if "parsed_content_type" in self.last_sql:
            return [(label, ids[0], ids[1]) for label, ids in self.conn.types.items()]
        return []  # no content stored yet for this version

    def fetchone(self) -> tuple[int]:
        self.conn.next_id += 1
        return (self.conn.next_id,)


class _Conn:
    def __init__(self, types: dict[str, tuple[int, bool]]) -> None:
        self.types = types
        self.queries = 0
        self.executed: list[tuple[str, Any]] = []
        self.next_id = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def _parsed(version: int = 1) -> ParsedDocument:
    return ParsedDocument(
        name="a.pdf",
        source="s",
        sha="x",
        mime_type="application/pdf",
        size_bytes=1,
        created_by="t",
        current_version=version,
    )


def _item(ref: str, label: str, text: str, parent: str | None = None) -> ParsedItem:
    return ParsedItem(ref, label, text, [], None, None, parent)


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parsed_repo, "_content_type_cache", {})


def test_known_labels_are_served_from_cache() -> None:
    conn = _Conn({"text": (1, True), "list": (2, False)})

    assert parsed_repo._content_types(conn, {"text"})["list"] == (2, False)
    assert parsed_repo._content_types(conn, {"text", "list"})["text"] == (1, True)
    assert conn.queries == 1


def test_unknown_label_reloads_once_and_picks_up_new_rows() -> None:
    conn = _Conn({"text": (1, True)})
    parsed_repo._content_types(conn, {"text"})
    conn.types["chart"] = (9, False)

    assert parsed_repo._content_types(conn, {"chart"})["chart"] == (9, False)
    assert conn.queries == 2


def test_label_missing_from_table_still_raises() -> None:
    with pytest.raises(ValueError, match="nope"):
        parsed_repo._content_types(_Conn({"text": (1, True)}), {"nope"})


def test_save_parsed_writes_content_version_and_spoken_counts() -> None:
    conn = _Conn({"text": (1, True), "list": (2, False), "list_item": (3, True)})
    items = [
        _item("#/texts/0", "text", "Hello"),
        _item("#/groups/0", "list", ""),
        _item("#/texts/1", "list_item", "abc", parent="#/groups/0"),
    ]
    parsed = _parsed(version=3)

    parsed_repo.save_parsed(parsed, items, conn)

    assert (parsed.item_count, parsed.text_chars) == (3, 8)
    inserted_versions = {p[1] for s, p in conn.executed if "INSERT INTO parsed_content " in s}
    assert inserted_versions == {3}
    update = next(p for s, p in conn.executed if s.startswith("UPDATE parsed_document"))
    assert update[:3] == (3, 3, 8)


def _upsert(parsed: ParsedDocument) -> tuple[str, Any]:
    conn = _Conn({"text": (1, True)})
    parsed_repo.save_parsed(parsed, [_item("#/texts/0", "text", "Hello")], conn)
    return next((s, p) for s, p in conn.executed if "INSERT INTO parsed_document " in s)


def test_save_parsed_stores_the_spoken_policy() -> None:
    parsed = _parsed()
    parsed.spoken_policy = {"table": "speak"}

    _, params = _upsert(parsed)

    assert params[-1].obj == {"table": "speak"}


def test_save_parsed_without_a_policy_keeps_the_stored_one() -> None:
    sql, params = _upsert(_parsed())

    assert params[-1] is None
    assert "COALESCE(EXCLUDED.spoken_policy, parsed_document.spoken_policy)" in sql
