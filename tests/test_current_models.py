from sqlalchemy import DateTime

from app.models.current import CurrentBase


def test_current_model_matches_all_live_conceptual_tables():
    assert set(CurrentBase.metadata.tables) == {
        "cliente",
        "sede",
        "zona",
        "plaza_estacionamiento",
        "sensor",
        "telemetria_evento",
        "usuario",
    }
    assert "password_hash" not in CurrentBase.metadata.tables["usuario"].c
    assert "event_uid" not in CurrentBase.metadata.tables["telemetria_evento"].c
    assert "ultima_observacion_at" not in CurrentBase.metadata.tables["plaza_estacionamiento"].c


def test_current_timestamp_columns_preserve_timezone_naive_database_types():
    for table, column in (
        ("plaza_estacionamiento", "fecha_actualizacion"),
        ("sensor", "ultima_transmision"),
        ("telemetria_evento", "fecha_hora"),
    ):
        field_type = CurrentBase.metadata.tables[table].c[column].type
        assert isinstance(field_type, DateTime)
        assert field_type.timezone is False


def test_current_mapping_retains_existing_unique_keys_and_relationships():
    tables = CurrentBase.metadata.tables
    assert {fk.target_fullname for fk in tables["sede"].foreign_keys} == {"cliente.cliente_id"}
    assert tables["sensor"].c.mac_address.unique is True
    assert tables["usuario"].c.correo.unique is True
    assert {fk.target_fullname for fk in tables["telemetria_evento"].foreign_keys} == {
        "sensor.sensor_id",
        "plaza_estacionamiento.plaza_id",
    }
