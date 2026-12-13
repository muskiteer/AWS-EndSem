"""Runtime configuration and structured JSON logging for the ECS Fargate worker."""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class WorkerConfig:
    """Immutable worker configuration read from ECS task environment variables."""

    queue_url: str
    input_bucket: str
    output_bucket: str
    table_name: str
    aws_region: str
    worker_stage: str
    run_mode: str
    max_image_bytes: int
    max_pixels: int
    thumb_max_size: int
    poll_wait_seconds: int
    visibility_timeout_seconds: int
    lease_seconds: int
    log_level: str
    worker_id: str

    @classmethod
    def from_env(cls) -> "WorkerConfig":
        """Load configuration from environment variables."""
        return cls(
            queue_url=os.environ.get("QUEUE_URL", ""),
            input_bucket=os.environ["INPUT_BUCKET"],
            output_bucket=os.environ["OUTPUT_BUCKET"],
            table_name=os.environ["TABLE_NAME"],
            aws_region=os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1")),
            worker_stage=os.environ.get("WORKER_STAGE", "ALL").upper(),
            run_mode=os.environ.get("RUN_MODE", "POLL").upper(),
            max_image_bytes=int(os.environ.get("MAX_IMAGE_BYTES", str(10 * 1024 * 1024))),
            max_pixels=int(os.environ.get("MAX_PIXELS", "25000000")),
            thumb_max_size=int(os.environ.get("THUMB_MAX_SIZE", "256")),
            poll_wait_seconds=int(os.environ.get("POLL_WAIT_SECONDS", "20")),
            visibility_timeout_seconds=int(os.environ.get("VISIBILITY_TIMEOUT_SECONDS", "120")),
            lease_seconds=int(os.environ.get("LEASE_SECONDS", "120")),
            log_level=os.environ.get("LOG_LEVEL", "INFO"),
            worker_id=os.environ.get("HOSTNAME", f"worker-{uuid.uuid4().hex[:8]}"),
        )


class JsonFormatter(logging.Formatter):
    """Formats logs as single-line JSON with correlation fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in ("imageId", "jobId", "userId", "workerId", "status", "errorCode"):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(level: str) -> None:
    """Configure root logger for structured JSON CloudWatch logs."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
