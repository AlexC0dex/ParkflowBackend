"""Print PostgreSQL schema metadata without reading or changing table rows."""

from collections.abc import Iterable

from sqlalchemy import Engine, inspect
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.database import create_database_engine

EXPECTED_TABLES = (
    "cliente",
    "sede",
    "zona",
    "plaza_estacionamiento",
    "sensor",
    "telemetria_evento",
    "usuario",
)


def _format_items(items: Iterable[str]) -> str:
    values = sorted(items)
    return ", ".join(values) if values else "ninguno"


def schema_report(engine: Engine) -> str:
    """Render tables, columns, keys, checks and indexes from SQL metadata."""
    inspector = inspect(engine)
    actual_tables = set(inspector.get_table_names())
    lines = ["# Inspección de esquema ParkFlow", "", f"Esquema consultado: `{inspector.default_schema_name}`", ""]
    missing = [name for name in EXPECTED_TABLES if name not in actual_tables]
    lines.append("## Tablas esperadas")
    lines.extend(f"- `{name}`: {'presente' if name in actual_tables else 'no encontrada'}" for name in EXPECTED_TABLES)
    if missing:
        lines.append("")
        lines.append("Tablas conceptuales no encontradas en el esquema inspeccionado: " + _format_items(missing) + ".")

    for table_name in sorted(actual_tables):
        lines.extend(["", f"## `{table_name}`", "", "### Columnas", ""])
        lines.extend([
            "| Columna | Tipo | Nula | PK | Default / identidad |",
            "| --- | --- | --- | --- | --- |",
        ])
        pk_columns = set(inspector.get_pk_constraint(table_name).get("constrained_columns") or [])
        for column in inspector.get_columns(table_name):
            name = column["name"]
            identity = column.get("identity")
            default = column.get("default")
            generation = (
                f"IDENTITY {identity.get('always', False)}"
                if identity
                else str(default) if default is not None else "—"
            )
            lines.append(
                f"| `{name}` | `{column['type']}` | "
                f"{'sí' if column.get('nullable', True) else 'no'} | "
                f"{'sí' if name in pk_columns else 'no'} | `{generation}` |"
            )

        fk_items = []
        for fk in inspector.get_foreign_keys(table_name):
            local = ", ".join(fk.get("constrained_columns") or [])
            remote = ", ".join(fk.get("referred_columns") or [])
            fk_items.append(
                f"({local}) -> {fk.get('referred_table')}({remote})"
            )
        unique_items = []
        for item in inspector.get_unique_constraints(table_name):
            name = item.get("name") or "(sin nombre)"
            columns = ", ".join(item.get("column_names") or [])
            unique_items.append(f"{name} ({columns})")
        check_items = [
            item.get("name") or item.get("sqltext") or "(CHECK sin nombre)"
            for item in inspector.get_check_constraints(table_name)
        ]
        index_items = []
        for item in inspector.get_indexes(table_name):
            name = item.get("name") or "(sin nombre)"
            columns = ", ".join(item.get("column_names") or [])
            index_items.append(f"{name} ({columns})")
        lines.extend(
            [
                "",
                "### Restricciones e índices",
                "",
                f"- Claves foráneas: {_format_items(fk_items)}",
                f"- Restricciones únicas: {_format_items(unique_items)}",
                f"- CHECK: {_format_items(check_items)}",
                f"- Índices: {_format_items(index_items)}",
            ]
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    settings = get_settings()
    engine = create_database_engine(settings.database_url_writer)
    try:
        print(schema_report(engine), end="")
    except SQLAlchemyError:
        print(
            "No se pudo inspeccionar PostgreSQL mediante DATABASE_URL_WRITER. "
            "Verifica que el servicio esté activo y que la URL sea válida."
        )
        return 2
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
