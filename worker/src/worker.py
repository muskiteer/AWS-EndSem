"""ECS Fargate worker supporting stage-pinned SQS polling and Step Functions one-shot RunTask."""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import sys
import tempfile
import threading
import time
import urllib.parse
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import boto3
from botocore.exceptions import ClientError

from src.config import WorkerConfig, configure_logging
from src.processor import (
    InvalidImageError,
    apply_grayscale_png,
    compress_image_png,
    generate_png_thumbnail,
)

logger = logging.getLogger(__name__)

_KEY_PATTERN = re.compile(r"^users/([^/]+)/([^/]+)/original\.(jpg|jpeg|png|webp)$")
_SFN_TERMINATED_CODES = {"TaskDoesNotExist", "TaskTimedOut", "InvalidToken"}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_s3_event(raw_body: str, expected_bucket: str) -> tuple[str, str, str] | None:
    """Parse an EventBridge S3 Object Created payload into (user_id, image_id, key)."""
    try:
        envelope = json.loads(raw_body)
    except json.JSONDecodeError:
        logger.warning("Ignoring non-JSON SQS message body")
        return None

    if not isinstance(envelope, dict):
        return None

    detail = envelope.get("detail")
    if not isinstance(detail, dict):
        logger.warning("Ignoring SQS event without EventBridge detail object")
        return None

    bucket_name = detail.get("bucket", {}).get("name")
    raw_key = detail.get("object", {}).get("key")
    if bucket_name != expected_bucket or not isinstance(raw_key, str):
        logger.warning("Ignoring event for unexpected bucket=%s key=%s", bucket_name, raw_key)
        return None

    key = urllib.parse.unquote_plus(raw_key)
    match = _KEY_PATTERN.match(key)
    if not match:
        logger.warning("Ignoring S3 object outside expected prefix/pattern: %s", key)
        return None

    user_id, image_id, _ = match.groups()
    return user_id, image_id, key


def parse_step_function_task(raw_body: str) -> dict[str, Any] | None:
    """Parse a Step Functions waitForTaskToken SQS stage message if applicable."""
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        return None

    if not isinstance(payload, dict) or payload.get("source") != "uc15.stepfunctions":
        return None
    required = ("stage", "taskToken", "userId", "imageId", "sourceBucket", "sourceKey")
    if not all(isinstance(payload.get(field), str) and payload[field] for field in required):
        logger.warning("Malformed Step Functions stage payload")
        return None
    return payload


@contextmanager
def _visibility_heartbeat(
    sqs_client: Any,
    queue_url: str,
    receipt_handle: str,
    visibility_timeout: int,
) -> Iterator[None]:
    """Extend SQS message visibility periodically during long-running jobs."""
    stop_event = threading.Event()
    interval = max(10, visibility_timeout // 2)

    def _beat() -> None:
        while not stop_event.wait(interval):
            try:
                sqs_client.change_message_visibility(
                    QueueUrl=queue_url,
                    ReceiptHandle=receipt_handle,
                    VisibilityTimeout=visibility_timeout,
                )
            except Exception:
                logger.warning("Failed to extend SQS message visibility", exc_info=True)

    thread = threading.Thread(target=_beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop_event.set()
        thread.join(timeout=2)


def _claim_job(table: Any, user_id: str, image_id: str, cfg: WorkerConfig) -> str:
    """Conditionally claim UPLOADING/QUEUED or stale PROCESSING record for direct events."""
    now_epoch = int(time.time())
    lease_expires = now_epoch + cfg.lease_seconds
    now_iso = _utc_now_iso()

    try:
        table.update_item(
            Key={"PK": user_id, "SK": image_id},
            UpdateExpression=(
                "SET #status = :processing, workerId = :worker_id, "
                "leaseExpiresAt = :lease_exp, updatedAt = :now "
                "ADD attemptCount :one"
            ),
            ConditionExpression=(
                "attribute_exists(PK) AND ("
                "#status IN (:uploading, :queued) OR "
                "(#status = :processing AND (attribute_not_exists(leaseExpiresAt) OR leaseExpiresAt < :now_epoch))"
                ")"
            ),
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":processing": "PROCESSING",
                ":uploading": "UPLOADING",
                ":queued": "QUEUED",
                ":worker_id": cfg.worker_id,
                ":lease_exp": lease_expires,
                ":now": now_iso,
                ":now_epoch": now_epoch,
                ":one": 1,
            },
        )
        return "CLAIMED"
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise

    current = table.get_item(Key={"PK": user_id, "SK": image_id}).get("Item")
    if not current:
        return "ALREADY_DONE"
    if current.get("status") in {"READY", "FAILED"}:
        return "ALREADY_DONE"
    return "BUSY"


def _mark_stage_processing(
    table: Any,
    *,
    user_id: str,
    image_id: str,
    stage: str,
    cfg: WorkerConfig,
) -> None:
    now_epoch = int(time.time())
    table.update_item(
        Key={"PK": user_id, "SK": image_id},
        UpdateExpression=(
            "SET #status = :processing, currentStage = :stage, workerId = :worker_id, "
            "leaseExpiresAt = :lease_exp, updatedAt = :now"
        ),
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":processing": "PROCESSING",
            ":stage": stage,
            ":worker_id": cfg.worker_id,
            ":lease_exp": now_epoch + cfg.lease_seconds,
            ":now": _utc_now_iso(),
        },
    )


