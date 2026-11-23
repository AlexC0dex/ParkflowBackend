"""Compare either the inspected legacy mapping or MVP target with PostgreSQL."""

import argparse

from sqlalchemy import Date, DateTime, Integer, String, inspect
from sqlalchemy.engine import Engine

from app.core.config import get_settings
from app.core.database import create_database_engine
from app.models.current import CurrentBase
from app.models.proposed import ProposedBase


def _column_kind(column_type):
    if isinstance(column_type, DateTime):
        return ("datetime", column_type.timezone)
    if isinstance(column_type, Date):
        return ("date",)
    if isinstance(column_type, String):
        return ("string", column_type.length)
    if isinstance(column_type, Integer):
        return ("integer",)
    return (column_type.__class__.__name__, str(column_type))


def compatibility_report(engine: Engine, *, target: bool = False) -> str:
    inspector = inspect(engine)
    actual_tables = set(inspector.get_table_names())
    expected_metadata = ProposedBase.metadata if target else CurrentBase.metadata
    expected_tables = set(expected_metadata.tables)
    issues: list[str] = []
    model_name = "objetivo MVP" if target else "esquema instalado"
    lines = [
        f"Esquema inspeccionado: {inspector.default_schema_name}",
        f"Modelo comparado: {model_name}",
    ]

    if expected_tables != actual_tables:
        missing = sorted(expected_tables - actual_tables)
        extra = sorted(actual_tables - expected_tables)
        if missing:
            issues.append(f"Tablas faltantes: {', '.join(missing)}")
        if extra:
            lines.append(f"Tablas adicionales: {', '.join(extra)}")

    for table_name in sorted(expected_tables & actual_tables):
        expected = expected_metadata.tables[table_name]
        actual_columns = {item["name"]: item for item in inspector.get_columns(table_name)}
        expected_columns = set(expected.c.keys())
        if expected_columns != set(actual_columns):
            missing = sorted(expected_columns - set(actual_columns))
            extra = sorted(set(actual_columns) - expected_columns)
            if missing:
                issues.append(f"{table_name}: columnas faltantes {', '.join(missing)}")
            if extra:
                issues.append(f"{table_name}: columnas no mapeadas {', '.join(extra)}")

        for name in expected_columns & set(actual_columns):
            expected_column = expected.c[name]
            actual_column = actual_columns[name]
            if _column_kind(expected_column.type) != _column_kind(actual_column["type"]):
                issues.append(
                    f"{table_name}.{name}: tipo esperado {_column_kind(expected_column.type)}, "
                    f"real {_column_kind(actual_column['type'])}"
                )
            if bool(expected_column.nullable) != bool(actual_column.get("nullable", True)):
                issues.append(f"{table_name}.{name}: nullabilidad distinta")

        expected_pk = set(expected.primary_key.columns.keys())
        actual_pk = set(inspector.get_pk_constraint(table_name).get("constrained_columns") or [])
        if expected_pk != actual_pk:
            issues.append(f"{table_name}: clave primaria distinta (modelo={sorted(expected_pk)}, real={sorted(actual_pk)})")

        expected_fks = {
            (fk.parent.name, fk.column.table.name, fk.column.name)
            for fk in expected.foreign_keys
        }
        actual_fks = {
            (local, fk.get("referred_table"), remote)
            for fk in inspector.get_foreign_keys(table_name)
            for local, remote in zip(
                fk.get("constrained_columns") or [], fk.get("referred_columns") or []
            )
        }
        if expected_fks != actual_fks:
            issues.append(f"{table_name}: relaciones FK distintas")

        expected_unique = {
            tuple(sorted(constraint.columns.keys()))
            for constraint in expected.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        actual_unique = {
            tuple(sorted(item.get("column_names") or []))
            for item in inspector.get_unique_constraints(table_name)
        }
        actual_unique.update(
            tuple(sorted(item.get("column_names") or []))
            for item in inspector.get_indexes(table_name)
            if item.get("unique")
        )
        if expected_unique != actual_unique:
            issues.append(f"{table_name}: restricciones únicas distintas")

        expected_indexes = {
            (index.name, tuple(index.columns.keys()))
            for index in expected.indexes
            if not index.unique
        }
        actual_indexes = {
            (item.get("name"), tuple(item.get("column_names") or ()))
            for item in inspector.get_indexes(table_name)
            if not item.get("unique")
        }
        missing_indexes = expected_indexes - actual_indexes
        if missing_indexes:
            names = ", ".join(sorted(name for name, _ in missing_indexes))
            issues.append(f"{table_name}: faltan índices {names}")

    lines.append("Compatibilidad: " + ("coincide" if not issues else "diferencias encontradas"))
    lines.extend(f"- {issue}" for issue in issues)
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        action="store_true",
        help="Compara contra el modelo esperado después de aplicar las migraciones.",
    )
    args = parser.parse_args()
    engine = create_database_engine(get_settings().database_url_writer)
    try:
        report = compatibility_report(engine, target=args.target)
        print(report, end="")
        return 0 if "Compatibilidad: coincide" in report else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
