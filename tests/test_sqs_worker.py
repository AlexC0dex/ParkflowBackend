import json
import logging

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.stub import Stubber

from app.repositories.telemetry import SqlAlchemyTelemetryRepository, TelemetrySchemaError
from app.worker.main import write_heartbeat
from app.worker.consumer import MessageOutcome, SQSWorker
from sqlalchemy import create_engine


VALID = {
    "event_id": "evt-1",
    "sensor_id": "sensor-1",
    "estado": "ocupado",
    "observed_at": "2026-11-22T19:00:00Z",
    "topic_cliente_id": "c-1",
    "topic_sede_id": "s-1",
    "topic_sensor_id": "sensor-1",
}


class FakeSQS:
    def __init__(self):
        self.calls = []
        self.messages = []

    def receive_message(self, **kwargs):
        self.calls.append(("receive", kwargs))
        return {"Messages": self.messages}

    def delete_message(self, **kwargs):
        self.calls.append(("delete", kwargs))

    def change_message_visibility(self, **kwargs):
        self.calls.append(("visibility", kwargs))


class FakeTelemetryRepository:
    def __init__(self, result=True, error=None, order=None):
        self.result = result
        self.error = error
        self.order = order if order is not None else []

    def persist_event_idempotently(self, message, *, received_at):
        self.order.append("persist")
        assert received_at.tzinfo is not None
        if self.error:
            raise self.error
        return self.result


def make_worker(repository):
    sqs = FakeSQS()
    worker = SQSWorker(
        sqs_client=sqs,
        queue_url="https://sqs.us-east-1.amazonaws.com/123/parkflow",
        repository=repository,
        wait_time_seconds=20,
        visibility_timeout=60,
        max_messages=10,
    )
    return worker, sqs


def make_message(body=None, receive_count="1"):
    return {
        "Body": json.dumps(VALID if body is None else body),
        "ReceiptHandle": "receipt-1",
        "Attributes": {"ApproximateReceiveCount": receive_count},
    }


def test_worker_commits_before_acknowledging_sqs_message(caplog):
    caplog.set_level(logging.INFO, logger="parkflow.worker")
    order = []
    repository = FakeTelemetryRepository(order=order)
    worker, sqs = make_worker(repository)
    original_delete = sqs.delete_message

    def delete_message(**kwargs):
        order.append("delete")
        original_delete(**kwargs)

    sqs.delete_message = delete_message
    assert worker.process_message(make_message()) == MessageOutcome.PROCESSED
    assert order == ["persist", "delete"]
    assert '"event":"telemetry_message_processed"' in caplog.text
    assert '"outcome":"processed"' in caplog.text
    assert "evt-1" not in caplog.text
    assert "sensor-1" not in caplog.text


def test_duplicate_is_acknowledged_only_after_idempotent_persistence_check(caplog):
    caplog.set_level(logging.INFO, logger="parkflow.worker")
    worker, sqs = make_worker(FakeTelemetryRepository(result=False))
    assert worker.process_message(make_message()) == MessageOutcome.DUPLICATE
    assert [name for name, _ in sqs.calls] == ["delete"]
    assert '"outcome":"duplicate"' in caplog.text


def test_transient_database_failure_is_retried_with_backoff_and_not_deleted():
    worker, sqs = make_worker(FakeTelemetryRepository(error=RuntimeError("db down")))
    outcome = worker.process_message(make_message(receive_count="4"))
    assert outcome == MessageOutcome.RETRY
    assert [name for name, _ in sqs.calls] == ["visibility"]
    assert sqs.calls[0][1]["VisibilityTimeout"] == 8


