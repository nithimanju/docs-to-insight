"""Spoken policy: parsing, validation, and which layer wins."""

from __future__ import annotations

import pytest

from src.config import settings
from src.config.spoken_policy import (
    SpokenPolicyError,
    check_spoken_policy,
    parse_spoken_policy,
    resolve_spoken_mode,
)


def test_parse_reads_pairs_and_ignores_spaces() -> None:
    assert parse_spoken_policy(" table=announce, footnote = skip ,") == {
        "table": "announce",
        "footnote": "skip",
    }
    assert parse_spoken_policy("") == {}


@pytest.mark.parametrize(
    ("text", "message"),
    [("tabel=skip", "tabel"), ("table=whisper", "whisper"), ("table", "table"), ("list=skip", "list")],
)
def test_parse_rejects_bad_input_and_names_it(text: str, message: str) -> None:
    with pytest.raises(SpokenPolicyError, match=message):
        parse_spoken_policy(text)


def test_check_rejects_an_unknown_type() -> None:
    with pytest.raises(SpokenPolicyError, match="nope"):
        check_spoken_policy({"nope": "skip"})


def test_last_policy_that_names_the_type_wins() -> None:
    env, ingest, read = {"table": "announce", "code": "announce"}, {"table": "skip"}, {"table": "speak"}

    assert resolve_spoken_mode("table", True, False, env, ingest, read) == "speak"
    assert resolve_spoken_mode("table", True, False, env, ingest, {}) == "skip"
    assert resolve_spoken_mode("code", True, False, env, ingest, read) == "announce"


def test_type_named_by_no_policy_uses_its_seeded_flag() -> None:
    assert resolve_spoken_mode("text", True, False, {}) == "speak"
    assert resolve_spoken_mode("page_header", False, False, {}) == "skip"


def test_pieces_of_a_sentence_follow_text() -> None:
    assert resolve_spoken_mode("code", True, True, {"code": "announce"}) == "speak"
    assert resolve_spoken_mode("code", True, True, {"text": "skip"}) == "skip"


def test_default_policy_matches_the_decision() -> None:
    assert parse_spoken_policy(settings.DEFAULT_SPOKEN_POLICY) == {
        "document_index": "skip",
        "footnote": "skip",
        "reference": "skip",
        "table": "announce",
        "formula": "announce",
        "code": "announce",
    }
