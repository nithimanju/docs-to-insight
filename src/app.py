from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.config import settings
from src.documents.mcp_tools import mcp_http_app, mcp_server
from src.documents.routers import document_router
from src.ingest.routers import ingest_router
from src.retrieve.routers import retriever_router
from src.retrieve.services.vector_search import hnsw_plan_warning
from src.utils.logger import logger


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Warn at start when the HNSW index exists but searches would not use it (decisions.md 2026-11-30)."""
    try:
        warning = hnsw_plan_warning()
    except Exception:  # noqa: BLE001 - the database may not be reachable yet; never block start-up
        logger.exception("could not check the HNSW search plan")
    else:
        if warning:
            logger.warning(warning)
    async with mcp_server.session_manager.run():
        yield


app = FastAPI(title=settings.API_TITLE, version=settings.API_VERSION, lifespan=lifespan)

app.include_router(retriever_router.router)
app.include_router(ingest_router.router)
app.include_router(document_router.router)

if settings.EVAL_ENABLED:
    from src.eval_run.routers import eval_router

    app.include_router(eval_router.router)

app.mount("/", mcp_http_app())
