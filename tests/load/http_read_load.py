"""Non-mutating HTTP read load check for PF-NF-01.

Run against a seeded environment. The script refuses to report a successful
acceptance result when the sites endpoint has no data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import time
from collections.abc import Awaitable, Callable

import httpx


class ReadinessTimeout(RuntimeError):
    """The API did not become ready before the startup deadline."""


async def wait_until_ready(
    client: httpx.AsyncClient,
    *,
    timeout_seconds: float,
    retry_interval: float = 0.5,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_status: int | None = None
    while time.monotonic() < deadline:
        try:
            response = await client.get("/ready")
            last_status = response.status_code
            if response.is_success:
                return
        except httpx.HTTPError:
            last_status = None
        await sleep(min(retry_interval, max(0.0, deadline - time.monotonic())))
    detail = f"último HTTP {last_status}" if last_status is not None else "sin respuesta HTTP"
    raise ReadinessTimeout(f"La API no estuvo lista en {timeout_seconds:g}s ({detail}).")


async def measure(args: argparse.Namespace) -> dict[str, object]:
    base_url = args.base_url.rstrip("/")
    path = args.path if args.path.startswith("/") else f"/{args.path}"
    semaphore = asyncio.Semaphore(args.concurrency)
    latencies: list[float] = []
    failures = 0

    async with httpx.AsyncClient(
        base_url=base_url,
        timeout=args.timeout,
        limits=httpx.Limits(
            max_connections=args.concurrency,
            max_keepalive_connections=args.concurrency,
        ),
    ) as client:
        await wait_until_ready(client, timeout_seconds=args.startup_timeout)
        baseline = await client.get(path)
        baseline.raise_for_status()
        try:
            data_present = bool(baseline.json().get("items"))
        except (AttributeError, ValueError):
            data_present = False

        async def request_once() -> None:
            nonlocal failures
            async with semaphore:
                started = time.perf_counter()
                try:
                    response = await client.get(path)
                    latencies.append((time.perf_counter() - started) * 1000)
                    if response.is_error:
                        failures += 1
                except httpx.HTTPError:
                    latencies.append((time.perf_counter() - started) * 1000)
                    failures += 1

        total = args.concurrency * args.requests_per_user
        await asyncio.gather(*(request_once() for _ in range(total)))

    ordered = sorted(latencies)
    p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)] if ordered else math.inf
    error_rate = failures / total if total else 1.0
    result = {
        "url": f"{base_url}{path}",
        "concurrency": args.concurrency,
        "requests_per_user": args.requests_per_user,
        "requests_total": total,
        "data_present": data_present,
        "errors": failures,
        "error_rate_percent": round(error_rate * 100, 3),
        "p50_ms": round(statistics.median(latencies), 2) if latencies else None,
        "p95_ms": round(p95, 2) if math.isfinite(p95) else None,
        "p95_target_ms": args.p95_target_ms,
        "error_target_percent": args.error_target_percent,
        "acceptance_met": (
            data_present
            and p95 < args.p95_target_ms
            and error_rate * 100 < args.error_target_percent
        ),
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--path", default="/api/v1/sedes")
    parser.add_argument("--concurrency", type=int, default=200)
    parser.add_argument("--requests-per-user", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--startup-timeout", type=float, default=30.0)
    parser.add_argument("--p95-target-ms", type=float, default=500.0)
    parser.add_argument("--error-target-percent", type=float, default=1.0)
    args = parser.parse_args()
    if args.concurrency < 1 or args.requests_per_user < 1 or args.startup_timeout <= 0:
        parser.error("concurrency, requests-per-user y startup-timeout deben ser positivos")

    try:
        result = asyncio.run(measure(args))
    except (httpx.HTTPError, ReadinessTimeout) as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}))
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["acceptance_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
