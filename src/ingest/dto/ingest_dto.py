"""Request / response DTOs for the ingest API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class IngestMetadata(BaseModel):
    """Caller-supplied metadata. Unknown keys are rejected until added here."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    source_url: str | None = None
    licence: str | None = None
    description: str | None = None
    created_by: str = "system"


class IngestResult(BaseModel):
    document_id: int | None
    index_run_id: int | None
    doc_id: str
    status: str
    chunk_count: int
    embedded_count: int
    errors: list[Any]
    sha256: str  # of the uploaded bytes (decision 2026-12-20)
    source_path: str  # stored original, relative to DOCS_HOME
