from fastapi import FastAPI

from src.config import settings
from src.injest.routers import ingest_router
from src.retrieve.routers import retriever_router

app = FastAPI(title=settings.API_TITLE, version=settings.API_VERSION)

app.include_router(retriever_router.router)
app.include_router(ingest_router.router)
