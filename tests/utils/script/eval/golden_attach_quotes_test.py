"""Quote splitting, page verification and alignment for golden_attach_quotes."""

from __future__ import annotations

from src.evaluate.text_match import split_fragments
from src.utils.script.eval import golden_attach_quotes as gaq


def _q(ref: str, *locations: tuple[str, int]) -> dict:
    return {
        "id": ref, "question": "q", "answer": "a", "answer_type": "single_fact",
        "source_locations": [{"doc_id": d, "page": p, "region": "r"} for d, p in locations],
        "requires_corpus": True, "notes": "",
    }


def _cand(ref: str, *quotes: str) -> dict:
    return {"question_id": ref, "evidence_quotes": list(quotes)}


def test_split_on_stitched_ellipsis_only():
    assert split_fragments("The run is 50 feet ... Current load is 20 ") == [
        "The run is 50 feet", "Current load is 20",
    ]
    assert split_fragments("a … b") == ["a", "b"]


def test_dot_leaders_are_not_split():
    quote = "12. Overhaul propeller.................... 1000"
    assert split_fragments(quote) == [quote]


def test_quote_on_page_is_whitespace_insensitive_and_needs_every_fragment():
    page = "The wire run   is 50 feet long.\nOther text.\nCurrent load is 20 amps"
    assert gaq.quote_on_page("The wire run is 50 feet ... Current load is 20", page)
    assert not gaq.quote_on_page("The wire run is 50 feet ... missing words", page)
    assert not gaq.quote_on_page("anything", None)


def test_single_quote_attached_positionally():
    pages = {("d1", 1): "alpha beta gamma"}
    updated, problems = gaq.attach_quotes([_q("q1", ("d1", 1))], [_cand("q1", "alpha beta")], pages)
    assert not problems
    assert updated[0]["source_locations"][0]["evidence_quote"] == "alpha beta"


def test_two_quotes_two_locations_are_aligned_by_page_content():
    pages = {("d1", 1): "first page text", ("d1", 2): "second page text"}
    # quotes listed in the opposite order to the locations
    updated, problems = gaq.attach_quotes(
        [_q("q1", ("d1", 1), ("d1", 2))], [_cand("q1", "second page", "first page")], pages
    )
    assert not problems
    locs = updated[0]["source_locations"]
    assert locs[0]["evidence_quote"] == "first page"
    assert locs[1]["evidence_quote"] == "second page"


def test_quote_not_on_any_page_is_reported_and_nothing_attached():
    pages = {("d1", 1): "alpha"}
    updated, problems = gaq.attach_quotes([_q("q1", ("d1", 1))], [_cand("q1", "not there")], pages)
    assert problems and "not on any cited page" in problems[0]
    assert "evidence_quote" not in updated[0]["source_locations"][0]


def test_two_quotes_for_one_location_are_joined_as_fragments():
    pages = {("d1", 1): "alpha beta gamma delta"}
    updated, problems = gaq.attach_quotes(
        [_q("q1", ("d1", 1))], [_cand("q1", "alpha beta", "gamma delta")], pages
    )
    assert not problems
    assert updated[0]["source_locations"][0]["evidence_quote"] == "alpha beta ... gamma delta"


def test_question_without_quotes_is_left_alone_and_input_not_mutated():
    original = [_q("q1", ("d1", 1))]
    updated, problems = gaq.attach_quotes(original, [_cand("q1")], {("d1", 1): "x"})
    assert not problems and updated == original and updated is not original


def test_write_jsonl_preserves_bom_and_non_ascii(tmp_path):
    path = tmp_path / "q.jsonl"
    gaq.write_jsonl(path, [{"id": "q1", "t": "20°C"}], had_bom=True)
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and "20°C".encode() in raw
    rows, had_bom = gaq.load_jsonl(path)
    assert had_bom and rows == [{"id": "q1", "t": "20°C"}]


def test_line_break_hyphen_and_replacement_char_do_not_fail_verification():
    page = 'The wire is 50 feet long, includ- ing the ground. Sizes 5/8� 3/4�'
    assert gaq.quote_on_page("wire is 50 feet long, including the ground", page)
    assert gaq.quote_on_page('Sizes 5/8" 3/4"', page)


def test_hyphen_before_a_capital_is_not_treated_as_a_line_break():
    # Only "letter- lowercase" is undone; this keeps "Wire- Gauge" style text intact.
    assert not gaq.quote_on_page("WireGauge", "Wire- Gauge")
    assert gaq.quote_on_page("Wire- Gauge", "Wire- Gauge")
