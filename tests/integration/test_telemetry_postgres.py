"""PostgreSQL integration coverage isolated to a temporary schema.

Set ``PARKFLOW_TEST_DATABASE_URL`` to a disposable/test PostgreSQL database.
The fixture creates a uniquely named schema, creates its tables, and drops only
that schema during teardown; it never writes to the database's public schema.
"""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import boto3
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from botocore import UNSIGNED
from botocore.config import Config as BotoConfig
from botocore.stub import Stubber
from httpx import ASGITransport, AsyncClient
from sqlalchemy import MetaData, create_engine, func, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app
from app.models.proposed import (
    Cliente,
    PlazaEstacionamiento,
    Sensor,
    Sede,
    TelemetriaEvento,
    Usuario,
    Zona,
)
from app.repositories.admin import SqlAlchemyAdminRepository
from app.repositories.availability import SqlAlchemyAvailabilityRepository
from app.repositories.telemetry import (
    PermanentTelemetryError,
    SqlAlchemyTelemetryRepository,
)
from app.schemas.telemetry import TelemetryMessage
from app.worker.consumer import SQSWorker


@pytest.fixture
def telemetry_postgres_engine():
    database_url = os.getenv("PARKFLOW_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Define PARKFLOW_TEST_DATABASE_URL para habilitar integración PostgreSQL.")

    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("PARKFLOW_TEST_DATABASE_URL debe apuntar a PostgreSQL.")

    schema_name = f"pf_test_{uuid.uuid4().hex}"
    admin_engine = create_engine(database_url, pool_pre_ping=True)
    schema_engine = None
    schema_created = False
    try:
        try:
            with admin_engine.begin() as connection:
                connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
        except SQLAlchemyError as exc:
            admin_engine.dispose()
            pytest.fail(
                "No se pudo preparar el esquema PostgreSQL aislado "
                f"({type(exc.orig).__name__}); revisa la conectividad y los permisos.",
                pytrace=False,
            )
        schema_created = True

        schema_engine = create_engine(
            database_url,
            pool_pre_ping=True,
            connect_args={"options": f"-csearch_path={schema_name}"},
        )
        from app.models.proposed import ProposedBase

        ProposedBase.metadata.create_all(schema_engine)
        yield schema_engine
    finally:
        if schema_engine is not None:
            schema_engine.dispose()
        try:
            if schema_created:
                with admin_engine.begin() as connection:
                    connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            admin_engine.dispose()


