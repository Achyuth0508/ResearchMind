from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.api.documents import router as documents_router
from app.api.intelligence import router as intelligence_router
from app.api.literature import router as literature_router
from app.api.experiments import router as experiments_router
from app.api.notes import router as notes_router
from app.api.profile import router as profile_router
from app.api.projects import router as projects_router
from app.api.tags import router as tags_router
from app.core.config import get_settings

settings = get_settings()

@asynccontextmanager
async def lifespan(_: FastAPI):  # noqa: ANN201
    from app.services.processing import recover_on_startup

    await run_in_threadpool(recover_on_startup)  # reset jobs interrupted by a previous shutdown
    yield


app = FastAPI(
    lifespan=lifespan,
    title="ResearchMind API",
    description="Authenticated PDF document management for ResearchMind.",
    version="0.1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(documents_router)
for router in (intelligence_router, literature_router, experiments_router, profile_router, projects_router, notes_router, tags_router):
    app.include_router(router)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}
