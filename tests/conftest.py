"""Shared test fixtures."""

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine

from app.core.config import Settings
from app.main import create_app


class ASGITestClient:
    """Synchronous test helper backed by HTTPX's in-process ASGI transport."""

    def __init__(self, app):
        self.app = app

    def get(self, path: str, headers: dict[str, str] | None = None):
        async def send_request():
            async with AsyncClient(
                transport=ASGITransport(app=self.app),
                base_url="http://testserver",
            ) as client:
                return await client.get(path, headers=headers)

        return asyncio.run(send_request())

    def post(self, path: str, json: dict, headers: dict[str, str] | None = None):
        async def send_request():
            async with AsyncClient(
                transport=ASGITransport(app=self.app),
                base_url="http://testserver",
            ) as client:
                return await client.post(path, json=json, headers=headers)

        return asyncio.run(send_request())


@pytest.fixture
def app_with_database():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    settings = Settings(
        database_url_writer="sqlite+pysqlite:///:memory:",
        allowed_origins=["https://frontend.example"],
        docs_enabled=True,
    )
    app = create_app(settings=settings, database_engine=engine)
    yield app
    engine.dispose()


@pytest.fixture
def client(app_with_database):
    yield ASGITestClient(app_with_database)
