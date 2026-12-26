"""Docling's docling-parse PDF backend, adjusted so words split at a line end are joined."""

from __future__ import annotations

from collections.abc import Iterator

from docling.backend.docling_parse_backend import (
    ThreadedDoclingParseDocumentBackend,
    ThreadedDoclingParsePageBackend,
)

SOFT_HYPHEN = "\u00ad"


class DoclingParseBackend(ThreadedDoclingParseDocumentBackend):
    def iter_pages(self) -> Iterator[ThreadedDoclingParsePageBackend]:
        for page in super().iter_pages():
            segmented_page = page.get_segmented_page()
            if segmented_page is not None:
                for cell in segmented_page.textline_cells:
                    line = cell.text.rstrip()
                    # Docling's line joiner only recognizes "-" as a line-end hyphen.
                    if line.endswith(SOFT_HYPHEN):
                        cell.text = line[:-1] + "-"
            yield page
