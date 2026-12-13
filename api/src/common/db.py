"""DynamoDB data access helpers for image metadata and status."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from src.common.responses import ApiError


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ImageRepository:
    """Encapsulates single-table DynamoDB operations partitioned by userId (PK)."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def count_user_images(self, user_id: str) -> int:
        """Count existing images for a user via partition Query (never Scan)."""
        response = self._table.query(
            KeyConditionExpression=Key("PK").eq(user_id),
            Select="COUNT",
        )
        return int(response.get("Count", 0))

    def create_uploading_record(
        self,
        *,
        user_id: str,
        image_id: str,
        file_name: str,
        content_type: str,
        size_bytes: int,
        input_key: str,
        options: dict[str, bool] | None = None,
    ) -> dict[str, Any]:
        """Insert a new image item in UPLOADING state."""
        now = utc_now_iso()
        effective_options = options or {"thumbnail": True, "grayscale": False, "compress": False}
        item: dict[str, Any] = {
            "PK": user_id,
            "SK": image_id,
            "imageId": image_id,
            "userId": user_id,
            "status": "UPLOADING",
            "fileName": file_name,
            "contentType": content_type,
            "sizeBytes": size_bytes,
            "inputKey": input_key,
            "options": effective_options,
            "createdAt": now,
            "updatedAt": now,
            "attemptCount": 0,
        }
        try:
            self._table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ApiError(409, "IMAGE_CONFLICT", "Generated imageId already exists.") from exc
            raise
        return item

    def list_user_images(
        self,
        user_id: str,
        *,
        limit: int = 50,
        next_token: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Query images owned by user_id sorted newest-first by ULID SK."""
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("PK").eq(user_id),
            "ScanIndexForward": False,
            "Limit": limit,
        }
        if next_token:
            try:
                decoded = base64.urlsafe_b64decode(next_token.encode("ascii")).decode("utf-8")
                exclusive_key = json.loads(decoded)
                if exclusive_key.get("PK") != user_id:
                    raise ValueError("Token PK mismatch")
                kwargs["ExclusiveStartKey"] = exclusive_key
            except Exception as exc:
                raise ApiError(400, "INVALID_PAGINATION_TOKEN", "Invalid nextToken value.") from exc

        response = self._table.query(**kwargs)
        items = response.get("Items", [])
        last_key = response.get("LastEvaluatedKey")
        encoded_next: str | None = None
        if last_key:
            raw = json.dumps(last_key).encode("utf-8")
            encoded_next = base64.urlsafe_b64encode(raw).decode("ascii")
        return items, encoded_next

    def get_user_image(self, user_id: str, image_id: str) -> dict[str, Any]:
        """Fetch a single image record verifying ownership via composite PK/SK."""
        response = self._table.get_item(Key={"PK": user_id, "SK": image_id})
        item = response.get("Item")
        if not item:
            raise ApiError(404, "IMAGE_NOT_FOUND", "Image was not found.")
        return item

    def delete_user_image(self, user_id: str, image_id: str) -> dict[str, Any]:
        """Delete an owned image record and return the deleted attributes."""
        try:
            response = self._table.delete_item(
                Key={"PK": user_id, "SK": image_id},
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
                ReturnValues="ALL_OLD",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ApiError(404, "IMAGE_NOT_FOUND", "Image was not found.") from exc
            raise
        return response.get("Attributes", {})

    def mark_retry_queued(self, user_id: str, image_id: str, max_attempts: int = 5) -> dict[str, Any]:
        """Conditionally transition a FAILED image back to QUEUED for controlled retry."""
        now = utc_now_iso()
        try:
            response = self._table.update_item(
                Key={"PK": user_id, "SK": image_id},
                UpdateExpression=(
                    "SET #status = :queued, updatedAt = :now "
                    "REMOVE errorCode, leaseExpiresAt, workerId"
                ),
                ConditionExpression=(
                    "attribute_exists(PK) AND #status = :failed AND "
                    "(attribute_not_exists(attemptCount) OR attemptCount < :max_attempts)"
                ),
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":queued": "QUEUED",
                    ":failed": "FAILED",
                    ":now": now,
                    ":max_attempts": max_attempts,
                },
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ApiError(
                    409,
                    "RETRY_NOT_ELIGIBLE",
                    "Image must be in FAILED state and below retry limit.",
                ) from exc
            raise
        return response.get("Attributes", {})
