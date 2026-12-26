"""Value objects for the raw document and its parsed structure."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParsedDocument:
    name: str
    source: str
    sha: str
    mime_type: str
    size_bytes: int
    created_by: str
    current_version: int = 1
    parsed_document_id: int | None = None
    item_count: int = 0
    text_chars: int = 0
    spoken_policy: dict[str, str] | None = None


@dataclass
class ParsedContent:
    parsed_document_id: int
    version: int
    content_type: str
    content: str
    reading_order: int
    stable_ref: str
    content_hash: str
    created_by: str
    heading_path: list[str] = field(default_factory=list)
    parent_id: int | None = None
    page_no: int | None = None
    bbox: dict[str, Any] | None = None
    parsed_content_id: int | None = None

    def external_ref(self) -> str:
        return f"{self.parsed_document_id}:v{self.version}:{self.stable_ref}"
