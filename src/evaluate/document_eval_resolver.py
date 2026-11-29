"""Resolve retrieved chunks to golden locations: a hit/miss per question.

Rules are logged in decisions.md [2026-11-15] and summarised in CLAUDE.md ("Resolving
retrieved chunks to golden locations"). In short, per golden ``source_locations`` entry:

1. quote first: every ``...``-fragment of ``evidence_quote`` is found, after folding (whitespace and
   soft hyphens ignored), in a
   retrieved chunk of the right document, or across two adjacent chunks;
2. otherwise page fallback: the golden page is among the pages in a chunk's ``region``;
3. the path is recorded, and a fallback after a tried quote is a visible quote failure.

A question is a hit only if every location matched.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.eval_run.dto.eval_dto import (
    PATH_PAGE_FALLBACK,
    PATH_QUOTE,
    LocationResult,
    Resolution,
)
from src.evaluate.text_match import split_fragments, squash
from src.vo.document_vo import DocumentChunk

# One search window: the folded text and the rank at which every chunk in it is retrieved.
_Window = tuple[str, int]


def resolve_question(question: Mapping[str, Any], chunks: Sequence[DocumentChunk]) -> Resolution:
    """Decide hit/miss for one golden question against ranked retrieved ``chunks``.

    ``chunks`` are best first (rank = index + 1). A golden ``doc_id`` is the stem of the
    ingested file name (decisions.md 2026-11-29), so a chunk belongs to a golden document
    when ``Path(chunk.document_name).stem`` equals it.
    """
    ranked = list(enumerate(chunks, start=1))
    locations = [_resolve_location(loc, ranked) for loc in question.get("source_locations", [])]
    hit = bool(locations) and all(loc.matched for loc in locations)
    matched_rank = max(loc.matched_rank for loc in locations) if hit else None
    return Resolution(hit=hit, locations=locations, matched_rank=matched_rank)


def _resolve_location(
    location: Mapping[str, Any], ranked: list[tuple[int, DocumentChunk]]
) -> LocationResult:
    doc_id, page = location["doc_id"], location["page"]
    candidates = [
        (rank, c) for rank, c in ranked if c.document_name and Path(c.document_name).stem == doc_id
    ]

    fragments = [f for f in (squash(f) for f in split_fragments(location.get("evidence_quote") or "")) if f]
    quote_attempted = bool(fragments)
    if quote_attempted:
        rank = _quote_rank(fragments, candidates)
        if rank is not None:
            return LocationResult(doc_id, page, True, PATH_QUOTE, True, rank)

    rank = _page_rank(page, candidates)
    if rank is not None:
        return LocationResult(doc_id, page, True, PATH_PAGE_FALLBACK, quote_attempted, rank)
    return LocationResult(doc_id, page, False, None, quote_attempted, None)


# --- quote path ------------------------------------------------------------------


def _windows(candidates: list[tuple[int, DocumentChunk]]) -> list[_Window]:
    """Each retrieved chunk alone, plus each pair of adjacent chunks joined (whitespace is ignored, so no separator).

    Adjacent means the same document (candidates are already one document) and
    ``reading_order`` differing by 1. A pair needs both chunks retrieved, so its rank is
    the worse (larger) of the two.
    """
    windows: list[_Window] = [(squash(c.content or ""), rank) for rank, c in candidates]
    by_order: dict[int, tuple[int, DocumentChunk]] = {}
    for rank, chunk in candidates:
        # keep the better-ranked chunk if a reading_order appears twice
        if chunk.reading_order not in by_order or rank < by_order[chunk.reading_order][0]:
            by_order[chunk.reading_order] = (rank, chunk)
    for order, (rank, chunk) in by_order.items():
        following = by_order.get(order + 1)
        if following is not None:
            joined = squash(chunk.content or "") + squash(following[1].content or "")
            windows.append((joined, max(rank, following[0])))
    return windows


def _quote_rank(fragments: list[str], candidates: list[tuple[int, DocumentChunk]]) -> int | None:
    """Rank at which every fragment is found, or None. Each fragment may use any window."""
    windows = _windows(candidates)
    worst = 0
    for fragment in fragments:
        ranks = [rank for text, rank in windows if fragment in text]
        if not ranks:
            return None
        worst = max(worst, min(ranks))
    return worst


# --- page path ---------------------------------------------------------------------


def _chunk_pages(chunk: DocumentChunk) -> set[int]:
    """Every page in the chunk's region; falls back to ``chunk.page`` if there is no region."""
    pages = {
        r["page"] for r in chunk.region or [] if isinstance(r, dict) and r.get("page") is not None
    }
    if not pages and chunk.page is not None:
        pages = {chunk.page}
    return pages


def _page_rank(page: int, candidates: list[tuple[int, DocumentChunk]]) -> int | None:
    ranks = [rank for rank, chunk in candidates if page in _chunk_pages(chunk)]
    return min(ranks) if ranks else None