def _append_stage(
    table: Any,
    *,
    user_id: str,
    image_id: str,
    stage: str,
    extra_set: str = "",
    extra_vals: dict[str, Any] | None = None,
) -> None:
    expr = "SET appliedStages = list_append(if_not_exists(appliedStages, :empty), :stage_list), updatedAt = :now"
    values: dict[str, Any] = {
        ":empty": [],
        ":stage_list": [stage],
        ":now": _utc_now_iso(),
    }
    if extra_set:
        expr = f"{expr}, {extra_set}"
    if extra_vals:
        values.update(extra_vals)
    table.update_item(
        Key={"PK": user_id, "SK": image_id},
        UpdateExpression=expr,
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeValues=values,
    )


def _mark_ready(
    table: Any,
    *,
    user_id: str,
    image_id: str,
    output_key: str,
    width: int,
    height: int,
    size_bytes: int,
    stage_name: str = "THUMBNAIL",
) -> None:
    table.update_item(
        Key={"PK": user_id, "SK": image_id},
        UpdateExpression=(
            "SET #status = :ready, outputKey = :output_key, thumbWidth = :w, "
            "thumbHeight = :h, thumbSizeBytes = :sb, updatedAt = :now, "
            "appliedStages = list_append(if_not_exists(appliedStages, :empty), :stage_list) "
            "REMOVE leaseExpiresAt, workerId, errorCode, currentStage"
        ),
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":ready": "READY",
            ":output_key": output_key,
            ":w": width,
            ":h": height,
            ":sb": size_bytes,
            ":now": _utc_now_iso(),
            ":empty": [],
            ":stage_list": [stage_name],
        },
    )


def _mark_failed(table: Any, *, user_id: str, image_id: str, error_code: str) -> None:
    table.update_item(
        Key={"PK": user_id, "SK": image_id},
        UpdateExpression=(
            "SET #status = :failed, errorCode = :err, updatedAt = :now "
            "REMOVE leaseExpiresAt, workerId, currentStage"
        ),
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":failed": "FAILED",
            ":err": error_code,
            ":now": _utc_now_iso(),
        },
    )


def _download_bounded(s3_client: Any, bucket: str, key: str, dest: Path, max_bytes: int) -> None:
    obj = s3_client.get_object(Bucket=bucket, Key=key)
    content_length = obj.get("ContentLength")
    if isinstance(content_length, int) and content_length > max_bytes:
        raise InvalidImageError("IMAGE_TOO_LARGE", "S3 object exceeds maximum allowed byte size.")

    total = 0
    body = obj["Body"]
    try:
        with dest.open("wb") as handle:
            for chunk in body.iter_chunks(chunk_size=65536):
                total += len(chunk)
                if total > max_bytes:
                    raise InvalidImageError("IMAGE_TOO_LARGE", "Streamed image exceeds byte limit.")
                handle.write(chunk)
    finally:
        body.close()


