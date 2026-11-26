"""Async, read-only adapter for the conceptual availability tables.

All columns are reflected from PostgreSQL. The adapter performs no DDL and
fails closed when the live schema does not expose the observation timestamp
required to distinguish stale spaces from free ones.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager

from sqlalchemy import (
    DateTime,
    MetaData,
    String,
    and_,
    case,
    cast,
    distinct,
    func,
    literal,
    select,
    text,
)
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import ApiException
from app.schemas.availability import (
    OccupancySummary,
    Page,
    ParkingSpotAvailability,
    ParkingStatus,
    SiteAvailability,
    ZoneAvailability,
)
from app.services.availability import count_statuses, effective_status


class AvailabilitySchemaError(RuntimeError):
    """Live schema cannot safely provide availability results."""


class SqlAlchemyAvailabilityRepository:
    TABLES = ("sede", "zona", "plaza_estacionamiento", "sensor")

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        stale_after_seconds: int = 90,
        active_site_statuses: list[str] | None = None,
        active_sensor_statuses: list[str] | None = None,
    ):
        self.engine = engine
        if engine.dialect.name != "postgresql":
            raise AvailabilitySchemaError("La disponibilidad requiere PostgreSQL.")
        self.stale_after_seconds = stale_after_seconds
        self.active_site_statuses = tuple(
            status.lower() for status in (active_site_statuses or ["activo", "active"])
        )
        self.active_sensor_statuses = tuple(
            status.lower()
            for status in (active_sensor_statuses or ["activo", "active", "operativo", "online"])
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
                raise AvailabilitySchemaError(
                    "Faltan tablas: " + ", ".join(sorted(missing_tables))
                )
            required = {
                "sede": {"sede_id", "cliente_id", "nombre_sede", "estado"},
                "zona": {"zona_id", "sede_id", "nombre_zona"},
                "plaza_estacionamiento": {
                    "plaza_id", "zona_id", "estado_actual", "ultima_observacion_at"
                },
                "sensor": {"sensor_id", "plaza_id"},
            }
            missing = [
                f"{table}.{column}"
                for table, columns in required.items()
                for column in columns - set(self.metadata.tables[table].c.keys())
            ]
            if missing:
                raise AvailabilitySchemaError(
                    "Faltan columnas: " + ", ".join(sorted(missing))
                )
            spot = self.metadata.tables["plaza_estacionamiento"]
            timestamp_type = spot.c.ultima_observacion_at.type
            if not isinstance(timestamp_type, DateTime) or not timestamp_type.timezone:
                raise AvailabilitySchemaError(
                    "plaza_estacionamiento.ultima_observacion_at debe ser TIMESTAMPTZ."
                )
            if not ({"codigo_plaza", "numero_plaza"} & set(spot.c.keys())):
                raise AvailabilitySchemaError(
                    "Se requiere codigo_plaza o numero_plaza para el contrato público."
                )
            self.tables = self.metadata.tables

    def _id_value(self, column, raw_id: str):
        try:
            py_type = column.type.python_type
            return py_type(raw_id)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ApiException(422, "VALIDATION_ERROR", "El identificador no es válido.") from exc

    def _active_site_clause(self):
        site = self.tables["sede"]
        return func.lower(cast(site.c.estado, String)).in_(self.active_site_statuses)

    @asynccontextmanager
    async def _snapshot(self):
        """Read a request snapshot consistently across its aggregate queries."""
        await self.initialize()
        async with self.engine.connect() as connection:
            async with connection.begin():
                await connection.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
                yield connection

    def _spot_query(self, *, site_id=None, zone_id=None):
        site = self.tables["sede"]
        zone = self.tables["zona"]
        spot = self.tables["plaza_estacionamiento"]
        sensor = self.tables["sensor"]
        statement = select(
            spot.c.plaza_id.label("plaza_id"),
            spot.c.estado_actual.label("estado_actual"),
            spot.c.ultima_observacion_at.label("ultima_observacion_at"),
            (spot.c.codigo_plaza if "codigo_plaza" in spot.c else spot.c.numero_plaza).label("codigo"),
            sensor.c.sensor_id.label("sensor_id"),
        ).select_from(
            spot.join(zone, spot.c.zona_id == zone.c.zona_id)
            .join(site, zone.c.sede_id == site.c.sede_id)
            .outerjoin(sensor, sensor.c.plaza_id == spot.c.plaza_id)
        )
        if site_id is not None:
            statement = statement.where(site.c.sede_id == site_id)
        if zone_id is not None:
            statement = statement.where(zone.c.zona_id == zone_id)
        statement = statement.order_by(
            (spot.c.codigo_plaza if "codigo_plaza" in spot.c else spot.c.numero_plaza),
            spot.c.plaza_id,
        )
        return statement

    def _availability_rows(self, rows, *, now):
        seen_spots: set[object] = set()
        result = []
        for row in rows:
            data = row._mapping
            if data["plaza_id"] in seen_spots:
                raise AvailabilitySchemaError(
                    "Hay más de un sensor asociado a una plaza; resolver antes de agregar disponibilidad."
                )
            seen_spots.add(data["plaza_id"])
            observed_at = data["ultima_observacion_at"]
            sensor_exists = data["sensor_id"] is not None
            sensor_state = data["sensor_state"]
            sensor_active = (
                str(sensor_state).lower() in self.active_sensor_statuses
                if sensor_exists and sensor_state is not None
                else None
            )
            state = effective_status(
                data["estado_actual"] if sensor_exists else None,
                observed_at,
                now=now,
                stale_after=self.stale_after_seconds,
                sensor_active=sensor_active,
            )
            item = {
                "id": str(data["plaza_id"]),
                "codigo": str(data["codigo"] or data["plaza_id"]),
                "estado": state,
                "actualizado_en": (
                    observed_at.astimezone(timezone.utc) if observed_at is not None else None
                ),
                "sensor_operativo": sensor_active,
            }
            result.append(item)
        return result

    async def _spot_rows(self, connection, *, now, site_id=None, zone_id=None):
        statement = self._spot_query(site_id=site_id, zone_id=zone_id)
        sensor = self.tables["sensor"]
        if "estado_operativo" in sensor.c:
            statement = statement.add_columns(sensor.c.estado_operativo.label("sensor_state"))
        else:
            statement = statement.add_columns(literal(None).label("sensor_state"))
        rows = (await connection.execute(statement)).all()
        return self._availability_rows(rows, now=now)

    async def list_active_sites(self, *, limit: int, offset: int, client_id: str | None = None) -> Page[SiteAvailability]:
        await self.initialize()
        site = self.tables["sede"]
        zone = self.tables["zona"]
        spot = self.tables["plaza_estacionamiento"]
        sensor = self.tables["sensor"]
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=self.stale_after_seconds)
        # This endpoint performs one grouped SELECT for the normal page path,
        # so PostgreSQL already gives the whole response one statement-level
        # snapshot. Avoid the extra SET TRANSACTION round trip used by routes
        # that must coordinate several independent reads.
        async with self.engine.connect() as connection:
            sensor_active = (
                func.lower(cast(sensor.c.estado_operativo, String)).in_(
                    self.active_sensor_statuses
                )
                if "estado_operativo" in sensor.c
                else literal(False)
            )
            sensors_per_spot = (
                select(
                    sensor.c.plaza_id.label("plaza_id"),
                    func.count(sensor.c.sensor_id).label("sensor_count"),
                    func.bool_or(sensor_active).label("sensor_active"),
                )
                .group_by(sensor.c.plaza_id)
                .subquery("sensors_per_spot")
            )
            reported_state = func.lower(func.btrim(cast(spot.c.estado_actual, String)))
            fresh = and_(
                sensors_per_spot.c.sensor_count == 1,
                sensors_per_spot.c.sensor_active.is_(True),
                spot.c.ultima_observacion_at.is_not(None),
                spot.c.ultima_observacion_at <= now,
                spot.c.ultima_observacion_at >= cutoff,
            )
            free_condition = and_(fresh, reported_state == ParkingStatus.FREE.value)
            occupied_condition = and_(fresh, reported_state == ParkingStatus.OCCUPIED.value)
            site_columns = [site.c.sede_id, site.c.nombre_sede]
            if "direccion" in site.c:
                site_columns.append(site.c.direccion)
            clauses = [self._active_site_clause()]
            if client_id is not None:
                clauses.append(site.c.cliente_id == self._id_value(site.c.cliente_id, client_id))
            query = (
                select(
                    *site_columns,
                    func.count().over().label("total_sites"),
                    func.count(distinct(spot.c.plaza_id)).label("capacity"),
                    func.count(
                        distinct(case((free_condition, spot.c.plaza_id)))
                    ).label("free"),
                    func.count(
                        distinct(case((occupied_condition, spot.c.plaza_id)))
                    ).label("occupied"),
                    func.max(spot.c.ultima_observacion_at).label("updated_at"),
                    func.max(func.coalesce(sensors_per_spot.c.sensor_count, 0)).label(
                        "max_sensor_count"
                    ),
                )
                .select_from(
                    site.outerjoin(zone, zone.c.sede_id == site.c.sede_id)
                    .outerjoin(spot, spot.c.zona_id == zone.c.zona_id)
                    .outerjoin(
                        sensors_per_spot,
                        sensors_per_spot.c.plaza_id == spot.c.plaza_id,
                    )
                )
                .where(*clauses)
                .group_by(*site_columns)
                .order_by(site.c.sede_id)
                .limit(limit)
                .offset(offset)
            )
            rows = (await connection.execute(query)).all()
            if rows:
                total = rows[0]._mapping["total_sites"]
            else:
                # A count is needed only for an empty table or an offset past
                # the final page; the common first-page path uses the window.
                total = await connection.scalar(
                    select(func.count())
                    .select_from(site)
                    .where(*clauses)
                )

            items = []
            for row in rows:
                data = row._mapping
                if data["max_sensor_count"] > 1:
                    raise AvailabilitySchemaError(
                        "Hay más de un sensor asociado a una plaza; resolver antes de agregar disponibilidad."
                    )
                capacity = data["capacity"] or 0
                free = data["free"] or 0
                occupied = data["occupied"] or 0
                updated_at = data["updated_at"]
                items.append(
                    SiteAvailability(
                        id=str(data["sede_id"]),
                        nombre=data["nombre_sede"],
                        direccion=data.get("direccion"),
                        capacidad_total=capacity,
                        plazas_libres=free,
                        plazas_ocupadas=occupied,
                        plazas_sin_datos=capacity - free - occupied,
                        actualizado_en=(
                            updated_at.astimezone(timezone.utc)
                            if updated_at is not None
                            else None
                        ),
                    )
                )
        return Page[SiteAvailability](items=items, total=total or 0, limit=limit, offset=offset)

    async def site_zones(self, site_id: str) -> list[ZoneAvailability] | None:
        await self.initialize()
        site = self.tables["sede"]
        zone = self.tables["zona"]
        parsed_id = self._id_value(site.c.sede_id, site_id)
        now = datetime.now(timezone.utc)
        async with self._snapshot() as connection:
            exists = await connection.scalar(select(site.c.sede_id).where(site.c.sede_id == parsed_id))
            if exists is None:
                return None
            rows = (
                await connection.execute(
                    select(zone).where(zone.c.sede_id == parsed_id).order_by(zone.c.zona_id)
                )
            ).all()
            result = []
            for row in rows:
                # ``select(zone)`` exposes the table's columns directly in the
                # RowMapping; the table name is not a guaranteed row key.
                data = row._mapping
                spots = await self._spot_rows(connection, zone_id=data["zona_id"], now=now)
                counts = count_statuses([item["estado"] for item in spots])
                result.append(
                    ZoneAvailability(
                        id=str(data["zona_id"]),
                        nombre=data["nombre_zona"],
                        capacidad_total=counts.capacity,
                        plazas_libres=counts.free,
                        plazas_ocupadas=counts.occupied,
                        plazas_sin_datos=counts.no_data,
                    )
                )
        return result

    async def zone_spots(
        self,
        zone_id: str,
        *,
        state: str | None,
        limit: int,
        offset: int,
    ) -> Page[ParkingSpotAvailability] | None:
        await self.initialize()
        zone = self.tables["zona"]
        parsed_id = self._id_value(zone.c.zona_id, zone_id)
        now = datetime.now(timezone.utc)
        async with self._snapshot() as connection:
            exists = await connection.scalar(select(zone.c.zona_id).where(zone.c.zona_id == parsed_id))
            if exists is None:
                return None
            spots = await self._spot_rows(connection, zone_id=parsed_id, now=now)
            if state is not None:
                spots = [item for item in spots if item["estado"] == ParkingStatus(state)]
            total = len(spots)
            page_items = [ParkingSpotAvailability(**item) for item in spots[offset : offset + limit]]
            return Page[ParkingSpotAvailability](items=page_items, total=total, limit=limit, offset=offset)

    async def site_occupancy(self, site_id: str) -> OccupancySummary | None:
        await self.initialize()
        site = self.tables["sede"]
        parsed_id = self._id_value(site.c.sede_id, site_id)
        now = datetime.now(timezone.utc)
        async with self._snapshot() as connection:
            exists = await connection.scalar(select(site.c.sede_id).where(site.c.sede_id == parsed_id))
            if exists is None:
                return None
            spots = await self._spot_rows(connection, site_id=parsed_id, now=now)
            counts = count_statuses([item["estado"] for item in spots])
            return OccupancySummary(
                sede_id=str(parsed_id),
                capacidad_total=counts.capacity,
                libres=counts.free,
                ocupadas=counts.occupied,
                sin_datos=counts.no_data,
                porcentaje_ocupacion=counts.occupancy_percent,
                actualizado_en=max(
                    (item["actualizado_en"] for item in spots if item["actualizado_en"]),
                    default=None,
                ),
            )
