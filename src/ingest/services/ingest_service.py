"""Ingest pipeline: convert, chunk, embed, index_version, index_run, insert_document.

Moved from ``src/app.py::main``. Transport-independent: the upload endpoint, and later
S3 or API adapters, only need to produce ``(bytes, metadata)``. See the 2026-11-14
``decisions.md`` entries for the input, sync, metadata and error choices.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import PureWindowsPath
from typing import Any

import psycopg.errors
from docling.datamodel.base_models import DocumentStream

from src.config import settings
from src.config.index_settings import get_index_setting
from src.documents.services.document_read_service import clear_cache_for_document
from src.embed.client import EmbeddingFailedError, embed_documents
from src.ingest.docling.chunker import chunk_docling_document
from src.ingest.docling.converter import convert_document
from src.ingest.docling.models import DocumentRecord
from src.ingest.dto.ingest_dto import IngestMetadata, IngestResult
from src.ingest.formats import UnsupportedFormatError, UploadFormat, detect_format
from src.ingest.storage.original_store import store_original
from src.persistance.document_repo import document_exists, insert_document
from src.persistance.index_repo import (
    finish_index_run,
    insert_index_run,
    insert_index_version_if_not_exist,
)
from src.persistance.parsed_repo import save_parsed
from src.utils.logger import logger
from src.vo.catalog_vo import STATUS_COMPLETED, STATUS_FAILURE, STATUS_RUNNING, Status
from src.vo.document_vo import Document
from src.vo.index_vo import IndexRun
from src.vo.parsed_vo import ParsedDocument

MAX_UPLOAD_BYTES = 100 * 1024 * 1024


class InvalidDocumentError(ValueError):
    """The uploaded bytes cannot be ingested (empty, too large, unsupported format)."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class DuplicateDocumentError(InvalidDocumentError):
    """An active copy of this document already exists under the current index version."""

    def __init__(self, message: str) -> None:
        super().__init__(message, 409)


def ingest_document(content: bytes, metadata: dict[str, Any]) -> IngestResult:
    """Ingest one document given its bytes and a metadata dict.

    Transport-independent: callers (upload endpoint, S3 or API adapters) only
    need to produce ``(bytes, metadata)``.
    """
    meta, filename, upload_format = _validate_request(content, metadata)
    document_source = meta.source_url or filename
    created_by = meta.created_by

    started = time.perf_counter()
    original = store_original(content, extension=upload_format.extension)
    logger.info(
        "original sha256=%s path=%s reused=%s",
        original.sha256,
        original.relative_path,
        original.reused,
    )
    _reject_duplicate(filename)  # cheap: before the slow conversion
    document = _convert_and_chunk(content, filename)
    parsed = ParsedDocument(
        name=filename,
        source=original.relative_path,
        sha=original.sha256,
        mime_type=upload_format.mime_type,
        size_bytes=len(content),
        created_by=created_by,
        current_version=settings.PARSED_CONTENT_VERSION,
        spoken_policy=meta.spoken_policy,
    )
    embedded, index_run, content_ids = _embed_while_preparing(
        document, parsed, created_by, started
    )
    stored = _store_document(
        document,
        index_run,
        document_source,
        created_by,
        started,
        parsed.parsed_document_id,
        content_ids,
    )
    _close_index_run(index_run, STATUS_COMPLETED, created_by, started)
    clear_cache_for_document(parsed.parsed_document_id)

    logger.info(
        "stored document_id=%s index_run_id=%s confidences=%s chunks=%s doc_id=%s",
        stored.document_id,
        index_run.index_run_id,
        len(stored.confidences),
        len(stored.chunks),
        document.doc_id,
    )
    return IngestResult(
        document_id=stored.document_id,
        index_run_id=index_run.index_run_id,
        doc_id=document.doc_id,
        status=str(document.status),
        chunk_count=len(document.chunks),
        embedded_count=embedded,
        errors=list(document.errors),
        sha256=original.sha256,
        source_path=original.relative_path,
    )


def _validate_request(
    content: bytes, metadata: dict[str, Any]
) -> tuple[IngestMetadata, str, UploadFormat]:
    """Check metadata and bytes; return the metadata, the bare filename and its format."""
    meta = IngestMetadata.model_validate(metadata)
    # Directories stripped: S3 keys / API names carry prefixes, and doc_id is the stem.
    filename = PureWindowsPath(meta.filename).name
    if not filename:
        raise InvalidDocumentError("metadata.filename is empty", 422)
    return meta, filename, _validate_content(content, filename)


def _reject_duplicate(filename: str) -> None:
    """Raise ``DuplicateDocumentError`` if this file is already active under the version.

    Resolving the index version here is idempotent; ``_start_index_run`` does it again.
    """
    index_version = insert_index_version_if_not_exist(get_index_setting())
    if document_exists(index_version.index_version_id, filename):
        raise DuplicateDocumentError(
            f"{filename!r} is already ingested under index_version_id="
            f"{index_version.index_version_id}; deactivate it first to ingest it again"
        )


def _validate_content(content: bytes, filename: str) -> UploadFormat:
    if not content:
        raise InvalidDocumentError("Empty document", 422)
    if len(content) > MAX_UPLOAD_BYTES:
        raise InvalidDocumentError(
            f"Document exceeds {MAX_UPLOAD_BYTES} bytes", 413
        )
    try:
        return detect_format(filename, content, settings.INGEST_ALLOWED_FORMATS)
    except UnsupportedFormatError as exc:
        raise InvalidDocumentError(str(exc), 415) from exc