@pytest.fixture
def telemetry_topology(telemetry_postgres_engine):
    with Session(telemetry_postgres_engine) as session, session.begin():
        client = Cliente(
            ruc=f"TEST-{uuid.uuid4().hex[:12]}",
            estado_contrato="ACTIVO",
            nombre="Cliente integración",
        )
        session.add(client)
        session.flush()

        site = Sede(
            cliente_id=client.cliente_id,
            nombre_sede="Sede integración",
            estado="ACTIVO",
            capacidad_plazas=1,
        )
        session.add(site)
        session.flush()

        zone = Zona(sede_id=site.sede_id, nombre_zona="Zona integración", capacidad_plazas=1)
        session.add(zone)
        session.flush()

        spot = PlazaEstacionamiento(
            zona_id=zone.zona_id,
            codigo_plaza="IT-001",
            estado_actual="libre",
            ultima_observacion_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        session.add(spot)
        session.flush()

        sensor = Sensor(
            plaza_id=spot.plaza_id,
            mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
            serial=f"IT-{uuid.uuid4().hex[:12]}",
            mqtt_client_id=f"it-{uuid.uuid4().hex}",
            estado_operativo="ONLINE",
        )
        session.add(sensor)
        session.flush()
        topology = {
            "client_id": client.cliente_id,
            "site_id": site.sede_id,
            "spot_id": spot.plaza_id,
            "sensor_id": sensor.sensor_id,
        }
    return topology


def telemetry_message(topology, *, event_id, state, observed_at, site_id=None, sensor_id=None):
    resolved_sensor_id = str(sensor_id if sensor_id is not None else topology["sensor_id"])
    return TelemetryMessage.model_validate(
        {
            "event_id": event_id,
            "sensor_id": resolved_sensor_id,
            "estado": state,
            "observed_at": observed_at,
            "topic_cliente_id": str(topology["client_id"]),
            "topic_sede_id": str(site_id if site_id is not None else topology["site_id"]),
            "topic_sensor_id": resolved_sensor_id,
        }
    )


def test_sqs_worker_persists_event_and_public_api_reflects_occupancy(
    telemetry_postgres_engine, telemetry_topology
):
    """Exercise the Boto3 boundary, SQL commit, and public read in one flow."""
    observed_at = datetime.now(timezone.utc)
    event = telemetry_message(
        telemetry_topology,
        event_id="it-worker-api-1",
        state="ocupado",
        observed_at=observed_at,
    )
    queue_url = "https://sqs.us-east-1.amazonaws.com/123/parkflow-test"
    sqs = boto3.client(
        "sqs", region_name="us-east-1", config=BotoConfig(signature_version=UNSIGNED)
    )
    worker = SQSWorker(
        sqs_client=sqs,
        queue_url=queue_url,
        repository=SqlAlchemyTelemetryRepository(telemetry_postgres_engine),
    )
    message = {"Body": json.dumps(event.model_dump(mode="json")), "ReceiptHandle": "it-receipt"}
    with Stubber(sqs) as stubber:
        stubber.add_response(
            "receive_message",
            {"Messages": [message]},
            {
                "QueueUrl": queue_url,
                "MaxNumberOfMessages": 10,
                "WaitTimeSeconds": 20,
                "VisibilityTimeout": 60,
                "MessageSystemAttributeNames": ["ApproximateReceiveCount"],
            },
        )
        stubber.add_response(
            "delete_message", {}, {"QueueUrl": queue_url, "ReceiptHandle": "it-receipt"}
        )
        assert worker.run_once() == 1
        stubber.assert_no_pending_responses()

    with telemetry_postgres_engine.connect() as connection:
        schema_name = connection.scalar(text("SELECT current_schema()"))
        count = connection.scalar(
            select(func.count()).select_from(TelemetriaEvento).where(
                TelemetriaEvento.sensor_id == telemetry_topology["sensor_id"],
                TelemetriaEvento.event_uid == "it-worker-api-1",
            )
        )
        zone_id = connection.scalar(
            select(PlazaEstacionamiento.zona_id).where(
                PlazaEstacionamiento.plaza_id == telemetry_topology["spot_id"]
            )
        )
    assert count == 1

    schema_url = telemetry_postgres_engine.url.update_query_dict(
        {"options": f"-csearch_path={schema_name}"}
    )
    app = create_app(settings=Settings(database_url_writer=schema_url.render_as_string(hide_password=False)))

    async def read_public_api():
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                spots = await client.get(f"/api/v1/zonas/{zone_id}/plazas")
                occupancy = await client.get(
                    f"/api/v1/sedes/{telemetry_topology['site_id']}/ocupacion"
                )
                return spots, occupancy
        finally:
            if app.state.database_engines is not None:
                app.state.database_engines.dispose()
            await app.state.async_database_engines.dispose()

    spots, occupancy = asyncio.run(read_public_api())
    assert spots.status_code == occupancy.status_code == 200
    assert spots.json()["items"][0]["estado"] == "ocupado"
    assert occupancy.json()["ocupadas"] == 1
    assert occupancy.json()["libres"] == occupancy.json()["sin_datos"] == 0


def test_telemetry_is_atomic_idempotent_and_updates_current_state(
    telemetry_postgres_engine, telemetry_topology
):
    repository = SqlAlchemyTelemetryRepository(telemetry_postgres_engine)
    now = datetime.now(timezone.utc)
    event = telemetry_message(
        telemetry_topology,
        event_id="it-event-atomic-1",
        state="ocupado",
        observed_at=now,
    )

    assert repository.persist_event_idempotently(event, received_at=now) is True
    assert repository.persist_event_idempotently(event, received_at=now) is False

    metadata = MetaData()
    metadata.reflect(bind=telemetry_postgres_engine, only=["plaza_estacionamiento", "telemetria_evento"])
    spot = metadata.tables["plaza_estacionamiento"]
    event_table = metadata.tables["telemetria_evento"]
    with telemetry_postgres_engine.connect() as connection:
        row = connection.execute(
            select(spot.c.estado_actual, spot.c.ultima_observacion_at).where(
                spot.c.plaza_id == telemetry_topology["spot_id"]
            )
        ).one()
        count = connection.scalar(
            select(func.count()).select_from(event_table).where(
                event_table.c.sensor_id == telemetry_topology["sensor_id"],
                event_table.c.event_uid == "it-event-atomic-1",
            )
        )
    assert row.estado_actual == "ocupado"
    assert row.ultima_observacion_at == now
    assert count == 1


def test_concurrent_duplicate_telemetry_commits_only_one_event(
    telemetry_postgres_engine, telemetry_topology
):
    repository = SqlAlchemyTelemetryRepository(telemetry_postgres_engine)
    now = datetime.now(timezone.utc)
    event = telemetry_message(
        telemetry_topology,
        event_id="it-event-concurrent-1",
        state="ocupado",
        observed_at=now,
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(
                lambda _: repository.persist_event_idempotently(event, received_at=now),
                range(2),
            )
        )

    assert sorted(outcomes) == [False, True]
    metadata = MetaData()
    metadata.reflect(bind=telemetry_postgres_engine, only=["telemetria_evento"])
    event_table = metadata.tables["telemetria_evento"]
    with telemetry_postgres_engine.connect() as connection:
        count = connection.scalar(
            select(func.count()).select_from(event_table).where(
                event_table.c.sensor_id == telemetry_topology["sensor_id"],
                event_table.c.event_uid == "it-event-concurrent-1",
            )
        )
    assert count == 1


def test_out_of_order_event_is_recorded_without_replacing_newer_state(
    telemetry_postgres_engine, telemetry_topology
):
    repository = SqlAlchemyTelemetryRepository(telemetry_postgres_engine)
    current_time = datetime.now(timezone.utc)
    recent = telemetry_message(
        telemetry_topology,
        event_id="it-event-recent-1",
        state="ocupado",
        observed_at=current_time,
    )
    old = telemetry_message(
        telemetry_topology,
        event_id="it-event-old-1",
        state="libre",
        observed_at=current_time - timedelta(minutes=2),
    )

    assert repository.persist_event_idempotently(recent, received_at=current_time) is True
    assert repository.persist_event_idempotently(old, received_at=current_time) is True

    metadata = MetaData()
    metadata.reflect(bind=telemetry_postgres_engine, only=["plaza_estacionamiento", "telemetria_evento"])
    spot = metadata.tables["plaza_estacionamiento"]
    event_table = metadata.tables["telemetria_evento"]
    with telemetry_postgres_engine.connect() as connection:
        row = connection.execute(
            select(spot.c.estado_actual, spot.c.ultima_observacion_at).where(
                spot.c.plaza_id == telemetry_topology["spot_id"]
            )
        ).one()
        count = connection.scalar(
            select(func.count()).select_from(event_table).where(
                event_table.c.sensor_id == telemetry_topology["sensor_id"]
            )
        )
    assert row.estado_actual == "ocupado"
    assert row.ultima_observacion_at == current_time
    assert count == 2


def test_topic_site_mismatch_rolls_back_without_recording_event(
    telemetry_postgres_engine, telemetry_topology
):
    repository = SqlAlchemyTelemetryRepository(telemetry_postgres_engine)
    now = datetime.now(timezone.utc)
    event = telemetry_message(
        telemetry_topology,
        event_id="it-event-wrong-site-1",
        state="ocupado",
        observed_at=now,
        site_id=telemetry_topology["site_id"] + 1,
    )

    with pytest.raises(PermanentTelemetryError, match="tópico"):
        repository.persist_event_idempotently(event, received_at=now)

    metadata = MetaData()
    metadata.reflect(bind=telemetry_postgres_engine, only=["telemetria_evento"])
    event_table = metadata.tables["telemetria_evento"]
    with telemetry_postgres_engine.connect() as connection:
        count = connection.scalar(
            select(func.count()).select_from(event_table).where(
                event_table.c.event_uid == "it-event-wrong-site-1"
            )
        )
    assert count == 0


def test_postgres_availability_marks_stale_future_and_offline_sensor_as_no_data(
    telemetry_postgres_engine, telemetry_topology
):
    now = datetime.now(timezone.utc)
    with Session(telemetry_postgres_engine) as session, session.begin():
        spot = session.get(PlazaEstacionamiento, telemetry_topology["spot_id"])
        spot.estado_actual = "libre"
        spot.ultima_observacion_at = now - timedelta(seconds=80)

        zone_id = session.get(PlazaEstacionamiento, telemetry_topology["spot_id"]).zona_id
        stale_spot = PlazaEstacionamiento(
            zona_id=zone_id,
            codigo_plaza="IT-STALE",
            estado_actual="libre",
            ultima_observacion_at=now - timedelta(seconds=120),
        )
        future_spot = PlazaEstacionamiento(
            zona_id=zone_id,
            codigo_plaza="IT-FUTURE",
            estado_actual="ocupado",
            ultima_observacion_at=now + timedelta(seconds=30),
        )
        offline_spot = PlazaEstacionamiento(
            zona_id=zone_id,
            codigo_plaza="IT-OFFLINE",
            estado_actual="libre",
            ultima_observacion_at=now - timedelta(seconds=10),
        )
        session.add_all([stale_spot, future_spot, offline_spot])
        session.flush()
        session.add_all(
            [
                Sensor(
                    plaza_id=stale_spot.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="ONLINE",
                ),
                Sensor(
                    plaza_id=future_spot.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="ONLINE",
                ),
                Sensor(
                    plaza_id=offline_spot.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="OFFLINE",
                ),
            ]
        )
        zone_id = stale_spot.zona_id

    with telemetry_postgres_engine.connect() as connection:
        schema_name = connection.scalar(text("SELECT current_schema()"))
    async_url = telemetry_postgres_engine.url.set(drivername="postgresql+psycopg")
    async_engine = create_async_engine(
        async_url,
        connect_args={"options": f"-csearch_path={schema_name}"},
    )

    async def read_zone_spots():
        try:
            repository = SqlAlchemyAvailabilityRepository(async_engine, stale_after_seconds=90)
            return await repository.zone_spots(
                str(zone_id), state=None, limit=10, offset=0
            )
        finally:
            await async_engine.dispose()

    page = asyncio.run(read_zone_spots())
    states = {item.codigo: item.estado.value for item in page.items}
    assert states == {
        "IT-001": "libre",
        "IT-FUTURE": "sin_datos",
        "IT-OFFLINE": "sin_datos",
        "IT-STALE": "sin_datos",
    }


def test_postgres_availability_queries_return_consistent_site_zone_and_spot_counts(
    telemetry_postgres_engine, telemetry_topology
):
    now = datetime.now(timezone.utc)
    with Session(telemetry_postgres_engine) as session, session.begin():
        first_spot = session.get(PlazaEstacionamiento, telemetry_topology["spot_id"])
        first_spot.estado_actual = "libre"
        first_spot.ultima_observacion_at = now - timedelta(seconds=5)

        occupied = PlazaEstacionamiento(
            zona_id=first_spot.zona_id,
            codigo_plaza="IT-OCCUPIED",
            estado_actual="ocupado",
            ultima_observacion_at=now - timedelta(seconds=10),
        )
        stale = PlazaEstacionamiento(
            zona_id=first_spot.zona_id,
            codigo_plaza="IT-STALE",
            estado_actual="libre",
            ultima_observacion_at=now - timedelta(seconds=120),
        )
        offline = PlazaEstacionamiento(
            zona_id=first_spot.zona_id,
            codigo_plaza="IT-OFFLINE",
            estado_actual="ocupado",
            ultima_observacion_at=now - timedelta(seconds=10),
        )
        unknown = PlazaEstacionamiento(
            zona_id=first_spot.zona_id,
            codigo_plaza="IT-UNKNOWN",
            estado_actual="libre",
            ultima_observacion_at=now - timedelta(seconds=10),
        )
        session.add_all([occupied, stale, offline, unknown])
        session.flush()
        session.add_all(
            [
                Sensor(
                    plaza_id=occupied.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="ONLINE",
                ),
                Sensor(
                    plaza_id=stale.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="ONLINE",
                ),
                Sensor(
                    plaza_id=offline.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="OFFLINE",
                ),
                Sensor(
                    plaza_id=unknown.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo=None,
                ),
            ]
        )
        zone_id = first_spot.zona_id

    with telemetry_postgres_engine.connect() as connection:
        schema_name = connection.scalar(text("SELECT current_schema()"))
    async_engine = create_async_engine(
        telemetry_postgres_engine.url.set(drivername="postgresql+psycopg"),
        connect_args={"options": f"-csearch_path={schema_name}"},
    )

    async def query_availability():
        try:
            repository = SqlAlchemyAvailabilityRepository(async_engine, stale_after_seconds=90)
            sites = await repository.list_active_sites(limit=50, offset=0)
            zones = await repository.site_zones(str(telemetry_topology["site_id"]))
            all_spots = await repository.zone_spots(
                str(zone_id), state=None, limit=10, offset=0
            )
            no_data_spots = await repository.zone_spots(
                str(zone_id), state="sin_datos", limit=10, offset=0
            )
            occupancy = await repository.site_occupancy(str(telemetry_topology["site_id"]))
            return sites, zones, all_spots, no_data_spots, occupancy
        finally:
            await async_engine.dispose()

    sites, zones, all_spots, no_data_spots, occupancy = asyncio.run(query_availability())
    assert sites.total == 1
    assert sites.items[0].capacidad_total == 5
    assert (sites.items[0].plazas_libres, sites.items[0].plazas_ocupadas) == (1, 1)
    assert sites.items[0].plazas_sin_datos == 3
    assert len(zones) == 1
    assert (
        zones[0].capacidad_total,
        zones[0].plazas_libres,
        zones[0].plazas_ocupadas,
        zones[0].plazas_sin_datos,
    ) == (5, 1, 1, 3)
    assert all_spots.total == 5
    assert [spot.codigo for spot in no_data_spots.items] == ["IT-OFFLINE", "IT-STALE", "IT-UNKNOWN"]
    assert (occupancy.capacidad_total, occupancy.libres, occupancy.ocupadas, occupancy.sin_datos) == (
        5,
        1,
        1,
        3,
    )
    assert occupancy.porcentaje_ocupacion == 50.0

    with Session(telemetry_postgres_engine) as session, session.begin():
        site = session.get(Sede, telemetry_topology["site_id"])
        site.estado = "INACTIVO"

    empty_engine = create_async_engine(
        telemetry_postgres_engine.url.set(drivername="postgresql+psycopg"),
        connect_args={"options": f"-csearch_path={schema_name}"},
    )

    async def read_inactive_sites():
        try:
            repository = SqlAlchemyAvailabilityRepository(empty_engine)
            return await repository.list_active_sites(limit=50, offset=0)
        finally:
            await empty_engine.dispose()

    empty_page = asyncio.run(read_inactive_sites())
    assert empty_page.total == 0
    assert empty_page.items == []


def test_postgres_admin_repository_scopes_user_and_counts_recent_site_events(
    telemetry_postgres_engine, telemetry_topology
):
    now = datetime.now(timezone.utc)
    email = f"admin-{uuid.uuid4().hex}@example.invalid"
    with Session(telemetry_postgres_engine) as session, session.begin():
        client_id = telemetry_topology["client_id"]
        session.add(
            Usuario(
                cliente_id=client_id,
                nombre="Admin",
                apellido="Integración",
                correo=email,
                tipo_usuario="administrador",
                estado="ACTIVO",
                password_hash="$argon2id$test-hash-not-used-by-this-test",
            )
        )
        session.add_all(
            [
                TelemetriaEvento(
                    sensor_id=telemetry_topology["sensor_id"],
                    plaza_id=telemetry_topology["spot_id"],
                    estado_reportado="libre",
                    event_uid=f"it-recent-{uuid.uuid4().hex}",
                    observed_at=now,
                    received_at=now,
                ),
                TelemetriaEvento(
                    sensor_id=telemetry_topology["sensor_id"],
                    plaza_id=telemetry_topology["spot_id"],
                    estado_reportado="ocupado",
                    event_uid=f"it-old-{uuid.uuid4().hex}",
                    observed_at=now - timedelta(hours=25),
                    received_at=now - timedelta(hours=25),
                ),
            ]
        )

    with telemetry_postgres_engine.connect() as connection:
        schema_name = connection.scalar(text("SELECT current_schema()"))
    async_engine = create_async_engine(
        telemetry_postgres_engine.url.set(drivername="postgresql+psycopg"),
        connect_args={"options": f"-csearch_path={schema_name}"},
    )

    async def query_repository():
        try:
            repository = SqlAlchemyAdminRepository(async_engine)
            user = await repository.get_active_user_by_email(email)
            site_client_id = await repository.site_client_id(str(telemetry_topology["site_id"]))
            event_count = await repository.count_site_events_since(
                site_id=str(telemetry_topology["site_id"]),
                since=now - timedelta(hours=24),
            )
            return user, site_client_id, event_count
        finally:
            await async_engine.dispose()

    user, site_client_id, event_count = asyncio.run(query_repository())
    assert user is not None
    assert user["cliente_id"] == telemetry_topology["client_id"]
    assert user["tipo_usuario"] == "administrador"
    assert site_client_id == str(telemetry_topology["client_id"])
    assert event_count == 1


def test_alembic_migrations_build_an_empty_schema_and_audit_triggers(
    telemetry_postgres_engine,
):
    base_url = telemetry_postgres_engine.url
    schema_name = f"pf_migration_{uuid.uuid4().hex}"
    admin_engine = create_engine(base_url, pool_pre_ping=True)
    schema_created = False
    migration_engine = None
    try:
        with admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
        schema_created = True

        schema_url = base_url.update_query_dict(
            {"options": f"-csearch_path={schema_name}"}
        )
        config = Config("alembic.ini")
        config.set_main_option(
            "sqlalchemy.url",
            schema_url.render_as_string(hide_password=False).replace("%", "%%"),
        )
        command.upgrade(config, "head")

        migration_engine = create_engine(schema_url, pool_pre_ping=True)
        inspector = inspect(migration_engine)
        assert set(inspector.get_table_names()) == {
            "alembic_version",
            "cliente",
            "sede",
            "zona",
            "plaza_estacionamiento",
            "sensor",
            "telemetria_evento",
            "usuario",
        }
        with migration_engine.begin() as connection:
            revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
            trigger_count = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_trigger t "
                    "JOIN pg_class c ON c.oid=t.tgrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname=:schema AND t.tgname LIKE 'trg_%_updated_at' "
                    "AND NOT t.tgisinternal"
                ),
                {"schema": schema_name},
            )
            assert revision == "0001_additive_mvp_fields"
            assert trigger_count == 6

            ruc = f"MIG-{uuid.uuid4().hex[:12]}"
            created_at, updated_at = connection.execute(
                text(
                    "INSERT INTO cliente (ruc, nombre) "
                    "VALUES (:ruc, 'Cliente migración') "
                    "RETURNING created_at, updated_at"
                ),
                {"ruc": ruc},
            ).one()
            assert created_at.tzinfo is not None
            assert updated_at.tzinfo is not None

            updated_at = connection.scalar(
                text(
                    "UPDATE cliente SET updated_at='2000-01-01T00:00:00Z' "
                    "WHERE ruc=:ruc RETURNING updated_at"
                ),
                {"ruc": ruc},
            )
            assert updated_at.tzinfo is not None
            assert updated_at.year > 2000

        migration_engine.dispose()
        migration_engine = None
        command.downgrade(config, "0000_legacy_schema")
        migration_engine = create_engine(schema_url, pool_pre_ping=True)
        assert "created_at" not in {
            column["name"] for column in inspect(migration_engine).get_columns("cliente")
        }
        with migration_engine.begin() as connection:
            revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
            trigger_count = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_trigger t "
                    "JOIN pg_class c ON c.oid=t.tgrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname=:schema AND t.tgname LIKE 'trg_%_updated_at' "
                    "AND NOT t.tgisinternal"
                ),
                {"schema": schema_name},
            )
            preserved_rows = connection.scalar(
                text("SELECT count(*) FROM cliente WHERE ruc=:ruc"), {"ruc": ruc}
            )
            assert revision == "0000_legacy_schema"
            assert trigger_count == 0
            assert preserved_rows == 1

        migration_engine.dispose()
        migration_engine = None
        command.upgrade(config, "head")
        migration_engine = create_engine(schema_url, pool_pre_ping=True)
        with migration_engine.begin() as connection:
            revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
            trigger_count = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_trigger t "
                    "JOIN pg_class c ON c.oid=t.tgrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname=:schema AND t.tgname LIKE 'trg_%_updated_at' "
                    "AND NOT t.tgisinternal"
                ),
                {"schema": schema_name},
            )
            preserved_rows = connection.scalar(
                text("SELECT count(*) FROM cliente WHERE ruc=:ruc"), {"ruc": ruc}
            )
            assert revision == "0001_additive_mvp_fields"
            assert trigger_count == 6
            assert preserved_rows == 1
    finally:
        if migration_engine is not None:
            migration_engine.dispose()
        try:
            if schema_created:
                with admin_engine.begin() as connection:
                    connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            admin_engine.dispose()


