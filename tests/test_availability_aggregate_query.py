import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table
from sqlalchemy.dialects import postgresql

from app.repositories.availability import SqlAlchemyAvailabilityRepository


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    async def execute(self, statement):
        statement.compile(dialect=postgresql.dialect())
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.rows)

    async def scalar(self, statement):
        statement.compile(dialect=postgresql.dialect())
        self.statements.append(statement)
        return 0


class FakeEngine:
    def __init__(self, connection):
        self.connection = connection

    @asynccontextmanager
    async def connect(self):
        yield self.connection


def test_active_sites_uses_one_grouped_read_for_the_requested_page():
    metadata = MetaData()
    site = Table(
        "sede",
        metadata,
        Column("sede_id", Integer, primary_key=True),
        Column("nombre_sede", String),
        Column("direccion", String),
        Column("estado", String),
    )
    zone = Table(
        "zona",
        metadata,
        Column("zona_id", Integer, primary_key=True),
        Column("sede_id", Integer),
    )
    spot = Table(
        "plaza_estacionamiento",
        metadata,
        Column("plaza_id", Integer, primary_key=True),
        Column("zona_id", Integer),
        Column("codigo_plaza", String),
        Column("estado_actual", String),
        Column("ultima_observacion_at", DateTime(timezone=True)),
    )
    sensor = Table(
        "sensor",
        metadata,
        Column("sensor_id", Integer, primary_key=True),
        Column("plaza_id", Integer),
        Column("estado_operativo", String),
    )
    now = datetime.now(timezone.utc)
    result_row = SimpleNamespace(
        _mapping={
            "sede_id": 7,
            "nombre_sede": "Sede demo",
            "direccion": "Dirección demo",
            "total_sites": 1,
            "capacity": 300,
            "free": 200,
            "occupied": 98,
            "updated_at": now,
            "max_sensor_count": 1,
        }
    )
    connection = FakeConnection([result_row])

    repo = object.__new__(SqlAlchemyAvailabilityRepository)
    repo.tables = {
        "sede": site,
        "zona": zone,
        "plaza_estacionamiento": spot,
        "sensor": sensor,
    }
    repo.active_site_statuses = ("activo", "active")
    repo.active_sensor_statuses = ("activo", "active", "online")
    repo.stale_after_seconds = 90
    repo.engine = FakeEngine(connection)

    async def initialize():
        return None

    repo.initialize = initialize

    page = asyncio.run(repo.list_active_sites(limit=50, offset=0))

    assert len(connection.statements) == 1
    assert page.total == 1
    assert page.items[0].capacidad_total == 300
    assert page.items[0].plazas_libres == 200
    assert page.items[0].plazas_ocupadas == 98
    assert page.items[0].plazas_sin_datos == 2


def test_concurrent_first_reads_reflect_schema_only_once():
    class ReflectionConnection:
        def __init__(self):
            self.calls = 0

        async def run_sync(self, callback, **kwargs):
            self.calls += 1
            await asyncio.sleep(0.01)
            callback(None, **kwargs)

    connection = ReflectionConnection()
    engine = FakeEngine(connection)
    engine.dialect = SimpleNamespace(name="postgresql")
    repo = SqlAlchemyAvailabilityRepository(engine)

    def reflect_stub(_connection, *, only):
        assert set(only) == set(repo.TABLES)
        Table("sede", repo.metadata, Column("sede_id", Integer), Column("cliente_id", Integer),
              Column("nombre_sede", String), Column("estado", String))
        Table("zona", repo.metadata, Column("zona_id", Integer),
              Column("sede_id", Integer), Column("nombre_zona", String))
        Table("plaza_estacionamiento", repo.metadata, Column("plaza_id", Integer),
              Column("zona_id", Integer), Column("estado_actual", String),
              Column("ultima_observacion_at", DateTime(timezone=True)),
              Column("codigo_plaza", String))
        Table("sensor", repo.metadata, Column("sensor_id", Integer),
              Column("plaza_id", Integer))

    repo.metadata.reflect = reflect_stub

    async def initialize_concurrently():
        await asyncio.gather(repo.initialize(), repo.initialize())

    asyncio.run(initialize_concurrently())

    assert connection.calls == 1
    assert set(repo.tables) == set(repo.TABLES)
