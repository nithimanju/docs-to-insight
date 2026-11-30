"""Eval service: golden questions -> `/ask` -> resolver -> metrics -> database.

See decisions.md [2026-11-15] "Eval orchestration". The resolver and metric functions
are hand-written in ``src/evaluate/`` and injected here.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import subprocess
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psycopg

from src.config import settings
from src.config.postgres import connect
from src.eval_run.dto.eval_dto import (
    SKIPPED_ANSWER_TYPES,
    EvalSummary,
    MetricsFn,
    QuestionOutcome,
    Resolver,
)
from src.eval_run.services.golden_service import (
    golden_doc_ids,
    golden_hash,
    load_questions,
)
from src.persistance import eval_repo
from src.retrieve.services.vector_search import hnsw_plan_warning
from src.utils.logger import logger
from src.vo.catalog_vo import (
    STATUS_COMPLETED,
    STATUS_FAILURE,
    STATUS_PARTIAL_SUCCESS,
    STATUS_SKIPPED,
    STATUS_SUCCESS,
)
from src.vo.document_vo import DocumentChunk

ASK_PATH = "/retrieve/ask"
_SCORED_STATUSES = frozenset({STATUS_SUCCESS, STATUS_PARTIAL_SUCCESS})
_CHUNK_FIELDS = {f.name for f in fields(DocumentChunk)}


class EvalSetupError(RuntimeError):
    """Raised before any run row exists (missing resolver or metrics, unreadable golden file)."""


# --- pluggable pieces ---------------------------------------------------------


def load_default_resolver() -> Resolver:
    try:
        module = importlib.import_module("src.evaluate.document_eval_resolver")
        return module.resolve_question
    except (ImportError, AttributeError) as exc:
        raise EvalSetupError(
            "src/evaluate/document_eval_resolver.py with resolve_question() is required "
            "(hand-written, see decisions.md [2026-11-15])"
        ) from exc


def load_default_metrics() -> MetricsFn:
    try:
        module = importlib.import_module("src.evaluate.metrics")
        return module.question_metrics
    except (ImportError, AttributeError) as exc:
        raise EvalSetupError(
            "src/evaluate/metrics.py with question_metrics() is required "
            "(hand-written, see decisions.md [2026-11-15])"
        ) from exc


def _git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=True
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


# --- HTTP ----------------------------------------------------------------------


async def ask(
    client: httpx.AsyncClient,
    query: str,
    *,
    retries: int,
    backoff_s: float = 0.5,
) -> list[DocumentChunk]:
    """Call ``/ask`` with retry on transport errors, timeouts and 5xx; 4xx fails at once."""
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = await client.get(ASK_PATH, params={"user_query": query})
            if resp.status_code >= 500:
                raise httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp
                )
            resp.raise_for_status()
            return [
                DocumentChunk(**{k: v for k, v in item.items() if k in _CHUNK_FIELDS})
                for item in resp.json()
            ]
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                raise
            last = exc
            if attempt < retries:
                await asyncio.sleep(backoff_s * (2**attempt))
    assert last is not None
    raise last


def _retrieved_rows(chunks: list[DocumentChunk]) -> list[dict[str, Any]]:
    return [
        {
            "rank": i + 1,
            "chunk_id": c.chunk_id,
            "score": c.score,
            "document_name": c.document_name,
            "page": c.page,
        }
        for i, c in enumerate(chunks)
    ]


async def _evaluate_question(
    question: Mapping[str, Any],
    *,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    resolver: Resolver,
    metrics_fn: MetricsFn,
    retries: int,
) -> QuestionOutcome:
    ref, answer_type = question["id"], question["answer_type"]
    if answer_type in SKIPPED_ANSWER_TYPES:
        return QuestionOutcome(
            ref, answer_type, STATUS_SKIPPED, description=f"{answer_type}: not scored by retrieval"
        )
    try:
        async with semaphore:  # latency excludes time spent waiting for a free slot
            started = asyncio.get_running_loop().time()
            chunks = await ask(client, question["question"], retries=retries)
            latency_ms = (asyncio.get_running_loop().time() - started) * 1000
    except Exception as exc:  # noqa: BLE001 - recorded, never counted as a miss
        return QuestionOutcome(
            ref, answer_type, STATUS_FAILURE, error=f"/ask failed: {type(exc).__name__}: {exc}"
        )
    try:
        resolution = resolver(question, chunks)
        metrics = dict(metrics_fn(resolution, answer_type))
    except Exception as exc:  # noqa: BLE001 - a resolver bug must not look like a miss
        return QuestionOutcome(
            ref,
            answer_type,
            STATUS_FAILURE,
            retrieved=_retrieved_rows(chunks),
            latency_ms=latency_ms,
            error=f"resolve/metrics failed: {type(exc).__name__}: {exc}",
        )
    notes: list[str] = []
    if resolution.partial:
        matched = sum(1 for loc in resolution.locations if loc.matched)
        notes.append(f"partial: {matched} of {len(resolution.locations)} locations matched")
    if resolution.quote_failures:
        notes.append(f"quote failed on {resolution.quote_failures} location(s); page fallback used")
    return QuestionOutcome(
        ref,
        answer_type,
        STATUS_PARTIAL_SUCCESS if resolution.partial else STATUS_SUCCESS,
        resolution=resolution,
        metrics=metrics,
        retrieved=_retrieved_rows(chunks),
        latency_ms=latency_ms,
        description="; ".join(notes) or None,
    )


# --- summary -------------------------------------------------------------------


def summarise(
    outcomes: list[QuestionOutcome], summary: EvalSummary
) -> EvalSummary:
    """Fill counts and per-answer-type averages.

    SUCCESS and PARTIAL_SUCCESS rows are averaged (a partial multi-hop is a scored miss);
    FAILURE and SKIPPED rows never are.
    """
    summary.question_count = len(outcomes)
    summary.status_counts = dict(Counter(o.status for o in outcomes))
    paths: Counter[str] = Counter()
    sums: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for o in outcomes:
        if o.status == STATUS_FAILURE:
            summary.failed_questions.append({"question": o.question_ref, "error": o.error or ""})
        if o.status not in _SCORED_STATUSES or o.resolution is None:
            continue
        summary.quote_failures += o.resolution.quote_failures
        for p in o.resolution.paths_used:
            paths[p] += 1
        for name, value in o.metrics.items():
            sums[o.answer_type][name].append(value)
            sums["overall"][name].append(value)
    summary.path_counts = dict(paths)
    summary.averages = {
        group: {name: sum(vals) / len(vals) for name, vals in metrics.items()}
        for group, metrics in sums.items()
    }
    return summary


def _write_detail_file(
    run_id: int, outcomes: list[QuestionOutcome], summary: EvalSummary
) -> str:
    out_dir = Path(settings.EVAL_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"eval_run_{run_id}_{stamp}.json"
    payload = {"summary": summary.to_dict(), "questions": [asdict(o) for o in outcomes]}
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path.as_posix()


# --- orchestration -----------------------------------------------------------------


def _preflight_problems(
    snapshot: Mapping[str, Any],
    index_version_id: int,
    golden_ids: set[str],
) -> tuple[list[str], list[str]]:
    """Return ``(problems, warnings)``; any problem fails the run before a request is sent."""
    problems: list[str] = []
    warnings: list[str] = []
    if not snapshot["version_exists"]:
        problems.append(f"index_version_id={index_version_id} does not exist")
    if snapshot["foreign_documents"]:
        problems.append(
            f"{snapshot['foreign_documents']} document(s) belong to another index version; "
            "retrieval is not scoped by version"
        )
    if snapshot["duplicate_hashes"]:
        problems.append(
            f"{len(snapshot['duplicate_hashes'])} source_hash value(s) are ingested more than once"
        )
    if snapshot["doc_count"] == 0:
        problems.append("no documents are ingested")
    # a golden doc_id is the stem of the ingested file name (decisions.md 2026-11-29)
    ingested = {Path(name).stem for name in snapshot["document_names"]}
    not_ingested = sorted(golden_ids - ingested)
    if not_ingested:
        warnings.append(f"{len(not_ingested)} golden document(s) are not ingested: {not_ingested[:10]}")
    return problems, warnings


async def run_eval(
    *,
    index_version_id: int | None = None,
    top_k: int | None = None,
    created_by: str = "system",
    resolver: Resolver | None = None,
    metrics_fn: MetricsFn | None = None,
    http_client: httpx.AsyncClient | None = None,
    connect_fn: Callable[[], psycopg.Connection] = connect,
    questions_path: Path | None = None,
    write_detail: bool = True,
) -> EvalSummary:
    """Run the whole evaluation and return a summary; the database holds the detail."""
    version = index_version_id
    if version is None and settings.INDEX_VERSION_ID:
        version = int(settings.INDEX_VERSION_ID)
    if version is None:
        raise EvalSetupError("index_version_id not given and INDEX_VERSION_ID is not set")
    k = top_k if top_k is not None else settings.RETRIEVE_TOP_K

    resolver = resolver or load_default_resolver()
    metrics_fn = metrics_fn or load_default_metrics()
    q_path = questions_path or Path(settings.GOLDEN_QUESTIONS_PATH)
    try:
        questions = load_questions(q_path)
    except (OSError, ValueError, KeyError) as exc:
        raise EvalSetupError(f"cannot read the golden set: {exc}") from exc

    conn = connect_fn()
    try:
        # Blocking DB calls run in a thread: when /eval is served by the same app that
        # answers /ask, the event loop must stay free to accept those requests.
        question_ids = await asyncio.to_thread(eval_repo.upsert_questions, conn, questions, created_by)
        conn.commit()
        run_id = eval_repo.create_eval_run(
            conn,
            index_version_id=version,
            top_k=k,
            golden_hash=golden_hash(q_path),
            git_sha=_git_sha(),
            created_by=created_by,
        )
        summary = EvalSummary(eval_run_id=run_id, index_version_id=version, status="RUNNING", top_k=k)
        logger.info("eval_run_id=%s index_version_id=%s questions=%s", run_id, version, len(questions))

        try:
            snapshot = await asyncio.to_thread(eval_repo.preflight_snapshot, conn, version)
            problems, summary.warnings = _preflight_problems(
                snapshot, version, golden_doc_ids(questions)
            )
            plan_warning = await asyncio.to_thread(hnsw_plan_warning)
            if plan_warning:
                summary.warnings.append(plan_warning)
            if problems:
                error = "pre-flight failed: " + "; ".join(problems)
                eval_repo.fail_eval_run(
                    conn,
                    run_id,
                    error,
                    created_by,
                    doc_count=snapshot["doc_count"],
                    chunk_count=snapshot["chunk_count"],
                )
                summary.status, summary.error = STATUS_FAILURE, error
                return summary

            owns_client = http_client is None
            client = http_client or httpx.AsyncClient(
                base_url=settings.EVAL_BASE_URL, timeout=settings.EVAL_REQUEST_TIMEOUT_S
            )
            try:
                semaphore = asyncio.Semaphore(settings.EVAL_CONCURRENCY)
                outcomes = list(
                    await asyncio.gather(
                        *(
                            _evaluate_question(
                                q,
                                client=client,
                                semaphore=semaphore,
                                resolver=resolver,
                                metrics_fn=metrics_fn,
                                retries=settings.EVAL_MAX_RETRIES,
                            )
                            for q in questions
                        )
                    )
                )
            finally:
                if owns_client:
                    await client.aclose()

            summary.status = await asyncio.to_thread(
                eval_repo.write_results,
                conn,
                run_id,
                outcomes,
                question_ids,
                doc_count=snapshot["doc_count"],
                chunk_count=snapshot["chunk_count"],
                created_by=created_by,
            )
            summarise(outcomes, summary)
            if summary.status != STATUS_COMPLETED:
                summary.error = f"{len(summary.failed_questions)} question(s) failed"
            if write_detail:
                summary.detail_file = _write_detail_file(run_id, outcomes, summary)
            return summary
        except Exception as exc:
            try:
                eval_repo.fail_eval_run(conn, run_id, f"{type(exc).__name__}: {exc}", created_by)
            except Exception:  # noqa: BLE001 - never mask the original error
                logger.exception("could not mark eval_run_id=%s failed", run_id)
            raise
    finally:
        conn.close()
