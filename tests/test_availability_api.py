from datetime import datetime, timezone

from app.schemas.availability import (
    OccupancySummary,
    Page,
    ParkingSpotAvailability,
    SiteAvailability,
    ZoneAvailability,
)
from tests.conftest import ASGITestClient


class FakeAvailabilityRepository:
    async def list_active_sites(self, *, limit, offset):
        site = SiteAvailability(
            id="1", nombre="Centro", capacidad_total=1, plazas_libres=1,
            plazas_ocupadas=0, plazas_sin_datos=0,
            actualizado_en=datetime(2026, 11, 22, tzinfo=timezone.utc),
        )
        return Page[SiteAvailability](items=[site], total=1, limit=limit, offset=offset)

    async def site_zones(self, site_id):
        if site_id == "404":
            return None
        return [ZoneAvailability(
            id="10", nombre="Sótano 1", capacidad_total=1,
            plazas_libres=1, plazas_ocupadas=0, plazas_sin_datos=0,
        )]

    async def zone_spots(self, zone_id, *, state, limit, offset):
        if zone_id == "404":
            return None
        items = [] if state == "ocupado" else [ParkingSpotAvailability(
            id="p-1", codigo="A-1", estado="libre", sensor_operativo=True,
        )]
        return Page[ParkingSpotAvailability](items=items, total=len(items), limit=limit, offset=offset)

    async def site_occupancy(self, site_id):
        if site_id == "404":
            return None
        return OccupancySummary(
            sede_id=site_id, capacidad_total=1, libres=1, ocupadas=0,
            sin_datos=0, porcentaje_ocupacion=0,
        )


def test_public_availability_endpoints_return_contract_shapes(app_with_database):
    app_with_database.state.availability_repository = FakeAvailabilityRepository()
    client = ASGITestClient(app_with_database)

    sites = client.get("/api/v1/sedes?limit=10&offset=2")
    assert sites.status_code == 200
    assert sites.json()["items"][0]["id"] == "1"
    assert sites.json()["limit"] == 10
    assert sites.json()["offset"] == 2

    zones = client.get("/api/v1/sedes/1/zonas")
    assert zones.status_code == 200
    assert zones.json()[0]["nombre"] == "Sótano 1"

    spots = client.get("/api/v1/zonas/10/plazas?estado=libre")
    assert spots.status_code == 200
    assert spots.json()["items"][0]["estado"] == "libre"

    occupancy = client.get("/api/v1/sedes/1/ocupacion")
    assert occupancy.status_code == 200
    assert occupancy.json()["porcentaje_ocupacion"] == 0


def test_sites_return_200_with_empty_page(app_with_database):
    class EmptySitesRepository(FakeAvailabilityRepository):
        async def list_active_sites(self, *, limit, offset):
            return Page[SiteAvailability](items=[], total=0, limit=limit, offset=offset)

    app_with_database.state.availability_repository = EmptySitesRepository()
    response = ASGITestClient(app_with_database).get("/api/v1/sedes")

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


def test_public_availability_not_found_and_validation_errors_are_standardized(client, app_with_database):
    app_with_database.state.availability_repository = FakeAvailabilityRepository()
    test_client = ASGITestClient(app_with_database)

    missing = test_client.get("/api/v1/sedes/404/ocupacion")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "SEDE_NOT_FOUND"

    invalid_state = test_client.get("/api/v1/zonas/10/plazas?estado=offline")
    assert invalid_state.status_code == 422
    assert invalid_state.json()["error"]["code"] == "VALIDATION_ERROR"

    invalid_page = test_client.get("/api/v1/sedes?limit=101")
    assert invalid_page.status_code == 422
    assert invalid_page.json()["error"]["code"] == "VALIDATION_ERROR"


def test_openapi_includes_frontend_contracts_and_examples(client):
    schema = client.get("/openapi.json").json()
    assert "/api/v1/sedes" in schema["paths"]
    assert "/api/v1/sedes/{sede_id}/ocupacion" in schema["paths"]
    assert "/api/v1/auth/login" in schema["paths"]
    admin = schema["paths"]["/api/v1/admin/sedes/{sede_id}/resumen"]["get"]
    assert admin["security"] == [{"HTTPBearer": []}]
    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert "SiteAvailability" in schema["components"]["schemas"]
    assert "ParkingSpotAvailability" in schema["components"]["schemas"]


def test_endpoints_report_unconfigured_persistence_as_503(client):
    response = client.get("/api/v1/sedes")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
