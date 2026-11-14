"""GET /retrieve — HTTP wrapper around ``retriever.retrieve``."""

from __future__ import annotations

from fastapi import APIRouter

from src.config.settings import RETRIEVE_TOP_K
from src.retrieve.services.retriever import retrieve
from src.vo.document_vo import DocumentChunk

router = APIRouter(prefix="/retrieve", tags=["Retrieval"])

@router.get("/ask")
def ask(user_query: str) -> list[DocumentChunk]:
    return retrieve(user_query, {}, RETRIEVE_TOP_K)
