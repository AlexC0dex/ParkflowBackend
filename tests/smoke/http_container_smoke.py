"""Read-only HTTP smoke check from a separate Compose container."""

import argparse
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request(base_url: str, path: str, *, method: str = "GET", headers=None):
    target = base_url.rstrip("/") + path
    try:
        with urlopen(Request(target, method=method, headers=headers or {}), timeout=5) as response:
            return response.status, response.headers, response.read()
    except HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://api:8000")
    parser.add_argument("--origin", default="http://localhost:3000")
    args = parser.parse_args()

    deadline = time.monotonic() + 30
    while True:
        try:
            ready_status, _, ready_body = request(args.base_url, "/ready")
        except (URLError, TimeoutError):
            ready_status = None
        if ready_status == 200:
            assert json.loads(ready_body) == {"status": "ok"}
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("La API no alcanzó readiness 200 en 30 segundos.")
        time.sleep(0.5)

    health_status, _, health_body = request(args.base_url, "/health")
    assert health_status == 200 and json.loads(health_body) == {"status": "ok"}

    openapi_status, _, openapi_body = request(args.base_url, "/openapi.json")
    assert openapi_status == 200
    assert "/api/v1/sedes" in json.loads(openapi_body)["paths"]

    sites_status, _, sites_body = request(args.base_url, "/api/v1/sedes?limit=1&offset=0")
    sites = json.loads(sites_body)
    assert sites_status == 200
    assert isinstance(sites["items"], list)
    assert sites["limit"] == 1 and sites["offset"] == 0

    cors_status, cors_headers, _ = request(
        args.base_url,
        "/api/v1/sedes",
        method="OPTIONS",
        headers={
            "Origin": args.origin,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert cors_status == 200
    assert cors_headers.get("Access-Control-Allow-Origin") == args.origin

    missing_status, _, missing_body = request(args.base_url, "/api/v1/__smoke_missing__")
    assert missing_status == 404
    assert json.loads(missing_body)["error"]["code"] == "NOT_FOUND"

    print(json.dumps({
        "health": health_status,
        "ready": ready_status,
        "openapi": openapi_status,
        "sedes": sites_status,
        "cors": cors_status,
        "not_found": missing_status,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
