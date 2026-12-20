"""Shared fakes for Docling-shaped objects.

Chunker helpers duck-type on attributes (``getattr(item, "label", None)`` etc.)
rather than Docling's concrete classes, so plain ``SimpleNamespace`` objects
exercise the same code paths without needing a real conversion or model
download.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


def make_bbox(l: float = 0.0, t: float = 10.0, r: float = 5.0, b: float = 0.0, coord_origin: Any = None) -> SimpleNamespace:
    return SimpleNamespace(l=l, t=t, r=r, b=b, coord_origin=coord_origin)


def make_prov(page_no: int = 1, bbox: Any = None, charspan: tuple[int | None, int | None] | None = (0, 10)) -> SimpleNamespace:
    return SimpleNamespace(page_no=page_no, bbox=bbox or make_bbox(), charspan=charspan)


def make_doc_item(label: Any = "text", prov: list[Any] | None = None, self_ref: str | None = None, data: Any = None) -> SimpleNamespace:
    return SimpleNamespace(label=label, prov=prov if prov is not None else [make_prov()], self_ref=self_ref, data=data)


# --- ingest pipeline fakes (used by the ingest service and integration tests) ------------


def make_ingest_document(n_chunks: int = 2) -> SimpleNamespace:
    """A chunked document as ``chunk_docling_document`` would return it."""
    chunks = [
        SimpleNamespace(content=f"c{i}", chunk_id=i + 1, embedding_vector=None)
        for i in range(n_chunks)
    ]
    return SimpleNamespace(
        doc_id="a",
        status="success",
        chunks=chunks,
        errors=[],
        source_hash="h" * 32,
        parsed_items=[],
    )


def make_index_version() -> SimpleNamespace:
    return SimpleNamespace(
        version="v",
        index_version_id=7,
        chunker=SimpleNamespace(chunker_id=1),
        parser=SimpleNamespace(parser_id=1),
        embedder=SimpleNamespace(embedder_id=1),
    )


@pytest.fixture
def calls() -> dict[str, Any]:
    """What the faked pipeline saw; set ``calls["fail_insert"] = True`` to fail the DB insert."""
    return {}


@pytest.fixture
def ingest_pipeline(monkeypatch: pytest.MonkeyPatch, calls: dict[str, Any]) -> None:
    """Fake Docling, the embedder and the database behind ``ingest_service``."""
    from src.ingest.services import ingest_service as svc

    document = make_ingest_document()

    def fake_convert(stream: Any) -> str:
        calls["stream_name"] = stream.name
        calls["stream_bytes"] = stream.stream.getvalue()
        return "conversion"

    def fake_insert_run(run: Any) -> Any:
        calls["run_inserted"] = True
        return SimpleNamespace(**{**vars(run), "index_run_id": 5})

    def fake_insert_document(
        doc: Any, document_source: str, created_by: str, **parsed: Any
    ) -> Any:
        calls["document_source"] = document_source
        calls["created_by"] = created_by
        calls["parsed_link"] = parsed
        if calls.get("fail_insert"):
            raise RuntimeError("db down")
        return SimpleNamespace(document_id=11, confidences=[], chunks=doc.chunks)

    def fake_finish(run: Any, status: Any, elapsed: float) -> None:
        calls["finish_status"] = status.name

    def fake_store(content: bytes, extension: str = ".pdf") -> Any:
        calls["stored_bytes"] = content
        calls["stored_extension"] = extension
        return SimpleNamespace(sha256="ab" * 32, relative_path="originals/ab/x.pdf", reused=False)

    def fake_save_parsed(parsed: Any, items: list[Any]) -> dict[str, int]:
        calls["parsed"] = parsed
        if calls.get("fail_parsed"):
            raise RuntimeError("parsed insert failed")
        parsed.parsed_document_id = 3
        return {"#/texts/0": 30}

    monkeypatch.setattr(svc, "store_original", fake_store)
    monkeypatch.setattr(svc, "save_parsed", fake_save_parsed)
    monkeypatch.setattr(svc, "convert_document", fake_convert)
    monkeypatch.setattr(svc, "chunk_docling_document", lambda conv: document)
    monkeypatch.setattr(svc, "embed_documents", lambda texts, ids: [[0.1], None])
    monkeypatch.setattr(svc, "get_index_setting", lambda: object())
    monkeypatch.setattr(
        svc, "insert_index_version_if_not_exist", lambda s: make_index_version()
    )
    monkeypatch.setattr(svc, "document_exists", lambda version_id, name: calls.get("exists", False))
    monkeypatch.setattr(svc, "insert_index_run", fake_insert_run)
    monkeypatch.setattr(svc, "insert_document", fake_insert_document)
    monkeypatch.setattr(svc, "finish_index_run", fake_finish)
