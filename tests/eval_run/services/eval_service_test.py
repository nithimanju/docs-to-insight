"""Orchestrator behaviour with a mocked ``/ask`` and a faked persistence layer."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from src.config import settings
from src.eval_run.dto.eval_dto import EvalSummary, LocationResult, QuestionOutcome, Resolution
from src.eval_run.services import eval_service
from src.vo.catalog_vo import (
    STATUS_COMPLETED,
    STATUS_FAILURE,
    STATUS_PARTIAL_SUCCESS,
    STATUS_SKIPPED,
    STATUS_SUCCESS,
)


def _question(ref: str, answer_type: str = "single_fact", doc_id: str = "a") -> dict[str, Any]:
    return {
        "id": ref,
        "question": f"question {ref}",
        "answer": "x",
        "answer_type": answer_type,
        "source_locations": [{"doc_id": doc_id, "page": 3, "region": "r"}],
        "requires_corpus": True,
        "notes": "",
    }


def _chunk_json(i: int = 1) -> dict[str, Any]:
    return {
        "content": "text", "reading_order": i, "created_by": "system", "chunk_id": i,
        "document_name": "a.pdf", "page": 3, "score": 0.9, "unknown_field": "ignored",
    }


def _resolver(question, chunks) -> Resolution:
    loc = LocationResult("a", 3, matched=True, path="quote", matched_rank=1)
    return Resolution(hit=True, locations=[loc], matched_rank=1)


def _metrics(resolution, answer_type) -> dict[str, float]:
    return {"recall@5": 1.0 if resolution.hit else 0.0}


class FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.closed = False

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Faked repo + golden files; returns a namespace to inspect what was recorded."""
    calls = SimpleNamespace(failed=[], written=None, status_after=None)
    snapshot = {
        "version_exists": True, "foreign_documents": 0, "duplicate_hashes": [],
        "doc_count": 2, "chunk_count": 10, "document_names": {"a.pdf"},
    }
    calls.snapshot = snapshot

    repo = eval_service.eval_repo
    monkeypatch.setattr(repo, "upsert_questions", lambda conn, qs, by: {q["id"]: i for i, q in enumerate(qs, 1)})
    monkeypatch.setattr(repo, "create_eval_run", lambda conn, **kw: 99)
    monkeypatch.setattr(repo, "preflight_snapshot", lambda conn, v: calls.snapshot)
    monkeypatch.setattr(repo, "fail_eval_run", lambda conn, rid, err, by, **kw: calls.failed.append(err))

    def write_results(conn, rid, outcomes, ids, **kw):
        calls.written = outcomes
        return STATUS_FAILURE if any(o.status == STATUS_FAILURE for o in outcomes) else STATUS_COMPLETED

    monkeypatch.setattr(repo, "write_results", write_results)
    monkeypatch.setattr(settings, "EVAL_MAX_RETRIES", 2)
    monkeypatch.setattr(settings, "EVAL_CONCURRENCY", 3)
    monkeypatch.setattr(eval_service, "_git_sha", lambda: "abc")
    monkeypatch.setattr(eval_service, "hnsw_plan_warning", lambda: None)  # needs the database
    monkeypatch.setattr(asyncio, "sleep", _no_sleep_factory(asyncio.sleep))

    calls.questions_path = tmp_path / "questions.jsonl"
    calls.write_questions = lambda qs: calls.questions_path.write_text(
        "\n".join(json.dumps(q) for q in qs), encoding="utf-8"
    )
    return calls


def _no_sleep_factory(real_sleep):
    async def fast(delay, *a, **kw):
        await real_sleep(0 if delay >= 0.4 else delay)  # backoff only; test sleeps are small

    return fast


def _run(env, handler, **kw):
    async def go():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await eval_service.run_eval(
                index_version_id=1, top_k=20, resolver=_resolver, metrics_fn=_metrics,
                http_client=client, connect_fn=FakeConn,
                questions_path=env.questions_path,
                write_detail=False, **kw,
            )

    return asyncio.run(go())


