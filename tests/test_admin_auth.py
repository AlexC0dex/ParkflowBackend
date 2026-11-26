import asyncio
import logging

from datetime import datetime, timezone

from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine

from app.core.config import Settings
from app.main import create_app
from app.schemas.availability import OccupancySummary, Page, ParkingSpotAvailability, SiteAvailability, ZoneAvailability
from tests.conftest import ASGITestClient

JWT_SECRET = "test-secret-key-for-parkflow-at-least-32-bytes"


class FakeAdminRepository:
    def __init__(self, *, client_id="c-1", role="administrador"):
        self.user = {
            "usuario_id": 7,
            "cliente_id": client_id,
            "correo": "admin@example.com",
            "tipo_usuario": role,
            "password_hash": PasswordHasher().hash("correct-password"),
        }
        self.site_client = "c-1"

    async def get_active_user_by_email(self, email):
        return self.user if email.lower() == self.user["correo"] else None

    async def site_client_id(self, site_id):
        return self.site_client if site_id == "1" else None

    async def zone_client_id(self, zone_id):
        return self.site_client if zone_id == "10" else "other-client"

    async def count_site_events_since(self, *, site_id, since):
        assert since.tzinfo is not None
        return 24


class FakeAvailabilityRepository:
    async def list_active_sites(self, *, limit, offset, client_id=None):
        if client_id not in (None, "c-1"):
            return Page(items=[], total=0, limit=limit, offset=offset)
        return Page(items=[SiteAvailability(id="1", nombre="Own", capacidad_total=1, plazas_libres=1, plazas_ocupadas=0, plazas_sin_datos=0)], total=1, limit=limit, offset=offset)

    async def site_zones(self, site_id):
        return [ZoneAvailability(id="10", nombre="Own", capacidad_total=1, plazas_libres=1, plazas_ocupadas=0, plazas_sin_datos=0)] if site_id == "1" else None

    async def zone_spots(self, zone_id, *, state, limit, offset):
        if zone_id != "10": return None
        return Page(items=[ParkingSpotAvailability(id="100", codigo="A-1", estado="libre")], total=1, limit=limit, offset=offset)

    async def site_occupancy(self, site_id):
        return OccupancySummary(
            sede_id=site_id,
            capacidad_total=4,
            libres=2,
            ocupadas=1,
            sin_datos=1,
            porcentaje_ocupacion=33.33,
            actualizado_en=datetime(2026, 11, 22, tzinfo=timezone.utc),
        )


def make_client(*, admin_repo=None, client_id="c-1", max_attempts=5):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    settings = Settings(
        database_url_writer="sqlite+pysqlite:///:memory:",
        jwt_secret_key=JWT_SECRET,
        auth_max_attempts=max_attempts,
    )
    repository = admin_repo or FakeAdminRepository(client_id=client_id)
    app = create_app(
        settings=settings,
        database_engine=engine,
        admin_repository=repository,
        availability_repository=FakeAvailabilityRepository(),
    )
    return ASGITestClient(app)


def test_login_returns_short_lived_bearer_jwt_without_password_data(caplog):
    caplog.set_level(logging.INFO, logger="parkflow.api")
    client = make_client()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert response.json()["expires_in"] == 3600
    assert "password" not in response.text
    assert "correct-password" not in caplog.text
    assert response.json()["access_token"] not in caplog.text


def test_bad_credentials_return_401_and_attempts_are_limited():
    client = make_client(max_attempts=2)
    responses = [
        client.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "bad"})
        for _ in range(3)
    ]
    first, second, third = responses
    assert first.status_code == second.status_code == 401
    assert first.json()["error"]["code"] == "AUTH_INVALID"
    assert third.status_code == 429
    assert third.json()["error"]["code"] == "AUTH_RATE_LIMITED"


def test_concurrent_bad_logins_respect_attempt_limit():
    class SlowAdminRepository(FakeAdminRepository):
        async def get_active_user_by_email(self, email):
            await asyncio.sleep(0.01)
            return await super().get_active_user_by_email(email)

    app = make_client(admin_repo=SlowAdminRepository(), max_attempts=2).app

    async def send_simultaneous_logins():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await asyncio.gather(*(
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "admin@example.com", "password": "bad"},
                )
                for _ in range(3)
            ))

    responses = asyncio.run(send_simultaneous_logins())
    assert sorted(response.status_code for response in responses) == [401, 401, 429]


def test_admin_summary_requires_token_and_is_scoped_to_tenant():
    client = make_client()
    denied = client.get("/api/v1/admin/sedes/1/resumen")
    token_response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    headers = {"Authorization": f"Bearer {token_response.json()['access_token']}"}
    allowed = client.get("/api/v1/admin/sedes/1/resumen", headers=headers)
    missing = client.get("/api/v1/admin/sedes/404/resumen", headers=headers)
    assert denied.status_code == 401
    assert token_response.status_code == 200
    assert allowed.status_code == 200
    assert allowed.json()["eventos_ultimas_24h"] == 24
    assert missing.status_code == 404


def test_admin_cannot_read_other_tenant_site():
    client = make_client(client_id="another-client")
    token = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    response = client.get(
        "/api/v1/admin/sedes/1/resumen",
        headers={"Authorization": f"Bearer {token.json()['access_token']}"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN_SEDE"


def test_operator_can_login_but_cannot_use_administrative_summary():
    client = make_client(admin_repo=FakeAdminRepository(role="operador"))
    token = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    response = client.get(
        "/api/v1/admin/sedes/1/resumen",
        headers={"Authorization": f"Bearer {token.json()['access_token']}"},
    )
    assert token.status_code == 200
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_unknown_role_cannot_login():
    client = make_client(admin_repo=FakeAdminRepository(role="conductor"))
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    assert response.status_code == 401


def test_invalid_jwt_is_rejected():
    client = make_client()
    response = client.get(
        "/api/v1/admin/sedes/1/resumen",
        headers={"Authorization": "Bearer invalid-token"},
    )
    assert response.status_code == 401


def test_private_routes_are_tenant_scoped_for_admin_and_operator():
    for role in ("administrador", "operador"):
        client = make_client(admin_repo=FakeAdminRepository(role=role))
        token = client.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "correct-password"})
        headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
        assert client.get("/api/v1/me", headers=headers).status_code == 200
        assert client.get("/api/v1/me/sedes?limit=1&offset=0", headers=headers).json()["total"] == 1
        assert client.get("/api/v1/me/sedes/1/zonas", headers=headers).status_code == 200
        assert client.get("/api/v1/me/zonas/10/plazas?estado=libre&limit=1&offset=0", headers=headers).status_code == 200
        assert client.get("/api/v1/me/sedes/1/ocupacion", headers=headers).status_code == 200
        assert client.get("/api/v1/me/sedes/2/zonas", headers=headers).status_code == 403
        assert client.get("/api/v1/me/zonas/99/plazas", headers=headers).status_code == 403
