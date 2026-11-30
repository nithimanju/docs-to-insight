"""Measure query latency (p50 / p95 / max) before and after the HNSW index.

Method: decisions.md [2026-11-30] "How query p95 is measured". The scored golden questions
(no unanswerable or ambiguous ones) are sent one request at a time, after untimed warm-up
passes, then a number of timed passes. For every timed request three times are taken:

* ``end_to_end``: ``GET /retrieve/ask`` over HTTP, as a user would call it;
* ``embed``: the query embedding on its own (``embed_queries``);
* ``sql``: ``similarity_search`` on its own, on a fresh connection like the endpoint uses.

Percentiles use the nearest-rank method. Run it inside the app container, where the
database host and the embedding server resolve, once per configuration::

    docker exec doc-intel-dev python -m src.utils.script.eval.measure_p95 --label exact_scan
    # ... alembic upgrade head ...
    docker exec doc-intel-dev python -m src.utils.script.eval.measure_p95 --label hnsw --explain

The result is printed and written to ``logs/perf/p95_<label>_<utc time>.json``. Nothing is
written to the database.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from src.config.postgres import connect
from src.config.settings import EVAL_BASE_URL, GOLDEN_QUESTIONS_PATH, HNSW_EF_SEARCH, RETRIEVE_TOP_K
from src.embed.client import embed_queries
from src.eval_run.dto.eval_dto import SKIPPED_ANSWER_TYPES
from src.retrieve.services.vector_search import _SEARCH_SQL, similarity_search

OUTPUT_DIR = Path("logs/perf")
_TIMEOUT_S = 60.0


def load_questions(path: str = GOLDEN_QUESTIONS_PATH) -> list[str]:
    """Text of every scored golden question (skipped answer types are left out)."""
    with Path(path).open(encoding="utf-8-sig") as fh:
        records = [json.loads(line) for line in fh if line.strip()]
    return [r["question"] for r in records if r["answer_type"] not in SKIPPED_ANSWER_TYPES]


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile: the smallest value with at least ``pct`` % of values <= it."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def summarise(values_ms: list[float]) -> dict[str, float]:
    return {
        "n": len(values_ms),
        "p50_ms": round(statistics.median(values_ms), 1),
        "p95_ms": round(percentile(values_ms, 95), 1),
        "max_ms": round(max(values_ms), 1),
    }


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0


def _one_pass(client: httpx.Client, questions: list[str], record: dict[str, list[float]] | None) -> None:
    for text in questions:
        started = time.perf_counter()
        response = client.get("/retrieve/ask", params={"user_query": text})
        response.raise_for_status()
        end_to_end = _ms(started)

        started = time.perf_counter()
        vector = embed_queries(texts=[text], ids=["0"])[0]
        embed = _ms(started)

        started = time.perf_counter()
        similarity_search(vector, {}, RETRIEVE_TOP_K)
        sql = _ms(started)

        if record is not None:
            record["end_to_end"].append(end_to_end)
            record["embed"].append(embed)
            record["sql"].append(sql)


_VECTOR_LITERAL = re.compile(r"'\[[^\]]*\]'::vector")


def redact_vector(line: str) -> str:
    """Replace the 640-number query vector in a plan line, so a stored plan stays readable."""
    return _VECTOR_LITERAL.sub("'[<query vector>]'::vector", line)


def explain_plan(question: str) -> list[str]:
    """``EXPLAIN`` of the search query at the configured ``ef_search``: shows if the HNSW index is used."""
    vector = embed_queries(texts=[question], ids=["0"])[0]
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(HNSW_EF_SEARCH),))
        cur.execute("EXPLAIN " + _SEARCH_SQL, (vector, vector, RETRIEVE_TOP_K))
        return [redact_vector(row[0]) for row in cur.fetchall()]


def database_state() -> dict[str, Any]:
    """Live counts and the vector index, recorded next to the timings."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM document WHERE active")
        docs = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM document_chunk WHERE active")
        chunks = cur.fetchone()[0]
        cur.execute(
            "SELECT indexname, pg_relation_size(indexname::regclass) FROM pg_indexes "
            "WHERE tablename = 'document_chunk' AND indexdef ILIKE '%hnsw%'"
        )
        index = cur.fetchone()
    return {
        "active_documents": docs,
        "active_chunks": chunks,
        "hnsw_index": index[0] if index else None,
        "hnsw_index_bytes": index[1] if index else None,
    }


def measure(label: str, warmups: int, passes: int, explain: bool) -> dict[str, Any]:
    questions = load_questions()
    record: dict[str, list[float]] = {"end_to_end": [], "embed": [], "sql": []}
    with httpx.Client(base_url=EVAL_BASE_URL, timeout=_TIMEOUT_S) as client:
        for _ in range(warmups):
            _one_pass(client, questions, None)
        for _ in range(passes):
            _one_pass(client, questions, record)
    result: dict[str, Any] = {
        "label": label,
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "top_k": RETRIEVE_TOP_K,
        "questions": len(questions),
        "warmup_passes": warmups,
        "timed_passes": passes,
        "database": database_state(),
        "timings": {name: summarise(values) for name, values in record.items()},
    }
    if explain:
        result["explain"] = explain_plan(questions[0])
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure retrieval latency (p50/p95/max).")
    parser.add_argument("--label", required=True, help="for example exact_scan or hnsw")
    parser.add_argument("--warmups", type=int, default=1, help="untimed passes (default 1)")
    parser.add_argument("--passes", type=int, default=5, help="timed passes (default 5)")
    parser.add_argument("--explain", action="store_true", help="also store EXPLAIN of the query")
    args = parser.parse_args(argv)

    result = measure(args.label, args.warmups, args.passes, args.explain)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = OUTPUT_DIR / f"p95_{args.label}_{stamp}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