def test_happy_path_scores_every_question_and_completes(env):
    env.write_questions([_question("q002"), _question("q001")])
    summary = _run(env, lambda req: httpx.Response(200, json=[_chunk_json()]))
    assert summary.status == STATUS_COMPLETED
    assert [o.question_ref for o in env.written] == ["q001", "q002"]  # sorted, not completion order
    assert summary.averages["overall"]["recall@5"] == 1.0
    assert summary.path_counts == {"quote": 2}


def test_unanswerable_is_skipped_without_calling_ask(env):
    env.write_questions([_question("q001"), _question("q002", "unanswerable")])
    seen: list[str] = []

    def handler(req):
        seen.append(req.url.params["user_query"])
        return httpx.Response(200, json=[_chunk_json()])

    summary = _run(env, handler)
    assert seen == ["question q001"]
    assert summary.status_counts == {STATUS_SUCCESS: 1, STATUS_SKIPPED: 1}
    skipped = [o for o in env.written if o.status == STATUS_SKIPPED]
    assert skipped and not skipped[0].metrics


def test_ambiguous_is_skipped_like_unanswerable(env):
    env.write_questions([_question("q001"), _question("q002", "ambiguous")])
    seen: list[str] = []

    def handler(req):
        seen.append(req.url.params["user_query"])
        return httpx.Response(200, json=[_chunk_json()])

    summary = _run(env, handler)
    assert seen == ["question q001"]
    assert summary.status_counts == {STATUS_SUCCESS: 1, STATUS_SKIPPED: 1}
    assert "ambiguous" not in summary.averages


def test_multi_hop_partial_match_is_partial_success_and_still_averaged(env):
    env.write_questions([_question("q001", "multi_hop")])

    def partial(question, chunks) -> Resolution:
        locs = [LocationResult("a", 3, True, "quote"), LocationResult("a", 4, False)]
        return Resolution(hit=False, locations=locs)

    async def go():
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=[_chunk_json()]))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await eval_service.run_eval(
                index_version_id=1, resolver=partial, metrics_fn=lambda r, t: {"recall@5": 0.0},
                http_client=client, connect_fn=FakeConn, questions_path=env.questions_path,
                write_detail=False,
            )

    summary = asyncio.run(go())
    outcome = env.written[0]
    assert outcome.status == STATUS_PARTIAL_SUCCESS
    assert "1 of 2 locations" in outcome.description
    assert summary.status == STATUS_COMPLETED  # a partial multi-hop is not a failed run
    assert summary.averages["multi_hop"]["recall@5"] == 0.0


def test_total_miss_is_success_with_hit_false_not_partial(env):
    miss = Resolution(hit=False, locations=[LocationResult("a", 3, False)])
    assert not miss.partial


def test_concurrency_is_capped(env):
    env.write_questions([_question(f"q{i:03d}") for i in range(12)])
    state = {"now": 0, "peak": 0}

    async def handler(req):
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.01)
        state["now"] -= 1
        return httpx.Response(200, json=[_chunk_json()])

    summary = _run(env, handler)
    assert summary.status == STATUS_COMPLETED
    assert state["peak"] <= 3


def test_server_error_is_retried_then_succeeds(env):
    env.write_questions([_question("q001")])
    attempts = {"n": 0}

    def handler(req):
        attempts["n"] += 1
        return httpx.Response(500) if attempts["n"] < 3 else httpx.Response(200, json=[_chunk_json()])

    summary = _run(env, handler)
    assert attempts["n"] == 3
    assert summary.status == STATUS_COMPLETED


def test_persistent_error_is_a_failure_not_a_miss(env):
    env.write_questions([_question("q001"), _question("q002")])

    def handler(req):
        if req.url.params["user_query"].endswith("q001"):
            return httpx.Response(503)
        return httpx.Response(200, json=[_chunk_json()])

    summary = _run(env, handler)
    failed = next(o for o in env.written if o.question_ref == "q001")
    assert failed.status == STATUS_FAILURE and failed.resolution is None and not failed.metrics
    assert summary.status == STATUS_FAILURE
    assert summary.failed_questions[0]["question"] == "q001"
    # the failed question must not drag the average down as a zero
    assert summary.averages["overall"]["recall@5"] == 1.0


