"""Spec tests for ``src/evaluate/document_eval_resolver.py``.

Written from the contract in src/eval_run/dto/eval_dto.py. They are skipped until the module
exists. Rules from decisions.md [2026-11-15]: quote first then page fallback; every location is
required; whitespace, line-break hyphens and replacement characters are folded; a quote
may span two adjacent chunks (same document, reading_order differs by 1).
Case folding and dash unification are not decided and are deliberately NOT tested here.
"""

from __future__ import annotations

import pytest

from src.vo.document_vo import DocumentChunk

resolver_module = pytest.importorskip("src.evaluate.document_eval_resolver")
resolve_question = getattr(resolver_module, "resolve_question", None)
if resolve_question is None:
    pytest.skip("resolve_question() is not written yet", allow_module_level=True)


def chunk(content: str, name: str = "doc_a.pdf", pages: tuple[int, ...] = (3,), **kw) -> DocumentChunk:
    return DocumentChunk(
        content=content,
        reading_order=kw.pop("reading_order", 1),
        created_by="t",
        document_name=name,
        page=min(pages),
        region=[{"page": p, "bbox": {}, "char_start": 0, "char_end": 1} for p in pages],
        **kw,
    )


def question(*locations: dict) -> dict:
    return {"id": "q1", "answer_type": "single_fact", "source_locations": list(locations)}


def loc(doc_id: str = "doc_a", page: int = 3, quote: str | None = None) -> dict:
    out = {"doc_id": doc_id, "page": page, "region": "r"}
    if quote is not None:
        out["evidence_quote"] = quote
    return out


def test_quote_found_is_a_hit_on_the_quote_path():
    res = resolve_question(question(loc(quote="max voltage drop is 1 volt")),
                           [chunk("The max voltage drop is 1 volt for this circuit")])
    assert res.hit and res.locations[0].path == "quote" and res.locations[0].quote_attempted
    assert res.matched_rank == 1


def test_quote_missing_falls_back_to_page_and_is_flagged():
    res = resolve_question(question(loc(page=3, quote="words that are not there")),
                           [chunk("different text", pages=(3,))])
    assert res.hit
    assert res.locations[0].path == "page_fallback" and res.locations[0].quote_attempted
    assert res.quote_failures == 1


def test_no_quote_uses_page_path_without_a_quote_failure():
    res = resolve_question(question(loc(page=3)), [chunk("anything", pages=(3,))])
    assert res.hit and res.locations[0].path == "page_fallback"
    assert not res.locations[0].quote_attempted and res.quote_failures == 0


def test_stitched_fragments_must_all_be_present():
    q = question(loc(quote="first part ... second part"))
    assert resolve_question(q, [chunk("first part and then second part")]).hit
    # one fragment absent, and no page match -> miss
    miss = resolve_question(q, [chunk("first part only", pages=(9,))])
    assert not miss.hit


def test_whitespace_differences_are_ignored():
    res = resolve_question(question(loc(quote="line one line two")),
                           [chunk("line   one\n  line\ttwo")])
    assert res.hit and res.locations[0].path == "quote"


def test_multi_hop_needs_every_location():
    q = question(loc("doc_a", 3, "alpha"), loc("doc_b", 5, "beta"))
    only_first = resolve_question(q, [chunk("alpha here", "doc_a.pdf", (3,))])
    assert not only_first.hit and [l.matched for l in only_first.locations] == [True, False]
    both = resolve_question(q, [chunk("alpha here", "doc_a.pdf", (3,)), chunk("beta here", "doc_b.pdf", (5,))])
    assert both.hit and both.matched_rank == 2  # rank at which every location is covered


def test_multi_page_chunk_matches_on_any_region_page():
    res = resolve_question(question(loc(page=4)), [chunk("spans pages", pages=(3, 4))])
    assert res.hit and res.locations[0].path == "page_fallback"


def test_same_page_in_another_document_is_a_miss():
    res = resolve_question(question(loc("doc_a", 3, "alpha")), [chunk("alpha", "doc_b.pdf", (3,))])
    assert not res.hit and res.matched_rank is None


