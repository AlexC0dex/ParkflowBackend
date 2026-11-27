"""Worker entry point. AWS credentials use Boto3's default provider chain/IAM role."""

import logging
import json
import os
import time
from pathlib import Path

import boto3

from app.core.config import get_settings
from app.core.database import create_database_engine
from app.repositories.telemetry import SqlAlchemyTelemetryRepository
from app.worker.consumer import SQSWorker


def write_heartbeat(path: str | None = None) -> None:
    """Record that the worker main loop is making progress."""
    target = Path(path or os.getenv("WORKER_HEARTBEAT_FILE", "/tmp/parkflow-worker-heartbeat"))
    target.touch()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger = logging.getLogger("parkflow.worker")

    def log_event(level: int, event: str, **fields: str) -> None:
        logger.log(level, json.dumps({"event": event, **fields}, separators=(",", ":")))

    settings = get_settings()
    if not settings.sqs_queue_url:
        log_event(logging.WARNING, "worker_idle", reason="sqs_queue_not_configured")
        while True:
            write_heartbeat()
            time.sleep(30)

    engine = create_database_engine(settings.database_url_writer)
    try:
        try:
            repository = SqlAlchemyTelemetryRepository(engine)
        except Exception as exc:
            detail = str(exc) if type(exc).__name__ == "TelemetrySchemaError" else ""
            log_event(
                logging.ERROR, "worker_start_failed",
                error_type=type(exc).__name__, detail=detail,
            )
            raise SystemExit(1) from None
        # No static AWS credentials are read from application settings. Boto3
        # resolves an EC2 task/instance role in cloud or the local AWS profile.
        try:
            sqs = boto3.client("sqs", region_name=settings.aws_region)
            worker = SQSWorker(
                sqs_client=sqs,
                queue_url=settings.sqs_queue_url,
                repository=repository,
                wait_time_seconds=settings.sqs_wait_time_seconds,
                visibility_timeout=settings.sqs_visibility_timeout,
                max_messages=settings.sqs_max_messages,
            )
        except Exception as exc:
            log_event(logging.ERROR, "worker_start_failed", error_type=type(exc).__name__)
            raise SystemExit(1) from None
        log_event(logging.INFO, "worker_started", queue_configured="true")
        while True:
            write_heartbeat()
            try:
                worker.run_once()
            except Exception as exc:
                log_event(logging.ERROR, "sqs_receive_failed", error_type=type(exc).__name__)
                time.sleep(5)
            finally:
                write_heartbeat()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
