import pytest
from pydantic import ValidationError

from app.schemas.auth import LoginRequest


def test_login_accepts_internal_account_domains_and_trims_email():
    body = LoginRequest.model_validate({"email": " admin@parking.local ", "password": "secret"})
    assert body.email == "admin@parking.local"


@pytest.mark.parametrize("email", ["admin", "@example.com", "admin@", "admin @example.com", "a@b@c"])
def test_login_rejects_malformed_email_identifier(email):
    with pytest.raises(ValidationError):
        LoginRequest.model_validate({"email": email, "password": "secret"})
