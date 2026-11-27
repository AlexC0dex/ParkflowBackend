"""At-least-once SQS consumer for ParkFlow telemetry messages."""

import json
import logging
from datetime import datetime, timezone
from enum import StrEnum
from time import perf_counter

from pydantic import ValidationError

from app.repositories.contracts import TelemetryWriteRepository
from app.schemas.telemetry import TelemetryMessage

logger = logging.getLogger("parkflow.worker")


def _log_event(level: int, event: str, **fields: object) -> None:
    logger.log(
        level,
        json.dumps({"event": event, **fields}, separators=(",", ":")),
    )


class MessageOutcome(StrEnum):
    PROCESSED = "processed"
    DUPLICATE = "duplicate"
    INVALID = "invalid"
    RETRY = "retry"
    ACK_RETRY = "ack_retry"


class SQSWorker:
    def __init__(
        self,
        *,
        sqs_client,
        queue_url: str,
        repository: TelemetryWriteRepository,
        wait_time_seconds: int = 20,
        visibility_timeout: int = 60,
        max_messages: int = 10,
    ):
        if not queue_url:
            raise ValueError("SQS_QUEUE_URL es obligatorio para activar el worker")
        if not 0 <= wait_time_seconds <= 20:
            raise ValueError("SQS long polling admite entre 0 y 20 segundos")
        if not 1 <= visibility_timeout <= 43200:
            raise ValueError("visibility_timeout debe estar entre 1 y 43200")
        if not 1 <= max_messages <= 10:
            raise ValueError("SQS admite entre 1 y 10 mensajes por recepción")
        self.sqs = sqs_client
        self.queue_url = queue_url
        self.repository = repository
        self.wait_time_seconds = wait_time_seconds
        self.visibility_timeout = visibility_timeout
        self.max_messages = max_messages

    def run_once(self) -> int:
        response = self.sqs.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=self.max_messages,
            WaitTimeSeconds=self.wait_time_seconds,
            VisibilityTimeout=self.visibility_timeout,
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
        )
        messages = response.get("Messages", [])
        for message in messages:
            self.process_message(message)
        return len(messages)

    def process_message(self, message: dict) -> MessageOutcome:
        started = perf_counter()
        receipt_handle = message["ReceiptHandle"]
        try:
            payload = json.loads(message["Body"])
            event = TelemetryMessage.model_validate(payload)
        except (json.JSONDecodeError, TypeError, ValidationError) as exc:
            # Do not acknowledge poison messages. SQS redrive policy must move
            # them to the configured DLQ after maxReceiveCount.
            fields = (
                [".".join(str(p) for p in e["loc"]) for e in exc.errors()]
                if isinstance(exc, ValidationError)
                else []
            )
            _log_event(
                logging.WARNING,
                "telemetry_message_invalid",
                outcome=MessageOutcome.INVALID,
                error_type=type(exc).__name__,
                invalid_fields=fields,
                elapsed_ms=round((perf_counter() - started) * 1000, 2),
            )
            return MessageOutcome.INVALID

        received_count = int(message.get("Attributes", {}).get("ApproximateReceiveCount", "1"))
        received_at = datetime.now(timezone.utc)
        try:
            inserted = self.repository.persist_event_idempotently(event, received_at=received_at)
        except Exception as exc:
            # DB transaction rolls back in the repository. Leave for retry and
            # lower hot-loop pressure; SQS redrive policy ultimately routes to DLQ.
            delay = min(2 ** min(max(received_count - 1, 0), 10), self.visibility_timeout)
            _log_event(
                logging.ERROR,
                "telemetry_persistence_failed",
                outcome=MessageOutcome.RETRY,
                receive_count=received_count,
                visibility_delay_seconds=delay,
                error_type=type(exc).__name__,
                elapsed_ms=round((perf_counter() - started) * 1000, 2),
            )
            try:
                self.sqs.change_message_visibility(
                    QueueUrl=self.queue_url,
                    ReceiptHandle=receipt_handle,
                    VisibilityTimeout=delay,
                )
            except Exception as visibility_error:
                _log_event(
                    logging.ERROR,
                    "telemetry_visibility_update_failed",
                    error_type=type(visibility_error).__name__,
                )
            return MessageOutcome.RETRY

        try:
            # Acknowledge only after the DB transaction returned successfully.
            self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=receipt_handle)
        except Exception as ack_error:
            # The committed event is idempotent, so redelivery is safe.
            _log_event(
                logging.ERROR,
                "telemetry_ack_failed_after_commit",
                outcome=MessageOutcome.ACK_RETRY,
                error_type=type(ack_error).__name__,
                elapsed_ms=round((perf_counter() - started) * 1000, 2),
            )
            return MessageOutcome.ACK_RETRY
        outcome = MessageOutcome.PROCESSED if inserted else MessageOutcome.DUPLICATE
        _log_event(
            logging.INFO,
            "telemetry_message_processed",
            outcome=outcome,
            receive_count=received_count,
            elapsed_ms=round((perf_counter() - started) * 1000, 2),
        )
        return outcome
