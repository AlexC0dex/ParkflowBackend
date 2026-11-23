"""Contract tests for health and readiness."""

import asyncio
import logging
from types import SimpleNamespace

from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


def test_health_is_independent_of_database(client, caplog):
    caplog.set_level(logging.INFO, logger="parkflow.api")
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"]
    assert '"event":"request_complete"' in caplog.text
    assert '"request_id"' in caplog.text


def test_request_id_is_propagated_and_invalid_incoming_value_is_replaced(client):
    valid = client.get("/health", headers={"X-Request-ID": "front-end_123"})
    invalid = client.get("/health", headers={"X-Request-ID": "bad\r\nid"})

    assert valid.headers["x-request-id"] == "front-end_123"
    assert invalid.headers["x-request-id"] != "bad\r\nid"


def test_unmatched_routes_and_methods_use_the_standard_error_contract(client):
    missing = client.get("/no-such-route")
    wrong_method = client.post("/health", json={})

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_ready_returns_200_when_database_responds(client):
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_503_and_stable_error_when_database_is_unavailable():
    # The invalid dialect makes the connection attempt fail without relying on a service.
    class UnavailableEngine:
        def connect(self):
            raise OSError("simulated database outage")

        def dispose(self):
            return None

    app = create_app(
        Settings(database_url_writer="sqlite+pysqlite:///:memory:", docs_enabled=True),
        database_engine=UnavailableEngine(),  # type: ignore[arg-type]
    )
    from tests.conftest import ASGITestClient

    test_client = ASGITestClient(app)
    response = test_client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "DEPENDENCY_UNAVAILABLE",
            "message": "Una dependencia crítica no está disponible.",
            "details": {},
        }
    }


def test_async_readiness_returns_503_without_falling_back_to_sync_engine():
    class UnavailableAsyncConnection:
        async def __aenter__(self):
            raise OSError("simulated async database outage")

        async def __aexit__(self, *_):
            return False

    class UnavailableAsyncEngine:
        def connect(self):
            return UnavailableAsyncConnection()

    class UnavailableSyncEngine:
        def connect(self):
            raise AssertionError("runtime readiness debe preferir el writer async")

        def dispose(self):
            return None

    app = create_app(
        Settings(database_url_writer="sqlite+pysqlite:///:memory:", docs_enabled=True),
        database_engine=UnavailableSyncEngine(),  # type: ignore[arg-type]
    )
    app.state.async_database_engines = SimpleNamespace(writer=UnavailableAsyncEngine())
    from tests.conftest import ASGITestClient

    test_client = ASGITestClient(app)
    health = test_client.get("/health")
    ready = test_client.get("/ready")

    assert health.status_code == 200
    assert ready.status_code == 503
    assert ready.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"


def test_health_remains_responsive_while_async_readiness_waits_for_database():
    class SlowAsyncConnection:
        def __init__(self, started, release):
            self.started = started
            self.release = release

        async def __aenter__(self):
            self.started.set()
            await self.release.wait()
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, _statement):
            return None

    class SlowAsyncEngine:
        def __init__(self, started, release):
            self.started = started
            self.release = release

        def connect(self):
            return SlowAsyncConnection(self.started, self.release)

    class UnusedSyncEngine:
        def connect(self):
            raise AssertionError("La readiness runtime debe usar el writer async")

        def dispose(self):
            return None

    app = create_app(
        Settings(database_url_writer="sqlite+pysqlite:///:memory:", docs_enabled=True),
        database_engine=UnusedSyncEngine(),  # type: ignore[arg-type]
    )

    async def verify_liveness_during_readiness():
        started = asyncio.Event()
        release = asyncio.Event()
        app.state.async_database_engines = SimpleNamespace(
            writer=SlowAsyncEngine(started, release)
        )
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            ready_task = asyncio.create_task(client.get("/ready"))
            await asyncio.wait_for(started.wait(), timeout=1)
            try:
                health = await asyncio.wait_for(client.get("/health"), timeout=0.1)
            finally:
                release.set()
            ready = await ready_task
        return health, ready

    health, ready = asyncio.run(verify_liveness_during_readiness())
    assert health.status_code == 200
    assert ready.status_code == 200


def test_openapi_is_available_and_describes_health_contract(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert "/health" in schema["paths"]
    assert "/ready" in schema["paths"]
    unavailable = schema["paths"]["/ready"]["get"]["responses"]["503"]
    assert unavailable["content"]["application/json"]["example"]["error"]["code"] == (
        "DEPENDENCY_UNAVAILABLE"
    )
    assert "ApiErrorResponse" in schema["components"]["schemas"]


def test_interactive_docs_follow_environment_configuration(client, monkeypatch):
    from tests.conftest import ASGITestClient

    monkeypatch.delenv("ENABLE_API_DOCS", raising=False)
    assert client.get("/docs").status_code == 200
    disabled_app = create_app(
        Settings(database_url_writer="sqlite+pysqlite:///:memory:", docs_enabled=False),
        database_engine=client.app.state.database_engine,
    )
    disabled_client = ASGITestClient(disabled_app)

    assert disabled_client.get("/docs").status_code == 404
    assert disabled_client.get("/openapi.json").status_code == 200

    production_app = create_app(
        Settings(_env_file=None, app_env="production", docs_enabled=""),
        database_engine=client.app.state.database_engine,
    )
    assert ASGITestClient(production_app).get("/docs").status_code == 404
    assert ASGITestClient(production_app).get("/openapi.json").status_code == 200


def test_cors_allows_only_configured_origin(client):
    allowed = client.get("/health", headers={"Origin": "https://frontend.example"})
    denied = client.get("/health", headers={"Origin": "https://other.example"})

    assert allowed.headers["access-control-allow-origin"] == "https://frontend.example"
    assert "x-request-id" in allowed.headers.get("access-control-expose-headers", "").lower()
    assert "access-control-allow-origin" not in denied.headers
