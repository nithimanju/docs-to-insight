"""Metrics: hand-computed values, invariants, and a cross-check against ranx.

The cross-check is required by CLAUDE.md guard 2. Expected, documented differences from a
standard library (decisions.md [2026-11-18]): ours is all-or-none per question, ranx's
recall/hit_rate/mrr count any relevant document. Where the definitions coincide
(NDCG, and every metric when a question has one location) they must agree exactly.
"""

from __future__ import annotations

import math

import pytest

from src.eval_run.dto.eval_dto import METRIC_NAMES, LocationResult, Resolution
from src.evaluate.metrics import ndcg, question_metrics


def res(*ranks: int | None) -> Resolution:
    """A resolution with one location per entry: a rank (matched there) or None (missed)."""
    locs = [
        LocationResult("d", i + 1, matched=r is not None, path="quote" if r else None, matched_rank=r)
        for i, r in enumerate(ranks)
    ]
    hit = bool(locs) and all(loc.matched for loc in locs)
    return Resolution(hit=hit, locations=locs, matched_rank=max(r for r in ranks if r) if hit else None)


def test_returns_exactly_the_seeded_metric_names():
    assert set(question_metrics(res(3), "single_fact")) == set(METRIC_NAMES)


@pytest.mark.parametrize(
    "rank, recall1, recall5, mrr, ndcg10",
    [
        (1, 1, 1, 1.0, 1.0),
        (2, 0, 1, 0.5, 1 / math.log2(3)),
        (5, 0, 1, 0.2, 1 / math.log2(6)),
        (6, 0, 0, 1 / 6, 1 / math.log2(7)),
        (10, 0, 0, 0.1, 1 / math.log2(11)),
        (11, 0, 0, 1 / 11, 0.0),  # retrieved, but outside the top 10 for NDCG
    ],
)
def test_single_location_hand_computed(rank, recall1, recall5, mrr, ndcg10):
    m = question_metrics(res(rank), "single_fact")
    assert m["hit_rate"] == 1.0
    assert (m["recall@1"], m["recall@5"]) == (recall1, recall5)
    assert m["mrr"] == pytest.approx(mrr)
    assert m["ndcg@10"] == pytest.approx(ndcg10)


def test_miss_scores_zero_everywhere():
    assert set(question_metrics(res(None), "single_fact").values()) == {0.0}
    assert set(question_metrics(Resolution(False, []), "single_fact").values()) == {0.0}


def test_multi_hop_needs_every_location_for_recall_and_mrr():
    both = question_metrics(res(1, 4), "multi_hop")
    assert both["recall@5"] == 1.0 and both["recall@1"] == 0.0 and both["mrr"] == pytest.approx(0.25)
    partial = question_metrics(res(1, None), "multi_hop")
    assert partial["hit_rate"] == 0.0 and partial["recall@5"] == 0.0 and partial["mrr"] == 0.0


def test_partial_multi_hop_still_earns_some_ndcg():
    value = question_metrics(res(1, None), "multi_hop")["ndcg@10"]
    ideal = 1 + 1 / math.log2(3)
    assert value == pytest.approx(1.0 / ideal)


def test_one_chunk_covering_two_locations_cannot_exceed_one():
    value = ndcg(res(1, 1), 10)
    assert value == pytest.approx(1.0)  # one relevant item, found at rank 1


def test_ndcg_perfect_and_worst_ordering_of_two_items():
    assert ndcg(res(1, 2), 10) == pytest.approx(1.0)
    worse = ndcg(res(3, 4), 10)
    assert 0.0 < worse < 1.0


def test_matched_beyond_k_counts_in_ideal_but_not_dcg():
    value = ndcg(res(1, 15), 10)
    assert value == pytest.approx(1.0 / (1 + 1 / math.log2(3)))


@pytest.mark.parametrize("answer_type", ["unanswerable", "ambiguous"])
def test_skipped_types_are_rejected(answer_type):
    with pytest.raises(ValueError):
        question_metrics(res(1), answer_type)


def test_matched_location_without_a_rank_is_an_error():
    bad = Resolution(True, [LocationResult("d", 1, matched=True, path="quote", matched_rank=None)])
    with pytest.raises(ValueError):
        question_metrics(bad, "single_fact")


# --- cross-check against ranx (CLAUDE.md guard 2) ---------------------------------

ranx = pytest.importorskip("ranx")

# (ranks of each location's match, None = location never retrieved), list length 20
CASES = [
    (1,), (2,), (3,), (5,), (6,), (9,), (10,), (11,), (20,), (None,),
    (1, 2), (1, 3), (2, 7), (4, 5), (1, 12), (3, None), (1, 2, 3), (2, 4, 9), (1, None, 15),
]
TOP_K = 20


METRICS = ("recall@1", "recall@5", f"recall@{TOP_K}", "ndcg@10", f"hit_rate@{TOP_K}", "mrr")


@pytest.fixture(scope="module")
def ranx_scores() -> dict[tuple[int | None, ...], dict[str, float]]:
    """Every case scored by ranx in ONE evaluation (numba compiles once, not per call)."""
    qrels_dict: dict[str, dict[str, int]] = {}
    run_dict: dict[str, dict[str, float]] = {}
    for i, case in enumerate(CASES):
        qid = f"q{i:03d}"
        qrels_dict[qid] = {f"rel{j}": 1 for j in range(len(case))}
        # rank r holds a relevant doc where a location matched there, else a filler doc
        at_rank = {r: f"rel{j}" for j, r in enumerate(case) if r is not None}
        run_dict[qid] = {
            (at_rank.get(r) or f"filler{r}"): float(TOP_K - r + 1) for r in range(1, TOP_K + 1)
        }
    qrels, run = ranx.Qrels(qrels_dict), ranx.Run(run_dict)
    out = ranx.evaluate(qrels, run, list(METRICS), return_mean=False, make_comparable=False)
    ids = sorted(qrels_dict)  # ranx returns per-query arrays in sorted query-id order
    return {
        case: {m: float(out[m][ids.index(f"q{i:03d}")]) for m in METRICS}
        for i, case in enumerate(CASES)
    }


@pytest.mark.parametrize("case", CASES)
def test_ndcg_agrees_with_ranx_when_locations_have_distinct_ranks(case, ranx_scores):
    assert ndcg(res(*case), 10) == pytest.approx(ranx_scores[case]["ndcg@10"], abs=1e-9)


@pytest.mark.parametrize("case", [c for c in CASES if len(c) == 1])
def test_every_metric_agrees_with_ranx_for_single_location_questions(case, ranx_scores):
    m, ref = question_metrics(res(*case), "single_fact"), ranx_scores[case]
    assert m["recall@1"] == pytest.approx(ref["recall@1"])
    assert m["recall@5"] == pytest.approx(ref["recall@5"])
    assert m["hit_rate"] == pytest.approx(ref[f"hit_rate@{TOP_K}"])
    assert m["mrr"] == pytest.approx(ref["mrr"])


@pytest.mark.parametrize("case", [c for c in CASES if len(c) > 1])
def test_all_or_none_recall_equals_ranx_fractional_recall_being_one(case, ranx_scores):
    """Documented difference: ours is binary; ranx recall is the fraction retrieved."""
    m, ref = question_metrics(res(*case), "multi_hop"), ranx_scores[case]
    for k in (1, 5):
        assert m[f"recall@{k}"] == (1.0 if ref[f"recall@{k}"] == 1.0 else 0.0)
    assert m["hit_rate"] == (1.0 if ref[f"recall@{TOP_K}"] == 1.0 else 0.0)
