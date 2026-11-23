"""Additive ParkFlow MVP fields, indexes, checks, and audit timestamps.

Existing columns and rows are preserved. Legacy naive timestamps are not
backfilled because their timezone/meaning has not been established. Existing
parking spaces therefore remain ``sin_datos`` until a new valid telemetry
message writes ``ultima_observacion_at``.
"""

from alembic import op
import sqlalchemy as sa


revision = "0001_additive_mvp_fields"
down_revision = "0000_legacy_schema"
branch_labels = None
depends_on = None


AUDIT_TABLES = ("cliente", "sede", "zona", "plaza_estacionamiento", "sensor", "usuario")


def _audit_schema() -> str:
    """Resolve the migration schema while keeping offline SQL generation usable."""
    context = op.get_context()
    if context.as_sql:
        # The documented offline script targets the normal PostgreSQL schema.
        return "public"
    return op.get_bind().execute(sa.text("SELECT current_schema()")).scalar_one()


def upgrade() -> None:
    # Preserve unknown historical creation times as NULL. The trigger below
    # supplies UTC-aware timestamps to new rows and future updates.
    for table_name in AUDIT_TABLES:
        op.add_column(
            table_name,
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.add_column(
            table_name,
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        )

    op.add_column("cliente", sa.Column("nombre", sa.String(length=150), nullable=True))
    op.add_column(
        "plaza_estacionamiento",
        sa.Column("ultima_observacion_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("sensor", sa.Column("mqtt_client_id", sa.String(length=150), nullable=True))
    op.add_column("telemetria_evento", sa.Column("event_uid", sa.String(length=150), nullable=True))
    op.add_column(
        "telemetria_evento",
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Keep legacy ``fecha_hora`` unchanged; its semantics and timezone are
    # unverified. New code uses this explicit, UTC-aware observation field.
    op.add_column(
        "telemetria_evento",
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("usuario", sa.Column("password_hash", sa.String(length=255), nullable=True))

    op.create_unique_constraint("uq_sensor_mqtt_client_id", "sensor", ["mqtt_client_id"])
    op.create_unique_constraint(
        "uq_telemetria_sensor_event_uid", "telemetria_evento", ["sensor_id", "event_uid"]
    )
    op.create_unique_constraint(
        "uq_plaza_zona_codigo", "plaza_estacionamiento", ["zona_id", "codigo_plaza"]
    )

    op.create_check_constraint(
        "ck_sede_capacidad_nonnegative",
        "sede",
        "capacidad_plazas IS NULL OR capacidad_plazas >= 0",
    )
    op.create_check_constraint(
        "ck_zona_capacidad_nonnegative",
        "zona",
        "capacidad_plazas IS NULL OR capacidad_plazas >= 0",
    )
    op.create_check_constraint(
        "ck_plaza_estado_reportado",
        "plaza_estacionamiento",
        "estado_actual IS NULL OR lower(btrim(estado_actual)) IN ('libre', 'ocupado')",
    )
    op.create_check_constraint(
        "ck_telemetria_estado_reportado",
        "telemetria_evento",
        "estado_reportado IS NULL OR lower(btrim(estado_reportado)) IN ('libre', 'ocupado')",
    )

    op.create_index("ix_sede_cliente_id", "sede", ["cliente_id"])
    op.create_index("ix_zona_sede_id", "zona", ["sede_id"])
    op.create_index("ix_plaza_zona_id", "plaza_estacionamiento", ["zona_id"])
    op.create_index("ix_sensor_plaza_id", "sensor", ["plaza_id"])
    op.create_index(
        "ix_evento_sensor_observed_at", "telemetria_evento", ["sensor_id", "observed_at"]
    )
    op.create_index(
        "ix_evento_plaza_received_at", "telemetria_evento", ["plaza_id", "received_at"]
    )

    # Legacy rows retain NULL audit timestamps: their original creation time is
    # unknowable. New rows get timestamps on insert; updates always advance it.
    schema = op.get_context().dialect.identifier_preparer.quote(_audit_schema())
    function = f"{schema}.parkflow_set_updated_at"
    op.execute(
        f"""
        CREATE FUNCTION {function}()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog
        AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                NEW.created_at = COALESCE(NEW.created_at, CURRENT_TIMESTAMP);
                NEW.updated_at = COALESCE(NEW.updated_at, CURRENT_TIMESTAMP);
            ELSE
                NEW.updated_at = CURRENT_TIMESTAMP;
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    for table_name in AUDIT_TABLES:
        table = op.get_context().dialect.identifier_preparer.quote(table_name)
        op.execute(
            f"CREATE TRIGGER trg_{table_name}_updated_at "
            f"BEFORE INSERT OR UPDATE ON {schema}.{table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        )


def downgrade() -> None:
    # Reversal removes only structures introduced by this revision. New values
    # written to the added columns will be discarded, so take a backup first.
    schema = op.get_context().dialect.identifier_preparer.quote(_audit_schema())
    for table_name in reversed(AUDIT_TABLES):
        table = op.get_context().dialect.identifier_preparer.quote(table_name)
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table_name}_updated_at ON {schema}.{table}")
    op.execute(f"DROP FUNCTION IF EXISTS {schema}.parkflow_set_updated_at()")

    op.drop_index("ix_evento_plaza_received_at", table_name="telemetria_evento")
    op.drop_index("ix_evento_sensor_observed_at", table_name="telemetria_evento")
    op.drop_index("ix_sensor_plaza_id", table_name="sensor")
    op.drop_index("ix_plaza_zona_id", table_name="plaza_estacionamiento")
    op.drop_index("ix_zona_sede_id", table_name="zona")
    op.drop_index("ix_sede_cliente_id", table_name="sede")

    op.drop_constraint("ck_telemetria_estado_reportado", "telemetria_evento", type_="check")
    op.drop_constraint("ck_plaza_estado_reportado", "plaza_estacionamiento", type_="check")
    op.drop_constraint("ck_zona_capacidad_nonnegative", "zona", type_="check")
    op.drop_constraint("ck_sede_capacidad_nonnegative", "sede", type_="check")

    op.drop_constraint("uq_plaza_zona_codigo", "plaza_estacionamiento", type_="unique")
    op.drop_constraint("uq_telemetria_sensor_event_uid", "telemetria_evento", type_="unique")
    op.drop_constraint("uq_sensor_mqtt_client_id", "sensor", type_="unique")

    op.drop_column("usuario", "password_hash")
    op.drop_column("telemetria_evento", "observed_at")
    op.drop_column("telemetria_evento", "received_at")
    op.drop_column("telemetria_evento", "event_uid")
    op.drop_column("sensor", "mqtt_client_id")
    op.drop_column("plaza_estacionamiento", "ultima_observacion_at")
    op.drop_column("cliente", "nombre")
    for table_name in reversed(AUDIT_TABLES):
        op.drop_column(table_name, "updated_at")
        op.drop_column(table_name, "created_at")
