from fastapi import FastAPI

from src.config import settings
from src.ingest.routers import ingest_router
from src.retrieve.routers import retriever_router

app = FastAPI(title=settings.API_TITLE, version=settings.API_VERSION)

app.include_router(retriever_router.router)
app.include_router(ingest_router.router)

if settings.EVAL_ENABLED:
    from src.eval_run.routers import eval_router

    app.include_router(eval_router.router)
