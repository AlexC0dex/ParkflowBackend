"""Strict, reflective PostgreSQL adapter for atomic telemetry persistence.

Legacy fields retain their installed meanings. Explicit ``observed_at`` and
``received_at`` columns provide freshness and ingestion timestamps without
rewriting the legacy naive timestamp.
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, MetaData, String, cast, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.inspection import inspect

from app.repositories.contracts import TelemetryWriteRepository
from app.schemas.telemetry import TelemetryMessage


class TelemetrySchemaError(RuntimeError):
    """The live schema does not satisfy safe telemetry persistence needs."""


class PermanentTelemetryError(ValueError):
    """A validly shaped message contradicts the registered sensor topology."""


class SqlAlchemyTelemetryRepository(TelemetryWriteRepository):
    TABLES = (
        "cliente",
        "sede",
        "zona",
        "plaza_estacionamiento",
        "sensor",
        "telemetria_evento",
    )
    REQUIRED_COLUMNS = {
        "cliente": {"cliente_id"},
        "sede": {"sede_id", "cliente_id"},
        "zona": {"zona_id", "sede_id"},
        "plaza_estacionamiento": {
            "plaza_id", "zona_id", "estado_actual", "ultima_observacion_at"
        },
        "sensor": {"sensor_id", "plaza_id"},
        "telemetria_evento": {
            "evento_id", "sensor_id", "plaza_id", "estado_reportado", "event_uid",
            "observed_at", "received_at"
        },
    }

    def __init__(self, engine: Engine):
        if engine.dialect.name != "postgresql":
            raise TelemetrySchemaError("El worker requiere PostgreSQL para el bloqueo transaccional.")
        self.engine = engine
        inspector = inspect(engine)
        existing = set(inspector.get_table_names())
        missing_tables = set(self.TABLES) - existing
        if missing_tables:
            raise TelemetrySchemaError(f"Faltan tablas requeridas: {', '.join(sorted(missing_tables))}")

        metadata = MetaData()
        metadata.reflect(bind=engine, only=list(self.TABLES))
        self.tables = metadata.tables
        missing = []
        for table_name, required in self.REQUIRED_COLUMNS.items():
            missing.extend(
                f"{table_name}.{column}"
                for column in required - set(self.tables[table_name].c.keys())
            )
        if missing:
            raise TelemetrySchemaError(
                "Faltan columnas necesarias para telemetría: " + ", ".join(sorted(missing))
            )

        for table_name, column_name in (
            ("plaza_estacionamiento", "ultima_observacion_at"),
            ("telemetria_evento", "observed_at"),
            ("telemetria_evento", "received_at"),
        ):
            column_type = self.tables[table_name].c[column_name].type
            if not isinstance(column_type, DateTime) or not column_type.timezone:
                raise TelemetrySchemaError(
                    f"{table_name}.{column_name} debe ser TIMESTAMPTZ para preservar UTC."
                )

        if not self._has_event_uid_unique_index(inspector):
            raise TelemetrySchemaError(
                "Se requiere unicidad de telemetria_evento(sensor_id, event_uid) para idempotencia."
            )

    def _has_event_uid_unique_index(self, inspector) -> bool:
        expected = {"sensor_id", "event_uid"}
        constraints = inspector.get_unique_constraints("telemetria_evento")
        indexes = inspector.get_indexes("telemetria_evento")
        return any(set(item.get("column_names") or ()) == expected for item in constraints) or any(
            bool(item.get("unique")) and set(item.get("column_names") or ()) == expected
            for item in indexes
        )

    def persist_event_idempotently(self, message: TelemetryMessage, *, received_at: datetime) -> bool:
        if received_at.tzinfo is None or received_at.utcoffset() is None:
            raise ValueError("received_at debe incluir zona horaria")
        received_at = received_at.astimezone(timezone.utc)
        try:
            return self._persist(message, received_at)
        except IntegrityError:
            # A concurrent delivery may win the unique-key race; verify the
            # duplicate outside the aborted transaction before acknowledging it.
            sensor_id = self._lookup_sensor_id(message.topic_sensor_id)
            if sensor_id is not None and self._event_exists(sensor_id, message.event_id):
                return False
            raise

    def _lookup_sensor_id(self, topic_sensor_id: str) -> int | str | None:
        sensor = self.tables["sensor"]
        predicate = cast(sensor.c.sensor_id, String) == topic_sensor_id
        for alternate in ("mqtt_client_id", "serial"):
            if alternate in sensor.c:
                predicate = predicate | (sensor.c[alternate] == topic_sensor_id)
        with self.engine.connect() as connection:
            rows = connection.execute(select(sensor.c.sensor_id).where(predicate).limit(2)).all()
        if len(rows) > 1:
            raise PermanentTelemetryError("La identidad del sensor no es única en el esquema.")
        return rows[0][0] if rows else None

    def _event_exists(self, sensor_id: int | str, event_uid: str) -> bool:
        event = self.tables["telemetria_evento"]
        with self.engine.connect() as connection:
            return connection.execute(
                select(event.c.evento_id).where(
                    event.c.sensor_id == sensor_id,
                    event.c.event_uid == event_uid,
                ).limit(1)
            ).first() is not None

    def _persist(self, message: TelemetryMessage, received_at: datetime) -> bool:
        cliente = self.tables["cliente"]
        sede = self.tables["sede"]
        zona = self.tables["zona"]
        plaza = self.tables["plaza_estacionamiento"]
        sensor = self.tables["sensor"]
        event = self.tables["telemetria_evento"]

        sensor_predicate = cast(sensor.c.sensor_id, String) == message.topic_sensor_id
        for alternate in ("mqtt_client_id", "serial"):
            if alternate in sensor.c:
                sensor_predicate = sensor_predicate | (sensor.c[alternate] == message.topic_sensor_id)

        with self.engine.begin() as connection:
            topology = connection.execute(
                select(
                    sensor.c.sensor_id,
                    sensor.c.plaza_id,
                    plaza.c.zona_id,
                    zona.c.sede_id,
                    sede.c.cliente_id,
                )
                .select_from(
                    sensor.join(plaza, sensor.c.plaza_id == plaza.c.plaza_id)
                    .join(zona, plaza.c.zona_id == zona.c.zona_id)
                    .join(sede, zona.c.sede_id == sede.c.sede_id)
                    .join(cliente, sede.c.cliente_id == cliente.c.cliente_id)
                )
                .where(sensor_predicate)
                .limit(2)
            ).all()
            if not topology:
                raise PermanentTelemetryError("El sensor no está registrado.")
            if len(topology) > 1:
                raise PermanentTelemetryError("La identidad del sensor no es única.")
            sensor_id, plaza_id, _, sede_id, cliente_id = topology[0]
            if str(sede_id) != message.topic_sede_id or str(cliente_id) != message.topic_cliente_id:
                raise PermanentTelemetryError("El tópico no corresponde al cliente y sede del sensor.")

            duplicate = connection.execute(
                select(event.c.evento_id).where(
                    event.c.sensor_id == sensor_id,
                    event.c.event_uid == message.event_id,
                ).limit(1)
            ).first()
            if duplicate:
                return False

            spot = connection.execute(
                select(plaza.c.plaza_id, plaza.c.ultima_observacion_at)
                .where(plaza.c.plaza_id == plaza_id)
                .with_for_update()
            ).first()
            if spot is None:
                raise PermanentTelemetryError("La plaza asociada al sensor no existe.")

            event_values = {
                "sensor_id": sensor_id,
                "plaza_id": plaza_id,
                "estado_reportado": message.estado,
                "observed_at": message.observed_at,
                "event_uid": message.event_id,
            }
            event_values["received_at"] = received_at
            connection.execute(event.insert().values(**event_values))

            observed_at = message.observed_at.astimezone(timezone.utc)
            current_observed_at = spot.ultima_observacion_at
            if current_observed_at is None or observed_at > current_observed_at.astimezone(timezone.utc):
                connection.execute(
                    plaza.update()
                    .where(plaza.c.plaza_id == plaza_id)
                    .values(
                        estado_actual=message.estado,
                        ultima_observacion_at=observed_at,
                        updated_at=received_at,
                    )
                )
            return True

