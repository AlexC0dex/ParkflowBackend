"""The schema inspection utility reports metadata without inspecting row data."""

from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine

from app.scripts.inspect_schema import schema_report


def test_schema_report_lists_columns_and_missing_expected_tables():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    metadata = MetaData()
    Table(
        "cliente",
        metadata,
        Column("cliente_id", Integer, primary_key=True),
        Column("ruc", String(20), nullable=False, unique=True),
    )
    Table(
        "sede",
        metadata,
        Column("sede_id", Integer, primary_key=True),
        Column("cliente_id", Integer, ForeignKey("cliente.cliente_id")),
    )
    metadata.create_all(engine)

    report = schema_report(engine)

    assert "`cliente`: presente" in report
    assert "`usuario`: no encontrada" in report
    assert "`cliente_id`" in report
    assert "Claves foráneas: (cliente_id) -> cliente(cliente_id)" in report
    assert "Restricciones únicas:" in report
    engine.dispose()
