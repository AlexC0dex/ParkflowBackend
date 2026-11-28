"""HTTP contracts for tenant-scoped administrative monitoring reads.

These schemas deliberately remain separate from ``schemas.telemetry``: the
latter validates messages consumed by the worker, whereas these models are
read-only API responses for administrators.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from app.schemas.availability import Page, ParkingStatus, UTCModel


class TelemetryFreshness(StrEnum):
    FRESH = "vigente"
    STALE = "sin_transmision_reciente"
    NO_OBSERVATIONS = "sin_observaciones"


class SensorMonitoringItem(UTCModel):
    id: str
    codigo: str | None = None
    modelo: str | None = None
    sede_id: str
    sede_nombre: str
    zona_id: str
    zona_nombre: str
    plaza_id: str | None = None
    plaza_codigo: str | None = None
    estado_operativo: str | None = None
    vigencia_telemetria: TelemetryFreshness
    ultima_observacion: datetime | None = None
    ultima_recepcion: datetime | None = None
    estado_ocupacion: ParkingStatus = ParkingStatus.NO_DATA


class SensorMonitoringSummary(UTCModel):
    sensores_registrados: int = Field(ge=0)
    sensores_operativos_registrados: int = Field(ge=0)
    sensores_inactivos_registrados: int = Field(ge=0)
    telemetria_vigente: int = Field(ge=0)
    sin_transmision_reciente: int = Field(ge=0)
    sin_observaciones: int = Field(ge=0)
    cobertura_telemetria: float | None = Field(default=None, ge=0, le=100)


class SensorZoneCoverage(UTCModel):
    sede_id: str
    sede_nombre: str
    zona_id: str
    zona_nombre: str
    sensores_registrados: int = Field(ge=0)
    telemetria_vigente: int = Field(ge=0)
    sin_transmision_reciente: int = Field(ge=0)
    sin_observaciones: int = Field(ge=0)
    cobertura_telemetria: float | None = Field(default=None, ge=0, le=100)


class SensorMonitoringDetail(SensorMonitoringItem):
    serial: str | None = None


class TelemetryEventItem(UTCModel):
    id: str
    sensor_id: str
    sensor_codigo: str | None = None
    sede_id: str
    sede_nombre: str
    zona_id: str
    zona_nombre: str
    plaza_id: str | None = None
    plaza_codigo: str | None = None
    estado_reportado: ParkingStatus
    observado_en: datetime
    recibido_en: datetime | None = None


class TelemetryInterval(UTCModel):
    inicio: datetime
    eventos: int = Field(ge=0)
    libres: int = Field(ge=0)
    ocupados: int = Field(ge=0)


class TelemetryZoneAggregate(UTCModel):
    sede_id: str
    sede_nombre: str
    zona_id: str
    zona_nombre: str
    eventos: int = Field(ge=0)
    libres: int = Field(ge=0)
    ocupados: int = Field(ge=0)


class TelemetrySummary(UTCModel):
    basado_en: str = "observed_at"
    intervalo: str
    eventos_totales: int = Field(ge=0)
    sensores_distintos: int = Field(ge=0)
    libres: int = Field(ge=0)
    ocupados: int = Field(ge=0)
    por_intervalo: list[TelemetryInterval]
    por_zona: list[TelemetryZoneAggregate]


SensorMonitoringPage = Page[SensorMonitoringItem]
TelemetryEventPage = Page[TelemetryEventItem]
