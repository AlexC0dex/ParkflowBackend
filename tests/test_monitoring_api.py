"""Authorization and HTTP-contract tests for the Phase 6 read API."""

from datetime import datetime, timezone

from sqlalchemy import create_engine

from app.core.config import Settings
from app.core.errors import ApiException
from app.main import create_app
from app.schemas.availability import Page
from app.schemas.monitoring import (
    SensorMonitoringDetail,
    SensorMonitoringItem,
    SensorMonitoringSummary,
    SensorZoneCoverage,
    TelemetryEventItem,
    TelemetrySummary,
)
from tests.conftest import ASGITestClient
from tests.test_admin_auth import FakeAdminRepository

JWT_SECRET = "test-secret-key-for-parkflow-at-least-32-bytes"
NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


class FakeMonitoringRepository:
    async def initialize(self):
        return None

    @staticmethod
    def _scope(client_id: str, site_id: str | None = None, zone_id: str | None = None, sensor_id: str | None = None):
        if client_id != "c-1":
            raise ApiException(403, "FORBIDDEN_SEDE", "No tiene acceso a esta sede.")
        if site_id and site_id != "1":
            raise ApiException(403, "FORBIDDEN_SEDE", "No tiene acceso a esta sede.")
        if zone_id and zone_id != "10":
            raise ApiException(403, "FORBIDDEN_ZONA", "No tiene acceso a esta zona.")
        if sensor_id and sensor_id != "100":
            raise ApiException(403, "FORBIDDEN_SENSOR", "No tiene acceso a este sensor.")

    def item(self):
        return SensorMonitoringItem(id="100", codigo="S-100", modelo="ESP32", sede_id="1", sede_nombre="Centro", zona_id="10", zona_nombre="A", plaza_id="1000", plaza_codigo="A-01", estado_operativo="operativo", vigencia_telemetria="vigente", ultima_observacion=NOW, ultima_recepcion=NOW, estado_ocupacion="libre")

    async def sensors(self, *, client_id, site_id, zone_id, operational, freshness, search, limit, offset):
        self._scope(client_id, site_id, zone_id)
        if freshness and freshness not in {"vigente", "sin_transmision_reciente", "sin_observaciones"}:
            raise ApiException(422, "VALIDATION_ERROR", "La vigencia de telemetría no es válida.")
        items = [] if search == "none" else [self.item()]
        return Page(items=items[offset : offset + limit], total=len(items), limit=limit, offset=offset)

    async def sensor_summary(self, *, client_id, site_id, zone_id):
        self._scope(client_id, site_id, zone_id)
        return SensorMonitoringSummary(sensores_registrados=2, sensores_operativos_registrados=1, sensores_inactivos_registrados=1, telemetria_vigente=1, sin_transmision_reciente=0, sin_observaciones=1, cobertura_telemetria=50)

    async def sensor_detail(self, *, client_id, sensor_id):
        self._scope(client_id, sensor_id=sensor_id)
        return SensorMonitoringDetail(**self.item().model_dump(), serial="SER-100")

    async def zone_coverage(self, *, client_id, site_id):
        self._scope(client_id, site_id)
        return [SensorZoneCoverage(sede_id="1", sede_nombre="Centro", zona_id="10", zona_nombre="A", sensores_registrados=2, telemetria_vigente=1, sin_transmision_reciente=0, sin_observaciones=1, cobertura_telemetria=50)]

    async def events(self, *, client_id, site_id, zone_id, sensor_id, state, start, end, limit, offset):
        self._scope(client_id, site_id, zone_id, sensor_id)
        if state and state not in {"libre", "ocupado"}:
            raise ApiException(422, "VALIDATION_ERROR", "El estado reportado no es válido.")
        item = TelemetryEventItem(id="1", sensor_id="100", sensor_codigo="S-100", sede_id="1", sede_nombre="Centro", zona_id="10", zona_nombre="A", plaza_id="1000", plaza_codigo="A-01", estado_reportado="libre", observado_en=NOW, recibido_en=NOW)
        return Page(items=[item][offset : offset + limit], total=1, limit=limit, offset=offset)

    async def telemetry_summary(self, *, client_id, site_id, zone_id, sensor_id, state, start, end):
        self._scope(client_id, site_id, zone_id, sensor_id)
        return TelemetrySummary(intervalo="hour", eventos_totales=1, sensores_distintos=1, libres=1, ocupados=0, por_intervalo=[], por_zona=[])


def make_client(*, role="administrador", client_id="c-1"):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    app = create_app(settings=Settings(database_url_writer="sqlite+pysqlite:///:memory:", jwt_secret_key=JWT_SECRET), database_engine=engine, admin_repository=FakeAdminRepository(role=role, client_id=client_id), monitoring_repository=FakeMonitoringRepository())
    return ASGITestClient(app)


def auth_headers(client):
    response = client.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "correct-password"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_monitoring_endpoints_are_admin_only_and_are_registered():
    client = make_client(); headers = auth_headers(client)
    for path in ("/api/v1/admin/sensores", "/api/v1/admin/sensores/resumen", "/api/v1/admin/sensores/por-zona", "/api/v1/admin/sensores/100"):
        assert client.get(path, headers=headers).status_code == 200
    assert client.get("/api/v1/admin/telemetria?inicio=2026-11-28T11:00:00Z&fin=2026-11-28T12:00:00Z", headers=headers).status_code == 200
    assert client.get("/api/v1/admin/telemetria/resumen?inicio=2026-11-28T11:00:00Z&fin=2026-11-28T12:00:00Z", headers=headers).status_code == 200
    assert "/api/v1/admin/sensores" in client.get("/openapi.json").json()["paths"]


def test_operator_and_other_tenant_are_denied_monitoring():
    operator = make_client(role="operador"); headers = auth_headers(operator)
    assert operator.get("/api/v1/admin/sensores", headers=headers).status_code == 403
    other = make_client(client_id="other"); headers = auth_headers(other)
    assert other.get("/api/v1/admin/sensores?sede_id=1", headers=headers).status_code == 403


def test_monitoring_filters_pagination_and_time_validation():
    client = make_client(); headers = auth_headers(client)
    assert client.get("/api/v1/admin/sensores?limit=1&offset=0&buscar=none", headers=headers).json()["total"] == 0
    assert client.get("/api/v1/admin/sensores?limit=101", headers=headers).status_code == 422
    assert client.get("/api/v1/admin/sensores?vigencia=invalida", headers=headers).status_code == 422
    invalid = client.get("/api/v1/admin/telemetria?inicio=2026-11-28T12:00:00Z&fin=2026-11-20T12:00:00Z", headers=headers)
    too_wide = client.get("/api/v1/admin/telemetria?inicio=2026-11-20T12:00:00Z&fin=2026-11-28T12:00:01Z", headers=headers)
    assert invalid.status_code == too_wide.status_code == 422


def test_monitoring_summary_contract_keeps_operational_and_freshness_distinct():
    client = make_client(); response = client.get("/api/v1/admin/sensores/resumen", headers=auth_headers(client))
    assert response.status_code == 200
    payload = response.json()
    assert payload["sensores_operativos_registrados"] == 1
    assert payload["telemetria_vigente"] == 1
    assert payload["sin_observaciones"] == 1
