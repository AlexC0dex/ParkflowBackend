"""Environment based application settings."""

from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic import SecretStr
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    app_env: str = "development"
    database_url_writer: str = Field(
        default="postgresql+psycopg://localhost/parkflow",
        validation_alias="DATABASE_URL_WRITER",
    )
    database_url_reader: str | None = Field(default=None, validation_alias="DATABASE_URL_READER")
    db_pool_size: int = Field(default=20, ge=1, le=100, validation_alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, ge=0, le=100, validation_alias="DB_MAX_OVERFLOW")
    db_pool_timeout_seconds: int = Field(
        default=30, ge=1, le=300, validation_alias="DB_POOL_TIMEOUT_SECONDS"
    )
    allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=list, validation_alias="ALLOWED_ORIGINS"
    )
    docs_enabled: bool | None = Field(default=None, validation_alias="ENABLE_API_DOCS")
    jwt_secret_key: SecretStr | None = Field(default=None, validation_alias="JWT_SECRET_KEY")
    jwt_expire_minutes: int = Field(default=60, ge=1, le=1440, validation_alias="JWT_EXPIRE_MINUTES")
    auth_max_attempts: int = Field(default=5, ge=1, le=20, validation_alias="AUTH_MAX_ATTEMPTS")
    auth_attempt_window_seconds: int = Field(
        default=60, ge=1, le=3600, validation_alias="AUTH_ATTEMPT_WINDOW_SECONDS"
    )
    aws_region: str = Field(default="us-east-1", validation_alias="AWS_REGION")
    sqs_queue_url: str | None = Field(default=None, validation_alias="SQS_QUEUE_URL")
    sqs_wait_time_seconds: int = Field(default=20, ge=0, le=20, validation_alias="SQS_WAIT_TIME_SECONDS")
    sqs_visibility_timeout: int = Field(default=60, ge=1, le=43200, validation_alias="SQS_VISIBILITY_TIMEOUT")
    sqs_max_messages: int = Field(default=10, ge=1, le=10, validation_alias="SQS_MAX_MESSAGES")
    stale_after_seconds: int = Field(default=90, ge=1, le=86400, validation_alias="STALE_AFTER_SECONDS")
    active_site_statuses: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["activo", "active"], validation_alias="ACTIVE_SITE_STATUSES"
    )
    active_sensor_statuses: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["activo", "active", "operativo", "online"],
        validation_alias="ACTIVE_SENSOR_STATUSES",
    )
    active_user_statuses: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["activo", "active"], validation_alias="ACTIVE_USER_STATUSES"
    )

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator(
        "active_site_statuses", "active_sensor_statuses", "active_user_statuses", mode="before"
    )
    @classmethod
    def parse_status_lists(cls, value: object) -> object:
        if isinstance(value, str):
            return [status.strip().lower() for status in value.split(",") if status.strip()]
        return value

    @field_validator("database_url_reader", mode="before")
    @classmethod
    def empty_reader_means_no_replica(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("docs_enabled", mode="before")
    @classmethod
    def empty_docs_setting_uses_environment_default(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("sqs_queue_url", mode="before")
    @classmethod
    def empty_queue_means_disabled(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def effective_docs_enabled(self) -> bool:
        if self.docs_enabled is not None:
            return self.docs_enabled
        return self.app_env.lower() != "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
