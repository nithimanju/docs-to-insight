"""Per-question retrieval metrics from a ``Resolution``. Definitions: decisions.md [2026-11-18].

All values are per question; the eval service averages them. A question has one or more
required locations; ``Resolution.matched_rank`` is the rank at which every one is covered.

- ``hit_rate``   1 if every location is matched in the retrieved set, else 0
- ``recall@k``   1 if every location is matched within the top k, else 0 (binary, all-or-none)
- ``mrr``        1 / rank at which every location is covered, 0 on a miss
- ``ndcg@10``    binary relevance, one relevant item per distinct matched rank
"""

from __future__ import annotations

import math

from src.eval_run.dto.eval_dto import METRIC_NAMES, SKIPPED_ANSWER_TYPES, Resolution

RECALL_KS: tuple[int, ...] = (1, 5)
NDCG_K = 10


def question_metrics(resolution: Resolution, answer_type: str) -> dict[str, float]:
    """Return every name in ``METRIC_NAMES`` for one scored question."""
    if answer_type in SKIPPED_ANSWER_TYPES:
        raise ValueError(f"{answer_type!r} questions are not scored by retrieval metrics")

    rank = _all_covered_rank(resolution)
    metrics: dict[str, float] = {"hit_rate": 1.0 if rank is not None else 0.0}
    for k in RECALL_KS:
        metrics[f"recall@{k}"] = 1.0 if rank is not None and rank <= k else 0.0
    metrics["mrr"] = 1.0 / rank if rank is not None else 0.0
    metrics[f"ndcg@{NDCG_K}"] = ndcg(resolution, NDCG_K)

    if set(metrics) != set(METRIC_NAMES):  # keep this in step with the seeded eval_record rows
        raise AssertionError(f"metric names {sorted(metrics)} differ from {sorted(METRIC_NAMES)}")
    return metrics


def _all_covered_rank(resolution: Resolution) -> int | None:
    """Rank at which every location is covered, or None. Computed from the locations."""
    if not resolution.locations or not all(loc.matched for loc in resolution.locations):
        return None
    ranks = [loc.matched_rank for loc in resolution.locations]
    if any(r is None or r < 1 for r in ranks):
        raise ValueError("a matched location needs a 1-based matched_rank")
    return max(ranks)


def ndcg(resolution: Resolution, k: int) -> float:
    """NDCG@k with binary relevance and gain 1 / log2(rank + 1).

    Relevant items are the distinct ranks at which a location matched; a chunk that covers
    two locations is one relevant item. The ideal list puts every relevant item first, and
    each unmatched location still counts as one relevant item that was not retrieved, so a
    location that never shows up costs score. Matched ranks beyond ``k`` add to the ideal
    but not to the DCG.
    """
    if not resolution.locations:
        return 0.0
    matched = {loc.matched_rank for loc in resolution.locations if loc.matched}
    if None in matched or any(r < 1 for r in matched):
        raise ValueError("a matched location needs a 1-based matched_rank")
    unmatched = sum(1 for loc in resolution.locations if not loc.matched)

    dcg = sum(1.0 / math.log2(r + 1) for r in matched if r <= k)
    ideal_items = min(len(matched) + unmatched, k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_items + 1))
    return dcg / idcg if idcg else 0.0
