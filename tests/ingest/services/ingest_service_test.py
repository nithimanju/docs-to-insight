"""Ingest service: validation, embedding outcomes, run lifecycle and orchestration.

Docling, the embedder and the database are replaced with fakes, so these tests need
no model download, TEI container or Postgres.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from src.embed.client import EmbeddingFailedError
from src.ingest.services import ingest_service as svc
from src.vo.catalog_vo import STATUS_COMPLETED, STATUS_FAILURE, STATUS_RUNNING
from tests.conftest import make_index_version, make_ingest_document

PDF = b"%PDF-1.7\n%fake"


# --- _validate_content / _validate_request --------------------------------------------


@pytest.mark.parametrize(
    ("content", "status"),
    [(b"", 422), (b"hello", 415), (b"x" * 20, 415)],
)
def test_validate_content_rejects(content: bytes, status: int) -> None:
    with pytest.raises(svc.InvalidDocumentError) as exc:
        svc._validate_content(content, "a.pdf")
    assert exc.value.status_code == status


def test_validate_content_rejects_oversize(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc, "MAX_UPLOAD_BYTES", 8)
    with pytest.raises(svc.InvalidDocumentError) as exc:
        svc._validate_content(PDF, "a.pdf")
    assert exc.value.status_code == 413


def test_validate_content_accepts_pdf() -> None:
    upload_format = svc._validate_content(PDF, "a.pdf")
    assert (upload_format.extension, upload_format.mime_type) == (".pdf", "application/pdf")


def test_validate_content_accepts_docx_with_its_mime_type() -> None:
    upload_format = svc._validate_content(b"PK\x03\x04rest", "Report.DOCX")
    assert upload_format.extension == ".docx"
    assert upload_format.mime_type.endswith("wordprocessingml.document")


@pytest.mark.parametrize(
    ("content", "filename"),
    [
        (b"%PDF-1.7", "a.docx"),  # PDF bytes renamed to .docx
        (b"PK\x03\x04", "a.pdf"),  # ZIP bytes renamed to .pdf
        (b"\xff\xfe\x00bad", "a.md"),  # not UTF-8
        (b"%PDF-1.7", "a.odt"),  # format not supported
        (b"%PDF-1.7", "noextension"),
    ],
)
def test_validate_content_rejects_mismatch_with_allowed_list(
    content: bytes, filename: str
) -> None:
    with pytest.raises(svc.InvalidDocumentError) as exc:
        svc._validate_content(content, filename)
    assert exc.value.status_code == 415
    assert ".pdf" in str(exc.value)


def test_validate_content_honours_allowed_formats(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc.settings, "INGEST_ALLOWED_FORMATS", frozenset({"pdf"}))
    with pytest.raises(svc.InvalidDocumentError) as exc:
        svc._validate_content(b"# title", "a.md")
    assert exc.value.status_code == 415
    assert ".md" not in str(exc.value).split("allowed:")[1]


@pytest.mark.parametrize(
    "raw",
    [
        "a.pdf",
        "faa/2024/a.pdf",  # S3 key / POSIX path
        "C:\\Users\\me\\docs\\a.pdf",  # Windows path
        "docs\\2024/a.pdf",  # mixed separators
        "/abs/path/a.pdf",
    ],
)
def test_validate_request_strips_directories_on_any_os(raw: str) -> None:
    _, filename, _ = svc._validate_request(PDF, {"filename": raw})
    assert filename == "a.pdf"


def test_validate_request_defaults() -> None:
    meta, _, _ = svc._validate_request(PDF, {"filename": "a.pdf"})
    assert meta.created_by == "system"
    assert meta.source_url is None


@pytest.mark.parametrize("filename", ["", "/"])
def test_validate_request_rejects_filename_without_name(filename: str) -> None:
    with pytest.raises(svc.InvalidDocumentError) as exc:
        svc._validate_request(PDF, {"filename": filename})
    assert exc.value.status_code == 422


def test_validate_request_rejects_unknown_key() -> None:
    with pytest.raises(ValidationError):
        svc._validate_request(PDF, {"filename": "a.pdf", "surprise": 1})


def test_validate_request_requires_filename() -> None:
    with pytest.raises(ValidationError):
        svc._validate_request(PDF, {})


def test_validate_request_checks_content_before_returning() -> None:
    with pytest.raises(svc.InvalidDocumentError) as exc:
        svc._validate_request(b"nope", {"filename": "a.pdf"})
    assert exc.value.status_code == 415


# --- _embed_chunks --------------------------------------------------------------------


def test_embed_chunks_all_embedded_keeps_status(monkeypatch: pytest.MonkeyPatch) -> None:
    document = make_ingest_document(2)
    monkeypatch.setattr(svc, "embed_documents", lambda texts, ids: [[0.1], [0.2]])

    assert svc._embed_chunks(document) == 2
    assert document.status == "success"
    assert document.errors == []
    assert [c.embedding_vector for c in document.chunks] == [[0.1], [0.2]]


def test_embed_chunks_some_rejected_is_partial_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = make_ingest_document(2)
    monkeypatch.setattr(svc, "embed_documents", lambda texts, ids: [[0.1], None])

    assert svc._embed_chunks(document) == 1
    assert document.status == "partial_success"
    assert document.errors == [{"chunk_id": 2, "error": "embed_rejected"}]
    assert document.chunks[1].embedding_vector is None


def test_embed_chunks_none_embedded_is_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    document = make_ingest_document(2)
    monkeypatch.setattr(svc, "embed_documents", lambda texts, ids: [None, None])

    assert svc._embed_chunks(document) == 0
    assert document.status == "failure"
    assert len(document.errors) == 2


def test_embed_chunks_no_chunks_keeps_status(monkeypatch: pytest.MonkeyPatch) -> None:
    document = make_ingest_document(0)
    monkeypatch.setattr(svc, "embed_documents", lambda texts, ids: [])

    assert svc._embed_chunks(document) == 0
    assert document.status == "success"


def test_embed_chunks_sends_texts_and_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    document = make_ingest_document(2)
    seen: dict[str, Any] = {}

    def fake_embed(texts: list[str], ids: list[int]) -> list[list[float]]:
        seen["texts"], seen["ids"] = texts, ids
        return [[0.1], [0.2]]

    monkeypatch.setattr(svc, "embed_documents", fake_embed)
    svc._embed_chunks(document)
    assert seen == {"texts": ["c0", "c1"], "ids": [1, 2]}


def test_embed_chunks_propagates_embedding_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(texts: list[str], ids: list[int]) -> None:
        raise EmbeddingFailedError("tei down")

    monkeypatch.setattr(svc, "embed_documents", boom)
    with pytest.raises(EmbeddingFailedError):
        svc._embed_chunks(make_ingest_document(1))


# --- _start_index_run -----------------------------------------------------------------


def test_start_index_run_attaches_version_and_running_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = make_ingest_document(3)
    version = make_index_version()
    monkeypatch.setattr(svc, "get_index_setting", lambda: object())
    monkeypatch.setattr(svc, "insert_index_version_if_not_exist", lambda s: version)
    monkeypatch.setattr(
        svc, "insert_index_run", lambda run: SimpleNamespace(**{**vars(run), "index_run_id": 5})
    )

    run = svc._start_index_run(document, "alice")

    assert run.index_run_id == 5
    assert run.status.name == STATUS_RUNNING
    assert run.doc_count == 1
    assert run.chunk_count == 3
    assert run.created_by == "alice"
    assert document.index_version is version
    assert document.index_version_id == "7"
    assert document.index_run is run


# --- _store_document / _close_index_run -----------------------------------------------


def test_store_document_returns_stored_document(monkeypatch: pytest.MonkeyPatch) -> None:
    stored = SimpleNamespace(document_id=11)
    seen: dict[str, Any] = {}

    def fake_insert(doc: Any, document_source: str, created_by: str, **parsed: Any) -> Any:
        seen.update(source=document_source, created_by=created_by, **parsed)
        return stored

    monkeypatch.setattr(svc, "insert_document", fake_insert)
    monkeypatch.setattr(svc, "finish_index_run", lambda *a: pytest.fail("run closed"))

    result = svc._store_document(
        make_ingest_document(), SimpleNamespace(index_run_id=5), "src", "bob", time.perf_counter()
    )

    assert result is stored
    assert seen == {
        "source": "src",
        "created_by": "bob",
        "parsed_document_id": None,
        "content_ids": None,
    }


def test_store_document_failure_marks_run_failed_and_reraises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: dict[str, Any] = {}

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    def fake_finish(run: Any, status: Any, elapsed: float) -> None:
        closed.update(run=run, status=status.name, created_by=status.created_by)

    monkeypatch.setattr(svc, "insert_document", boom)
    monkeypatch.setattr(svc, "finish_index_run", fake_finish)
    run = SimpleNamespace(index_run_id=5)

    with pytest.raises(RuntimeError, match="db down"):
        svc._store_document(make_ingest_document(), run, "src", "bob", time.perf_counter())

    assert closed == {"run": run, "status": STATUS_FAILURE, "created_by": "bob"}


def test_store_document_failure_to_mark_run_does_not_mask_original_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    def cannot_finish(*args: Any, **kwargs: Any) -> None:
        raise OSError("cannot update run")

    monkeypatch.setattr(svc, "insert_document", boom)
    monkeypatch.setattr(svc, "finish_index_run", cannot_finish)

    with pytest.raises(RuntimeError, match="db down"):
        svc._store_document(
            make_ingest_document(), SimpleNamespace(index_run_id=5), "src", "bob", time.perf_counter()
        )


def test_close_index_run_sets_status_and_elapsed(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_finish(run: Any, status: Any, elapsed: float) -> None:
        seen.update(run=run, name=status.name, created_by=status.created_by, elapsed=elapsed)

    monkeypatch.setattr(svc, "finish_index_run", fake_finish)
    run = SimpleNamespace(index_run_id=5)

    svc._close_index_run(run, STATUS_COMPLETED, "bob", time.perf_counter() - 2.0)

    assert seen["run"] is run
    assert seen["name"] == STATUS_COMPLETED
    assert seen["created_by"] == "bob"
    assert seen["elapsed"] >= 2.0


# --- ingest_document (orchestration) --------------------------------------------------


@pytest.mark.usefixtures("ingest_pipeline")
def test_ingest_document_happy_path(calls: dict[str, Any]) -> None:
    result = svc.ingest_document(
        PDF, {"filename": "faa/2024/a.pdf", "source_url": "https://x/a.pdf"}
    )

    assert calls["stream_name"] == "a.pdf"  # directories stripped
    assert calls["stream_bytes"] == PDF
    assert calls["document_source"] == "https://x/a.pdf"
    assert calls["finish_status"] == STATUS_COMPLETED
    assert result.document_id == 11
    assert result.index_run_id == 5
    assert result.doc_id == "a"
    assert result.chunk_count == 2
    assert result.embedded_count == 1
    assert result.status == "partial_success"
    assert result.errors == [{"chunk_id": 2, "error": "embed_rejected"}]
    assert calls["stored_bytes"] == PDF
    assert result.sha256 == "ab" * 32
    assert result.source_path == "originals/ab/x.pdf"


@pytest.mark.usefixtures("ingest_pipeline")
def test_original_is_stored_before_duplicate_rejection(calls: dict[str, Any]) -> None:
    calls["exists"] = True
    with pytest.raises(svc.DuplicateDocumentError):
        svc.ingest_document(PDF, {"filename": "a.pdf"})
    assert calls["stored_bytes"] == PDF


@pytest.mark.usefixtures("ingest_pipeline")
def test_invalid_upload_is_not_stored(calls: dict[str, Any]) -> None:
    with pytest.raises(svc.InvalidDocumentError):
        svc.ingest_document(b"not a pdf", {"filename": "a.pdf"})
    assert "stored_bytes" not in calls


@pytest.mark.usefixtures("ingest_pipeline")
def test_document_source_defaults_to_filename(calls: dict[str, Any]) -> None:
    svc.ingest_document(PDF, {"filename": "x/a.pdf"})
    assert calls["document_source"] == "a.pdf"


@pytest.mark.usefixtures("ingest_pipeline")
def test_created_by_is_passed_through(calls: dict[str, Any]) -> None:
    svc.ingest_document(PDF, {"filename": "a.pdf", "created_by": "alice"})
    assert calls["created_by"] == "alice"


@pytest.mark.usefixtures("ingest_pipeline")
def test_failed_insert_marks_run_failed(calls: dict[str, Any]) -> None:
    calls["fail_insert"] = True
    with pytest.raises(RuntimeError, match="db down"):
        svc.ingest_document(PDF, {"filename": "a.pdf"})
    assert calls["finish_status"] == STATUS_FAILURE


@pytest.mark.usefixtures("ingest_pipeline")
def test_invalid_content_stops_before_any_work(calls: dict[str, Any]) -> None:
    with pytest.raises(svc.InvalidDocumentError):
        svc.ingest_document(b"not a pdf", {"filename": "a.pdf"})
    assert "stream_name" not in calls
    assert "run_inserted" not in calls


@pytest.mark.usefixtures("ingest_pipeline")
def test_embedding_failure_marks_run_failed_and_stores_nothing(
    monkeypatch: pytest.MonkeyPatch, calls: dict[str, Any]
) -> None:
    def boom(texts: list[str], ids: list[int]) -> None:
        raise EmbeddingFailedError("tei down")

    monkeypatch.setattr(svc, "embed_documents", boom)

    with pytest.raises(EmbeddingFailedError):
        svc.ingest_document(PDF, {"filename": "a.pdf"})

    assert calls["finish_status"] == STATUS_FAILURE
    assert "document_source" not in calls


def test_parsed_insert_failure_marks_run_failed_and_stores_nothing(
    calls: dict[str, Any], ingest_pipeline: None
) -> None:
    calls["fail_parsed"] = True

    with pytest.raises(RuntimeError, match="parsed insert failed"):
        svc.ingest_document(PDF, {"filename": "a.pdf"})

    assert calls["finish_status"] == STATUS_FAILURE
    assert "document_source" not in calls


def test_ingest_saves_parsed_document_and_links_it(
    calls: dict[str, Any], ingest_pipeline: None
) -> None:
    svc.ingest_document(PDF, {"filename": "dir/a.pdf", "created_by": "bob"})

    parsed = calls["parsed"]
    assert (parsed.name, parsed.sha, parsed.source) == ("a.pdf", "ab" * 32, "originals/ab/x.pdf")
    assert (parsed.mime_type, parsed.size_bytes, parsed.created_by) == (
        "application/pdf",
        len(PDF),
        "bob",
    )
    assert calls["parsed_link"] == {
        "parsed_document_id": 3,
        "content_ids": {"#/texts/0": 30},
    }
    assert calls["finish_status"] == STATUS_COMPLETED


def test_ingest_stores_docx_with_its_extension_and_mime_type(
    calls: dict[str, Any], ingest_pipeline: None
) -> None:
    docx = b"PK\x03\x04fake-docx"
    svc.ingest_document(docx, {"filename": "notes.docx"})

    assert calls["stored_extension"] == ".docx"
    assert calls["parsed"].mime_type.endswith("wordprocessingml.document")


def test_ingest_clears_read_cache_and_uses_env_content_version(
    calls: dict[str, Any], ingest_pipeline: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    cleared: list[int | None] = []
    monkeypatch.setattr(svc, "clear_cache_for_document", cleared.append)
    monkeypatch.setattr(svc.settings, "PARSED_CONTENT_VERSION", 4)

    svc.ingest_document(PDF, {"filename": "a.pdf"})

    assert calls["parsed"].current_version == 4
    assert cleared == [3]


@pytest.mark.usefixtures("ingest_pipeline")
@pytest.mark.parametrize("policy", [None, {}, {"table": "speak"}])
def test_ingest_passes_the_spoken_policy_to_the_parsed_document(
    calls: dict[str, Any], policy: dict[str, str] | None
) -> None:
    override = {} if policy is None else {"spoken_policy": policy}
    svc.ingest_document(PDF, {"filename": "a.pdf", **override})

    assert calls["parsed"].spoken_policy == policy
