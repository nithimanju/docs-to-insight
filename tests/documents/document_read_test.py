"""Document read service, REST routes and MCP tools, with the database replaced by fakes."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from src.cache.read_cache import InProcessCache, ValkeyCache
from src.documents import mcp_tools
from src.documents.routers import document_router
from src.documents.services import document_read_service as svc

CREATED = datetime(2026, 12, 20, tzinfo=UTC)


def _summary(i: int) -> dict[str, Any]:
    return {"parsed_document_id": i, "name": f"d{i}.pdf", "mime_type": "application/pdf",
            "created_date": CREATED}


def _meta(i: int) -> dict[str, Any]:
    return {**_summary(i), "source_path": f"originals/{i}", "sha256": "ab" * 32,
            "size_bytes": 10, "item_count": 5, "text_chars": 40, "created_by": "t",
            "document_id": 100 + i, "document_status": "success"}


def _item(order: int) -> dict[str, Any]:
    return {"parsed_content_id": order + 1, "reading_order": order,
            "stable_ref": f"#/texts/{order}", "content_type": "text", "spoken": True,
            "text": f"t{order}", "parent_id": None, "heading_path": [], "page_no": None,
            "bbox": None}


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fake repo over documents 1..5, each with 5 items; counts every call."""
    state: dict[str, Any] = {"calls": 0, "visible": {1, 2, 3, 4, 5}, "args": []}

    def list_documents(name, after, limit, index_version_id, content_version):
        state["calls"] += 1
        state["args"].append((name, after, limit, index_version_id, content_version))
        ids = [i for i in sorted(state["visible"]) if i > after]
        return [_summary(i) for i in ids][:limit]

    def fetch_metadata(pid, index_version_id, content_version):
        state["calls"] += 1
        return _meta(pid) if pid in state["visible"] else None

    def fetch_content(pid, content_version, after, limit):
        state["calls"] += 1
        state["content_version"] = content_version
        rows = [_item(o) for o in range(5) if o > after]
        return rows if limit is None else rows[:limit]

    monkeypatch.setattr(svc.document_read_repo, "list_documents", list_documents)
    monkeypatch.setattr(svc.document_read_repo, "fetch_metadata", fetch_metadata)
    monkeypatch.setattr(svc.document_read_repo, "fetch_content", fetch_content)
    monkeypatch.setattr(svc, "_current_index_version_id", lambda: 7)
    monkeypatch.setattr(svc, "cache", InProcessCache(100))
    monkeypatch.setattr(svc.settings, "PARSED_CONTENT_VERSION", 2)
    return state


# --- service --------------------------------------------------------------------------


def test_list_pages_by_id_cursor(repo: dict[str, Any]) -> None:
    first = svc.list_document("", after=0, limit=2)
    second = svc.list_document("", after=first.next_after, limit=2)
    last = svc.list_document("", after=4, limit=2)

    assert [d.parsed_document_id for d in first.documents] == [1, 2]
    assert first.next_after == 2
    assert [d.parsed_document_id for d in second.documents] == [3, 4]
    assert ([d.parsed_document_id for d in last.documents], last.next_after) == ([5], None)
    assert repo["args"][0][3:] == (7, 2)  # index version and env content version


def test_list_is_cached_until_an_ingest_clears_it(repo: dict[str, Any]) -> None:
    svc.list_document("d", 0, 10)
    svc.list_document("d", 0, 10)
    assert repo["calls"] == 1

    repo["visible"].add(6)
    svc.clear_cache_for_document(6)

    assert [d.parsed_document_id for d in svc.list_document("d", 0, 10).documents][-1] == 6


