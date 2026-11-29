"""Text helpers for matching an evidence quote against page or chunk text.

Shared by the resolver and by the golden-set scripts so a quote is verified with exactly
the normalisation it is later matched with (decisions.md 2026-11-15 and 2026-11-29).
Normalisation is for matching only; a stored quote is never changed.
"""

from __future__ import annotations

import re

# A stitched-fragment separator: exactly three dots set off by whitespace (or an end).
# Dot leaders in tables ("....................") are longer runs and are not matched.
_FRAGMENT_SPLIT = re.compile(r"(?:^|\s+)(?:\.{3}|…)(?:\s+|$)")

_QUOTE_MARKS = str.maketrans({"�": '"', "“": '"', "”": '"', "″": '"'})
_LINE_BREAK_HYPHEN = re.compile(r"(?<=[A-Za-z])- (?=[a-z])")


def normalize_ws(text: str) -> str:
    """Collapse every run of whitespace to one space and trim the ends."""
    return re.sub(r"\s+", " ", text).strip()


def split_fragments(quote: str) -> list[str]:
    """Split a stitched quote into its non-empty, whitespace-normalised fragments."""
    parts = (normalize_ws(p) for p in _FRAGMENT_SPLIT.split(quote))
    return [p for p in parts if p]


def fold(text: str) -> str:
    """Whitespace-normalise and undo PDF-extraction artefacts, for matching only.

    Removes a line-break hyphen (``includ- ing`` -> ``including``) and maps the
    replacement character and curly quotes to ``"``.
    """
    return _LINE_BREAK_HYPHEN.sub("", normalize_ws(text).translate(_QUOTE_MARKS))


def squash(text: str) -> str:
    """``fold`` plus every whitespace character and soft hyphen removed (decisions.md 2026-11-29).

    Used only to compare a quote with chunk text, so OCR spacing differences
    (``w i l l`` vs ``wil l``) and soft hyphens do not hide a real match.
    """
    return re.sub(r"\s+", "", fold(text).replace("­", ""))
