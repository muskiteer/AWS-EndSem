"""AWS Lambda proxy handler for UC15 image registration, status, listing, delete, and retry."""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config as BotoConfig

from src.common.auth import extract_user_id
from src.common.config import ApiConfig
from src.common.db import ImageRepository, utc_now_iso
from src.common.responses import ApiError, error_response, json_response
from src.common.s3_presign import S3StorageHelper
from src.common.validation import (
    generate_ulid,
    validate_image_id,
    validate_processing_options,
    validate_upload_request,
)

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _default_clients(region_name: str | None = None) -> tuple[Any, Any, Any, Any]:
    region = region_name or os.environ.get("AWS_REGION", "us-east-1")
    boto_cfg = BotoConfig(signature_version="s3v4")
    dynamodb = boto3.resource("dynamodb", region_name=region)
    s3 = boto3.client("s3", region_name=region, config=boto_cfg)
    sqs = boto3.client("sqs", region_name=region)
    sfn = boto3.client("stepfunctions", region_name=region)
    return dynamodb, s3, sqs, sfn


def _parse_json_body(event: dict[str, Any]) -> dict[str, Any]:
    raw_body = event.get("body")
    if not raw_body:
        raise ApiError(400, "EMPTY_BODY", "Request body is required.")
    if event.get("isBase64Encoded"):
        import base64

        raw_body = base64.b64decode(raw_body).decode("utf-8")
    try:
        parsed = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise ApiError(400, "INVALID_JSON", "Request body must be valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ApiError(400, "INVALID_JSON", "Request body must be a JSON object.")
    return parsed


def _download_stem(file_name: str | None, fallback: str) -> str:
    raw = (file_name or fallback).rsplit(".", 1)[0]
    cleaned = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in raw).strip("_")
    return cleaned or fallback


def _serialize_item(
    item: dict[str, Any],
    storage: S3StorageHelper,
    cfg: ApiConfig,
) -> dict[str, Any]:
    status = item.get("status")
    output_key = item.get("outputKey")
    compressed_key = item.get("compressedKey")
    thumbnail_url: str | None = None
    thumbnail_download_url: str | None = None
    compressed_url: str | None = None
    compressed_download_url: str | None = None
    stem = _download_stem(item.get("fileName"), item["SK"])

    if status == "READY":
        if isinstance(output_key, str) and output_key:
            thumbnail_url = storage.create_presigned_get(
                bucket=cfg.output_bucket,
                key=output_key,
                ttl_seconds=cfg.presigned_ttl_seconds,
            )
            thumbnail_download_url = storage.create_presigned_get(
                bucket=cfg.output_bucket,
                key=output_key,
                ttl_seconds=cfg.presigned_ttl_seconds,
                download_filename=f"{stem}-thumb.png",
            )
        if isinstance(compressed_key, str) and compressed_key:
            compressed_url = storage.create_presigned_get(
                bucket=cfg.output_bucket,
                key=compressed_key,
                ttl_seconds=cfg.presigned_ttl_seconds,
            )
            compressed_download_url = storage.create_presigned_get(
                bucket=cfg.output_bucket,
                key=compressed_key,
                ttl_seconds=cfg.presigned_ttl_seconds,
                download_filename=f"{stem}-compressed.png",
            )

    raw_options = item.get("options") or {}
    options = {
        "thumbnail": True,
        "grayscale": bool(raw_options.get("grayscale", False)),
        "compress": bool(raw_options.get("compress", False)),
    }

    payload: dict[str, Any] = {
        "imageId": item["SK"],
        "fileName": item.get("fileName"),
        "contentType": item.get("contentType"),
        "sizeBytes": item.get("sizeBytes"),
        "status": status,
        "options": options,
        "appliedStages": item.get("appliedStages", []),
        "createdAt": item.get("createdAt"),
        "updatedAt": item.get("updatedAt"),
        "attemptCount": item.get("attemptCount", 0),
        "thumbnailUrl": thumbnail_url,
        "thumbnailDownloadUrl": thumbnail_download_url,
        "compressedUrl": compressed_url,
        "compressedDownloadUrl": compressed_download_url,
    }
    if item.get("compressedSizeBytes") is not None:
        payload["compressedSizeBytes"] = item["compressedSizeBytes"]
    if item.get("compressedWidth") is not None and item.get("compressedHeight") is not None:
        payload["compressedWidth"] = item["compressedWidth"]
        payload["compressedHeight"] = item["compressedHeight"]
    if item.get("thumbSizeBytes") is not None:
        payload["thumbSizeBytes"] = item["thumbSizeBytes"]
    if item.get("errorCode"):
        payload["errorCode"] = item["errorCode"]
    if item.get("thumbWidth") is not None and item.get("thumbHeight") is not None:
        payload["thumbWidth"] = item["thumbWidth"]
        payload["thumbHeight"] = item["thumbHeight"]
    return payload


