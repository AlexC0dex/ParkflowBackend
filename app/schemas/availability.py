"""Stable public contracts for availability reads."""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ParkingStatus(StrEnum):
    FREE = "libre"
    OCCUPIED = "ocupado"
    NO_DATA = "sin_datos"


class PageRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


class UTCModel(BaseModel):
    @field_validator("*", mode="after")
    @classmethod
    def normalize_datetime_fields(cls, value):
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("las fechas deben incluir zona horaria")
            return value.astimezone(timezone.utc)
        return value


class SiteAvailability(UTCModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "id": "1", "nombre": "Sede Centro", "direccion": "Av. Principal 100",
        "capacidad_total": 300, "plazas_libres": 168, "plazas_ocupadas": 126,
        "plazas_sin_datos": 6, "actualizado_en": "2026-11-22T19:00:00Z"
    }]})

    id: str
    nombre: str
    direccion: str | None = None
    capacidad_total: int = Field(ge=0)
    plazas_libres: int = Field(ge=0)
    plazas_ocupadas: int = Field(ge=0)
    plazas_sin_datos: int = Field(ge=0)
    actualizado_en: datetime | None = None


class ZoneAvailability(UTCModel):
    id: str
    nombre: str
    capacidad_total: int = Field(ge=0)
    plazas_libres: int = Field(ge=0)
    plazas_ocupadas: int = Field(ge=0)
    plazas_sin_datos: int = Field(ge=0)


class ParkingSpotAvailability(UTCModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "id": "p-01", "codigo": "S1-001", "estado": "libre",
        "actualizado_en": "2026-11-22T19:00:00Z", "sensor_operativo": True
    }]})

    id: str
    codigo: str
    estado: ParkingStatus
    actualizado_en: datetime | None = None
    sensor_operativo: bool | None = None


class OccupancySummary(UTCModel):
    model_config = ConfigDict(json_schema_extra={"description": (
        "El porcentaje usa ocupadas / (libres + ocupadas) * 100, redondeado a 2 decimales; "
        "es null si no hay plazas con lectura vigente."
    ), "examples": [{
        "sede_id": "1", "capacidad_total": 300, "libres": 168,
        "ocupadas": 126, "sin_datos": 6, "porcentaje_ocupacion": 42.86,
        "actualizado_en": "2026-11-22T19:00:00Z"
    }]})

    sede_id: str
    capacidad_total: int = Field(ge=0)
    libres: int = Field(ge=0)
    ocupadas: int = Field(ge=0)
    sin_datos: int = Field(ge=0)
    porcentaje_ocupacion: float | None = Field(ge=0, le=100)
    actualizado_en: datetime | None = None


class AdminSiteSummary(OccupancySummary):
    eventos_ultimas_24h: int = Field(ge=0)
