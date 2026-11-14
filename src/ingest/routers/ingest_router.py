"""POST /ingest — HTTP wrapper around ``ingest_service.ingest_document``."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import ValidationError

from src.embed.client import EmbeddingFailedError
from src.injest.dto.ingest_dto import IngestMetadata, IngestResult
from src.injest.services.ingest_service import (
    MAX_UPLOAD_BYTES,
    InvalidDocumentError,
    ingest_document,
)

router = APIRouter(prefix="/ingest", tags=["ingest"])


@router.post("", response_model=IngestResult)
def ingest(
    file: Annotated[UploadFile, File()],
    metadata: Annotated[str, Form(description="JSON object; see IngestMetadata")],
) -> IngestResult:
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    try:
        meta = IngestMetadata.model_validate_json(metadata)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False)) from exc

    try:
        return ingest_document(content, meta.model_dump())
    except InvalidDocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except EmbeddingFailedError as exc:
        raise HTTPException(status_code=502, detail="Embedding service failed") from exc
