"""S3 presigned POST/GET URL generation and object management helpers."""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError


class S3StorageHelper:
    """Wraps scoped S3 presigned URL generation and cleanup operations."""

    def __init__(self, s3_client: Any) -> None:
        self._s3 = s3_client

    def create_presigned_upload(
        self,
        *,
        bucket: str,
        key: str,
        content_type: str,
        max_bytes: int,
        ttl_seconds: int,
    ) -> dict[str, Any]:
        """Generate a short-lived presigned POST restricted to exact key, MIME, and size range."""
        return self._s3.generate_presigned_post(
            Bucket=bucket,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"key": key},
                {"Content-Type": content_type},
                ["content-length-range", 1, max_bytes],
            ],
            ExpiresIn=ttl_seconds,
        )

    def create_presigned_get(
        self,
        *,
        bucket: str,
        key: str,
        ttl_seconds: int,
        download_filename: str | None = None,
    ) -> str:
        """Generate a fresh short-lived presigned GET URL for a READY output object."""
        params: dict[str, Any] = {"Bucket": bucket, "Key": key}
        if download_filename:
            safe_name = download_filename.replace('"', "").replace("\\", "")
            params["ResponseContentDisposition"] = f'attachment; filename="{safe_name}"'
        return self._s3.generate_presigned_url(
            "get_object",
            Params=params,
            ExpiresIn=ttl_seconds,
        )

    def object_exists(self, *, bucket: str, key: str) -> bool:
        """Return True if the S3 object exists and is accessible."""
        try:
            self._s3.head_object(Bucket=bucket, Key=key)
            return True
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise

    def delete_object_if_present(self, *, bucket: str, key: str | None) -> None:
        """Best-effort delete of an S3 object when key is present."""
        if key:
            self._s3.delete_object(Bucket=bucket, Key=key)
