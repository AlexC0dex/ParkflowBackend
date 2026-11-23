"""Process and dependency health endpoints."""

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import error_response
from app.schemas.errors import ApiErrorResponse
from app.schemas.health import HealthResponse

router = APIRouter(tags=["Operación"])


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Comprueba que el proceso API está activo",
    description="Comprueba únicamente el proceso de la API; no consulta PostgreSQL.",
    responses={200: {"description": "El proceso API está activo."}},
)
async def health() -> HealthResponse:
    """Liveness probe that does not depend on external services."""
    return HealthResponse(status="ok")


@router.get(
    "/ready",
    response_model=None,
    summary="Comprueba si la API puede servir solicitudes",
    description="Devuelve 200 solo cuando el PostgreSQL writer responde a una consulta SQL.",
    responses={
        200: {
            "model": HealthResponse,
            "description": "La base de datos está disponible.",
        },
        503: {
            "model": ApiErrorResponse,
            "description": "Una dependencia crítica no está disponible.",
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "DEPENDENCY_UNAVAILABLE",
                            "message": "Una dependencia crítica no está disponible.",
                            "details": {},
                        }
                    }
                }
            },
        },
    },
)
async def readiness(request: Request) -> HealthResponse | JSONResponse:
    """Readiness probe that verifies the writer without blocking the API loop."""
    try:
        async_engines = request.app.state.async_database_engines
        if async_engines is not None:
            async with async_engines.writer.connect() as connection:
                await connection.execute(text("SELECT 1"))
        else:
            # Synchronous engines are used only by tests that inject a local
            # engine; production API instances always use the async writer.
            engine: Engine = request.app.state.database_engine
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=error_response(
                "DEPENDENCY_UNAVAILABLE",
                "Una dependencia crítica no está disponible.",
            ),
        )
    return HealthResponse(status="ok")
