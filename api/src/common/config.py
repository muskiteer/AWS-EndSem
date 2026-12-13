"""Runtime configuration for the UC15 API Lambda handlers."""

from __future__ import annotations

import os
from dataclasses import dataclass

ALLOWED_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


@dataclass(frozen=True)
class ApiConfig:
    """Immutable configuration loaded from Lambda environment variables."""

    table_name: str
    input_bucket: str
    output_bucket: str
    queue_url: str
    state_machine_arn: str
    max_image_bytes: int
    max_batch_files: int
    max_user_images: int
    presigned_ttl_seconds: int
    log_level: str

    @classmethod
    def from_env(cls) -> "ApiConfig":
        """Load configuration from environment variables with safe defaults."""
        return cls(
            table_name=os.environ["TABLE_NAME"],
            input_bucket=os.environ["INPUT_BUCKET"],
            output_bucket=os.environ["OUTPUT_BUCKET"],
            queue_url=os.environ.get("QUEUE_URL", ""),
            state_machine_arn=os.environ.get("STATE_MACHINE_ARN", ""),
            max_image_bytes=int(os.environ.get("MAX_IMAGE_BYTES", str(10 * 1024 * 1024))),
            max_batch_files=int(os.environ.get("MAX_BATCH_FILES", "10")),
            max_user_images=int(os.environ.get("MAX_USER_IMAGES", "100")),
            presigned_ttl_seconds=int(os.environ.get("PRESIGNED_TTL_SECONDS", "300")),
            log_level=os.environ.get("LOG_LEVEL", "INFO"),
        )
