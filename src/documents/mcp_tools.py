"""MCP server and tools over ``document_read_service``, for any MCP-capable agent, at /mcp."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette

from src.config import settings
from src.config.spoken_policy import SpokenPolicy, SpokenPolicyError
from src.documents.dto.document_dto import DocumentContent, DocumentList, DocumentMetadata
from src.documents.services import document_read_service as service

T = TypeVar("T")

mcp_server = MCPServer(
    name="docs-to-insight",
    instructions=(
        "Find a document with list_document, read its size with fetch_doc_metadata "
        "(item_count, text_chars), then read it with fetch_doc_content, page by page "
        "following next_after."
    ),
)


def _call(func: Callable[[], T]) -> T:
    """Turn expected service errors into tool errors, so the agent sees their message."""
    try:
        return func()
    except (
        service.DocumentNotFoundError,
        service.InvalidReadRequestError,
        SpokenPolicyError,
    ) as exc:
        raise ToolError(str(exc)) from exc


@mcp_server.tool()
def list_document(name: str = "", after: int = 0, limit: int | None = None) -> DocumentList:
    """List documents whose name contains `name` (case ignored), ordered by parsed_document_id.

    Pass the returned `next_after` as `after` to get the next page; null means no more.
    """
    return _call(lambda: service.list_document(name, after, limit))


@mcp_server.tool()
def fetch_doc_metadata(parsed_document_id: int) -> DocumentMetadata:
    """Name, path, sha256, MIME type, size, item_count, text_chars and dates of one document."""
    return _call(lambda: service.fetch_doc_metadata(parsed_document_id))


@mcp_server.tool()
def fetch_doc_content(
    parsed_document_id: int,
    is_paginated: bool = True,
    after: int = -1,
    limit: int | None = None,
    spoken_policy: SpokenPolicy | None = None,
) -> DocumentContent:
    """Document items in reading order.

    Paginated: items with reading_order > `after` (start at -1), at most `limit`; pass the
    returned `next_after` as `after` for the next page. Not paginated: the whole document.
    Each item has a `spoken_mode`: speak, skip or announce. `spoken_policy` overrides it by
    content type for this call, for example {"footnote": "speak"}.
    """
    return _call(
        lambda: service.fetch_doc_content(
            parsed_document_id, is_paginated, after, limit, spoken_policy
        )
    )


def mcp_http_app() -> Starlette:
    """The streamable HTTP app for /mcp, accepting only the configured hosts and origins."""
    return mcp_server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=settings.MCP_ALLOWED_HOSTS,
            allowed_origins=settings.MCP_ALLOWED_ORIGINS,
        ),
    )