def _safe_send_task_success(sfn_client: Any, task_token: str, output: dict[str, Any]) -> None:
    if sfn_client is None:
        return
    try:
        sfn_client.send_task_success(taskToken=task_token, output=json.dumps(output))
    except ClientError as exc:
        if exc.response["Error"]["Code"] in _SFN_TERMINATED_CODES:
            logger.warning("Step Functions task already closed/timed out during send_task_success")
            return
        raise


def _safe_send_task_failure(sfn_client: Any, task_token: str, error: str, cause: str) -> None:
    if sfn_client is None:
        return
    try:
        sfn_client.send_task_failure(taskToken=task_token, error=error, cause=cause)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in _SFN_TERMINATED_CODES:
            logger.warning("Step Functions task already closed/timed out during send_task_failure")
            return
        raise


def execute_stage(
    *,
    stage: str,
    user_id: str,
    image_id: str,
    source_bucket: str,
    source_key: str,
    cfg: WorkerConfig,
    s3_client: Any,
    dynamodb_resource: Any,
    job_id: str = "oneshot",
) -> dict[str, Any]:
    """Execute a single image-processing stage (GRAYSCALE, COMPRESS, or THUMBNAIL)."""
    stage = stage.upper()
    if cfg.worker_stage != "ALL" and stage != cfg.worker_stage:
        raise InvalidImageError(
            "STAGE_MISMATCH",
            f"Worker container is pinned to {cfg.worker_stage}, received {stage}.",
        )

    log_extra = {"imageId": image_id, "jobId": job_id, "userId": user_id, "workerId": cfg.worker_id}
    table = dynamodb_resource.Table(cfg.table_name)
    record = table.get_item(Key={"PK": user_id, "SK": image_id}).get("Item")
    if not record:
        raise InvalidImageError("IMAGE_NOT_FOUND", "Registered DynamoDB image record does not exist.")

    _mark_stage_processing(table, user_id=user_id, image_id=image_id, stage=stage, cfg=cfg)
    logger.info("Executing stage %s", stage, extra={**log_extra, "status": "PROCESSING"})

    with tempfile.TemporaryDirectory(prefix="uc15-worker-") as tmp_dir:
        local_path = Path(tmp_dir) / "source"
        try:
            _download_bounded(s3_client, source_bucket, source_key, local_path, cfg.max_image_bytes)

            if stage == "GRAYSCALE":
                result = apply_grayscale_png(
                    local_path,
                    max_image_bytes=cfg.max_image_bytes,
                    max_pixels=cfg.max_pixels,
                )
                bw_key = f"users/{user_id}/{image_id}/stage_bw.png"
                s3_client.put_object(
                    Bucket=cfg.output_bucket,
                    Key=bw_key,
                    Body=result.data,
                    ContentType="image/png",
                )
                _append_stage(
                    table,
                    user_id=user_id,
                    image_id=image_id,
                    stage="GRAYSCALE",
                    extra_set="intermediateKey = :ik",
                    extra_vals={":ik": bw_key},
                )
                logger.info("Completed GRAYSCALE stage", extra={**log_extra, "status": "PROCESSING"})
                return {"sourceBucket": cfg.output_bucket, "sourceKey": bw_key}

            if stage == "COMPRESS":
                result = compress_image_png(
                    local_path,
                    max_image_bytes=cfg.max_image_bytes,
                    max_pixels=cfg.max_pixels,
                )
                comp_key = f"users/{user_id}/{image_id}/compressed.png"
                comp_size = len(result.data)
                s3_client.put_object(
                    Bucket=cfg.output_bucket,
                    Key=comp_key,
                    Body=result.data,
                    ContentType="image/png",
                )
                _append_stage(
                    table,
                    user_id=user_id,
                    image_id=image_id,
                    stage="COMPRESS",
                    extra_set=(
                        "compressedKey = :ck, compressedSizeBytes = :cs, "
                        "compressedWidth = :cw, compressedHeight = :ch"
                    ),
                    extra_vals={
                        ":ck": comp_key,
                        ":cs": comp_size,
                        ":cw": result.width,
                        ":ch": result.height,
                    },
                )
                logger.info("Completed COMPRESS stage", extra={**log_extra, "status": "PROCESSING"})
                return {
                    "compressedKey": comp_key,
                    "compressedSizeBytes": comp_size,
                    "compressedWidth": result.width,
                    "compressedHeight": result.height,
                }

            if stage == "THUMBNAIL":
                thumb = generate_png_thumbnail(
                    local_path,
                    max_image_bytes=cfg.max_image_bytes,
                    max_pixels=cfg.max_pixels,
                    thumb_max_size=cfg.thumb_max_size,
                )
                output_key = f"users/{user_id}/{image_id}/thumb.png"
                thumb_size = len(thumb.data)
                s3_client.put_object(
                    Bucket=cfg.output_bucket,
                    Key=output_key,
                    Body=thumb.data,
                    ContentType="image/png",
                )
                _mark_ready(
                    table,
                    user_id=user_id,
                    image_id=image_id,
                    output_key=output_key,
                    width=thumb.width,
                    height=thumb.height,
                    size_bytes=thumb_size,
                    stage_name="THUMBNAIL",
                )
                logger.info("Completed THUMBNAIL stage and marked READY", extra={**log_extra, "status": "READY"})
                return {
                    "outputKey": output_key,
                    "thumbWidth": thumb.width,
                    "thumbHeight": thumb.height,
                    "thumbSizeBytes": thumb_size,
                }

            raise InvalidImageError("UNKNOWN_STAGE", f"Unsupported pipeline stage: {stage}")
        except InvalidImageError as exc:
            logger.warning(
                "Permanent image failure in stage %s; marking FAILED",
                stage,
                extra={**log_extra, "status": "FAILED", "errorCode": exc.error_code},
            )
            if exc.error_code != "IMAGE_NOT_FOUND":
                _mark_failed(table, user_id=user_id, image_id=image_id, error_code=exc.error_code)
            raise


