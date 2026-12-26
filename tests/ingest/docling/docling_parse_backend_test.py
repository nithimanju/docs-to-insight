"""Tests for src.ingest.docling.docling_parse_backend."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from docling.backend.docling_parse_backend import ThreadedDoclingParseDocumentBackend

from src.ingest.docling.docling_parse_backend import DoclingParseBackend


def _pages_through_backend(monkeypatch, *segmented_pages):
    pages = [SimpleNamespace(get_segmented_page=lambda s=s: s) for s in segmented_pages]
    monkeypatch.setattr(ThreadedDoclingParseDocumentBackend, "iter_pages", lambda self: iter(pages))
    monkeypatch.setattr(ThreadedDoclingParseDocumentBackend, "unload", lambda self: None)
    return list(DoclingParseBackend.__new__(DoclingParseBackend).iter_pages())


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("discusses engine over\u00ad", "discusses engine over-"),
        ("discusses engine over\u00ad ", "discusses engine over-"),
        ("co\u00adoperate here", "co\u00adoperate here"),
        ("a plain-hyphen line-", "a plain-hyphen line-"),
        ("no hyphen ", "no hyphen "),
        ("", ""),
    ],
)
def test_only_a_line_end_soft_hyphen_becomes_a_hyphen(monkeypatch, line, expected):
    cell = SimpleNamespace(text=line)
    _pages_through_backend(monkeypatch, SimpleNamespace(textline_cells=[cell]))
    assert cell.text == expected


def test_a_page_that_failed_to_parse_is_passed_through(monkeypatch):
    assert len(_pages_through_backend(monkeypatch, None)) == 1
