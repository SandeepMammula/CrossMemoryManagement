from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.database import lifespan as lifespan
from app.services.qdrant import ensure_meeting_chunks_collection
from app.database import db


@asynccontextmanager
async def lifespan(app):
    await db.connect()
    ensure_meeting_chunks_collection()
    try:
        yield
    finally:
        await db.disconnect()


def create_app() -> FastAPI:
    app = FastAPI(title="CrossMeeting Memory API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router, prefix="/api")
    return app


app = create_app()

