"""Baseline for a new ParkFlow database; existing installs must be stamped.

This revision records the seven-table schema inspected in ``parkflow.public``.
For an existing database, do not run this revision against populated tables:
verify the schema and use ``alembic stamp 0000_legacy_schema`` to adopt it.
"""

from alembic import op
import sqlalchemy as sa


revision = "0000_legacy_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cliente",
        sa.Column("cliente_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ruc", sa.String(length=20), nullable=False),
        sa.Column("estado_contrato", sa.String(length=50), nullable=True),
        sa.Column("fecha_inicio_servicio", sa.Date(), nullable=True),
        sa.PrimaryKeyConstraint("cliente_id"),
    )
    op.create_table(
        "sede",
        sa.Column("sede_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("cliente_id", sa.Integer(), nullable=True),
        sa.Column("nombre_sede", sa.String(length=100), nullable=False),
        sa.Column("direccion", sa.String(length=200), nullable=True),
        sa.Column("ciudad", sa.String(length=100), nullable=True),
        sa.Column("pais", sa.String(length=100), nullable=True),
        sa.Column("capacidad_plazas", sa.Integer(), nullable=True),
        sa.Column("estado", sa.String(length=20), nullable=True),
        sa.ForeignKeyConstraint(["cliente_id"], ["cliente.cliente_id"]),
        sa.PrimaryKeyConstraint("sede_id"),
    )
    op.create_table(
        "zona",
        sa.Column("zona_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("sede_id", sa.Integer(), nullable=True),
        sa.Column("nombre_zona", sa.String(length=100), nullable=False),
        sa.Column("tipo_zona", sa.String(length=50), nullable=True),
        sa.Column("vlan", sa.String(length=50), nullable=True),
        sa.Column("capacidad_plazas", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["sede_id"], ["sede.sede_id"]),
        sa.PrimaryKeyConstraint("zona_id"),
    )
    op.create_table(
        "plaza_estacionamiento",
        sa.Column("plaza_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("zona_id", sa.Integer(), nullable=True),
        sa.Column("codigo_plaza", sa.String(length=50), nullable=False),
        sa.Column("numero_plaza", sa.Integer(), nullable=True),
        sa.Column("estado_actual", sa.String(length=50), nullable=True),
        sa.Column("fecha_actualizacion", sa.DateTime(timezone=False), nullable=True),
        sa.ForeignKeyConstraint(["zona_id"], ["zona.zona_id"]),
        sa.PrimaryKeyConstraint("plaza_id"),
    )
    op.create_table(
        "sensor",
        sa.Column("sensor_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("plaza_id", sa.Integer(), nullable=True),
        sa.Column("mac_address", sa.String(length=50), nullable=True),
        sa.Column("serial", sa.String(length=100), nullable=True),
        sa.Column("modelo", sa.String(length=100), nullable=True),
        sa.Column("estado_operativo", sa.String(length=50), nullable=True),
        sa.Column("ultima_transmision", sa.DateTime(timezone=False), nullable=True),
        sa.ForeignKeyConstraint(["plaza_id"], ["plaza_estacionamiento.plaza_id"]),
        sa.PrimaryKeyConstraint("sensor_id"),
        sa.UniqueConstraint("mac_address", name="sensor_mac_address_key"),
    )
    op.create_table(
        "telemetria_evento",
        sa.Column("evento_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("sensor_id", sa.Integer(), nullable=True),
        sa.Column("plaza_id", sa.Integer(), nullable=True),
        sa.Column("estado_reportado", sa.String(length=50), nullable=True),
        sa.Column("fecha_hora", sa.DateTime(timezone=False), nullable=True),
        sa.ForeignKeyConstraint(["plaza_id"], ["plaza_estacionamiento.plaza_id"]),
        sa.ForeignKeyConstraint(["sensor_id"], ["sensor.sensor_id"]),
        sa.PrimaryKeyConstraint("evento_id"),
    )
    op.create_table(
        "usuario",
        sa.Column("usuario_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("cliente_id", sa.Integer(), nullable=True),
        sa.Column("nombre", sa.String(length=100), nullable=False),
        sa.Column("apellido", sa.String(length=100), nullable=False),
        sa.Column("correo", sa.String(length=150), nullable=False),
        sa.Column("tipo_usuario", sa.String(length=50), nullable=True),
        sa.Column("estado", sa.String(length=20), nullable=True),
        sa.ForeignKeyConstraint(["cliente_id"], ["cliente.cliente_id"]),
        sa.PrimaryKeyConstraint("usuario_id"),
        sa.UniqueConstraint("correo", name="usuario_correo_key"),
    )


def downgrade() -> None:
    # Only use on a disposable database created from this baseline. Existing
    # installs adopted with ``stamp`` must never be downgraded through it.
    for table_name in (
        "usuario",
        "telemetria_evento",
        "sensor",
        "plaza_estacionamiento",
        "zona",
        "sede",
        "cliente",
    ):
        op.drop_table(table_name)
