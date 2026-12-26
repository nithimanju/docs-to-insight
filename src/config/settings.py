"""Application settings loaded from environment / .env."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from src.config.spoken_policy import SpokenPolicy, parse_spoken_policy

_REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_REPO_ROOT / ".env", override=False)

# Embedding configuration
EMBEDDING_NAME: str = os.getenv("EMBEDDING_NAME", "microsoft/harrier-oss-v1-270m")
EMBEDDING_VERSION: str = os.getenv(
    "EMBEDDING_VERSION",
    "31de22b673913c7d658c0f03f792d77c2dcf8ebd",
)
EMBEDDING_MODEL_NAME: str = os.getenv(
    "EMBEDDING_MODEL_NAME",
    "microsoft/harrier-oss-v1-270m",
)
EMBEDDING_MODEL_REVISION: str = os.getenv(
    "EMBEDDING_MODEL_REVISION",
    "31de22b673913c7d658c0f03f792d77c2dcf8ebd",
)
EMBEDDING_BATCH_SIZE: int = int(os.getenv("EMBEDDING_BATCH_SIZE", "32"))
EMBEDDING_DIMENSION: int = int(os.getenv("EMBEDDING_DIMENSION", "640"))
IS_EMBEDDING_NORMALIZE: bool = os.getenv("IS_EMBEDDING_NORMALIZE", "true") == "true"
IS_EMBEDDING_TRUNCATE: bool = os.getenv("IS_EMBEDDING_TRUNCATE", "false") == "true"
EMBEDDING_BASE_URL: str = os.getenv(
    "EMBEDDING_BASE_URL",
    "http://embed:80",
).rstrip("/")

# Huggingface token
HF_TOKEN: str | None = os.getenv("HF_TOKEN") or None

# Parser configuration
PARSER_NAME: str = os.getenv("PARSER_NAME", "docling_parser")
PARSER_VERSION: str = os.getenv("PARSER_VERSION", "2.143.0")
DOCLING_IS_VLM: bool = os.getenv("DOCLING_IS_VLM", "false") == "true"
DOCLING_VLM_PRESET: str = os.getenv("DOCLING_VLM_PRESET", "granite_docling")
DOCLING_DO_OCR: bool = os.getenv("DOCLING_DO_OCR", "true") == "true"
DOCLING_DO_TABLE_STRUCTURE: bool = os.getenv("DOCLING_DO_TABLE_STRUCTURE", "true") == "true"
DOCLING_DO_CELL_MATCHING: bool = os.getenv("DOCLING_DO_CELL_MATCHING", "true") == "true"
DOCLING_IS_TESSERACT: bool = os.getenv("DOCLING_IS_TESSERACT", "false") == "true"
DOCLING_CPU_ONLY_FROM_OLD_NAME: bool = (
    os.getenv("DOCLING_CPU_ONLY") is None and os.getenv("DOCLING_OCR_CPU_ONLY") is not None
)
DOCLING_CPU_ONLY: bool = (
    os.getenv("DOCLING_CPU_ONLY", os.getenv("DOCLING_OCR_CPU_ONLY", "false")) == "true"
)
# RapidOCR runtime: onnxruntime (default), torch (uses the GPU), openvino or paddle.
DOCLING_OCR_BACKEND: str = os.getenv("DOCLING_OCR_BACKEND", "onnxruntime")
DOCLING_DO_HEADING_HIERARCHY: bool = (
    os.getenv("DOCLING_DO_HEADING_HIERARCHY", "true") == "true"
)
DOCLING_PDF_BACKEND: str = os.getenv("DOCLING_PDF_BACKEND", "docling_parse")
# Docling pipeline batch sizes (speed vs GPU memory); not part of the index version.
DOCLING_LAYOUT_BATCH_SIZE: int = int(os.getenv("DOCLING_LAYOUT_BATCH_SIZE", "4"))
DOCLING_TABLE_BATCH_SIZE: int = int(os.getenv("DOCLING_TABLE_BATCH_SIZE", "4"))
DOCLING_OCR_BATCH_SIZE: int = int(os.getenv("DOCLING_OCR_BATCH_SIZE", "4"))

DOCS_HOME: str = "/data/docs_home"

# Database configuration
POSTGRES_USER: str = os.getenv("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD: str = os.getenv("POSTGRES_PASSWORD", "postgres")
POSTGRES_DB: str = os.getenv("POSTGRES_DB", "doc_intel")
POSTGRES_HOST: str = os.getenv("POSTGRES_HOST", "db")
POSTGRES_PORT: str = os.getenv("POSTGRES_PORT", "5432")
DB_BATCH_SIZE: int = int(os.getenv("DB_BATCH_SIZE", "2000"))

DATABASE_URL: str = (
    f"postgresql+psycopg://{POSTGRES_USER}:{POSTGRES_PASSWORD}"
    f"@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
)

# Chunker configuration
CHUNK_MAX_TOKEN_LIMIT: int = int(os.getenv("CHUNK_MAX_TOKEN_LIMIT", "2000"))
CHUNK_NAME: str = os.getenv("CHUNK_NAME", "docling_hybrid_chunker")
CHUNKER_VERSION: str = os.getenv("CHUNKER_VERSION", "0.1")

# Index configuration
INDEX_VERSION_ID: str | None = os.getenv("INDEX_VERSION_ID") or None

# Retrieval configuration
RETRIEVE_TOP_K: int = int(os.getenv("RETRIEVE_TOP_K", "20"))
HNSW_EF_SEARCH: int = int(os.getenv("HNSW_EF_SEARCH", "40"))

# Eval configuration
EVAL_ENABLED: bool = os.getenv("EVAL_ENABLED", "false") == "true"
EVAL_BASE_URL: str = os.getenv("EVAL_BASE_URL", "http://localhost:8000").rstrip("/")
EVAL_CONCURRENCY: int = int(os.getenv("EVAL_CONCURRENCY", "8"))
EVAL_REQUEST_TIMEOUT_S: float = float(os.getenv("EVAL_REQUEST_TIMEOUT_S", "60"))
EVAL_MAX_RETRIES: int = int(os.getenv("EVAL_MAX_RETRIES", "2"))
EVAL_OUTPUT_DIR: str = os.getenv("EVAL_OUTPUT_DIR", "logs/eval")
GOLDEN_QUESTIONS_PATH: str = os.getenv("GOLDEN_QUESTIONS_PATH", "golden/questions.jsonl")

API_TITLE: str = os.getenv("API_TITLE", "Doc-Intel-APPlication")
API_VERSION: str = os.getenv("API_VERSION", "0.1.0")

# Logging configuration
LOG_FILE: str = os.getenv("LOG_FILE", "logs/doc-intel.log")

INGEST_ALLOWED_FORMATS: frozenset[str] = frozenset(
    name.strip()
    for name in os.getenv(
        "INGEST_ALLOWED_FORMATS",
        "pdf,docx,pptx,xlsx,html,md,txt,csv,asciidoc,latex,vtt,epub,jats,image",
    ).split(",")
    if name.strip()
)

PARSED_CONTENT_VERSION: int = int(os.getenv("PARSED_CONTENT_VERSION", "1"))
DEFAULT_SPOKEN_POLICY = (
    "document_index=skip,footnote=skip,reference=skip,table=announce,formula=announce,code=announce"
)
SPOKEN_POLICY: SpokenPolicy = parse_spoken_policy(
    os.getenv("SPOKEN_POLICY", DEFAULT_SPOKEN_POLICY)
)
READ_LIST_DEFAULT_LIMIT: int = int(os.getenv("READ_LIST_DEFAULT_LIMIT", "50"))
READ_LIST_MAX_LIMIT: int = int(os.getenv("READ_LIST_MAX_LIMIT", "200"))
READ_CONTENT_DEFAULT_LIMIT: int = int(os.getenv("READ_CONTENT_DEFAULT_LIMIT", "100"))
READ_CONTENT_MAX_LIMIT: int = int(os.getenv("READ_CONTENT_MAX_LIMIT", "1000"))
READ_CACHE_MAX_ENTRIES: int = int(os.getenv("READ_CACHE_MAX_ENTRIES", "512"))
CACHE_BACKEND: str = os.getenv("CACHE_BACKEND", "memory")
CACHE_URL: str = os.getenv("CACHE_URL", "redis://cache:6379/0")
CACHE_TTL_SECONDS: int = int(os.getenv("CACHE_TTL_SECONDS", "86400"))

MCP_ALLOWED_HOSTS: list[str] = [
    h.strip()
    for h in os.getenv("MCP_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,[::1]:*").split(",")
    if h.strip()
]
MCP_ALLOWED_ORIGINS: list[str] = [
    o.strip()
    for o in os.getenv(
        "MCP_ALLOWED_ORIGINS", "http://127.0.0.1:*,http://localhost:*,http://[::1]:*"
    ).split(",")
    if o.strip()
]
