"""Administrative authentication request and response contracts."""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class LoginRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "email": "admin@ejemplo.com", "password": "<secreto>"
    }]})

    email: str = Field(
        min_length=3,
        max_length=150,
        description="Correo registrado en PostgreSQL; admite dominios internos del proyecto.",
    )
    password: SecretStr = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def validate_email_identifier(cls, value: str) -> str:
        value = value.strip()
        local_part, separator, domain = value.partition("@")
        if (
            separator != "@"
            or not local_part
            or not domain
            or "@" in domain
            or any(character.isspace() for character in value)
        ):
            raise ValueError("email debe corresponder a una cuenta registrada")
        return value


class TokenResponse(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "access_token": "<JWT>", "token_type": "bearer", "expires_in": 3600
    }]})

    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(gt=0)
