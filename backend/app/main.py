"""KATHAN backend entry point.

Run (inside Docker this is done for you):
    uvicorn app.main:app --reload
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import DomainError


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    if problems := settings.production_problems():
        raise RuntimeError("KATHAN cannot start in production until .env.production is fixed:\n- " + "\n- ".join(problems))

    app = FastAPI(
        title="KATHAN API",
        description="Investigation-support API: from statement to verifiable evidence.",
        version=__version__,
        openapi_url=None if settings.is_production else "/openapi.json",  # no public API docs online
    )

    # Allow the React frontend (a different origin/port) to call this API directly.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    app.include_router(api_router)
    return app


app = create_app()
