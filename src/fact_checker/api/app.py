"""FastAPI application factory with an application DB and a separate SqliteSaver."""

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .routers import auth, health, sessions
from fact_checker.application.services.session_service import SessionService
from fact_checker.application.services.auth_service import AuthService
from fact_checker.application.errors import Conflict, NotFound, InvalidCredentials
from .settings import ApiSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ApiContainer:
    settings: ApiSettings
    auth: AuthService
    sessions: SessionService


def create_api_app(*, bootstrap) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with bootstrap() as container:
            app.state.container = container
            yield

    app = FastAPI(title="Fact Checker", version="0.1.0", lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(sessions.router)

    @app.exception_handler(NotFound)
    async def not_found_handler(request: Request, exc: NotFound):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(Conflict)
    async def conflict_handler(request: Request, exc: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(InvalidCredentials)
    async def credentials_handler(request: Request, exc: InvalidCredentials):
        return JSONResponse(status_code=401, content={"detail": str(exc)}, headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(Exception)
    async def unexpected_handler(request: Request, exc: Exception):
        logger.exception("Unhandled API failure: %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app