def test_list_without_index_version_is_empty(
    repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(svc, "_current_index_version_id", lambda: None)
    assert svc.list_document().documents == []


@pytest.mark.parametrize("limit", [0, 10_000])
def test_list_rejects_limit_out_of_range(repo: dict[str, Any], limit: int) -> None:
    with pytest.raises(svc.InvalidReadRequestError):
        svc.list_document("", 0, limit)


def test_metadata_is_cached_and_missing_is_not_found(repo: dict[str, Any]) -> None:
    assert svc.fetch_doc_metadata(1).text_chars == 40
    svc.fetch_doc_metadata(1)
    assert repo["calls"] == 1
    with pytest.raises(svc.DocumentNotFoundError, match="content version 2"):
        svc.fetch_doc_metadata(99)


def test_content_pages_by_reading_order(repo: dict[str, Any]) -> None:
    first = svc.fetch_doc_content(1, is_paginated=True, after=-1, limit=2)
    second = svc.fetch_doc_content(1, is_paginated=True, after=first.next_after, limit=2)
    last = svc.fetch_doc_content(1, is_paginated=True, after=3, limit=2)

    assert [i.reading_order for i in first.items] == [0, 1]
    assert [i.reading_order for i in second.items] == [2, 3]
    assert ([i.reading_order for i in last.items], last.next_after) == ([4], None)
    assert repo["content_version"] == 2


def test_full_content_ignores_cursor_and_returns_everything(repo: dict[str, Any]) -> None:
    full = svc.fetch_doc_content(1, is_paginated=False, after=3, limit=1)
    assert [i.reading_order for i in full.items] == [0, 1, 2, 3, 4]
    assert full.next_after is None


def test_content_of_invisible_document_is_not_found(repo: dict[str, Any]) -> None:
    with pytest.raises(svc.DocumentNotFoundError):
        svc.fetch_doc_content(99)


def test_clearing_a_document_drops_its_cached_content(repo: dict[str, Any]) -> None:
    svc.fetch_doc_content(1, False)
    calls = repo["calls"]
    svc.clear_cache_for_document(1)
    svc.fetch_doc_content(1, False)
    assert repo["calls"] > calls


def _valkey(server: fakeredis.FakeServer) -> ValkeyCache:
    client = fakeredis.FakeRedis(server=server, decode_responses=True)
    return ValkeyCache("redis://unused", 60, "dti:v2:", client=client)


def test_clear_through_one_process_is_seen_by_another(
    repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    server = fakeredis.FakeServer()
    api, cli = _valkey(server), _valkey(server)
    monkeypatch.setattr(svc, "cache", api)

    svc.list_document("d", 0, 10)
    svc.list_document("d", 0, 10)
    assert repo["calls"] == 1

    repo["visible"].add(6)
    monkeypatch.setattr(svc, "cache", cli)
    svc.clear_cache_for_document(6)
    monkeypatch.setattr(svc, "cache", api)

    assert svc.list_document("d", 0, 10).documents[-1].parsed_document_id == 6
    assert repo["calls"] == 2


def test_unavailable_cache_still_reads_from_the_database(
    repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down:
        def get(self, key): raise AssertionError("must not read")
        def set(self, key, value): raise AssertionError("must not write")
        def generation(self, name): return -1
        def bump(self, name): pass

    monkeypatch.setattr(svc, "cache", Down())
    svc.list_document("d", 0, 10)
    svc.list_document("d", 0, 10)
    svc.fetch_doc_metadata(1)
    svc.fetch_doc_metadata(1)

    assert repo["calls"] == 4


# --- REST -----------------------------------------------------------------------------


@pytest.fixture
def client(repo: dict[str, Any]) -> TestClient:
    app = FastAPI()
    app.include_router(document_router.router)
    return TestClient(app)


def test_rest_routes(client: TestClient) -> None:
    listed = client.get("/documents", params={"name": "d", "limit": 2}).json()
    assert listed["next_after"] == 2

    assert client.get("/documents/1/metadata").json()["item_count"] == 5

    content = client.get("/documents/1/content", params={"after": 2, "limit": 10}).json()
    assert [i["reading_order"] for i in content["items"]] == [3, 4]


def test_rest_errors(client: TestClient) -> None:
    assert client.get("/documents/99/metadata").status_code == 404
    assert client.get("/documents/99/content").status_code == 404
    assert client.get("/documents", params={"limit": 0}).status_code == 422


# --- MCP ------------------------------------------------------------------------------


def test_mcp_tools_call_the_service(repo: dict[str, Any]) -> None:
    listed = mcp_tools.list_document(name="d", limit=2)
    content = mcp_tools.fetch_doc_content(1, is_paginated=True, after=-1, limit=3)

    assert listed.next_after == 2
    assert content.next_after == 2


def test_mcp_not_found_is_a_tool_error(repo: dict[str, Any]) -> None:
    with pytest.raises(ToolError, match="99"):
        mcp_tools.fetch_doc_metadata(99)


def test_mcp_server_lists_the_three_tools() -> None:
    tools = asyncio.run(mcp_tools.mcp_server.list_tools())
    assert {t.name for t in tools} == {"list_document", "fetch_doc_metadata", "fetch_doc_content"}


def _tools_list(app_host_settings: list[str], monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(mcp_tools.settings, "MCP_ALLOWED_HOSTS", app_host_settings)
    with TestClient(mcp_tools.mcp_http_app()) as client:
        response = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream",
                     "MCP-Protocol-Version": "2025-06-18"},
        )
    return response.status_code


def test_mcp_rejects_a_host_not_in_the_allowed_list(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _tools_list(["localhost:*"], monkeypatch) != 200


def test_mcp_accepts_a_host_added_to_the_allowed_list(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _tools_list(["testserver"], monkeypatch) == 200
