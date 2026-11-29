"""Sanity check required by CLAUDE.md ("Resolving retrieved chunks to golden locations").

Feed every golden question its own evidence pages as the only retrieved chunks. Every
location with a quote must resolve on the quote path, every location without one on the
page path, and every answerable question must be a hit. A `page_fallback` after a tried
quote means the normalisation misses a real difference.

Reads the quotes already stored in ``golden/questions.jsonl``. Needs the gitignored page
catalog (build it with ``python -m src.eval.golden_pages``); skipped when it is absent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.eval.golden_gates import load_page_text_index
from src.eval_run.dto.eval_dto import PATH_PAGE_FALLBACK, PATH_QUOTE, SKIPPED_ANSWER_TYPES
from src.evaluate.document_eval_resolver import resolve_question
from src.evaluate.text_match import fold, split_fragments
from src.vo.document_vo import DocumentChunk

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "golden" / "questions.jsonl"
CATALOG = ROOT / "corpus" / ".cache" / "page_catalog.jsonl"

pytestmark = pytest.mark.integration

if not all(p.exists() for p in (QUESTIONS, CATALOG)):
    pytest.skip("golden questions or page catalog are not on this machine", allow_module_level=True)


@pytest.fixture(scope="module")
def prepared():
    pages = load_page_text_index(CATALOG)
    with QUESTIONS.open(encoding="utf-8-sig") as fh:
        questions = [json.loads(line) for line in fh if line.strip()]
    return pages, questions


def _own_pages(question: dict, pages: dict) -> list[DocumentChunk]:
    return [
        DocumentChunk(
            content=pages[(loc["doc_id"], loc["page"])],
            reading_order=i,
            created_by="test",
            document_name=f"{loc['doc_id']}.pdf",  # a doc_id is the file stem
            page=loc["page"],
            region=[{"page": loc["page"]}],
        )
        for i, loc in enumerate(question["source_locations"])
    ]


def test_every_golden_page_exists_in_the_catalog(prepared):
    pages, questions = prepared
    missing = [
        f"{q['id']}: {loc['doc_id']} p{loc['page']}"
        for q in questions
        for loc in q["source_locations"]
        if (loc["doc_id"], loc["page"]) not in pages
    ]
    assert missing == []


def test_every_stored_quote_is_on_its_own_page(prepared):
    pages, questions = prepared
    bad = []
    for q in questions:
        for loc in q["source_locations"]:
            quote = loc.get("evidence_quote")
            if not quote:
                continue
            page = fold(pages[(loc["doc_id"], loc["page"])])
            if not all(fold(f) in page for f in split_fragments(quote)):
                bad.append(f"{q['id']} p{loc['page']}")
    assert bad == []


def test_every_answerable_question_resolves_on_the_expected_path(prepared):
    pages, questions = prepared
    wrong: list[str] = []
    for q in questions:
        if q["answer_type"] in SKIPPED_ANSWER_TYPES or not q["source_locations"]:
            continue
        res = resolve_question(q, _own_pages(q, pages))
        if not res.hit:
            wrong.append(f"{q['id']}: not a hit")
            continue
        for loc, golden in zip(res.locations, q["source_locations"], strict=True):
            expected = PATH_QUOTE if golden.get("evidence_quote") else PATH_PAGE_FALLBACK
            if loc.path != expected:
                wrong.append(f"{q['id']} p{golden['page']}: {loc.path}, expected {expected}")
    assert wrong == []