def _process_step_function_stage(
    task: dict[str, Any],
    *,
    job_id: str,
    receipt_handle: str,
    cfg: WorkerConfig,
    sqs_client: Any,
    s3_client: Any,
    dynamodb_resource: Any,
    sfn_client: Any,
) -> bool:
    task_token = task["taskToken"]
    with _visibility_heartbeat(sqs_client, cfg.queue_url, receipt_handle, cfg.visibility_timeout_seconds):
        try:
            output = execute_stage(
                stage=task["stage"],
                user_id=task["userId"],
                image_id=task["imageId"],
                source_bucket=task["sourceBucket"],
                source_key=task["sourceKey"],
                cfg=cfg,
                s3_client=s3_client,
                dynamodb_resource=dynamodb_resource,
                job_id=job_id,
            )
            _safe_send_task_success(sfn_client, task_token, output)
            return True
        except InvalidImageError as exc:
            err_name = "RecordNotFound" if exc.error_code == "IMAGE_NOT_FOUND" else "InvalidImageError"
            _safe_send_task_failure(sfn_client, task_token, err_name, exc.error_code)
            return True


def process_message(
    message: dict[str, Any],
    *,
    cfg: WorkerConfig,
    sqs_client: Any,
    s3_client: Any,
    dynamodb_resource: Any,
    sfn_client: Any = None,
) -> bool:
    """Process either a Step Functions SQS stage task or a direct EventBridge S3 event."""
    job_id = message.get("MessageId", "unknown")
    receipt_handle = message["ReceiptHandle"]
    raw_body = message.get("Body", "")

    sfn_task = parse_step_function_task(raw_body)
    if sfn_task is not None:
        return _process_step_function_stage(
            sfn_task,
            job_id=job_id,
            receipt_handle=receipt_handle,
            cfg=cfg,
            sqs_client=sqs_client,
            s3_client=s3_client,
            dynamodb_resource=dynamodb_resource,
            sfn_client=sfn_client,
        )

    parsed = parse_s3_event(raw_body, cfg.input_bucket)
    if not parsed:
        return True

    user_id, image_id, input_key = parsed
    log_extra = {"imageId": image_id, "jobId": job_id, "userId": user_id, "workerId": cfg.worker_id}
    table = dynamodb_resource.Table(cfg.table_name)

    record = table.get_item(Key={"PK": user_id, "SK": image_id}).get("Item")
    if not record:
        logger.warning("Ignoring unmatched upload without DynamoDB metadata", extra=log_extra)
        return True

    claim_state = _claim_job(table, user_id, image_id, cfg)
    if claim_state == "ALREADY_DONE":
        logger.info("Duplicate delivery for already-finalized image; acknowledging", extra=log_extra)
        return True
    if claim_state == "BUSY":
        logger.info("Image currently leased by another worker; deferring retry", extra=log_extra)
        return False

    with _visibility_heartbeat(sqs_client, cfg.queue_url, receipt_handle, cfg.visibility_timeout_seconds):
        try:
            execute_stage(
                stage="THUMBNAIL",
                user_id=user_id,
                image_id=image_id,
                source_bucket=cfg.input_bucket,
                source_key=input_key,
                cfg=cfg,
                s3_client=s3_client,
                dynamodb_resource=dynamodb_resource,
                job_id=job_id,
            )
            return True
        except InvalidImageError:
            return True


