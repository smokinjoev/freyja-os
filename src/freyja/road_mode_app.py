"""Minimal Tailscale-facing application for the Road Mode phone client."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from freyja.config import settings
from freyja.road_mode import road_mode_router

app = FastAPI(
    title="Freyja Road Mode",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

origins = [origin.strip() for origin in settings.road_mode_allowed_origins.split(",") if origin.strip()]
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

app.include_router(road_mode_router)
