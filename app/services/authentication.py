"""Argon2id credential verification and short-lived JWT issuance."""

from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.errors import ApiException

ADMIN_ROLES = frozenset({"admin", "administrador", "administrator"})
OPERATOR_ROLES = frozenset({"operador"})
AUTHENTICATED_ROLES = ADMIN_ROLES | OPERATOR_ROLES


def normalize_role(value: object) -> str:
    """Return a supported, canonical role or an empty value for unknown roles."""
    role = str(value or "").strip().lower()
    return role if role in AUTHENTICATED_ROLES else ""


class AuthenticationService:
    def __init__(self, repository, secret: str, *, expires_minutes: int = 60):
        if len(secret) < 32:
            raise ValueError("JWT_SECRET_KEY debe tener al menos 32 caracteres")
        if expires_minutes < 1:
            raise ValueError("expires_minutes debe ser positivo")
        self.repository = repository
        self.secret = secret
        self.expires_minutes = expires_minutes
        self.password_hasher = PasswordHasher()
        self._dummy_hash = self.password_hasher.hash("not-a-real-parkflow-password")

    async def login(self, email: str, password: str) -> tuple[str, int]:
        user = await self.repository.get_active_user_by_email(email)
        password_hash = user.get("password_hash") if user else None
        candidate_hash = password_hash if isinstance(password_hash, str) else self._dummy_hash
        valid_password = self._verify(password, candidate_hash)
        role = normalize_role(user.get("tipo_usuario") if user else None)
        if not user or not valid_password or not role:
            raise ApiException(401, "AUTH_INVALID", "Credenciales inválidas.")

        now = datetime.now(timezone.utc)
        expires = now + timedelta(minutes=self.expires_minutes)
        claims = {
            "sub": str(user["usuario_id"]),
            "client_id": str(user["cliente_id"]),
            "role": role,
            "iat": now,
            "exp": expires,
        }
        token = jwt.encode(claims, self.secret, algorithm="HS256")
        return token, self.expires_minutes * 60

    def decode_admin_token(self, token: str) -> dict[str, object]:
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"])
        except jwt.PyJWTError as exc:
            raise ApiException(401, "AUTH_INVALID", "Token inválido o vencido.") from exc
        if not claims.get("sub") or not claims.get("client_id"):
            raise ApiException(401, "AUTH_INVALID", "Token inválido o vencido.")
        if normalize_role(claims.get("role")) not in ADMIN_ROLES:
            raise ApiException(403, "FORBIDDEN", "El perfil no tiene acceso administrativo.")
        return claims

    def _verify(self, password: str, password_hash: str) -> bool:
        try:
            return self.password_hasher.verify(password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
