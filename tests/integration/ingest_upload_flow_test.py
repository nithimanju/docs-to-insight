"""Upload -> router -> service -> persistence, through the real FastAPI app.

Docling, the embedder and the database are faked at the edges (``ingest_pipeline``), so
this runs without models or services; everything between the HTTP request and those
edges is the real code: app wiring, form parsing, DTO validation, content checks,
the service steps and the response model.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.app import app
from src.ingest.services import ingest_service as svc
from src.vo.catalog_vo import STATUS_COMPLETED, STATUS_FAILURE

pytestmark = pytest.mark.integration

PDF = b"%PDF-1.7\n%fake"


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def _upload(client: TestClient, content: bytes, metadata: dict[str, Any]):
    return client.post(
        "/ingest",
        files={"file": ("a.pdf", content, "application/pdf")},
        data={"metadata": json.dumps(metadata)},
    )


def test_app_serves_the_ingest_route(client: TestClient) -> None:
    assert "/ingest" in client.get("/openapi.json").json()["paths"]


@pytest.mark.usefixtures("ingest_pipeline")
def test_upload_runs_the_whole_pipeline(client: TestClient, calls: dict[str, Any]) -> None:
    response = _upload(
        client, PDF, {"filename": "faa/2024/a.pdf", "source_url": "https://x/a.pdf"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "document_id": 11,
        "index_run_id": 5,
        "doc_id": "a",
        "status": "partial_success",
        "chunk_count": 2,
        "embedded_count": 1,
        "errors": [{"chunk_id": 2, "error": "embed_rejected"}],
        "sha256": "ab" * 32,
        "source_path": "originals/ab/x.pdf",
    }
    assert calls["stream_name"] == "a.pdf"
    assert calls["stream_bytes"] == PDF
    assert calls["document_source"] == "https://x/a.pdf"
    assert calls["finish_status"] == STATUS_COMPLETED


@pytest.mark.usefixtures("ingest_pipeline")
@pytest.mark.parametrize(
    ("content", "status_code"),
    [(b"", 422), (b"not a pdf", 415)],
)
def test_invalid_upload_is_rejected_before_any_pipeline_work(
    client: TestClient, calls: dict[str, Any], content: bytes, status_code: int
) -> None:
    response = _upload(client, content, {"filename": "a.pdf"})

    assert response.status_code == status_code
    assert "stream_name" not in calls
    assert "run_inserted" not in calls


@pytest.mark.usefixtures("ingest_pipeline")
def test_oversize_upload_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, calls: dict[str, Any]
) -> None:
    monkeypatch.setattr(svc, "MAX_UPLOAD_BYTES", 8)

    assert _upload(client, PDF, {"filename": "a.pdf"}).status_code == 413
    assert "stream_name" not in calls


@pytest.mark.usefixtures("ingest_pipeline")
def test_database_failure_is_a_500_and_leaves_the_run_marked_failed(
    client: TestClient, calls: dict[str, Any]
) -> None:
    calls["fail_insert"] = True

    response = _upload(client, PDF, {"filename": "a.pdf"})

    assert response.status_code == 500
    assert calls["finish_status"] == STATUS_FAILURE


@pytest.mark.usefixtures("ingest_pipeline")
def test_duplicate_file_is_a_409_and_nothing_is_converted(
    client: TestClient, calls: dict[str, Any]
) -> None:
    calls["exists"] = True  # an active copy is already ingested under the version

    response = _upload(client, PDF, {"filename": "a.pdf"})

    assert response.status_code == 409
    assert "already ingested" in response.json()["detail"]
    assert "stream_name" not in calls  # the slow conversion never ran
    assert "run_inserted" not in calls  # and no index run was opened


@pytest.mark.usefixtures("ingest_pipeline")
def test_unique_violation_at_insert_is_a_409_and_the_run_is_marked_failed(
    client: TestClient, calls: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg.errors

    def duplicate(doc: Any, document_source: str, created_by: str, **parsed: Any) -> Any:
        raise psycopg.errors.UniqueViolation("uq_document_version_hash_active")

    monkeypatch.setattr(svc, "insert_document", duplicate)

    response = _upload(client, PDF, {"filename": "a.pdf"})

    assert response.status_code == 409
    assert calls["finish_status"] == STATUS_FAILURE
