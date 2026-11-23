"""SQLAlchemy mapping verified against the live ``parkflow.public`` schema.

This represents the current database only. Proposed MVP extensions remain in
``proposed.py`` until separately migrated and verified.
"""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Sequence, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class CurrentBase(DeclarativeBase):
    """Metadata for the currently installed schema (no create_all usage)."""


class Cliente(CurrentBase):
    __tablename__ = "cliente"

    cliente_id: Mapped[int] = mapped_column(
        Integer, Sequence("cliente_cliente_id_seq"), primary_key=True
    )
    ruc: Mapped[str] = mapped_column(String(20), nullable=False)
    estado_contrato: Mapped[str | None] = mapped_column(String(50))
    fecha_inicio_servicio: Mapped[date | None] = mapped_column(Date)


class Sede(CurrentBase):
    __tablename__ = "sede"

    sede_id: Mapped[int] = mapped_column(Integer, Sequence("sede_sede_id_seq"), primary_key=True)
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("cliente.cliente_id"))
    nombre_sede: Mapped[str] = mapped_column(String(100), nullable=False)
    direccion: Mapped[str | None] = mapped_column(String(200))
    ciudad: Mapped[str | None] = mapped_column(String(100))
    pais: Mapped[str | None] = mapped_column(String(100))
    capacidad_plazas: Mapped[int | None] = mapped_column(Integer)
    estado: Mapped[str | None] = mapped_column(String(20))


class Zona(CurrentBase):
    __tablename__ = "zona"

    zona_id: Mapped[int] = mapped_column(Integer, Sequence("zona_zona_id_seq"), primary_key=True)
    sede_id: Mapped[int | None] = mapped_column(ForeignKey("sede.sede_id"))
    nombre_zona: Mapped[str] = mapped_column(String(100), nullable=False)
    tipo_zona: Mapped[str | None] = mapped_column(String(50))
    vlan: Mapped[str | None] = mapped_column(String(50))
    capacidad_plazas: Mapped[int | None] = mapped_column(Integer)


class PlazaEstacionamiento(CurrentBase):
    __tablename__ = "plaza_estacionamiento"

    plaza_id: Mapped[int] = mapped_column(
        Integer, Sequence("plaza_estacionamiento_plaza_id_seq"), primary_key=True
    )
    zona_id: Mapped[int | None] = mapped_column(ForeignKey("zona.zona_id"))
    codigo_plaza: Mapped[str] = mapped_column(String(50), nullable=False)
    numero_plaza: Mapped[int | None] = mapped_column(Integer)
    estado_actual: Mapped[str | None] = mapped_column(String(50))
    fecha_actualizacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))


class Sensor(CurrentBase):
    __tablename__ = "sensor"

    sensor_id: Mapped[int] = mapped_column(
        Integer, Sequence("sensor_sensor_id_seq"), primary_key=True
    )
    plaza_id: Mapped[int | None] = mapped_column(ForeignKey("plaza_estacionamiento.plaza_id"))
    mac_address: Mapped[str | None] = mapped_column(String(50), unique=True)
    serial: Mapped[str | None] = mapped_column(String(100))
    modelo: Mapped[str | None] = mapped_column(String(100))
    estado_operativo: Mapped[str | None] = mapped_column(String(50))
    ultima_transmision: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))


class TelemetriaEvento(CurrentBase):
    __tablename__ = "telemetria_evento"

    evento_id: Mapped[int] = mapped_column(
        Integer, Sequence("telemetria_evento_evento_id_seq"), primary_key=True
    )
    sensor_id: Mapped[int | None] = mapped_column(ForeignKey("sensor.sensor_id"))
    plaza_id: Mapped[int | None] = mapped_column(ForeignKey("plaza_estacionamiento.plaza_id"))
    estado_reportado: Mapped[str | None] = mapped_column(String(50))
    fecha_hora: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))


class Usuario(CurrentBase):
    __tablename__ = "usuario"

    usuario_id: Mapped[int] = mapped_column(
        Integer, Sequence("usuario_usuario_id_seq"), primary_key=True
    )
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("cliente.cliente_id"))
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    apellido: Mapped[str] = mapped_column(String(100), nullable=False)
    correo: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    tipo_usuario: Mapped[str | None] = mapped_column(String(50))
    estado: Mapped[str | None] = mapped_column(String(20))