def _handle_post_images(
    event: dict[str, Any],
    user_id: str,
    repo: ImageRepository,
    storage: S3StorageHelper,
    cfg: ApiConfig,
) -> dict[str, Any]:
    body = _parse_json_body(event)
    specs = validate_upload_request(body, cfg)
    options = validate_processing_options(body)
    options_dict = options.to_dict()

    current_count = repo.count_user_images(user_id)
    if current_count + len(specs) > cfg.max_user_images:
        raise ApiError(
            429,
            "USER_QUOTA_EXCEEDED",
            f"Upload would exceed per-user limit of {cfg.max_user_images} images.",
        )

    uploads: list[dict[str, Any]] = []
    for spec in specs:
        image_id = generate_ulid()
        input_key = f"users/{user_id}/{image_id}/original.{spec.extension}"
        record = repo.create_uploading_record(
            user_id=user_id,
            image_id=image_id,
            file_name=spec.file_name,
            content_type=spec.content_type,
            size_bytes=spec.size_bytes,
            input_key=input_key,
            options=options_dict,
        )
        presigned = storage.create_presigned_upload(
            bucket=cfg.input_bucket,
            key=input_key,
            content_type=spec.content_type,
            max_bytes=cfg.max_image_bytes,
            ttl_seconds=cfg.presigned_ttl_seconds,
        )
        uploads.append(
            {
                "imageId": image_id,
                "fileName": record["fileName"],
                "contentType": record["contentType"],
                "sizeBytes": record["sizeBytes"],
                "status": record["status"],
                "options": options_dict,
                "inputKey": input_key,
                "expiresInSeconds": cfg.presigned_ttl_seconds,
                "upload": presigned,
            }
        )
    return json_response(201, {"items": uploads})


def _handle_list_images(
    event: dict[str, Any],
    user_id: str,
    repo: ImageRepository,
    storage: S3StorageHelper,
    cfg: ApiConfig,
) -> dict[str, Any]:
    query_params = event.get("queryStringParameters") or {}
    raw_limit = query_params.get("limit", "50")
    try:
        limit = max(1, min(100, int(raw_limit)))
    except ValueError as exc:
        raise ApiError(400, "INVALID_LIMIT", "Query parameter 'limit' must be an integer.") from exc

    next_token = query_params.get("nextToken")
    items, out_token = repo.list_user_images(user_id, limit=limit, next_token=next_token)
    serialized = [_serialize_item(item, storage, cfg) for item in items]
    response_body: dict[str, Any] = {"items": serialized}
    if out_token:
        response_body["nextToken"] = out_token
    return json_response(200, response_body)


def _handle_get_image(
    image_id: str,
    user_id: str,
    repo: ImageRepository,
    storage: S3StorageHelper,
    cfg: ApiConfig,
) -> dict[str, Any]:
    item = repo.get_user_image(user_id, image_id)
    return json_response(200, _serialize_item(item, storage, cfg))


