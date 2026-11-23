"""SQLAlchemy mapping for the post-migration ParkFlow schema.

Runtime repositories reflect the PostgreSQL schema and fail closed when these
additive fields are absent. This metadata is not used by ``create_all`` or
Alembic autogeneration; migrations remain explicit and reviewable.
"""

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class ProposedBase(DeclarativeBase):
    """Metadata for a proposed schema only; never create_all in production."""


class Cliente(ProposedBase):
    __tablename__ = "cliente"

    cliente_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ruc: Mapped[str] = mapped_column(String(20), nullable=False)
    estado_contrato: Mapped[str | None] = mapped_column(String(50))
    fecha_inicio_servicio: Mapped[date | None] = mapped_column(Date)
    nombre: Mapped[str | None] = mapped_column(String(150))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Sede(ProposedBase):
    __tablename__ = "sede"
    __table_args__ = (
        Index("ix_sede_cliente_id", "cliente_id"),
        CheckConstraint(
            "capacidad_plazas IS NULL OR capacidad_plazas >= 0",
            name="ck_sede_capacidad_nonnegative",
        ),
    )

    sede_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("cliente.cliente_id"))
    nombre_sede: Mapped[str] = mapped_column(String(100), nullable=False)
    direccion: Mapped[str | None] = mapped_column(String(200))
    ciudad: Mapped[str | None] = mapped_column(String(100))
    pais: Mapped[str | None] = mapped_column(String(100))
    capacidad_plazas: Mapped[int | None] = mapped_column(Integer)
    estado: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Zona(ProposedBase):
    __tablename__ = "zona"
    __table_args__ = (
        Index("ix_zona_sede_id", "sede_id"),
        CheckConstraint(
            "capacidad_plazas IS NULL OR capacidad_plazas >= 0",
            name="ck_zona_capacidad_nonnegative",
        ),
    )

    zona_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sede_id: Mapped[int | None] = mapped_column(ForeignKey("sede.sede_id"))
    nombre_zona: Mapped[str] = mapped_column(String(100), nullable=False)
    tipo_zona: Mapped[str | None] = mapped_column(String(50))
    vlan: Mapped[str | None] = mapped_column(String(50))
    capacidad_plazas: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlazaEstacionamiento(ProposedBase):
    __tablename__ = "plaza_estacionamiento"
    __table_args__ = (
        Index("ix_plaza_zona_id", "zona_id"),
        UniqueConstraint("zona_id", "codigo_plaza", name="uq_plaza_zona_codigo"),
        CheckConstraint(
            "estado_actual IS NULL OR lower(btrim(estado_actual)) IN ('libre', 'ocupado')",
            name="ck_plaza_estado_reportado",
        ),
    )

    plaza_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zona_id: Mapped[int | None] = mapped_column(ForeignKey("zona.zona_id"))
    codigo_plaza: Mapped[str] = mapped_column(String(50), nullable=False)
    numero_plaza: Mapped[int | None] = mapped_column(Integer)
    estado_actual: Mapped[str | None] = mapped_column(String(50))
    # Keep existing fecha_actualizacion semantics distinct from observation time.
    fecha_actualizacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    ultima_observacion_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Sensor(ProposedBase):
    __tablename__ = "sensor"
    __table_args__ = (Index("ix_sensor_plaza_id", "plaza_id"),)

    sensor_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plaza_id: Mapped[int | None] = mapped_column(ForeignKey("plaza_estacionamiento.plaza_id"))
    mac_address: Mapped[str | None] = mapped_column(String(50), unique=True)
    serial: Mapped[str | None] = mapped_column(String(100))
    modelo: Mapped[str | None] = mapped_column(String(100))
    estado_operativo: Mapped[str | None] = mapped_column(String(50))
    ultima_transmision: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    mqtt_client_id: Mapped[str | None] = mapped_column(String(150), unique=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TelemetriaEvento(ProposedBase):
    __tablename__ = "telemetria_evento"
    __table_args__ = (
        Index("ix_evento_sensor_observed_at", "sensor_id", "observed_at"),
        Index("ix_evento_plaza_received_at", "plaza_id", "received_at"),
        UniqueConstraint("sensor_id", "event_uid", name="uq_telemetria_sensor_event_uid"),
        CheckConstraint(
            "estado_reportado IS NULL OR lower(btrim(estado_reportado)) IN ('libre', 'ocupado')",
            name="ck_telemetria_estado_reportado",
        ),
    )

    evento_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sensor_id: Mapped[int | None] = mapped_column(ForeignKey("sensor.sensor_id"))
    plaza_id: Mapped[int | None] = mapped_column(ForeignKey("plaza_estacionamiento.plaza_id"))
    estado_reportado: Mapped[str | None] = mapped_column(String(50))
    # Preserve the installed, timezone-naive legacy timestamp. New application
    # code uses the explicit UTC-aware observed_at column below.
    fecha_hora: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    event_uid: Mapped[str | None] = mapped_column(String(150))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Usuario(ProposedBase):
    __tablename__ = "usuario"

    usuario_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("cliente.cliente_id"))
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    apellido: Mapped[str] = mapped_column(String(100), nullable=False)
    correo: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    tipo_usuario: Mapped[str | None] = mapped_column(String(50))
    estado: Mapped[str | None] = mapped_column(String(20))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
