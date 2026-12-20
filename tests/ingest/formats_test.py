"""Upload format detection: extension picks the format, bytes must agree."""

from __future__ import annotations

import pytest

from src.ingest.formats import (
    ALL_FORMAT_NAMES,
    UnsupportedFormatError,
    detect_format,
)

ALL = frozenset(ALL_FORMAT_NAMES)


@pytest.mark.parametrize(
    ("filename", "content", "name", "mime_type"),
    [
        ("a.pdf", b"%PDF-1.7", "pdf", "application/pdf"),
        ("a.pptx", b"PK\x03\x04x", "pptx", None),
        ("a.xlsx", b"PK\x03\x04x", "xlsx", None),
        ("a.epub", b"PK\x03\x04x", "epub", "application/epub+zip"),
        ("a.html", "<p>café</p>".encode(), "html", "text/html"),
        ("a.md", b"# t", "md", "text/markdown"),
        ("a.txt", b"plain", "txt", "text/plain"),
        ("a.csv", b"a,b\n1,2", "csv", "text/csv"),
        ("a.adoc", b"= T", "asciidoc", None),
        ("a.tex", b"\\section{x}", "latex", None),
        ("a.vtt", b"WEBVTT", "vtt", "text/vtt"),
        ("a.nxml", b"<article/>", "jats", None),
        ("a.png", b"\x89PNG\r\n\x1a\nrest", "image", "image/png"),
        ("a.JPG", b"\xff\xd8\xff\xe0", "image", "image/jpeg"),
        ("a.tiff", b"MM\x00*", "image", "image/tiff"),
        ("a.bmp", b"BMxx", "image", "image/bmp"),
        ("a.webp", b"RIFF\x00\x00\x00\x00WEBPVP8", "image", "image/webp"),
        ("a.gif", b"GIF89a", "image", "image/gif"),
    ],
)
def test_detects_each_format(
    filename: str, content: bytes, name: str, mime_type: str | None
) -> None:
    detected = detect_format(filename, content, ALL)
    assert detected.name == name
    if mime_type:
        assert detected.mime_type == mime_type


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("a.png", b"GIF89a"),  # image of another type
        ("a.webp", b"RIFF\x00\x00\x00\x00WAVE"),
        ("a.txt", b"bin\x00ary"),  # NUL byte in text
        ("a.doc", b"\xd0\xcf\x11\xe0"),  # legacy Office not supported
    ],
)
def test_rejects_mismatch_or_unsupported(filename: str, content: bytes) -> None:
    with pytest.raises(UnsupportedFormatError):
        detect_format(filename, content, ALL)


def test_disallowed_format_is_rejected_even_when_bytes_match() -> None:
    with pytest.raises(UnsupportedFormatError, match="allowed: .pdf$"):
        detect_format("a.png", b"\x89PNG\r\n\x1a\n", frozenset({"pdf"}))
