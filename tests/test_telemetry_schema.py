from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.telemetry import TelemetryMessage


def valid_message(**overrides):
    payload = {
        "event_id": "evt-1",
        "sensor_id": "sensor-001",
        "estado": "ocupado",
        "observed_at": "2026-11-22T19:00:00-05:00",
        "topic_cliente_id": "c-1",
        "topic_sede_id": "s-1",
        "topic_sensor_id": "sensor-001",
    }
    payload.update(overrides)
    return payload


def test_message_parses_and_normalizes_timestamp_to_utc():
    message = TelemetryMessage.model_validate(valid_message())
    assert message.observed_at == datetime(2026, 11, 23, 0, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("state", ["libre", "ocupado"])
def test_only_sensor_states_are_accepted(state):
    assert TelemetryMessage.model_validate(valid_message(estado=state)).estado == state


def test_invalid_state_is_rejected():
    with pytest.raises(ValidationError):
        TelemetryMessage.model_validate(valid_message(estado="sin_datos"))


def test_sensor_identity_must_match_authorized_topic():
    with pytest.raises(ValidationError, match="tópico MQTT autorizado"):
        TelemetryMessage.model_validate(valid_message(topic_sensor_id="other-sensor"))


def test_naive_observation_timestamp_is_rejected():
    with pytest.raises(ValidationError, match="zona horaria"):
        TelemetryMessage.model_validate(valid_message(observed_at="2026-11-22T19:00:00"))
