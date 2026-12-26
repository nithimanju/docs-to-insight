"""GET /documents — HTTP wrapper around ``document_read_service``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, HTTPException, Query

from src.config.spoken_policy import SpokenPolicyError, parse_spoken_policy
from src.documents.dto.document_dto import DocumentContent, DocumentList, DocumentMetadata
from src.documents.services import document_read_service as service

router = APIRouter(prefix="/documents", tags=["Documents"])

T = TypeVar("T")


def _call(func: Callable[[], T]) -> T:
    try:
        return func()
    except service.DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (service.InvalidReadRequestError, SpokenPolicyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=DocumentList)
def list_document(
    name: Annotated[str, Query(description="Part of the document name, case ignored")] = "",
    after: Annotated[int, Query(description="Last parsed_document_id received; 0 to start")] = 0,
    limit: int | None = None,
) -> DocumentList:
    return _call(lambda: service.list_document(name, after, limit))


@router.get("/{parsed_document_id}/metadata", response_model=DocumentMetadata)
def fetch_doc_metadata(parsed_document_id: int) -> DocumentMetadata:
    return _call(lambda: service.fetch_doc_metadata(parsed_document_id))


@router.get("/{parsed_document_id}/content", response_model=DocumentContent)
def fetch_doc_content(
    parsed_document_id: int,
    is_paginated: bool = True,
    after: Annotated[int, Query(description="Last reading_order received; -1 to start")] = -1,
    limit: int | None = None,
    spoken_policy: Annotated[
        str, Query(description="Overrides for this request, such as table=speak,footnote=speak")
    ] = "",
) -> DocumentContent:
    return _call(
        lambda: service.fetch_doc_content(
            parsed_document_id, is_paginated, after, limit, parse_spoken_policy(spoken_policy)
        )
    )