def run_oneshot_stage(cfg: WorkerConfig) -> int:
    """Execute a single stage launched on-demand by Step Functions ecs:runTask.sync."""
    user_id = os.environ["USER_ID"]
    image_id = os.environ["IMAGE_ID"]
    source_bucket = os.environ["SOURCE_BUCKET"]
    source_key = os.environ["SOURCE_KEY"]
    stage = os.environ.get("STAGE", cfg.worker_stage).upper()

    s3_client = boto3.client("s3", region_name=cfg.aws_region)
    dynamodb_resource = boto3.resource("dynamodb", region_name=cfg.aws_region)

    try:
        execute_stage(
            stage=stage,
            user_id=user_id,
            image_id=image_id,
            source_bucket=source_bucket,
            source_key=source_key,
            cfg=cfg,
            s3_client=s3_client,
            dynamodb_resource=dynamodb_resource,
            job_id=f"ecs-runtask-{stage.lower()}",
        )
        return 0
    except InvalidImageError:
        return 1


def run_worker_loop(cfg: WorkerConfig) -> None:
    """Continuously long-poll SQS until SIGTERM or SIGINT is received."""
    shutdown_requested = False

    def _handle_signal(signum: int, frame: Any) -> None:  # noqa: ARG001
        nonlocal shutdown_requested
        logger.info("Received shutdown signal %s; finishing active work before exit", signum)
        shutdown_requested = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    sqs_client = boto3.client("sqs", region_name=cfg.aws_region)
    s3_client = boto3.client("s3", region_name=cfg.aws_region)
    dynamodb_resource = boto3.resource("dynamodb", region_name=cfg.aws_region)
    sfn_client = boto3.client("stepfunctions", region_name=cfg.aws_region)

    logger.info("Worker polling started for stage=%s", cfg.worker_stage, extra={"workerId": cfg.worker_id})

    while not shutdown_requested:
        try:
            response = sqs_client.receive_message(
                QueueUrl=cfg.queue_url,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=cfg.poll_wait_seconds,
                AttributeNames=["ApproximateReceiveCount"],
            )
        except Exception:
            logger.exception("Error polling SQS queue; backing off briefly")
            time.sleep(2)
            continue

        for message in response.get("Messages", []):
            try:
                should_ack = process_message(
                    message,
                    cfg=cfg,
                    sqs_client=sqs_client,
                    s3_client=s3_client,
                    dynamodb_resource=dynamodb_resource,
                    sfn_client=sfn_client,
                )
                if should_ack:
                    sqs_client.delete_message(
                        QueueUrl=cfg.queue_url,
                        ReceiptHandle=message["ReceiptHandle"],
                    )
            except Exception:
                logger.exception(
                    "Transient failure processing SQS message; leaving on queue for retry",
                    extra={"jobId": message.get("MessageId", "unknown"), "workerId": cfg.worker_id},
                )


def main() -> None:
    """Container entrypoint supporting POLL (SQS service) and ONESHOT (ECS RunTask)."""
    cfg = WorkerConfig.from_env()
    configure_logging(cfg.log_level)
    if cfg.run_mode == "ONESHOT":
        sys.exit(run_oneshot_stage(cfg))
    run_worker_loop(cfg)


if __name__ == "__main__":
    main()
