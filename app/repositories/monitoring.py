"""Read-only PostgreSQL queries backing the administrative monitoring API."""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import DateTime, MetaData, String, and_, case, cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import ApiException
from app.repositories.availability import AvailabilitySchemaError
from app.schemas.availability import Page, ParkingStatus
from app.schemas.monitoring import (
    SensorMonitoringDetail,
    SensorMonitoringItem,
    SensorMonitoringPage,
    SensorMonitoringSummary,
    SensorZoneCoverage,
    TelemetryEventItem,
    TelemetryEventPage,
    TelemetryInterval,
    TelemetrySummary,
    TelemetryZoneAggregate,
)


class SqlAlchemyMonitoringRepository:
    """Reflective, tenant-scoped adapter; it never writes or changes the schema."""

    TABLES = ("sede", "zona", "plaza_estacionamiento", "sensor", "telemetria_evento")

    def __init__(self, engine: AsyncEngine, *, stale_after_seconds: int, active_sensor_statuses: list[str]):
        if engine.dialect.name != "postgresql":
            raise AvailabilitySchemaError("El monitoreo requiere PostgreSQL.")
        self.engine = engine
        self.stale_after_seconds = stale_after_seconds
        self.active_sensor_statuses = tuple(status.lower() for status in active_sensor_statuses)
        self.metadata = MetaData()
        self.tables = None
        self.observed_at_column: str | None = None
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
                "sede": {"sede_id", "cliente_id", "nombre_sede"},
                "zona": {"zona_id", "sede_id", "nombre_zona"},
                "plaza_estacionamiento": {"plaza_id", "zona_id", "codigo_plaza", "estado_actual", "ultima_observacion_at"},
                "sensor": {"sensor_id", "plaza_id", "estado_operativo"},
                "telemetria_evento": {"evento_id", "sensor_id", "plaza_id", "estado_reportado", "received_at"},
            }
            missing = [
                f"{table}.{column}" for table, columns in required.items()
                for column in columns - set(self.metadata.tables[table].c.keys())
            ]
            if missing:
                raise AvailabilitySchemaError("Faltan columnas: " + ", ".join(sorted(missing)))
            event_columns = self.metadata.tables["telemetria_evento"].c
            self.observed_at_column = "observed_at" if "observed_at" in event_columns else "fecha_hora" if "fecha_hora" in event_columns else None
            if self.observed_at_column is None:
                raise AvailabilitySchemaError("Falta una marca temporal de observación en telemetria_evento.")
            for table, column in (("plaza_estacionamiento", "ultima_observacion_at"), ("telemetria_evento", self.observed_at_column), ("telemetria_evento", "received_at")):
                column_type = self.metadata.tables[table].c[column].type
                if not isinstance(column_type, DateTime) or not column_type.timezone:
                    raise AvailabilitySchemaError(f"{table}.{column} debe ser TIMESTAMPTZ.")
            self.tables = self.metadata.tables

    def _id_value(self, column, raw_id: str):
        try:
            return column.type.python_type(raw_id)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ApiException(422, "VALIDATION_ERROR", "El identificador no es válido.") from exc

    def _topology(self):
        site = self.tables["sede"]
        zone = self.tables["zona"]
        spot = self.tables["plaza_estacionamiento"]
        sensor = self.tables["sensor"]
        return site, zone, spot, sensor

    def _observed_at(self, event):
        """Return the telemetry observation timestamp used by the deployed schema."""
        if self.observed_at_column is None:
            raise AvailabilitySchemaError("El repositorio de monitoreo no fue inicializado.")
        return event.c[self.observed_at_column]

    async def _validate_scope(self, *, client_id: str, site_id: str | None, zone_id: str | None, sensor_id: str | None) -> tuple[object | None, object | None, object | None]:
        """Fail closed for cross-tenant filters and incompatible hierarchy."""
        await self.initialize()
        site, zone, spot, sensor = self._topology()
        parsed_site = self._id_value(site.c.sede_id, site_id) if site_id is not None else None
        parsed_zone = self._id_value(zone.c.zona_id, zone_id) if zone_id is not None else None
        parsed_sensor = self._id_value(sensor.c.sensor_id, sensor_id) if sensor_id is not None else None
        parsed_client = self._id_value(site.c.cliente_id, client_id)
        async with self.engine.connect() as connection:
            async def owned(statement):
                return await connection.scalar(statement) is not None
            if parsed_site is not None and not await owned(select(site.c.sede_id).where(site.c.sede_id == parsed_site, site.c.cliente_id == parsed_client)):
                raise ApiException(403, "FORBIDDEN_SEDE", "No tiene acceso a esta sede.")
            if parsed_zone is not None:
                zone_owner = select(zone.c.zona_id).select_from(zone.join(site, zone.c.sede_id == site.c.sede_id)).where(zone.c.zona_id == parsed_zone, site.c.cliente_id == parsed_client)
                if not await owned(zone_owner):
                    raise ApiException(403, "FORBIDDEN_ZONA", "No tiene acceso a esta zona.")
                if parsed_site is not None and not await owned(select(zone.c.zona_id).where(zone.c.zona_id == parsed_zone, zone.c.sede_id == parsed_site)):
                    raise ApiException(422, "INCONSISTENT_FILTERS", "La zona no pertenece a la sede seleccionada.")
            if parsed_sensor is not None:
                sensor_owner = select(sensor.c.sensor_id).select_from(sensor.join(spot, sensor.c.plaza_id == spot.c.plaza_id).join(zone, spot.c.zona_id == zone.c.zona_id).join(site, zone.c.sede_id == site.c.sede_id)).where(sensor.c.sensor_id == parsed_sensor, site.c.cliente_id == parsed_client)
                if not await owned(sensor_owner):
                    raise ApiException(403, "FORBIDDEN_SENSOR", "No tiene acceso a este sensor.")
                if parsed_zone is not None and not await owned(select(sensor.c.sensor_id).select_from(sensor.join(spot, sensor.c.plaza_id == spot.c.plaza_id)).where(sensor.c.sensor_id == parsed_sensor, spot.c.zona_id == parsed_zone)):
                    raise ApiException(422, "INCONSISTENT_FILTERS", "El sensor no pertenece a la zona seleccionada.")
        return parsed_site, parsed_zone, parsed_sensor

    def _base_sensor_query(self, *, client_id, site_id=None, zone_id=None, sensor_id=None):
        site, zone, spot, sensor = self._topology()
        return (
            select()
            .select_from(sensor.join(spot, sensor.c.plaza_id == spot.c.plaza_id).join(zone, spot.c.zona_id == zone.c.zona_id).join(site, zone.c.sede_id == site.c.sede_id))
            .where(site.c.cliente_id == self._id_value(site.c.cliente_id, client_id))
            .where(*([site.c.sede_id == site_id] if site_id is not None else []))
            .where(*([zone.c.zona_id == zone_id] if zone_id is not None else []))
            .where(*([sensor.c.sensor_id == sensor_id] if sensor_id is not None else []))
        )

    def _sensor_state_columns(self, now: datetime):
        site, zone, spot, sensor = self._topology()
        event = self.tables["telemetria_evento"]
        observed_at = self._observed_at(event)
        latest = select(
            event.c.sensor_id.label("sensor_id"),
            func.max(observed_at).label("ultima_recepcion_observada"),
            func.max(event.c.received_at).label("ultima_recepcion"),
        ).group_by(event.c.sensor_id).subquery("latest_sensor_event")
        cutoff = now - timedelta(seconds=self.stale_after_seconds)
        fresh = and_(spot.c.ultima_observacion_at.is_not(None), spot.c.ultima_observacion_at <= now, spot.c.ultima_observacion_at >= cutoff)
        telemetry_state = case(
            (spot.c.ultima_observacion_at.is_(None), literal("sin_observaciones")),
            (fresh, literal("vigente")),
            else_=literal("sin_transmision_reciente"),
        ).label("vigencia_telemetria")
        occupancy = case(
            (and_(fresh, func.lower(func.btrim(cast(spot.c.estado_actual, String))) == ParkingStatus.FREE.value), literal(ParkingStatus.FREE.value)),
            (and_(fresh, func.lower(func.btrim(cast(spot.c.estado_actual, String))) == ParkingStatus.OCCUPIED.value), literal(ParkingStatus.OCCUPIED.value)),
            else_=literal(ParkingStatus.NO_DATA.value),
        ).label("estado_ocupacion")
        code_candidates = [column for column in (sensor.c.get("serial"), sensor.c.get("mqtt_client_id"), sensor.c.get("mac_address")) if column is not None]
        sensor_code = func.coalesce(*code_candidates).label("codigo") if code_candidates else literal(None).label("codigo")
        return latest, fresh, telemetry_state, occupancy, sensor_code

    async def sensors(self, *, client_id: str, site_id: str | None, zone_id: str | None, operational: str | None, freshness: str | None, search: str | None, limit: int, offset: int) -> SensorMonitoringPage:
        parsed_site, parsed_zone, _ = await self._validate_scope(client_id=client_id, site_id=site_id, zone_id=zone_id, sensor_id=None)
        now = datetime.now(timezone.utc)
        site, zone, spot, sensor = self._topology()
        latest, _, telemetry_state, occupancy, sensor_code = self._sensor_state_columns(now)
        query = self._base_sensor_query(client_id=client_id, site_id=parsed_site, zone_id=parsed_zone).add_columns(
            sensor.c.sensor_id, sensor_code, sensor.c.get("modelo", literal(None)).label("modelo"), site.c.sede_id, site.c.nombre_sede, zone.c.zona_id, zone.c.nombre_zona, spot.c.plaza_id, spot.c.codigo_plaza, sensor.c.estado_operativo, spot.c.ultima_observacion_at.label("ultima_observacion"), latest.c.ultima_recepcion, telemetry_state, occupancy,
        ).outerjoin(latest, latest.c.sensor_id == sensor.c.sensor_id)
        if operational:
            query = query.where(func.lower(func.btrim(cast(sensor.c.estado_operativo, String))) == operational.strip().lower())
        if freshness:
            if freshness not in {"vigente", "sin_transmision_reciente", "sin_observaciones"}:
                raise ApiException(422, "VALIDATION_ERROR", "La vigencia de telemetría no es válida.")
            query = query.where(telemetry_state == freshness)
        if search and search.strip():
            term = f"%{search.strip().lower()}%"
            query = query.where(func.lower(cast(func.coalesce(sensor_code, literal("")), String)).like(term) | func.lower(cast(spot.c.codigo_plaza, String)).like(term))
        count_query = select(func.count()).select_from(query.order_by(None).subquery())
        query = query.order_by(sensor.c.sensor_id).limit(limit).offset(offset)
        async with self.engine.connect() as connection:
            total = int(await connection.scalar(count_query) or 0)
            rows = (await connection.execute(query)).all()
        items = [SensorMonitoringItem(**{
            "id": str(row.sensor_id), "codigo": row.codigo, "modelo": row.modelo, "sede_id": str(row.sede_id), "sede_nombre": row.nombre_sede, "zona_id": str(row.zona_id), "zona_nombre": row.nombre_zona, "plaza_id": str(row.plaza_id) if row.plaza_id is not None else None, "plaza_codigo": row.codigo_plaza, "estado_operativo": row.estado_operativo, "vigencia_telemetria": row.vigencia_telemetria, "ultima_observacion": row.ultima_observacion, "ultima_recepcion": row.ultima_recepcion, "estado_ocupacion": row.estado_ocupacion,
        }) for row in rows]
        return SensorMonitoringPage(items=items, total=total, limit=limit, offset=offset)

    async def sensor_summary(self, *, client_id: str, site_id: str | None, zone_id: str | None) -> SensorMonitoringSummary:
        parsed_site, parsed_zone, _ = await self._validate_scope(client_id=client_id, site_id=site_id, zone_id=zone_id, sensor_id=None)
        now = datetime.now(timezone.utc)
        _, _, _, sensor = self._topology()
        _, fresh, telemetry_state, _, _ = self._sensor_state_columns(now)
        base = self._base_sensor_query(client_id=client_id, site_id=parsed_site, zone_id=parsed_zone)
        active = func.lower(func.btrim(cast(sensor.c.estado_operativo, String))).in_(self.active_sensor_statuses)
        query = base.add_columns(
            func.count(sensor.c.sensor_id).label("registered"),
            func.count(case((active, sensor.c.sensor_id))).label("operational"),
            func.count(case((and_(sensor.c.estado_operativo.is_not(None), ~active), sensor.c.sensor_id))).label("inactive"),
            func.count(case((fresh, sensor.c.sensor_id))).label("fresh"),
            func.count(case((self.tables["plaza_estacionamiento"].c.ultima_observacion_at.is_(None), sensor.c.sensor_id))).label("no_observations"),
            func.count(case((telemetry_state == "sin_transmision_reciente", sensor.c.sensor_id))).label("stale"),
        )
        async with self.engine.connect() as connection:
            row = (await connection.execute(query)).one()
        registered, operational, inactive, fresh_count, no_observations, stale = (int(value or 0) for value in row)
        return SensorMonitoringSummary(sensores_registrados=registered, sensores_operativos_registrados=operational, sensores_inactivos_registrados=inactive, telemetria_vigente=fresh_count, sin_transmision_reciente=stale, sin_observaciones=no_observations, cobertura_telemetria=round(fresh_count * 100 / registered, 2) if registered else None)

    async def sensor_detail(self, *, client_id: str, sensor_id: str) -> SensorMonitoringDetail:
        _, _, parsed_sensor = await self._validate_scope(client_id=client_id, site_id=None, zone_id=None, sensor_id=sensor_id)
        # Keep the detail query scoped by its identifier instead of exposing an unfiltered page.
        now = datetime.now(timezone.utc)
        site, zone, spot, sensor = self._topology()
        latest, _, telemetry_state, occupancy, sensor_code = self._sensor_state_columns(now)
        query = self._base_sensor_query(client_id=client_id, sensor_id=parsed_sensor).add_columns(sensor.c.sensor_id, sensor_code, sensor.c.get("modelo", literal(None)).label("modelo"), site.c.sede_id, site.c.nombre_sede, zone.c.zona_id, zone.c.nombre_zona, spot.c.plaza_id, spot.c.codigo_plaza, sensor.c.estado_operativo, spot.c.ultima_observacion_at.label("ultima_observacion"), latest.c.ultima_recepcion, telemetry_state, occupancy, sensor.c.get("serial", literal(None)).label("serial")).outerjoin(latest, latest.c.sensor_id == sensor.c.sensor_id)
        async with self.engine.connect() as connection:
            row = (await connection.execute(query)).one_or_none()
        if row is None:
            raise ApiException(404, "SENSOR_NOT_FOUND", "No se encontró el sensor.")
        return SensorMonitoringDetail(id=str(row.sensor_id), codigo=row.codigo, modelo=row.modelo, sede_id=str(row.sede_id), sede_nombre=row.nombre_sede, zona_id=str(row.zona_id), zona_nombre=row.nombre_zona, plaza_id=str(row.plaza_id) if row.plaza_id is not None else None, plaza_codigo=row.codigo_plaza, estado_operativo=row.estado_operativo, vigencia_telemetria=row.vigencia_telemetria, ultima_observacion=row.ultima_observacion, ultima_recepcion=row.ultima_recepcion, estado_ocupacion=row.estado_ocupacion, serial=row.serial)

    async def zone_coverage(self, *, client_id: str, site_id: str | None) -> list[SensorZoneCoverage]:
        parsed_site, _, _ = await self._validate_scope(client_id=client_id, site_id=site_id, zone_id=None, sensor_id=None)
        now = datetime.now(timezone.utc)
        site, zone, _, sensor = self._topology()
        _, fresh, telemetry_state, _, _ = self._sensor_state_columns(now)
        query = self._base_sensor_query(client_id=client_id, site_id=parsed_site).add_columns(site.c.sede_id, site.c.nombre_sede, zone.c.zona_id, zone.c.nombre_zona, func.count(sensor.c.sensor_id).label("registered"), func.count(case((fresh, sensor.c.sensor_id))).label("fresh"), func.count(case((telemetry_state == "sin_transmision_reciente", sensor.c.sensor_id))).label("stale"), func.count(case((telemetry_state == "sin_observaciones", sensor.c.sensor_id))).label("none")).group_by(site.c.sede_id, site.c.nombre_sede, zone.c.zona_id, zone.c.nombre_zona).order_by(site.c.sede_id, zone.c.zona_id)
        async with self.engine.connect() as connection:
            rows = (await connection.execute(query)).all()
        return [SensorZoneCoverage(sede_id=str(row.sede_id), sede_nombre=row.nombre_sede, zona_id=str(row.zona_id), zona_nombre=row.nombre_zona, sensores_registrados=int(row.registered), telemetria_vigente=int(row.fresh), sin_transmision_reciente=int(row.stale), sin_observaciones=int(row.none), cobertura_telemetria=round(int(row.fresh) * 100 / int(row.registered), 2) if row.registered else None) for row in rows]

    async def events(self, *, client_id: str, site_id: str | None, zone_id: str | None, sensor_id: str | None, state: str | None, start: datetime, end: datetime, limit: int, offset: int) -> TelemetryEventPage:
        parsed_site, parsed_zone, parsed_sensor = await self._validate_scope(client_id=client_id, site_id=site_id, zone_id=zone_id, sensor_id=sensor_id)
        site, zone, spot, sensor = self._topology(); event = self.tables["telemetria_evento"]
        code_candidates = [column for column in (sensor.c.get("serial"), sensor.c.get("mqtt_client_id"), sensor.c.get("mac_address")) if column is not None]
        sensor_code = func.coalesce(*code_candidates).label("sensor_codigo") if code_candidates else literal(None).label("sensor_codigo")
        observed_at = self._observed_at(event)
        clauses = [site.c.cliente_id == self._id_value(site.c.cliente_id, client_id), observed_at >= start, observed_at < end]
        if parsed_site is not None: clauses.append(site.c.sede_id == parsed_site)
        if parsed_zone is not None: clauses.append(zone.c.zona_id == parsed_zone)
        if parsed_sensor is not None: clauses.append(sensor.c.sensor_id == parsed_sensor)
        if state:
            if state not in {ParkingStatus.FREE.value, ParkingStatus.OCCUPIED.value}: raise ApiException(422, "VALIDATION_ERROR", "El estado reportado no es válido.")
            clauses.append(func.lower(func.btrim(cast(event.c.estado_reportado, String))) == state)
        base = select().select_from(event.join(sensor, event.c.sensor_id == sensor.c.sensor_id).join(spot, event.c.plaza_id == spot.c.plaza_id).join(zone, spot.c.zona_id == zone.c.zona_id).join(site, zone.c.sede_id == site.c.sede_id)).where(*clauses)
        query = base.add_columns(event.c.evento_id, sensor.c.sensor_id, sensor_code, site.c.sede_id, site.c.nombre_sede, zone.c.zona_id, zone.c.nombre_zona, spot.c.plaza_id, spot.c.codigo_plaza, event.c.estado_reportado, observed_at.label("observed_at"), event.c.received_at).order_by(observed_at.desc(), event.c.evento_id.desc()).limit(limit).offset(offset)
        async with self.engine.connect() as connection:
            total = int(await connection.scalar(select(func.count()).select_from(base.subquery())) or 0); rows = (await connection.execute(query)).all()
        return TelemetryEventPage(items=[TelemetryEventItem(id=str(row.evento_id), sensor_id=str(row.sensor_id), sensor_codigo=row.sensor_codigo, sede_id=str(row.sede_id), sede_nombre=row.nombre_sede, zona_id=str(row.zona_id), zona_nombre=row.nombre_zona, plaza_id=str(row.plaza_id) if row.plaza_id is not None else None, plaza_codigo=row.codigo_plaza, estado_reportado=row.estado_reportado, observado_en=row.observed_at, recibido_en=row.received_at) for row in rows], total=total, limit=limit, offset=offset)

    async def telemetry_summary(self, *, client_id: str, site_id: str | None, zone_id: str | None, sensor_id: str | None, state: str | None, start: datetime, end: datetime) -> TelemetrySummary:
        page = await self.events(client_id=client_id, site_id=site_id, zone_id=zone_id, sensor_id=sensor_id, state=state, start=start, end=end, limit=1, offset=0)
        parsed_site, parsed_zone, parsed_sensor = await self._validate_scope(client_id=client_id, site_id=site_id, zone_id=zone_id, sensor_id=sensor_id)
        site, zone, spot, sensor = self._topology(); event = self.tables["telemetria_evento"]
        observed_at = self._observed_at(event)
        clauses = [site.c.cliente_id == self._id_value(site.c.cliente_id, client_id), observed_at >= start, observed_at < end]
        if parsed_site is not None: clauses.append(site.c.sede_id == parsed_site)
        if parsed_zone is not None: clauses.append(zone.c.zona_id == parsed_zone)
        if parsed_sensor is not None: clauses.append(sensor.c.sensor_id == parsed_sensor)
        if state: clauses.append(func.lower(func.btrim(cast(event.c.estado_reportado, String))) == state)
        source = event.join(sensor, event.c.sensor_id == sensor.c.sensor_id).join(spot, event.c.plaza_id == spot.c.plaza_id).join(zone, spot.c.zona_id == zone.c.zona_id).join(site, zone.c.sede_id == site.c.sede_id)
        duration = end - start; interval = "minute" if duration <= timedelta(hours=3) else "hour" if duration <= timedelta(days=2) else "day"
        bucket = func.date_trunc(interval, observed_at).label("bucket")
        free = func.count(case((func.lower(func.btrim(cast(event.c.estado_reportado, String))) == ParkingStatus.FREE.value, event.c.evento_id))).label("free")
        occupied = func.count(case((func.lower(func.btrim(cast(event.c.estado_reportado, String))) == ParkingStatus.OCCUPIED.value, event.c.evento_id))).label("occupied")
        totals = select(func.count(event.c.evento_id), func.count(func.distinct(event.c.sensor_id)), free, occupied).select_from(source).where(*clauses)
        intervals = select(bucket, func.count(event.c.evento_id).label("events"), free, occupied).select_from(source).where(*clauses).group_by(bucket).order_by(bucket)
        zones = select(site.c.sede_id, site.c.nombre_sede, zone.c.zona_id, zone.c.nombre_zona, func.count(event.c.evento_id).label("events"), free, occupied).select_from(source).where(*clauses).group_by(site.c.sede_id, site.c.nombre_sede, zone.c.zona_id, zone.c.nombre_zona).order_by(site.c.sede_id, zone.c.zona_id)
        async with self.engine.connect() as connection:
            total_row = (await connection.execute(totals)).one(); interval_rows = (await connection.execute(intervals)).all(); zone_rows = (await connection.execute(zones)).all()
        return TelemetrySummary(intervalo=interval, eventos_totales=int(total_row[0] or 0), sensores_distintos=int(total_row[1] or 0), libres=int(total_row[2] or 0), ocupados=int(total_row[3] or 0), por_intervalo=[TelemetryInterval(inicio=row.bucket, eventos=int(row.events), libres=int(row.free), ocupados=int(row.occupied)) for row in interval_rows], por_zona=[TelemetryZoneAggregate(sede_id=str(row.sede_id), sede_nombre=row.nombre_sede, zona_id=str(row.zona_id), zona_nombre=row.nombre_zona, eventos=int(row.events), libres=int(row.free), ocupados=int(row.occupied)) for row in zone_rows])