def test_fastapi_availability_and_admin_contracts_run_against_postgres(
    telemetry_postgres_engine, telemetry_topology
):
    now = datetime.now(timezone.utc)
    admin_email = f"api-admin-{uuid.uuid4().hex}@example.invalid"
    password = "integration-test-password"
    with Session(telemetry_postgres_engine) as session, session.begin():
        free_spot = session.get(PlazaEstacionamiento, telemetry_topology["spot_id"])
        free_spot.estado_actual = "libre"
        free_spot.ultima_observacion_at = now - timedelta(seconds=5)

        occupied_spot = PlazaEstacionamiento(
            zona_id=free_spot.zona_id,
            codigo_plaza="IT-API-OCCUPIED",
            estado_actual="ocupado",
            ultima_observacion_at=now - timedelta(seconds=10),
        )
        stale_spot = PlazaEstacionamiento(
            zona_id=free_spot.zona_id,
            codigo_plaza="IT-API-STALE",
            estado_actual="libre",
            ultima_observacion_at=now - timedelta(seconds=120),
        )
        session.add_all([occupied_spot, stale_spot])
        session.flush()
        session.add_all(
            [
                Sensor(
                    plaza_id=occupied_spot.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="ONLINE",
                ),
                Sensor(
                    plaza_id=stale_spot.plaza_id,
                    mac_address=f"02:54:{uuid.uuid4().hex[:8]}",
                    serial=f"IT-{uuid.uuid4().hex[:12]}",
                    estado_operativo="ONLINE",
                ),
            ]
        )
        session.add(
            Usuario(
                cliente_id=telemetry_topology["client_id"],
                nombre="Admin",
                apellido="API",
                correo=admin_email,
                tipo_usuario="ADMIN",
                estado="ACTIVO",
                password_hash=PasswordHasher().hash(password),
            )
        )
        session.add(
            TelemetriaEvento(
                sensor_id=telemetry_topology["sensor_id"],
                plaza_id=telemetry_topology["spot_id"],
                estado_reportado="libre",
                event_uid=f"it-api-event-{uuid.uuid4().hex}",
                observed_at=now,
                received_at=now,
            )
        )
        zone_id = free_spot.zona_id

    with telemetry_postgres_engine.connect() as connection:
        schema_name = connection.scalar(text("SELECT current_schema()"))
    schema_url = telemetry_postgres_engine.url.update_query_dict(
        {"options": f"-csearch_path={schema_name}"}
    )
    settings = Settings(
        database_url_writer=schema_url.render_as_string(hide_password=False),
        allowed_origins=["http://frontend.example"],
        jwt_secret_key="integration-test-jwt-secret-key-32-bytes-minimum",
        docs_enabled=True,
    )
    app = create_app(settings=settings)

    async def verify_api_contracts():
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                health = await client.get("/health")
                ready = await client.get("/ready")
                sites = await client.get("/api/v1/sedes?limit=10&offset=0")
                zones = await client.get(f"/api/v1/sedes/{telemetry_topology['site_id']}/zonas")
                spots = await client.get(f"/api/v1/zonas/{zone_id}/plazas?limit=10&offset=0")
                no_data = await client.get(
                    f"/api/v1/zonas/{zone_id}/plazas?estado=sin_datos&limit=10&offset=0"
                )
                occupancy = await client.get(
                    f"/api/v1/sedes/{telemetry_topology['site_id']}/ocupacion"
                )
                denied = await client.get(
                    f"/api/v1/admin/sedes/{telemetry_topology['site_id']}/resumen"
                )
                missing_site = await client.get(
                    f"/api/v1/sedes/{telemetry_topology['site_id'] + 1000}/ocupacion"
                )
                invalid_filter = await client.get(
                    f"/api/v1/zonas/{zone_id}/plazas?estado=offline"
                )
                preflight = await client.options(
                    "/api/v1/sedes",
                    headers={
                        "Origin": "http://frontend.example",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                login = await client.post(
                    "/api/v1/auth/login",
                    json={"email": admin_email, "password": password},
                )
                summary = await client.get(
                    f"/api/v1/admin/sedes/{telemetry_topology['site_id']}/resumen",
                    headers={"Authorization": f"Bearer {login.json()['access_token']}"},
                )
                openapi = await client.get("/openapi.json")
                return (
                    health,
                    ready,
                    sites,
                    zones,
                    spots,
                    no_data,
                    occupancy,
                    denied,
                    missing_site,
                    invalid_filter,
                    preflight,
                    login,
                    summary,
                    openapi,
                )
        finally:
            if app.state.database_engines is not None:
                app.state.database_engines.dispose()
            await app.state.async_database_engines.dispose()

    (
        health,
        ready,
        sites,
        zones,
        spots,
        no_data,
        occupancy,
        denied,
        missing_site,
        invalid_filter,
        preflight,
        login,
        summary,
        openapi,
    ) = asyncio.run(verify_api_contracts())
    assert health.status_code == 200
    assert ready.status_code == 200
    assert sites.status_code == zones.status_code == spots.status_code == 200
    assert no_data.status_code == occupancy.status_code == 200
    assert sites.json()["total"] == 1
    site = sites.json()["items"][0]
    assert (site["capacidad_total"], site["plazas_libres"], site["plazas_ocupadas"], site["plazas_sin_datos"]) == (3, 1, 1, 1)
    assert sum(zones.json()[0][key] for key in ("plazas_libres", "plazas_ocupadas", "plazas_sin_datos")) == 3
    assert spots.json()["total"] == 3
    assert [item["codigo"] for item in no_data.json()["items"]] == ["IT-API-STALE"]
    assert "mac_address" not in spots.text and "serial" not in spots.text
    assert occupancy.json()["porcentaje_ocupacion"] == 50.0
    assert denied.status_code == 401
    assert missing_site.status_code == 404
    assert missing_site.json()["error"]["code"] == "SEDE_NOT_FOUND"
    assert invalid_filter.status_code == 422
    assert invalid_filter.json()["error"]["code"] == "VALIDATION_ERROR"
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://frontend.example"
    assert login.status_code == summary.status_code == 200
    assert summary.json()["eventos_ultimas_24h"] == 1
    assert "/api/v1/sedes/{sede_id}/ocupacion" in openapi.json()["paths"]


def test_monitoring_api_uses_postgres_aggregates_and_tenant_scope(
    telemetry_postgres_engine, telemetry_topology
):
    """Phase 6 reads use a real isolated schema, never the worker's input path."""
    now = datetime.now(timezone.utc)
    password = "monitoring-integration-password"
    admin_email = f"monitoring-admin-{uuid.uuid4().hex}@example.invalid"
    operator_email = f"monitoring-operator-{uuid.uuid4().hex}@example.invalid"
    with Session(telemetry_postgres_engine) as session, session.begin():
        own_spot = session.get(PlazaEstacionamiento, telemetry_topology["spot_id"])
        own_spot.estado_actual = "ocupado"
        own_spot.ultima_observacion_at = now - timedelta(seconds=5)
        session.add_all([
            Usuario(cliente_id=telemetry_topology["client_id"], nombre="Monitor", apellido="Admin", correo=admin_email, tipo_usuario="ADMIN", estado="ACTIVO", password_hash=PasswordHasher().hash(password)),
            Usuario(cliente_id=telemetry_topology["client_id"], nombre="Monitor", apellido="Operator", correo=operator_email, tipo_usuario="OPERADOR", estado="ACTIVO", password_hash=PasswordHasher().hash(password)),
            TelemetriaEvento(sensor_id=telemetry_topology["sensor_id"], plaza_id=telemetry_topology["spot_id"], estado_reportado="ocupado", event_uid=f"it-monitoring-{uuid.uuid4().hex}", observed_at=now - timedelta(seconds=5), received_at=now),
        ])
        foreign_client = Cliente(ruc=f"OTHER-{uuid.uuid4().hex[:12]}", estado_contrato="ACTIVO")
        session.add(foreign_client); session.flush()
        foreign_site = Sede(cliente_id=foreign_client.cliente_id, nombre_sede="Ajena", estado="ACTIVO")
        session.add(foreign_site); session.flush()
        foreign_zone = Zona(sede_id=foreign_site.sede_id, nombre_zona="Ajena")
        session.add(foreign_zone); session.flush()
        foreign_spot = PlazaEstacionamiento(zona_id=foreign_zone.zona_id, codigo_plaza="OTHER-1", estado_actual="libre", ultima_observacion_at=now)
        session.add(foreign_spot); session.flush()
        foreign_sensor = Sensor(plaza_id=foreign_spot.plaza_id, mac_address=f"02:55:{uuid.uuid4().hex[:8]}", serial="OTHER-SENSOR", estado_operativo="ONLINE")
        session.add(foreign_sensor); session.flush()
        foreign_sensor_id = foreign_sensor.sensor_id

    with telemetry_postgres_engine.connect() as connection:
        schema_name = connection.scalar(text("SELECT current_schema()"))
    schema_url = telemetry_postgres_engine.url.update_query_dict({"options": f"-csearch_path={schema_name}"})
    app = create_app(settings=Settings(database_url_writer=schema_url.render_as_string(hide_password=False), jwt_secret_key="monitoring-integration-jwt-secret-key-32-bytes", docs_enabled=True))

    async def verify_monitoring():
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                login = await client.post("/api/v1/auth/login", json={"email": admin_email, "password": password})
                operator_login = await client.post("/api/v1/auth/login", json={"email": operator_email, "password": password})
                headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
                operator_headers = {"Authorization": f"Bearer {operator_login.json()['access_token']}"}
                params = {"sede_id": str(telemetry_topology["site_id"]), "inicio": (now - timedelta(minutes=10)).isoformat(), "fin": (now + timedelta(minutes=1)).isoformat()}
                return (
                    login,
                    await client.get("/api/v1/admin/sensores/resumen", params={"sede_id": params["sede_id"]}, headers=headers),
                    await client.get("/api/v1/admin/sensores", params={"sede_id": params["sede_id"], "limit": 1, "offset": 0}, headers=headers),
                    await client.get("/api/v1/admin/sensores/por-zona", params={"sede_id": params["sede_id"]}, headers=headers),
                    await client.get(f"/api/v1/admin/sensores/{telemetry_topology['sensor_id']}", headers=headers),
                    await client.get("/api/v1/admin/telemetria", params=params, headers=headers),
                    await client.get("/api/v1/admin/telemetria/resumen", params=params, headers=headers),
                    await client.get(f"/api/v1/admin/sensores/{foreign_sensor_id}", headers=headers),
                    await client.get("/api/v1/admin/sensores", headers=operator_headers),
                )
        finally:
            await app.state.async_database_engines.dispose()

    login, summary, sensors, coverage, detail, events, aggregates, foreign, denied_operator = asyncio.run(verify_monitoring())
    assert login.status_code == summary.status_code == sensors.status_code == coverage.status_code == detail.status_code == events.status_code == aggregates.status_code == 200
    assert summary.json()["telemetria_vigente"] == 1
    assert summary.json()["cobertura_telemetria"] == 100.0
    assert sensors.json()["items"][0]["vigencia_telemetria"] == "vigente"
    assert detail.json()["ultima_observacion"] is not None
    assert coverage.json()[0]["telemetria_vigente"] == 1
    assert events.json()["total"] == aggregates.json()["eventos_totales"] == 1
    assert aggregates.json()["basado_en"] == "observed_at"
    assert foreign.status_code == denied_operator.status_code == 403
