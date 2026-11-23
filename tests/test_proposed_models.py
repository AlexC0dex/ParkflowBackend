"""Guardrails for proposed metadata; these tests do not assert live DB compatibility."""

from app.models.proposed import ProposedBase


def test_proposed_mapping_contains_seven_conceptual_entities():
    assert set(ProposedBase.metadata.tables) == {
        "cliente",
        "sede",
        "zona",
        "plaza_estacionamiento",
        "sensor",
        "telemetria_evento",
        "usuario",
    }


def test_proposed_foreign_keys_and_idempotency_constraint_are_present():
    tables = ProposedBase.metadata.tables
    assert {fk.target_fullname for fk in tables["sensor"].foreign_keys} == {
        "plaza_estacionamiento.plaza_id"
    }
    event_constraints = tables["telemetria_evento"].constraints
    assert any(
        getattr(constraint, "name", None) == "uq_telemetria_sensor_event_uid"
        for constraint in event_constraints
    )


def test_proposed_freshness_and_audit_columns_are_timezone_aware():
    columns = ProposedBase.metadata.tables["plaza_estacionamiento"].c
    assert "ultima_observacion_at" in columns
    assert columns.created_at.type.timezone is True
    assert columns.updated_at.type.timezone is True


def test_proposed_model_keeps_legacy_timestamps_distinct_from_utc_observation():
    tables = ProposedBase.metadata.tables
    assert tables["plaza_estacionamiento"].c.fecha_actualizacion.type.timezone is False
    assert tables["plaza_estacionamiento"].c.ultima_observacion_at.type.timezone is True
    assert tables["telemetria_evento"].c.fecha_hora.type.timezone is False
    assert tables["telemetria_evento"].c.observed_at.type.timezone is True


def test_audit_fields_allow_unknown_historical_creation_times():
    for table_name in ("cliente", "sede", "zona", "plaza_estacionamiento", "sensor", "usuario"):
        columns = ProposedBase.metadata.tables[table_name].c
        assert columns.created_at.nullable is True
        assert columns.updated_at.nullable is True
