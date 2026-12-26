"""Response DTOs for the document read APIs and MCP tools."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from src.config.spoken_policy import SpokenMode, SpokenPolicy


class DocumentSummary(BaseModel):
    parsed_document_id: int
    name: str
    mime_type: str
    created_date: datetime


class DocumentList(BaseModel):
    documents: list[DocumentSummary]
    next_after: int | None


class DocumentMetadata(BaseModel):
    parsed_document_id: int
    name: str
    source_path: str
    sha256: str
    mime_type: str
    size_bytes: int
    item_count: int
    text_chars: int
    created_by: str
    created_date: datetime
    document_id: int
    document_status: str
    spoken_policy: SpokenPolicy


class ContentItem(BaseModel):
    parsed_content_id: int
    reading_order: int
    stable_ref: str
    content_type: str
    spoken: bool
    spoken_mode: SpokenMode
    text: str
    parent_id: int | None
    heading_path: list[str]
    page_no: int | None
    bbox: dict[str, Any] | None


class DocumentContent(BaseModel):
    parsed_document_id: int
    items: list[ContentItem]
    next_after: int | None
