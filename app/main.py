"""FastAPI application entry point."""

import asyncio
from contextlib import asynccontextmanager
import logging
import json
import re
from time import perf_counter
from typing import AsyncIterator
from uuid import uuid4

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.health import router as health_router
from app.api.v1.router import router as v1_router
from app.core.config import Settings, get_settings
from app.core.database import (
    DatabaseEngines,
    create_async_database_engines,
)
from app.core.errors import ApiException, error_response
from app.core.security import LoginAttemptLimiter
from app.repositories.availability import AvailabilitySchemaError

logger = logging.getLogger("parkflow.api")
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def create_app(
    settings: Settings | None = None,
    database_engine: Engine | None = None,
    availability_repository=None,
    admin_repository=None,
    monitoring_repository=None,
) -> FastAPI:
    """Create the API application, allowing isolated configuration in tests."""
    app_settings = settings or get_settings()
    # Production API repositories are async; avoid an unused sync pool. A sync
    # engine is retained only for tests that explicitly inject one.
    database = (
        DatabaseEngines(writer=database_engine, reader=database_engine)
        if database_engine is not None
        else None
    )

    async_database = (
        create_async_database_engines(
            app_settings.database_url_writer,
            app_settings.database_url_reader,
            pool_size=app_settings.db_pool_size,
            max_overflow=app_settings.db_max_overflow,
            pool_timeout=app_settings.db_pool_timeout_seconds,
        )
        if database_engine is None
        else None
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if database is not None:
                database.dispose()
            if async_database is not None:
                await async_database.dispose()

    docs_url = "/docs" if app_settings.effective_docs_enabled else None
    redoc_url = "/redoc" if app_settings.effective_docs_enabled else None
    application = FastAPI(
        title="ParkFlow API",
        description=(
            "API de disponibilidad de estacionamientos ParkFlow. "
            "Los contratos de negocio se publican bajo `/api/v1`."
        ),
        version="1.0.0",
        openapi_url="/openapi.json",
        docs_url=docs_url,
        redoc_url=redoc_url,
        lifespan=lifespan,
        openapi_tags=[
            {"name": "Operación", "description": "Estado del proceso y de sus dependencias."},
            {"name": "API v1", "description": "Contratos versionados de ParkFlow."},
        ],
    )
    application.state.settings = app_settings
    application.state.database_engines = database
    application.state.database_engine = database.writer if database is not None else None
    application.state.async_database_engines = async_database
    application.state.availability_repository = availability_repository
    application.state.admin_repository = admin_repository
    application.state.monitoring_repository = monitoring_repository
    application.state.login_attempt_limiter = LoginAttemptLimiter(
        max_attempts=app_settings.auth_max_attempts,
        window_seconds=app_settings.auth_attempt_window_seconds,
    )
    application.state.login_lock = asyncio.Lock()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    @application.middleware("http")
    async def request_trace_middleware(request, call_next):
        supplied_id = request.headers.get("X-Request-ID", "")
        request_id = supplied_id if _REQUEST_ID_PATTERN.fullmatch(supplied_id) else str(uuid4())
        request.state.request_id = request_id
        started_at = perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        logger.info(json.dumps({
            "event": "request_complete",
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": round((perf_counter() - started_at) * 1000, 2),
        }, separators=(",", ":")))
        return response

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(_, exc: RequestValidationError) -> JSONResponse:
        # Keep the error shape stable without returning submitted values.
        details = {"fields": [".".join(str(part) for part in item["loc"]) for item in exc.errors()]}
        return JSONResponse(
            status_code=422,
            content=error_response("VALIDATION_ERROR", "La solicitud no es válida.", details),
        )

    @application.exception_handler(ApiException)
    async def application_error_handler(_, exc: ApiException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(exc.code, exc.message, exc.details),
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(_, exc: StarletteHTTPException) -> JSONResponse:
        code, message = {
            404: ("NOT_FOUND", "No se encontró el recurso solicitado."),
            405: ("METHOD_NOT_ALLOWED", "El método no está permitido para este recurso."),
        }.get(
            exc.status_code,
            ("HTTP_ERROR", "La solicitud no pudo completarse."),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(code, message),
            headers=exc.headers,
        )

    @application.exception_handler(AvailabilitySchemaError)
    async def availability_schema_error_handler(_, __: AvailabilitySchemaError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content=error_response(
                "DEPENDENCY_UNAVAILABLE",
                "El esquema de disponibilidad no está listo para consultarse.",
            ),
        )

    @application.exception_handler(SQLAlchemyError)
    async def database_error_handler(_, __: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content=error_response(
                "DEPENDENCY_UNAVAILABLE",
                "La base de datos no está disponible.",
            ),
        )

    @application.exception_handler(Exception)
    async def internal_error_handler(_, __: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content=error_response("INTERNAL_ERROR", "Error interno del servidor."),
        )

    application.include_router(health_router)
    application.include_router(v1_router, prefix="/api/v1")
    return application


app = create_app()
