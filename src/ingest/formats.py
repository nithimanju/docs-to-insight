"""Upload formats: the extension names the format, the bytes must agree with it.

See the DOC-15 entry in ``decisions.md``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath

_ZIP_MAGIC = b"PK\x03\x04"


def _starts_with(*magics: bytes) -> Callable[[bytes], bool]:
    return lambda content: content.startswith(magics)


def _is_webp(content: bytes) -> bool:
    return content[:4] == b"RIFF" and content[8:12] == b"WEBP"


def _is_utf8_text(content: bytes) -> bool:
    if b"\x00" in content:
        return False
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


@dataclass(frozen=True)
class UploadFormat:
    name: str
    extension: str
    mime_type: str


_PDF = _starts_with(b"%PDF-")
_ZIP = _starts_with(_ZIP_MAGIC)
_TEXT = _is_utf8_text

# extension -> (format name, MIME type, byte check)
_BY_EXTENSION: dict[str, tuple[str, str, Callable[[bytes], bool]]] = {
    ".pdf": ("pdf", "application/pdf", _PDF),
    ".docx": (
        "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        _ZIP,
    ),
    ".pptx": (
        "pptx",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        _ZIP,
    ),
    ".xlsx": (
        "xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        _ZIP,
    ),
    ".epub": ("epub", "application/epub+zip", _ZIP),
    ".html": ("html", "text/html", _TEXT),
    ".htm": ("html", "text/html", _TEXT),
    ".xhtml": ("html", "application/xhtml+xml", _TEXT),
    ".md": ("md", "text/markdown", _TEXT),
    ".txt": ("txt", "text/plain", _TEXT),
    ".csv": ("csv", "text/csv", _TEXT),
    ".adoc": ("asciidoc", "text/asciidoc", _TEXT),
    ".asciidoc": ("asciidoc", "text/asciidoc", _TEXT),
    ".tex": ("latex", "application/x-tex", _TEXT),
    ".vtt": ("vtt", "text/vtt", _TEXT),
    ".nxml": ("jats", "application/jats+xml", _TEXT),
    ".xml": ("jats", "application/jats+xml", _TEXT),
    ".png": ("image", "image/png", _starts_with(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("image", "image/jpeg", _starts_with(b"\xff\xd8\xff")),
    ".jpeg": ("image", "image/jpeg", _starts_with(b"\xff\xd8\xff")),
    ".tif": ("image", "image/tiff", _starts_with(b"II*\x00", b"MM\x00*")),
    ".tiff": ("image", "image/tiff", _starts_with(b"II*\x00", b"MM\x00*")),
    ".bmp": ("image", "image/bmp", _starts_with(b"BM")),
    ".webp": ("image", "image/webp", _is_webp),
    ".gif": ("image", "image/gif", _starts_with(b"GIF87a", b"GIF89a")),
}

ALL_FORMAT_NAMES: tuple[str, ...] = tuple(
    dict.fromkeys(name for name, _, _ in _BY_EXTENSION.values())
)


class UnsupportedFormatError(ValueError):
    """The extension is not allowed, or the bytes do not match it."""


def allowed_extensions(allowed: frozenset[str]) -> list[str]:
    return sorted(ext for ext, (name, _, _) in _BY_EXTENSION.items() if name in allowed)


def detect_format(filename: str, content: bytes, allowed: frozenset[str]) -> UploadFormat:
    """Return the format named by ``filename``'s extension once ``content`` matches it."""
    extension = PurePosixPath(filename.lower()).suffix
    entry = _BY_EXTENSION.get(extension)
    allowed_list = ", ".join(allowed_extensions(allowed))
    if entry is None or entry[0] not in allowed:
        raise UnsupportedFormatError(
            f"Unsupported file type {extension or '(none)'!r}; allowed: {allowed_list}"
        )
    name, mime_type, matches = entry
    if not matches(content):
        raise UnsupportedFormatError(
            f"File content does not match its {extension!r} extension; allowed: {allowed_list}"
        )
    return UploadFormat(name, extension, mime_type)
