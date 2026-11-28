"""Version 1 public availability endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.core.errors import ApiException
from app.repositories.availability import SqlAlchemyAvailabilityRepository
from app.repositories.contracts import AvailabilityReadRepository
from app.schemas.availability import (
    OccupancySummary,
    Page,
    ParkingSpotAvailability,
    ParkingStatus,
    SiteAvailability,
    ZoneAvailability,
)
from app.schemas.errors import ApiErrorResponse
from app.api.v1.auth import (
    current_user,
    require_owned_site,
    require_owned_zone,
    router as auth_router,
)
from app.api.v1.monitoring import router as monitoring_router

router = APIRouter(tags=["API v1"])
router.include_router(auth_router)
router.include_router(monitoring_router)


async def get_availability_repository(request: Request) -> AvailabilityReadRepository:
    repository = getattr(request.app.state, "availability_repository", None)
    if repository is None:
        engines = request.app.state.async_database_engines
        if engines is not None:
            settings = request.app.state.settings
            repository = SqlAlchemyAvailabilityRepository(
                engines.writer,
                stale_after_seconds=settings.stale_after_seconds,
                active_site_statuses=settings.active_site_statuses,
                active_sensor_statuses=settings.active_sensor_statuses,
            )
            request.app.state.availability_repository = repository
    if repository is None:
        raise ApiException(
            503,
            "DEPENDENCY_UNAVAILABLE",
            "La consulta de disponibilidad no está configurada.",
        )
    return repository


AvailabilityRepo = Annotated[AvailabilityReadRepository, Depends(get_availability_repository)]


@router.get(
    "/sedes",
    response_model=Page[SiteAvailability],
    summary="Lista sedes activas y su disponibilidad",
    responses={503: {"model": ApiErrorResponse, "description": "Persistencia no disponible."}},
)
async def list_sites(
    repository: AvailabilityRepo,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await repository.list_active_sites(limit=limit, offset=offset)


@router.get(
    "/sedes/{sede_id}/zonas",
    response_model=list[ZoneAvailability],
    summary="Lista zonas de una sede",
    responses={
        404: {"model": ApiErrorResponse, "description": "Sede inexistente."},
        503: {"model": ApiErrorResponse, "description": "Persistencia no disponible."},
    },
)
async def list_zones(sede_id: str, repository: AvailabilityRepo):
    zones = await repository.site_zones(sede_id)
    if zones is None:
        raise ApiException(404, "SEDE_NOT_FOUND", "No se encontró la sede.")
    return zones


@router.get(
    "/zonas/{zona_id}/plazas",
    response_model=Page[ParkingSpotAvailability],
    summary="Lista plazas de una zona",
    responses={
        404: {"model": ApiErrorResponse, "description": "Zona inexistente."},
        422: {"model": ApiErrorResponse, "description": "Filtro o paginación inválidos."},
        503: {"model": ApiErrorResponse, "description": "Persistencia no disponible."},
    },
)
async def list_spots(
    zona_id: str,
    repository: AvailabilityRepo,
    estado: ParkingStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    result = await repository.zone_spots(
        zona_id,
        state=estado.value if estado else None,
        limit=limit,
        offset=offset,
    )
    if result is None:
        raise ApiException(404, "ZONA_NOT_FOUND", "No se encontró la zona.")
    return result


@router.get(
    "/sedes/{sede_id}/ocupacion",
    response_model=OccupancySummary,
    summary="Consulta el resumen de ocupación de una sede",
    responses={
        404: {"model": ApiErrorResponse, "description": "Sede inexistente."},
        503: {"model": ApiErrorResponse, "description": "Persistencia no disponible."},
    },
)
async def site_occupancy(sede_id: str, repository: AvailabilityRepo):
    result = await repository.site_occupancy(sede_id)
    if result is None:
        raise ApiException(404, "SEDE_NOT_FOUND", "No se encontró la sede.")
    return result


@router.get("/me", summary="Perfil seguro de la sesión actual")
async def me(principal: Annotated[dict[str, object], Depends(current_user)]):
    return {"usuario_id": str(principal["sub"]), "cliente_id": str(principal["client_id"]), "rol": str(principal["role"])}


@router.get("/me/sedes", response_model=Page[SiteAvailability])
async def private_sites(
    principal: Annotated[dict[str, object], Depends(current_user)],
    repository: AvailabilityRepo,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await repository.list_active_sites(limit=limit, offset=offset, client_id=str(principal["client_id"]))


@router.get("/me/sedes/{sede_id}/zonas", response_model=list[ZoneAvailability])
async def private_zones(
    sede_id: str, request: Request, principal: Annotated[dict[str, object], Depends(current_user)], repository: AvailabilityRepo
):
    await require_owned_site(sede_id, principal, request)
    return await repository.site_zones(sede_id)


@router.get("/me/zonas/{zona_id}/plazas", response_model=Page[ParkingSpotAvailability])
async def private_spots(
    zona_id: str, request: Request, principal: Annotated[dict[str, object], Depends(current_user)], repository: AvailabilityRepo,
    estado: ParkingStatus | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
):
    await require_owned_zone(zona_id, principal, request)
    return await repository.zone_spots(zona_id, state=estado.value if estado else None, limit=limit, offset=offset)


@router.get("/me/sedes/{sede_id}/ocupacion", response_model=OccupancySummary)
async def private_occupancy(
    sede_id: str, request: Request, principal: Annotated[dict[str, object], Depends(current_user)], repository: AvailabilityRepo
):
    await require_owned_site(sede_id, principal, request)
    return await repository.site_occupancy(sede_id)
