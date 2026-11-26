"""Strict reflective async adapter for administrator and tenant queries."""

from datetime import timezone
import asyncio

from sqlalchemy import DateTime as SQLDateTime
from sqlalchemy import MetaData, String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.repositories.availability import AvailabilitySchemaError


class SqlAlchemyAdminRepository:
    TABLES = ("usuario", "sede", "telemetria_evento", "plaza_estacionamiento", "zona")

    def __init__(self, engine: AsyncEngine, *, active_user_statuses: list[str] | None = None):
        self.engine = engine
        self.active_user_statuses = tuple(
            value.lower() for value in (active_user_statuses or ["activo", "active"])
        )
        self.metadata = MetaData()
        self.tables = None
        self._initialize_lock = asyncio.Lock()

    async def initialize(self) -> None:
        if self.tables is not None:
            return
        async with self._initialize_lock:
            if self.tables is not None:
                return
            async with self.engine.connect() as connection:
                await connection.run_sync(self.metadata.reflect, only=list(self.TABLES))
            missing_tables = set(self.TABLES) - set(self.metadata.tables)
            if missing_tables:
                raise AvailabilitySchemaError("Faltan tablas: " + ", ".join(sorted(missing_tables)))
            required = {
                "usuario": {"usuario_id", "cliente_id", "correo", "tipo_usuario", "estado", "password_hash"},
                "sede": {"sede_id", "cliente_id"},
                "plaza_estacionamiento": {"plaza_id", "zona_id"},
                "zona": {"zona_id", "sede_id"},
                "telemetria_evento": {"sensor_id", "plaza_id", "received_at"},
            }
            missing = [
                f"{table}.{column}"
                for table, columns in required.items()
                for column in columns - set(self.metadata.tables[table].c.keys())
            ]
            if missing:
                raise AvailabilitySchemaError("Faltan columnas: " + ", ".join(sorted(missing)))
            received_at_type = self.metadata.tables["telemetria_evento"].c.received_at.type
            if not isinstance(received_at_type, SQLDateTime) or not received_at_type.timezone:
                raise AvailabilitySchemaError("telemetria_evento.received_at debe ser TIMESTAMPTZ.")
            self.tables = self.metadata.tables

    async def get_active_user_by_email(self, email: str) -> dict[str, object] | None:
        await self.initialize()
        user = self.tables["usuario"]
        statement = select(
            user.c.usuario_id,
            user.c.cliente_id,
            user.c.correo,
            user.c.tipo_usuario,
            user.c.password_hash,
        ).where(
            func.lower(cast(user.c.correo, String)) == email.strip().lower(),
            func.lower(cast(user.c.estado, String)).in_(self.active_user_statuses),
        )
        async with self.engine.connect() as connection:
            rows = (await connection.execute(statement.limit(2))).all()
        if not rows:
            return None
        if len(rows) > 1:
            raise AvailabilitySchemaError("El correo corresponde a más de una cuenta activa.")
        row = rows[0]
        data = row._mapping
        return {
            "usuario_id": data["usuario_id"],
            "cliente_id": data["cliente_id"],
            "correo": data["correo"],
            "tipo_usuario": data["tipo_usuario"],
            "password_hash": data["password_hash"],
        }

    async def site_client_id(self, site_id: str) -> str | None:
        await self.initialize()
        site = self.tables["sede"]
        try:
            parsed_id = site.c.sede_id.type.python_type(site_id)
        except (AttributeError, TypeError, ValueError):
            return None
        async with self.engine.connect() as connection:
            client_id = await connection.scalar(
                select(site.c.cliente_id).where(site.c.sede_id == parsed_id)
            )
        return str(client_id) if client_id is not None else None

    async def zone_client_id(self, zone_id: str) -> str | None:
        await self.initialize()
        zone = self.tables["zona"]
        site = self.tables["sede"]
        try:
            parsed_id = zone.c.zona_id.type.python_type(zone_id)
        except (AttributeError, TypeError, ValueError):
            return None
        async with self.engine.connect() as connection:
            client_id = await connection.scalar(
                select(site.c.cliente_id)
                .select_from(zone.join(site, zone.c.sede_id == site.c.sede_id))
                .where(zone.c.zona_id == parsed_id)
            )
        return str(client_id) if client_id is not None else None

    async def count_site_events_since(self, *, site_id: str, since) -> int:
        await self.initialize()
        site = self.tables["sede"]
        zone = self.tables["zona"]
        spot = self.tables["plaza_estacionamiento"]
        event = self.tables["telemetria_evento"]
        try:
            parsed_id = site.c.sede_id.type.python_type(site_id)
        except (AttributeError, TypeError, ValueError):
            return 0
        statement = (
            select(func.count())
            .select_from(
                event.join(spot, event.c.plaza_id == spot.c.plaza_id)
                .join(zone, spot.c.zona_id == zone.c.zona_id)
                .join(site, zone.c.sede_id == site.c.sede_id)
            )
            .where(site.c.sede_id == parsed_id, event.c.received_at >= since.astimezone(timezone.utc))
        )
        async with self.engine.connect() as connection:
            return int(await connection.scalar(statement) or 0)
