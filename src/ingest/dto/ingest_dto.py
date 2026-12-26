"""Request / response DTOs for the ingest API."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict
from pydantic_core import PydanticCustomError

from src.config.spoken_policy import SpokenPolicy, SpokenPolicyError, check_spoken_policy


def _known_content_types(policy: SpokenPolicy) -> SpokenPolicy:
    try:
        check_spoken_policy(policy)
    except SpokenPolicyError as exc:
        # A plain ValueError would put the exception in the error's ctx, which is not JSON.
        raise PydanticCustomError("spoken_policy", "{reason}", {"reason": str(exc)}) from exc
    return policy


class IngestMetadata(BaseModel):
    """Caller-supplied metadata. Unknown keys are rejected until added here."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    source_url: str | None = None
    licence: str | None = None
    description: str | None = None
    created_by: str = "system"
    spoken_policy: Annotated[SpokenPolicy, AfterValidator(_known_content_types)] | None = None


class IngestResult(BaseModel):
    document_id: int | None
    index_run_id: int | None
    doc_id: str
    status: str
    chunk_count: int
    embedded_count: int
    errors: list[Any]
    sha256: str
    source_path: str
