"""Ingest router: form parsing and HTTP error mapping, with the service faked."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.embed.client import EmbeddingFailedError
from src.ingest.dto.ingest_dto import IngestResult
from src.ingest.routers import ingest_router as ir
from src.ingest.services.ingest_service import InvalidDocumentError

PDF = b"%PDF-1.7\n%fake"


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(ir.router)
    return TestClient(app)


def _post(client: TestClient, content: bytes, metadata: Any):
    return client.post(
        "/ingest",
        files={"file": ("a.pdf", content, "application/pdf")},
        data={"metadata": metadata if isinstance(metadata, str) else json.dumps(metadata)},
    )


def _service_raises(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def boom(content: bytes, metadata: dict[str, Any]) -> None:
        raise error

    monkeypatch.setattr(ir, "ingest_document", boom)


def test_rejects_malformed_metadata(client: TestClient) -> None:
    assert _post(client, PDF, "not json").status_code == 422


def test_rejects_unknown_metadata_key(client: TestClient) -> None:
    assert _post(client, PDF, {"filename": "a.pdf", "surprise": 1}).status_code == 422


def test_rejects_missing_filename(client: TestClient) -> None:
    assert _post(client, PDF, {}).status_code == 422


@pytest.mark.parametrize("status_code", [413, 415, 422])
def test_invalid_document_keeps_its_status_code(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    _service_raises(monkeypatch, InvalidDocumentError("bad document", status_code))

    response = _post(client, PDF, {"filename": "a.pdf"})

    assert response.status_code == status_code
    assert response.json()["detail"] == "bad document"


def test_embedding_failure_maps_to_502(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service_raises(monkeypatch, EmbeddingFailedError("tei down"))
    assert _post(client, PDF, {"filename": "a.pdf"}).status_code == 502


def test_success_returns_service_result_and_passes_bytes_and_metadata(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_ingest(content: bytes, metadata: dict[str, Any]) -> IngestResult:
        seen["content"] = content
        seen["metadata"] = metadata
        return IngestResult(
            document_id=11,
            index_run_id=5,
            doc_id="a",
            status="success",
            chunk_count=2,
            embedded_count=2,
            errors=[],
            sha256="ab" * 32,
            source_path="originals/ab/x.pdf",
        )

    monkeypatch.setattr(ir, "ingest_document", fake_ingest)
    response = _post(client, PDF, {"filename": "a.pdf", "source_url": "https://x/a.pdf"})

    assert response.status_code == 200
    assert response.json()["document_id"] == 11
    assert response.json()["index_run_id"] == 5
    assert seen["content"] == PDF
    assert seen["metadata"]["filename"] == "a.pdf"
    assert seen["metadata"]["source_url"] == "https://x/a.pdf"
    assert seen["metadata"]["created_by"] == "system"


@pytest.mark.parametrize("policy", [{"tabel": "skip"}, {"table": "whisper"}])
def test_rejects_a_bad_spoken_policy(client: TestClient, policy: dict[str, str]) -> None:
    response = _post(client, PDF, {"filename": "a.pdf", "spoken_policy": policy})

    assert response.status_code == 422
    assert "spoken_policy" in response.json()["detail"][0]["loc"]
