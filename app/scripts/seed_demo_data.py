"""Insert a small, synthetic and repeatable ParkFlow demo dataset.

This script only upserts rows carrying its reserved ``PF-DEMO`` markers. It
never truncates or deletes existing data. Run it against a disposable/demo DB,
not the production database.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import MetaData, and_, insert, select, update
from sqlalchemy.engine import Connection, Engine

from app.core.config import get_settings
from app.core.database import create_database_engine


TABLE_NAMES = (
    "cliente",
    "sede",
    "zona",
    "plaza_estacionamiento",
    "sensor",
    "telemetria_evento",
    "usuario",
)
DEMO_RUC = "PF-DEMO-0001"
DEMO_ADMIN_EMAIL = "admin.demo@parkflow.invalid"
DEMO_SITES = (
    ("CENTRO", "Sede Demo Centro", "Av. Ejemplo 100", "Lima"),
    ("NORTE", "Sede Demo Norte", "Jr. Muestra 200", "Lima"),
)


def _upsert(
    connection: Connection,
    table,
    *,
    identity: dict[str, object],
    values: dict[str, object],
) -> tuple[int, bool]:
    predicate = and_(*(table.c[name] == value for name, value in identity.items()))
    matches = connection.execute(select(table).where(predicate).limit(2)).mappings().all()
    primary_key = next(iter(table.primary_key.columns))
    if len(matches) > 1:
        raise RuntimeError(
            f"La identidad sintética no es única en {table.name}; no se modificó esa tabla."
        )
    if matches:
        row_id = matches[0][primary_key.name]
        connection.execute(
            update(table).where(primary_key == row_id).values(**values)
        )
        return int(row_id), False

    result = connection.execute(
        insert(table).values(**identity, **values).returning(primary_key)
    )
    return int(result.scalar_one()), True


def seed_demo_data(engine: Engine) -> dict[str, object]:
    """Upsert the synthetic tenant, two sites and a 600-sensor workload."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("El conjunto demo debe cargarse en PostgreSQL.")

    metadata = MetaData()
    metadata.reflect(bind=engine, only=list(TABLE_NAMES))
    missing_tables = set(TABLE_NAMES) - set(metadata.tables)
    if missing_tables:
        raise RuntimeError("Faltan tablas: " + ", ".join(sorted(missing_tables)))
    tables = metadata.tables

    required_columns = {
        "cliente": {"cliente_id", "ruc", "estado_contrato", "fecha_inicio_servicio", "nombre"},
        "sede": {"sede_id", "cliente_id", "nombre_sede", "direccion", "ciudad", "pais", "capacidad_plazas", "estado"},
        "zona": {"zona_id", "sede_id", "nombre_zona", "tipo_zona", "vlan", "capacidad_plazas"},
        "plaza_estacionamiento": {"plaza_id", "zona_id", "codigo_plaza", "numero_plaza", "estado_actual", "fecha_actualizacion", "ultima_observacion_at"},
        "sensor": {"sensor_id", "plaza_id", "mac_address", "serial", "modelo", "estado_operativo", "ultima_transmision", "mqtt_client_id"},
        "telemetria_evento": {"evento_id", "sensor_id", "plaza_id", "estado_reportado", "fecha_hora", "event_uid", "received_at", "observed_at"},
        "usuario": {"usuario_id", "cliente_id", "nombre", "apellido", "correo", "tipo_usuario", "estado", "password_hash"},
    }
    missing_columns = [
        f"{table_name}.{column}"
        for table_name, columns in required_columns.items()
        for column in columns - set(tables[table_name].c.keys())
    ]
    if missing_columns:
        raise RuntimeError("Faltan columnas post-migración: " + ", ".join(sorted(missing_columns)))

    now = datetime.now(timezone.utc)
    naive_now = now.replace(tzinfo=None)
    inserted = {name: 0 for name in TABLE_NAMES}
    event_count = 0
    identifiers: dict[str, object] = {"sites": [], "zones": [], "spots": [], "sensors": []}

    with engine.begin() as connection:
        cliente_id, created = _upsert(
            connection,
            tables["cliente"],
            identity={"ruc": DEMO_RUC},
            values={
                "nombre": "Cliente sintético ParkFlow Demo",
                "estado_contrato": "ACTIVO",
                "fecha_inicio_servicio": now.date(),
            },
        )
        inserted["cliente"] += int(created)

        admin_table = tables["usuario"]
        admin_matches = connection.execute(
            select(admin_table.c.usuario_id)
            .where(admin_table.c.correo == DEMO_ADMIN_EMAIL)
            .limit(2)
        ).all()
        if len(admin_matches) > 1:
            raise RuntimeError("El correo demo no es único; se cancela la carga.")
        admin_values = {
            "nombre": "Demo",
            "apellido": "Administrador",
            "tipo_usuario": "ADMIN",
            "estado": "ACTIVO",
        }
        if admin_matches:
            # Preserve an Argon2id password previously set by the operator.
            admin_id = admin_matches[0][0]
            connection.execute(
                update(admin_table)
                .where(admin_table.c.usuario_id == admin_id)
                .values(cliente_id=cliente_id, **admin_values)
            )
        else:
            admin_id, created = _upsert(
                connection,
                admin_table,
                identity={"correo": DEMO_ADMIN_EMAIL},
                values={"cliente_id": cliente_id, "password_hash": None, **admin_values},
            )
            inserted["usuario"] += int(created)

        for site_code, site_name, address, city in DEMO_SITES:
            site_id, created = _upsert(
                connection,
                tables["sede"],
                identity={"cliente_id": cliente_id, "nombre_sede": site_name},
                values={
                    "direccion": address,
                    "ciudad": city,
                    "pais": "Perú",
                    "capacidad_plazas": 300,
                    "estado": "ACTIVO",
                },
            )
            inserted["sede"] += int(created)
            identifiers["sites"].append({"id": site_id, "codigo": site_code, "nombre": site_name})

            for floor_number in (1, 2):
                zone_name = f"PF-DEMO {site_code} Planta {floor_number}"
                zone_id, created = _upsert(
                    connection,
                    tables["zona"],
                    identity={"sede_id": site_id, "nombre_zona": zone_name},
                    values={
                        "tipo_zona": "SOTANO" if floor_number == 2 else "PLANTA",
                        "vlan": f"DEMO-{site_code}-{floor_number}",
                        "capacidad_plazas": 150,
                    },
                )
                inserted["zona"] += int(created)
                identifiers["zones"].append({"id": zone_id, "site_id": site_id, "nombre": zone_name})

                for spot_number in range(1, 151):
                    code = f"{site_code}-P{floor_number}-{spot_number:02d}"
                    offline = spot_number == 150
                    state = "libre" if offline or spot_number % 3 else "ocupado"
                    spot_id, created = _upsert(
                        connection,
                        tables["plaza_estacionamiento"],
                        identity={"zona_id": zone_id, "codigo_plaza": code},
                        values={
                            "numero_plaza": (floor_number - 1) * 150 + spot_number,
                            "estado_actual": None if offline else state,
                            "fecha_actualizacion": None if offline else naive_now,
                            "ultima_observacion_at": None if offline else now,
                        },
                    )
                    inserted["plaza_estacionamiento"] += int(created)
                    identifiers["spots"].append({"id": spot_id, "zone_id": zone_id, "codigo": code})

                    serial = f"PF-DEMO-{site_code}-P{floor_number}-{spot_number:02d}"
                    sensor_number = len(identifiers["sensors"])
                    mac = (
                        f"02:50:46:{sensor_number >> 16:02X}:"
                        f"{(sensor_number >> 8) & 0xFF:02X}:{sensor_number & 0xFF:02X}"
                    )
                    mqtt_id = f"parkflow-demo-{site_code.lower()}-{floor_number}-{spot_number:02d}"
                    sensor_id, created = _upsert(
                        connection,
                        tables["sensor"],
                        identity={"mac_address": mac},
                        values={
                            "plaza_id": spot_id,
                            "serial": serial,
                            "modelo": "PF-SIM-01",
                            "estado_operativo": "OFFLINE" if offline else "ONLINE",
                            "ultima_transmision": None if offline else naive_now,
                            "mqtt_client_id": mqtt_id,
                        },
                    )
                    inserted["sensor"] += int(created)
                    identifiers["sensors"].append({"id": sensor_id, "plaza_id": spot_id, "mqtt_client_id": mqtt_id})

                    if not offline:
                        event_uid = f"pf-demo-v1-{serial.lower()}"
                        _, created = _upsert(
                            connection,
                            tables["telemetria_evento"],
                            identity={"sensor_id": sensor_id, "event_uid": event_uid},
                            values={
                                "plaza_id": spot_id,
                                "estado_reportado": state,
                                "fecha_hora": naive_now,
                                "observed_at": now,
                                "received_at": now,
                            },
                        )
                        inserted["telemetria_evento"] += int(created)
                        event_count += 1

    return {
        "status": "ok",
        "dataset": "synthetic-demo-v1",
        "inserted": inserted,
        "counts": {
            "sites": len(identifiers["sites"]),
            "zones": len(identifiers["zones"]),
            "spots": len(identifiers["spots"]),
            "sensors": len(identifiers["sensors"]),
            "telemetry_events": event_count,
        },
        "admin_email": DEMO_ADMIN_EMAIL,
        "admin_password_set": False,
        "identifiers": identifiers,
    }


def main() -> int:
    engine = create_database_engine(get_settings().database_url_writer)
    try:
        report = seed_demo_data(engine)
    except Exception as exc:
        print(
            json.dumps(
                {"status": "error", "error_type": type(exc).__name__, "message": str(exc)},
                ensure_ascii=False,
            )
        )
        return 1
    finally:
        engine.dispose()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
