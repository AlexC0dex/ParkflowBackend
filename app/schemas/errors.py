"""Standard API error contract."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ApiErrorResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "error": {
                        "code": "DEPENDENCY_UNAVAILABLE",
                        "message": "Una dependencia crítica no está disponible.",
                        "details": {},
                    }
                }
            ]
        }
    )

    error: ErrorBody
