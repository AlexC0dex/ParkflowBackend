"""Validated SQS telemetry envelope; independent of any live DB mapping."""

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TelemetryMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_id: str = Field(min_length=1, max_length=150)
    sensor_id: str = Field(min_length=1, max_length=150)
    estado: str
    observed_at: datetime
    topic_cliente_id: str = Field(min_length=1, max_length=150)
    topic_sede_id: str = Field(min_length=1, max_length=150)
    topic_sensor_id: str = Field(min_length=1, max_length=150)

    @field_validator("estado")
    @classmethod
    def validate_state(cls, value: str) -> str:
        if value not in {"libre", "ocupado"}:
            raise ValueError("estado debe ser 'libre' o 'ocupado'")
        return value

    @field_validator("observed_at")
    @classmethod
    def require_utc_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at debe incluir zona horaria")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def topic_sensor_must_match_payload(self):
        if self.sensor_id != self.topic_sensor_id:
            raise ValueError("sensor_id no coincide con el tópico MQTT autorizado")
        return self
