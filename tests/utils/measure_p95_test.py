"""Pure helpers of ``src/utils/script/eval/measure_p95.py`` (no database or server needed)."""

from __future__ import annotations

import json

import pytest

from src.utils.script.eval.measure_p95 import load_questions, percentile, redact_vector, summarise


def test_percentile_is_nearest_rank():
    values = list(range(1, 21))  # 1..20
    assert percentile(values, 95) == 19
    assert percentile(values, 50) == 10
    assert percentile(values, 100) == 20
    assert percentile([7.0], 95) == 7.0


def test_percentile_of_nothing_is_an_error():
    with pytest.raises(ValueError):
        percentile([], 95)


def test_summarise_reports_p50_p95_max():
    out = summarise([float(v) for v in range(1, 101)])
    assert out == {"n": 100, "p50_ms": 50.5, "p95_ms": 95.0, "max_ms": 100.0}


def test_load_questions_leaves_out_skipped_answer_types(tmp_path):
    path = tmp_path / "q.jsonl"
    rows = [
        {"id": "q1", "question": "one", "answer_type": "single_fact"},
        {"id": "q2", "question": "two", "answer_type": "unanswerable"},
        {"id": "q3", "question": "three", "answer_type": "ambiguous"},
        {"id": "q4", "question": "four", "answer_type": "table_numeric"},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    assert load_questions(str(path)) == ["one", "four"]


def test_the_real_golden_set_gives_the_80_scored_questions():
    assert len(load_questions()) == 80


def test_redact_vector_keeps_the_rest_of_the_plan_line():
    line = "Sort Key: ((c.embedding_vector <=> '[0.1,-0.2,3e-05]'::vector))"
    assert redact_vector(line) == "Sort Key: ((c.embedding_vector <=> '[<query vector>]'::vector))"
    assert redact_vector("Seq Scan on document_chunk c") == "Seq Scan on document_chunk c"
