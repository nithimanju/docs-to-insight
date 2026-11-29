"""DTOs for the eval service and the ``src/evaluate/`` resolver and metrics.

This module fixes the shapes they exchange with the eval service (CLAUDE.md guard 2
and decisions.md [2026-11-15] "Resolver and metrics contract"). The rules behind the
resolver and metrics are the author's; see decisions.md [2026-11-18].
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from src.vo.document_vo import DocumentChunk

# Must match the eval_record rows seeded by migration a3c9e5b7d142.
METRIC_NAMES: tuple[str, ...] = ("recall@1", "recall@5", "hit_rate", "mrr", "ndcg@10")

# answer_type values that retrieval metrics do not score; stored as SKIPPED.
SKIPPED_ANSWER_TYPES: frozenset[str] = frozenset({"unanswerable", "ambiguous"})

PATH_QUOTE = "quote"
PATH_PAGE_FALLBACK = "page_fallback"
PATH_MIXED = "mixed"


@dataclass
class LocationResult:
    """Outcome for one golden ``source_locations`` entry."""

    doc_id: str
    page: int
    matched: bool
    path: str | None = None  # PATH_QUOTE, PATH_PAGE_FALLBACK, or None when not matched
    quote_attempted: bool = False  # True when a quote existed and was tried first
    matched_rank: int | None = None  # 1-based rank of the first chunk that matched


@dataclass
class Resolution:
    """Outcome for one question: a hit needs every required location matched."""

    hit: bool
    locations: list[LocationResult] = field(default_factory=list)
    matched_rank: int | None = None  # rank at which every location is covered, else None

    @property
    def partial(self) -> bool:
        """Some but not all required locations matched (multi-hop); stored PARTIAL_SUCCESS."""
        return not self.hit and any(loc.matched for loc in self.locations)

    @property
    def paths_used(self) -> list[str]:
        return sorted({loc.path for loc in self.locations if loc.path})

    @property
    def quote_failures(self) -> int:
        """Locations where a quote was tried, failed, and the page fallback took over."""
        return sum(
            1 for loc in self.locations if loc.quote_attempted and loc.path == PATH_PAGE_FALLBACK
        )


# resolve_question(question, chunks) -> Resolution
#   question: one golden record (``source_locations`` entries carry ``doc_id``, ``page``,
#             ``region`` and, after golden_attach_quotes, ``evidence_quote``)
#   chunks: retrieved chunks, best first (rank = index + 1)
#   a chunk belongs to a golden document when Path(chunk.document_name).stem == doc_id
Resolver = Callable[[Mapping[str, Any], Sequence[DocumentChunk]], Resolution]

# question_metrics(resolution, answer_type) -> {metric_name: value}; names from METRIC_NAMES
MetricsFn = Callable[[Resolution, str], Mapping[str, float]]


@dataclass
class QuestionOutcome:
    """Everything stored for one question in one eval run."""

    question_ref: str
    answer_type: str
    status: str  # SUCCESS, FAILURE or SKIPPED
    resolution: Resolution | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    retrieved: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float | None = None
    error: str | None = None
    description: str | None = None


@dataclass
class EvalSummary:
    eval_run_id: int | None
    index_version_id: int
    status: str
    error: str | None = None
    top_k: int = 0
    question_count: int = 0
    status_counts: dict[str, int] = field(default_factory=dict)
    path_counts: dict[str, int] = field(default_factory=dict)
    quote_failures: int = 0
    averages: dict[str, dict[str, float]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    failed_questions: list[dict[str, str]] = field(default_factory=list)
    detail_file: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