def _handle_delete_image(
    image_id: str,
    user_id: str,
    repo: ImageRepository,
    storage: S3StorageHelper,
    cfg: ApiConfig,
) -> dict[str, Any]:
    deleted = repo.delete_user_image(user_id, image_id)
    storage.delete_object_if_present(bucket=cfg.input_bucket, key=deleted.get("inputKey"))
    storage.delete_object_if_present(bucket=cfg.output_bucket, key=deleted.get("outputKey"))
    storage.delete_object_if_present(bucket=cfg.output_bucket, key=deleted.get("compressedKey"))
    storage.delete_object_if_present(bucket=cfg.output_bucket, key=deleted.get("intermediateKey"))
    return json_response(200, {"imageId": image_id, "deleted": True})


def _handle_retry_image(
    image_id: str,
    user_id: str,
    repo: ImageRepository,
    storage: S3StorageHelper,
    sqs_client: Any,
    sfn_client: Any,
    cfg: ApiConfig,
) -> dict[str, Any]:
    if not cfg.state_machine_arn and not cfg.queue_url:
        raise ApiError(503, "RETRY_UNAVAILABLE", "Retry pipeline is not configured.")

    existing = repo.get_user_image(user_id, image_id)
    input_key = existing.get("inputKey")
    if not input_key or not storage.object_exists(bucket=cfg.input_bucket, key=input_key):
        raise ApiError(409, "ORIGINAL_OBJECT_MISSING", "Original S3 object is missing; re-upload required.")

    updated = repo.mark_retry_queued(user_id, image_id)
    synthetic_event = {
        "source": "aws.s3",
        "detail-type": "Object Created",
        "time": utc_now_iso(),
        "detail": {
            "bucket": {"name": cfg.input_bucket},
            "object": {"key": input_key},
            "reason": "ManualRetry",
        },
    }
    if cfg.state_machine_arn and sfn_client is not None:
        sfn_client.start_execution(
            stateMachineArn=cfg.state_machine_arn,
            input=json.dumps(synthetic_event),
        )
    else:
        sqs_client.send_message(QueueUrl=cfg.queue_url, MessageBody=json.dumps(synthetic_event))
    return json_response(202, _serialize_item(updated, storage, cfg))


def handle_request(
    event: dict[str, Any],
    *,
    cfg: ApiConfig,
    dynamodb_resource: Any,
    s3_client: Any,
    sqs_client: Any,
    sfn_client: Any = None,
) -> dict[str, Any]:
    """Route an API Gateway HTTP API v2 event with uniform auth and error handling."""
    logging.getLogger().setLevel(cfg.log_level)
    try:
        user_id = extract_user_id(event)
        route_key = event.get("routeKey") or (
            f"{event.get('requestContext', {}).get('http', {}).get('method', '')} "
            f"{event.get('rawPath', '')}"
        )
        path_params = event.get("pathParameters") or {}

        repo = ImageRepository(dynamodb_resource.Table(cfg.table_name))
        storage = S3StorageHelper(s3_client)

        if route_key == "POST /images":
            return _handle_post_images(event, user_id, repo, storage, cfg)
        if route_key == "GET /images":
            return _handle_list_images(event, user_id, repo, storage, cfg)
        if route_key == "GET /images/{imageId}":
            image_id = validate_image_id(path_params.get("imageId"))
            return _handle_get_image(image_id, user_id, repo, storage, cfg)
        if route_key == "DELETE /images/{imageId}":
            image_id = validate_image_id(path_params.get("imageId"))
            return _handle_delete_image(image_id, user_id, repo, storage, cfg)
        if route_key == "POST /images/{imageId}/retry":
            image_id = validate_image_id(path_params.get("imageId"))
            return _handle_retry_image(image_id, user_id, repo, storage, sqs_client, sfn_client, cfg)

        return error_response(404, "ROUTE_NOT_FOUND", "Unsupported API route.")
    except ApiError as exc:
        logger.info("Client/API error %s: %s", exc.code, exc.message)
        return error_response(exc.status_code, exc.code, exc.message)
    except Exception:
        logger.exception("Unhandled error while processing API request")
        return error_response(500, "INTERNAL_ERROR", "An unexpected internal error occurred.")


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:  # noqa: ARG001
    """AWS Lambda entrypoint."""
    cfg = ApiConfig.from_env()
    dynamodb, s3, sqs, sfn = _default_clients()
    return handle_request(
        event,
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
        sfn_client=sfn,
    )
