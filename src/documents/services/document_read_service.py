"""Document read operations shared by the REST routes and the MCP tools (decisions.md, DOC-16)."""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from src.cache.read_cache import ReadCache, build_read_cache
from src.config import settings
from src.config.index_settings import get_index_setting
from src.config.postgres import connect
from src.documents.dto.document_dto import (
    ContentItem,
    DocumentContent,
    DocumentList,
    DocumentMetadata,
    DocumentSummary,
)
from src.persistance import document_read_repo
from src.persistance.index_repo import is_index_version_present

_LIST_PREFIX = "list:"
_M = TypeVar("_M", bound=BaseModel)

cache: ReadCache = build_read_cache()


class DocumentNotFoundError(LookupError):
    def __init__(self, parsed_document_id: int) -> None:
        super().__init__(
            f"parsed_document_id={parsed_document_id} not found at content version "
            f"{settings.PARSED_CONTENT_VERSION}"
        )
        self.parsed_document_id = parsed_document_id


class InvalidReadRequestError(ValueError):
    pass


def _current_index_version_id() -> int | None:
    with connect() as conn:
        return is_index_version_present(conn, get_index_setting())


def _check_limit(limit: int, maximum: int) -> None:
    if not 1 <= limit <= maximum:
        raise InvalidReadRequestError(f"limit must be between 1 and {maximum}")


def _check_after(after: int) -> None:
    if after < -1:
        raise InvalidReadRequestError("after must be -1 or greater")


def _doc_prefix(parsed_document_id: int) -> str:
    return f"doc:{parsed_document_id}:"


def _cached(key: str | None, model: type[_M]) -> _M | None:
    if key is None or (hit := cache.get(key)) is None:
        return None
    return model.model_validate_json(hit)


def _store(key: str | None, value: BaseModel) -> None:
    if key is not None:
        cache.set(key, value.model_dump_json())


def list_document(name_query: str = "", after: int = 0, limit: int | None = None) -> DocumentList:
    limit = settings.READ_LIST_DEFAULT_LIMIT if limit is None else limit
    _check_limit(limit, settings.READ_LIST_MAX_LIMIT)
    if after < 0:
        raise InvalidReadRequestError("after must be 0 or greater")
    gen = cache.generation(_LIST_PREFIX)
    key = None if gen < 0 else f"{_LIST_PREFIX}g{gen}:{name_query}\x00{after}\x00{limit}"
    if (hit := _cached(key, DocumentList)) is not None:
        return hit

    index_version_id = _current_index_version_id()
    rows = (
        []
        if index_version_id is None
        else document_read_repo.list_documents(
            name_query, after, limit + 1, index_version_id, settings.PARSED_CONTENT_VERSION
        )
    )
    page = rows[:limit]
    result = DocumentList(
        documents=[DocumentSummary(**row) for row in page],
        next_after=page[-1]["parsed_document_id"] if len(rows) > limit else None,
    )
    _store(key, result)
    return result


def fetch_doc_metadata(parsed_document_id: int) -> DocumentMetadata:
    gen = cache.generation(_doc_prefix(parsed_document_id))
    key = None if gen < 0 else f"{_doc_prefix(parsed_document_id)}g{gen}:meta"
    if (hit := _cached(key, DocumentMetadata)) is not None:
        return hit

    index_version_id = _current_index_version_id()
    row = (
        None
        if index_version_id is None
        else document_read_repo.fetch_metadata(
            parsed_document_id, index_version_id, settings.PARSED_CONTENT_VERSION
        )
    )
    if row is None:
        raise DocumentNotFoundError(parsed_document_id)
    result = DocumentMetadata(**row)
    _store(key, result)
    return result


def fetch_doc_content(
    parsed_document_id: int,
    is_paginated: bool = True,
    after: int = -1,
    limit: int | None = None,
) -> DocumentContent:
    """Content in reading order; paginated from ``after`` (exclusive), or the whole document."""
    if is_paginated:
        limit = settings.READ_CONTENT_DEFAULT_LIMIT if limit is None else limit
        _check_limit(limit, settings.READ_CONTENT_MAX_LIMIT)
        _check_after(after)
    else:
        after, limit = -1, None
    gen = cache.generation(_doc_prefix(parsed_document_id))
    key = None if gen < 0 else f"{_doc_prefix(parsed_document_id)}g{gen}:content:{after}:{limit}"
    if (hit := _cached(key, DocumentContent)) is not None:
        return hit

    fetch_doc_metadata(parsed_document_id)  # same visibility rule as list and metadata
    fetch = None if limit is None else limit + 1
    rows = document_read_repo.fetch_content(
        parsed_document_id, settings.PARSED_CONTENT_VERSION, after, fetch
    )
    page = rows if limit is None else rows[:limit]
    result = DocumentContent(
        parsed_document_id=parsed_document_id,
        items=[ContentItem(**row) for row in page],
        next_after=(
            page[-1]["reading_order"] if limit is not None and len(rows) > limit else None
        ),
    )
    _store(key, result)
    return result


def clear_cache_for_document(parsed_document_id: int | None) -> None:
    """Call after an ingest or deactivation: the list changes, and so may this document."""
    cache.bump(_LIST_PREFIX)
    if parsed_document_id is not None:
        cache.bump(_doc_prefix(parsed_document_id))