def test_failure_to_change_visibility_keeps_message_retryable_and_logs_safely(caplog):
    caplog.set_level(logging.ERROR, logger="parkflow.worker")
    worker, sqs = make_worker(FakeTelemetryRepository(error=RuntimeError("private db detail")))

    def fail_visibility(**kwargs):
        sqs.calls.append(("visibility", kwargs))
        raise RuntimeError("private sqs detail")

    sqs.change_message_visibility = fail_visibility
    outcome = worker.process_message(make_message(receive_count="2"))

    assert outcome == MessageOutcome.RETRY
    assert [name for name, _ in sqs.calls] == ["visibility"]
    assert '"event":"telemetry_persistence_failed"' in caplog.text
    assert '"event":"telemetry_visibility_update_failed"' in caplog.text
    assert "private db detail" not in caplog.text
    assert "private sqs detail" not in caplog.text


def test_invalid_message_is_left_for_configured_sqs_redrive(caplog):
    worker, sqs = make_worker(FakeTelemetryRepository())
    outcome = worker.process_message(make_message({**VALID, "estado": "sin_datos"}))
    assert outcome == MessageOutcome.INVALID
    assert sqs.calls == []
    assert '"outcome":"invalid"' in caplog.text
    assert "evt-1" not in caplog.text


def test_ack_failure_after_commit_returns_retryable_outcome(caplog):
    caplog.set_level(logging.ERROR, logger="parkflow.worker")
    worker, sqs = make_worker(FakeTelemetryRepository())

    def fail_delete(**kwargs):
        sqs.calls.append(("delete", kwargs))
        raise RuntimeError("private sqs detail")

    sqs.delete_message = fail_delete
    outcome = worker.process_message(make_message())

    assert outcome == MessageOutcome.ACK_RETRY
    assert [name for name, _ in sqs.calls] == ["delete"]
    assert '"event":"telemetry_ack_failed_after_commit"' in caplog.text
    assert "private sqs detail" not in caplog.text


def test_long_polling_and_batch_limits_are_passed_to_sqs():
    worker, sqs = make_worker(FakeTelemetryRepository())
    sqs.messages = []
    assert worker.run_once() == 0
    call = sqs.calls[0][1]
    assert call["WaitTimeSeconds"] == 20
    assert call["MaxNumberOfMessages"] == 10


def test_worker_heartbeat_updates_file_timestamp(tmp_path):
    heartbeat = tmp_path / "worker-heartbeat"
    write_heartbeat(str(heartbeat))
    assert heartbeat.is_file()
    first_timestamp = heartbeat.stat().st_mtime_ns
    write_heartbeat(str(heartbeat))
    assert heartbeat.stat().st_mtime_ns >= first_timestamp


def test_boto3_sqs_contract_acknowledges_only_after_persistence():
    queue_url = "https://sqs.us-east-1.amazonaws.com/123/parkflow"
    client = boto3.client(
        "sqs", region_name="us-east-1", config=Config(signature_version=UNSIGNED)
    )
    order = []
    repository = FakeTelemetryRepository(order=order)
    worker = SQSWorker(sqs_client=client, queue_url=queue_url, repository=repository)
    with Stubber(client) as stubber:
        stubber.add_response(
            "receive_message",
            {"Messages": [make_message()]},
            {
                "QueueUrl": queue_url,
                "MaxNumberOfMessages": 10,
                "WaitTimeSeconds": 20,
                "VisibilityTimeout": 60,
                "MessageSystemAttributeNames": ["ApproximateReceiveCount"],
            },
        )
        stubber.add_response(
            "delete_message", {},
            {"QueueUrl": queue_url, "ReceiptHandle": "receipt-1"},
        )
        assert worker.run_once() == 1
        stubber.assert_no_pending_responses()
    assert order == ["persist"]


def test_telemetry_adapter_refuses_non_postgresql_without_mutating_it():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    try:
        try:
            SqlAlchemyTelemetryRepository(engine)
        except TelemetrySchemaError as exc:
            assert "requiere PostgreSQL" in str(exc)
        else:
            raise AssertionError("se esperaba el rechazo del motor no compatible")
        assert engine.dialect.has_table(engine.connect(), "telemetria_evento") is False
    finally:
        engine.dispose()