def test_empty_retrieval_is_a_miss_with_every_location_unmatched():
    res = resolve_question(question(loc("doc_a", 3, "alpha"), loc("doc_b", 5)), [])
    assert not res.hit and all(not l.matched for l in res.locations)


def test_rank_is_one_based_in_retrieval_order():
    chunks = [chunk("noise", pages=(9,)), chunk("noise", pages=(8,)), chunk("the alpha text")]
    res = resolve_question(question(loc(quote="alpha")), chunks)
    assert res.hit and res.locations[0].matched_rank == 3 and res.matched_rank == 3


def test_line_break_hyphen_and_replacement_char_are_folded():
    res = resolve_question(question(loc(quote="including the ground wire")),
                           [chunk("includ- ing the ground wire")])
    assert res.hit and res.locations[0].path == "quote"
    res = resolve_question(question(loc(quote='sizes 5/8" 3/4"')),
                           [chunk("sizes 5/8� 3/4�")])
    assert res.hit and res.locations[0].path == "quote"


def test_quote_spanning_two_adjacent_chunks_matches_and_ranks_at_the_later_chunk():
    first = chunk("the maximum voltage", reading_order=7, pages=(9,))
    second = chunk("drop is 1 volt for this circuit", reading_order=8, pages=(9,))
    noise = chunk("unrelated", reading_order=40, pages=(2,))
    res = resolve_question(question(loc(page=3, quote="maximum voltage drop is 1 volt")),
                           [first, noise, second])
    assert res.hit and res.locations[0].path == "quote"
    assert res.locations[0].matched_rank == 3  # both chunks needed: the worse rank counts


def test_quote_across_non_adjacent_chunks_does_not_match():
    first = chunk("the maximum voltage", reading_order=7, pages=(9,))
    far = chunk("drop is 1 volt", reading_order=20, pages=(9,))
    res = resolve_question(question(loc(page=3, quote="maximum voltage drop is 1 volt")),
                           [first, far])
    assert not res.hit


def test_adjacent_chunks_of_different_documents_do_not_join():
    a = chunk("the maximum voltage", "doc_a.pdf", reading_order=7, pages=(9,))
    b = chunk("drop is 1 volt", "doc_b.pdf", reading_order=8, pages=(9,))
    res = resolve_question(question(loc(page=3, quote="maximum voltage drop is 1 volt")), [a, b])
    assert not res.hit


def test_multi_hop_partial_is_flagged_not_hit():
    q = question(loc("doc_a", 3, "alpha"), loc("doc_b", 5, "beta"))
    res = resolve_question(q, [chunk("alpha here", "doc_a.pdf", (3,))])
    assert not res.hit and res.partial
    none = resolve_question(q, [])
    assert not none.hit and not none.partial


def test_document_is_matched_by_file_stem_not_by_path_or_extension():
    q = question(loc("doc_a", 3, "alpha"))
    assert resolve_question(q, [chunk("alpha", "doc_a.pdf")]).hit
    assert resolve_question(q, [chunk("alpha", "uploads/doc_a.PDF")]).hit
    assert not resolve_question(q, [chunk("alpha", "doc_a2.pdf")]).hit  # a longer stem is another file
    assert not resolve_question(q, [chunk("alpha", None)]).hit  # a chunk with no document name


def test_ocr_spacing_and_soft_hyphen_still_match_on_the_quote_path():
    res = resolve_question(question(loc(quote="This w i l l permit the re­ quirement")),
                           [chunk("This wil l permit the requirement")])
    assert res.hit and res.locations[0].path == "quote" and res.quote_failures == 0


def test_a_different_digit_is_still_a_quote_failure():
    res = resolve_question(question(loc(quote="shall not exceed 0.24 BTU")),
                           [chunk("shall not exceed 0.024 BTU")])
    assert res.hit and res.locations[0].path == "page_fallback" and res.quote_failures == 1
