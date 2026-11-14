"""Baseline retrieval: embed the query, then cosine top-k over pgvector."""

from __future__ import annotations

from typing import Any

from src.config.settings import RETRIEVE_TOP_K
from src.embed.client import embed_queries
from src.retrieve.services.vector_search import similarity_search
from src.vo.document_vo import DocumentChunk


def retrieve(
    query: str,
    metadata: dict[str, Any] | None = None,
    top_k: int = RETRIEVE_TOP_K,
) -> list[DocumentChunk]:
    """Return the ``top_k`` chunks most similar to ``query``, best first."""
    query_embedding = embed_queries(texts=[query], ids=["0"])
    return similarity_search(query_embedding[0], metadata, top_k)
