"""Administrative sensor and telemetry read endpoints."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.v1.auth import current_admin
from app.core.errors import ApiException
from app.repositories.monitoring import SqlAlchemyMonitoringRepository
from app.schemas.monitoring import SensorMonitoringDetail, SensorMonitoringPage, SensorMonitoringSummary, SensorZoneCoverage, TelemetryEventPage, TelemetrySummary

router = APIRouter(prefix="/admin", tags=["Monitoreo administrativo"])


async def get_monitoring_repository(request: Request):
    repository = getattr(request.app.state, "monitoring_repository", None)
    if repository is None:
        engines = request.app.state.async_database_engines
        if engines is not None:
            settings = request.app.state.settings
            repository = SqlAlchemyMonitoringRepository(engines.writer, stale_after_seconds=settings.stale_after_seconds, active_sensor_statuses=settings.active_sensor_statuses)
            request.app.state.monitoring_repository = repository
    if repository is None:
        raise ApiException(503, "DEPENDENCY_UNAVAILABLE", "El monitoreo de sensores no está configurado.")
    if hasattr(repository, "initialize"):
        await repository.initialize()
    return repository


def valid_range(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ApiException(422, "VALIDATION_ERROR", "El rango temporal es inválido.")
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    if end - start > timedelta(days=7):
        raise ApiException(422, "VALIDATION_ERROR", "El rango máximo permitido es de siete días.")
    return start, end


@router.get("/sensores/resumen", response_model=SensorMonitoringSummary)
async def sensor_summary(request: Request, principal: Annotated[dict[str, object], Depends(current_admin)], sede_id: str | None = None, zona_id: str | None = None):
    return await (await get_monitoring_repository(request)).sensor_summary(client_id=str(principal["client_id"]), site_id=sede_id, zone_id=zona_id)


@router.get("/sensores/por-zona", response_model=list[SensorZoneCoverage])
async def sensor_coverage(request: Request, principal: Annotated[dict[str, object], Depends(current_admin)], sede_id: str | None = None):
    return await (await get_monitoring_repository(request)).zone_coverage(client_id=str(principal["client_id"]), site_id=sede_id)


@router.get("/sensores/{sensor_id}", response_model=SensorMonitoringDetail)
async def sensor_detail(sensor_id: str, request: Request, principal: Annotated[dict[str, object], Depends(current_admin)]):
    return await (await get_monitoring_repository(request)).sensor_detail(client_id=str(principal["client_id"]), sensor_id=sensor_id)


@router.get("/sensores", response_model=SensorMonitoringPage)
async def sensors(request: Request, principal: Annotated[dict[str, object], Depends(current_admin)], sede_id: str | None = None, zona_id: str | None = None, estado_operativo: str | None = None, vigencia: str | None = None, buscar: str | None = Query(default=None, max_length=100), limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    return await (await get_monitoring_repository(request)).sensors(client_id=str(principal["client_id"]), site_id=sede_id, zone_id=zona_id, operational=estado_operativo, freshness=vigencia, search=buscar, limit=limit, offset=offset)


@router.get("/telemetria/resumen", response_model=TelemetrySummary)
async def telemetry_summary(request: Request, principal: Annotated[dict[str, object], Depends(current_admin)], inicio: datetime, fin: datetime, sede_id: str | None = None, zona_id: str | None = None, sensor_id: str | None = None, estado: str | None = None):
    start, end = valid_range(inicio, fin)
    return await (await get_monitoring_repository(request)).telemetry_summary(client_id=str(principal["client_id"]), site_id=sede_id, zone_id=zona_id, sensor_id=sensor_id, state=estado, start=start, end=end)


@router.get("/telemetria", response_model=TelemetryEventPage)
async def telemetry_events(request: Request, principal: Annotated[dict[str, object], Depends(current_admin)], inicio: datetime, fin: datetime, sede_id: str | None = None, zona_id: str | None = None, sensor_id: str | None = None, estado: str | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    start, end = valid_range(inicio, fin)
    return await (await get_monitoring_repository(request)).events(client_id=str(principal["client_id"]), site_id=sede_id, zone_id=zona_id, sensor_id=sensor_id, state=estado, start=start, end=end, limit=limit, offset=offset)
