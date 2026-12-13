"""Request payload validation and ULID generation utilities."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any

from src.common.config import ALLOWED_MIME_TO_EXT, ApiConfig
from src.common.responses import ApiError

_CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_IMAGE_ID_RE = re.compile(r"^[0-9A-Za-z_-]{10,64}$")


def generate_ulid() -> str:
    """Generate a 26-character lexicographically sortable ULID string."""
    timestamp_ms = int(time.time() * 1000)
    time_chars: list[str] = []
    for _ in range(10):
        time_chars.append(_CROCKFORD_ALPHABET[timestamp_ms & 0x1F])
        timestamp_ms >>= 5
    time_part = "".join(reversed(time_chars))

    random_int = int.from_bytes(os.urandom(10), "big")
    rand_chars: list[str] = []
    for _ in range(16):
        rand_chars.append(_CROCKFORD_ALPHABET[random_int & 0x1F])
        random_int >>= 5
    rand_part = "".join(reversed(rand_chars))
    return f"{time_part}{rand_part}"


def sanitize_filename(raw_name: str) -> str:
    """Normalize a user-supplied filename to a safe display string."""
    base = raw_name.replace("\\", "/").split("/")[-1].strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    return (cleaned or "image")[:128]


def validate_image_id(image_id: str | None) -> str:
    """Validate path parameter imageId format."""
    if not image_id or not _IMAGE_ID_RE.match(image_id):
        raise ApiError(400, "INVALID_IMAGE_ID", "Invalid image identifier format.")
    return image_id


@dataclass(frozen=True)
class ProcessingOptions:
    """Selected Step Functions processing stages (thumbnail is always mandatory)."""

    thumbnail: bool = True
    grayscale: bool = False
    compress: bool = False

    def to_dict(self) -> dict[str, bool]:
        """Serialize options for DynamoDB and API responses."""
        return {
            "thumbnail": True,
            "grayscale": self.grayscale,
            "compress": self.compress,
        }


def validate_processing_options(body: dict[str, Any]) -> ProcessingOptions:
    """Validate optional processing flags; thumbnail resize is always mandatory."""
    raw_opts = body.get("options")
    if raw_opts is None:
        return ProcessingOptions()
    if not isinstance(raw_opts, dict):
        raise ApiError(400, "INVALID_OPTIONS", "'options' must be a JSON object.")

    grayscale = raw_opts.get("grayscale", False)
    compress = raw_opts.get("compress", False)
    if not isinstance(grayscale, bool) or not isinstance(compress, bool):
        raise ApiError(400, "INVALID_OPTIONS", "'grayscale' and 'compress' must be booleans.")

    return ProcessingOptions(thumbnail=True, grayscale=grayscale, compress=compress)


@dataclass(frozen=True)
class UploadFileSpec:
    """Validated metadata for a single file upload registration."""

    file_name: str
    content_type: str
    extension: str
    size_bytes: int


def validate_upload_request(body: dict[str, Any], cfg: ApiConfig) -> list[UploadFileSpec]:
    """Validate a batch of 1..MAX_BATCH_FILES upload requests."""
    files = body.get("files")
    if not isinstance(files, list) or len(files) == 0:
        raise ApiError(400, "INVALID_REQUEST", "Request must include a non-empty 'files' list.")
    if len(files) > cfg.max_batch_files:
        raise ApiError(
            400,
            "TOO_MANY_FILES",
            f"At most {cfg.max_batch_files} files may be registered per request.",
        )

    specs: list[UploadFileSpec] = []
    for index, item in enumerate(files):
        if not isinstance(item, dict):
            raise ApiError(400, "INVALID_FILE_SPEC", f"File entry at index {index} must be an object.")

        raw_name = item.get("fileName")
        content_type = item.get("contentType")
        size_bytes = item.get("sizeBytes")

        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ApiError(400, "INVALID_FILE_NAME", f"File at index {index} is missing 'fileName'.")
        if not isinstance(content_type, str) or content_type not in ALLOWED_MIME_TO_EXT:
            raise ApiError(
                400,
                "UNSUPPORTED_MEDIA_TYPE",
                "Only JPEG, PNG, and WebP images are supported.",
            )
        if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0:
            raise ApiError(400, "INVALID_FILE_SIZE", "File size must be a positive integer.")
        if size_bytes > cfg.max_image_bytes:
            raise ApiError(
                400,
                "FILE_TOO_LARGE",
                f"File exceeds maximum allowed size of {cfg.max_image_bytes} bytes.",
            )

        specs.append(
            UploadFileSpec(
                file_name=sanitize_filename(raw_name),
                content_type=content_type,
                extension=ALLOWED_MIME_TO_EXT[content_type],
                size_bytes=size_bytes,
            )
        )
    return specs
