import pytest

from app.scripts.set_user_password import set_password


def test_password_bootstrap_rejects_mismatched_confirmation_before_connecting():
    with pytest.raises(ValueError, match="no coinciden"):
        set_password("admin@example.com", "Long-enough-password", "different-password")


def test_password_bootstrap_requires_minimum_length_before_connecting():
    with pytest.raises(ValueError, match="12 caracteres"):
        set_password("admin@example.com", "too-short", "too-short")
