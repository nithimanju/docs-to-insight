"""Shared quote-matching helpers used by the resolver and the golden-set scripts."""

from __future__ import annotations

from src.evaluate.text_match import fold, normalize_ws, split_fragments


def test_normalize_ws_collapses_runs_and_trims():
    assert normalize_ws("  a \n\t b   c ") == "a b c"


def test_split_on_stitched_ellipsis():
    assert split_fragments("The run is 50 feet ... Current load is 20 ") == [
        "The run is 50 feet",
        "Current load is 20",
    ]
    assert split_fragments("a … b") == ["a", "b"]


def test_dot_leaders_are_not_a_separator():
    quote = "12. Overhaul propeller.................... 1000"
    assert split_fragments(quote) == [quote]


def test_fold_undoes_line_break_hyphens_and_replacement_marks():
    assert fold("includ- ing the ground") == "including the ground"
    assert fold("sizes 5/8� 3/4”") == 'sizes 5/8" 3/4"'


def test_fold_leaves_a_hyphen_before_a_capital_alone():
    assert fold("Wire- Gauge") == "Wire- Gauge"