def _convert_and_chunk(content: bytes, filename: str) -> DocumentRecord:
    """Docling-convert the in-memory upload, then chunk it."""
    stream = DocumentStream(name=filename, stream=BytesIO(content))
    conversion = convert_document(stream)
    document = chunk_docling_document(conversion)
    logger.info(
        "done doc_id=%s status=%s chunks=%s source_hash=%s",
        document.doc_id,
        document.status,
        len(document.chunks),
        document.source_hash[:16],
    )
    return document


def _embed_chunks(document: DocumentRecord) -> int:
    """Embed every chunk; return how many got a vector.

    Chunks the embedder rejects are recorded in ``document.errors``, and the
    document status drops to ``partial_success`` or ``failure``.
    """
    texts = [chunk.content for chunk in document.chunks]
    ids = [chunk.chunk_id for chunk in document.chunks]
    try:
        vectors = embed_documents(texts, ids=ids)
    except EmbeddingFailedError:
        logger.exception("TEI embed failed for doc_id=%s", document.doc_id)
        raise

    embedded = 0
    for chunk, vector in zip(document.chunks, vectors, strict=True):
        if vector is None:
            document.errors.append(
                {"chunk_id": chunk.chunk_id, "error": "embed_rejected"}
            )
            continue
        chunk.embedding_vector = vector
        embedded += 1

    if document.chunks and embedded < len(document.chunks):
        document.status = "failure" if embedded == 0 else "partial_success"

    logger.info(
        "embedded=%s skipped=%s status=%s doc_id=%s",
        embedded,
        len(document.chunks) - embedded,
        document.status,
        document.doc_id,
    )
    return embedded


def _timed(step: str, func: Any, *args: Any) -> Any:
    step_started = time.perf_counter()
    try:
        return func(*args)
    finally:
        logger.info("step=%s elapsed_s=%.3f", step, time.perf_counter() - step_started)


def _prepare_run_and_parsed(
    document: DocumentRecord, parsed: ParsedDocument, created_by: str, started: float
) -> tuple[IndexRun, dict[str, int]]:
    """Open the index run, then save the parsed document and content; close the run on failure."""
    index_run = _start_index_run(document, created_by)
    try:
        content_ids = save_parsed(parsed, document.parsed_items)
    except Exception:
        _fail_index_run(index_run, created_by, started)
        raise
    logger.info(
        "parsed_document_id=%s version=%s contents=%s doc_id=%s",
        parsed.parsed_document_id,
        parsed.current_version,
        len(content_ids),
        document.doc_id,
    )
    return index_run, content_ids


def _embed_while_preparing(
    document: DocumentRecord, parsed: ParsedDocument, created_by: str, started: float
) -> tuple[int, IndexRun, dict[str, int]]:
    """Embed in one thread while the other opens the run and saves the parsed content."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        embed_future = pool.submit(_timed, "embed", _embed_chunks, document)
        prepare_future = pool.submit(
            _timed, "prepare", _prepare_run_and_parsed, document, parsed, created_by, started
        )
    prepare_error = prepare_future.exception()
    if prepare_error is not None:
        raise prepare_error
    index_run, content_ids = prepare_future.result()
    embed_error = embed_future.exception()
    if embed_error is not None:
        _fail_index_run(index_run, created_by, started)
        raise embed_error
    return embed_future.result(), index_run, content_ids


def _fail_index_run(index_run: IndexRun, created_by: str, started: float) -> None:
    try:
        _close_index_run(index_run, STATUS_FAILURE, created_by, started)
    except Exception:  # noqa: BLE001 - never mask the original error
        logger.exception("could not mark index_run_id=%s failed", index_run.index_run_id)


def _start_index_run(document: DocumentRecord, created_by: str) -> IndexRun:
    """Persist the index version if new, then open a RUNNING index run for it."""
    index_version = insert_index_version_if_not_exist(get_index_setting())
    document.index_version = index_version
    document.index_version_id = str(index_version.index_version_id)
    logger.info(
        "index_version=%s id=%s chunker_id=%s parser_id=%s embedder_id=%s doc_id=%s",
        index_version.version,
        index_version.index_version_id,
        index_version.chunker.chunker_id,
        index_version.parser.parser_id,
        index_version.embedder.embedder_id,
        document.doc_id,
    )

    index_run = insert_index_run(
        IndexRun(
            doc_count=1,
            chunk_count=len(document.chunks),
            status=Status(name=STATUS_RUNNING, created_by=created_by),
            index_version=index_version,
            created_by=created_by,
        )
    )
    document.index_run = index_run
    logger.info(
        "index_run_id=%s index_version_id=%s doc_id=%s",
        index_run.index_run_id,
        index_version.index_version_id,
        document.doc_id,
    )
    return index_run


def _store_document(
    document: DocumentRecord,
    index_run: IndexRun,
    document_source: str,
    created_by: str,
    started: float,
    parsed_document_id: int | None = None,
    content_ids: dict[str, int] | None = None,
) -> Document:
    """Insert the document; if that fails, mark the run FAILURE and re-raise."""
    try:
        return insert_document(
            document,
            document_source=document_source,
            created_by=created_by,
            parsed_document_id=parsed_document_id,
            content_ids=content_ids,
        )
    except Exception as exc:
        _fail_index_run(index_run, created_by, started)
        if isinstance(exc, psycopg.errors.UniqueViolation):
            raise DuplicateDocumentError(
                f"{document.doc_id!r} duplicates an active document under this index version"
            ) from exc
        raise


def _close_index_run(
    index_run: IndexRun, status_name: str, created_by: str, started: float
) -> None:
    """Set the run's final status (COMPLETED or FAILURE) and elapsed time."""
    finish_index_run(
        index_run,
        Status(name=status_name, created_by=created_by),
        time.perf_counter() - started,
    )