def test_client_error_is_not_retried(env):
    env.write_questions([_question("q001")])
    attempts = {"n": 0}

    def handler(req):
        attempts["n"] += 1
        return httpx.Response(422)

    _run(env, handler)
    assert attempts["n"] == 1


def test_resolver_exception_is_a_failure(env):
    env.write_questions([_question("q001")])

    def boom(question, chunks):
        raise ValueError("bad rule")

    async def go():
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=[_chunk_json()]))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await eval_service.run_eval(
                index_version_id=1, resolver=boom, metrics_fn=_metrics, http_client=client,
                connect_fn=FakeConn, questions_path=env.questions_path,
                write_detail=False,
            )

    summary = asyncio.run(go())
    assert summary.status == STATUS_FAILURE
    assert "bad rule" in env.written[0].error


@pytest.mark.parametrize(
    "patch, expected",
    [
        ({"foreign_documents": 3}, "another index version"),
        ({"duplicate_hashes": ["h"]}, "more than once"),
        ({"doc_count": 0}, "no documents"),
        ({"version_exists": False}, "does not exist"),
    ],
)
def test_preflight_failure_stops_before_any_request(env, patch, expected):
    env.write_questions([_question("q001")])
    env.snapshot.update(patch)
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(200, json=[])

    summary = _run(env, handler)
    assert summary.status == STATUS_FAILURE and expected in summary.error
    assert calls["n"] == 0 and env.written is None
    assert env.failed and expected in env.failed[0]


def test_document_not_ingested_is_only_a_warning(env):
    env.write_questions([_question("q001")])
    env.snapshot["document_names"] = {"other.pdf"}
    summary = _run(env, lambda req: httpx.Response(200, json=[_chunk_json()]))
    assert summary.status == STATUS_COMPLETED
    assert summary.warnings and "not ingested" in summary.warnings[0]


def test_unexpected_exception_marks_run_failed_and_reraises(env, monkeypatch):
    env.write_questions([_question("q001")])
    monkeypatch.setattr(
        eval_service.eval_repo, "write_results",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("db down")),
    )
    with pytest.raises(RuntimeError):
        _run(env, lambda req: httpx.Response(200, json=[_chunk_json()]))
    assert env.failed and "db down" in env.failed[0]


def test_missing_resolver_module_is_a_setup_error(monkeypatch):
    def fail(name):
        raise ImportError(name)

    monkeypatch.setattr(eval_service.importlib, "import_module", fail)
    with pytest.raises(eval_service.EvalSetupError):
        eval_service.load_default_resolver()


def test_summarise_ignores_failures_and_skips():
    ok = QuestionOutcome("q1", "single_fact", STATUS_SUCCESS, _resolver({}, []), {"recall@5": 1.0})
    miss = QuestionOutcome("q2", "table_numeric", STATUS_SUCCESS, Resolution(False, []), {"recall@5": 0.0})
    bad = QuestionOutcome("q3", "single_fact", STATUS_FAILURE, error="x")
    skip = QuestionOutcome("q4", "unanswerable", STATUS_SKIPPED)
    summary = eval_service.summarise(
        [ok, miss, bad, skip], EvalSummary(1, 1, "RUNNING")
    )
    assert summary.averages["overall"]["recall@5"] == 0.5
    assert summary.averages["single_fact"]["recall@5"] == 1.0
    assert "unanswerable" not in summary.averages
    assert summary.status_counts == {STATUS_SUCCESS: 2, STATUS_FAILURE: 1, STATUS_SKIPPED: 1}


def test_hnsw_plan_warning_is_stored_with_the_run(env, monkeypatch):
    monkeypatch.setattr(eval_service, "hnsw_plan_warning", lambda: "HNSW index x exists but is not used")
    env.write_questions([_question("q001")])
    summary = _run(env, lambda req: httpx.Response(200, json=[_chunk_json()]))
    assert summary.status == STATUS_COMPLETED
    assert "HNSW index x exists but is not used" in summary.warnings
