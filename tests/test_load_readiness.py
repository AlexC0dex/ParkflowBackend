import asyncio
from types import SimpleNamespace

import httpx
import pytest

from tests.load.http_read_load import ReadinessTimeout, wait_until_ready


class FakeClient:
    def __init__(self, responses):
        self.responses = iter(responses)

    async def get(self, _path):
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return SimpleNamespace(status_code=response, is_success=200 <= response < 300)


def test_load_runner_waits_through_startup_disconnect_until_ready():
    client = FakeClient([
        httpx.RemoteProtocolError("starting"),
        503,
        200,
    ])
    asyncio.run(
        wait_until_ready(
            client,
            timeout_seconds=1,
            retry_interval=0.001,
            sleep=asyncio.sleep,
        )
    )


def test_load_runner_reports_readiness_timeout():
    client = FakeClient([503] * 20)
    with pytest.raises(ReadinessTimeout, match="último HTTP 503"):
        asyncio.run(
            wait_until_ready(
                client,
                timeout_seconds=0.005,
                retry_interval=0.001,
                sleep=asyncio.sleep,
            )
        )
